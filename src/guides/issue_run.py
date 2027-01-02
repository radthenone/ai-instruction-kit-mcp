"""``kit-ai run`` i ``kit-ai gates`` — deterministyczne kroki procedury issue-run (#751–#754).

Kod liczy to, co wcześniej procedura opisywała prozą: rozmiar i model ticketu, kolejkę
z pominięciami, katalog i stan nocy, wybudzenia, raport oraz bramki po zmienionych
ścieżkach. Agent dostaje gotowy wynik i podejmuje tylko decyzje, których nie da się
policzyć (implementacja, ocena findingów, needs-human).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import locale
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from collections.abc import Callable, Generator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from guides.clients import CLIENT_ALIASES
from guides.council import ProfileError  # ładuje scripts/model_tiers.py na sys.path (#515)
from guides.github_api import (
    fetch_rest_pages,
    is_cloud_session,
    map_rest_issue,
    map_rest_issue_state,
)
from guides.host_profile import VPS_PROFILE, get_host_profile
from guides.issue_stats import (
    SIZE_PREFIX,
    SIZES,
    GhRun,
    IssueInfo,
    _gh_run,
    attach_sub_issues,
    build_wave_plan,
    detect_merged_issues,
)
from guides.manifest import CMD_PLACEHOLDER, load_manifest
from guides.night_ctx import (
    base_branch,
    check_glob,
    derived_gates,
    gate_rules,
    profile_gate_rules,
    render_night_ctx,
)
from guides.resolver import PROFILE_REL_PATH, normalize_language
from guides.retro import default_projects_root, find_session_files, parse_session
from guides.server_guard import parse_cloud_check
from guides.tools import (
    KNOWN_TOOLS,
    ToolProbe,
    detect_issue_tools,
    parse_tools,
    resolve_tool_executable,
)
from model_tiers import EXTERNAL_REVIEWERS, TIERS, effective_tier, parse_profile, parse_target_chains, resolve_chain

# Rozmiar → tier implementacji i agenci review (#751, #775). Review dostaje każdy rozmiar, a model
# agenta review to jego tier w `agents:` Profilu. Implementacja zostaje na tierze standard, bo słabszy
# model robi więcej tur i więcej błędów.
DEFAULT_SIZES: dict[str, dict[str, Any]] = {
    "S": {"implement": "standard", "reviews": ["review-bugbot"]},
    "M": {"implement": "standard", "reviews": ["review-bugbot", "review-edge"]},
    "L": {"implement": "standard", "reviews": ["review-bugbot", "review-edge", "open-code-review-delegate"]},
}
# Tier agenta review spoza `agents:` Profilu (np. skill zewnętrzny `open-code-review-delegate`).
REVIEW_TIER_DEFAULT = "heavy"
STATE_SKIP = ("ready-for-human", "needs-info", "needs-triage", "wontfix")
SKIP_CLOSED = "zamknięte"
# Ścieżki chronione bez bloku `merge.protected` w Profilu (#776); wpisy jednego repo idą do jego Profilu.
DEFAULT_PROTECTED = (
    "**/auth/**",
    "**/acl/**",
    "**/permissions/**",
    "**/payments/**",
    "**/stripe/**",
    "**/migrations/**",
    ".github/workflows/**",
    ".env*",
)
# `review`: mocniejsze review i auto-merge; `human`: PR czeka na człowieka (ready-for-human).
PROTECTED_MODES = ("review", "human")
MERGE_FIELDS = ("protected", "protected_mode")
PROTECTED_REVIEW = "review-security"
PROTECTED_REVIEW_TIER = "ultra"
# Skrót wyjścia bramek (#786): ogon zielonej i linie bez treści w czerwonej (kropki postępu pytest
# i unittest, testy zaliczone w trybie `-v`).
GREEN_TAIL = 5
PASS_NOISE = re.compile(
    r"^(\S+\.py )?[.sx]+(\s*\[\s*\d+%\])?$|^\w+ \(.* \.\.\. ok$|^\S+::.*\sPASSED(\s+\[\s*\d+%\])?$|^\[gw\d+\] \[\s*\d+%\] PASSED "
)
BRANCH_TYPES = {
    "feature": "feat",
    "enhancement": "feat",
    "fix": "fix",
    "bug": "fix",
    "security": "fix",
    "docs": "docs",
    "refactor": "refactor",
    "performance": "perf",
    "test": "test",
    "chore": "chore",
    "style": "style",
}
ACTIVE_STATUSES = ("working", "fixing")
DONE_STATUSES = ("merged", "needs-human", "skipped", "halted")
# Porażki wykonawcy przesuwające target na następny wpis łańcucha (#793) → etykieta w raporcie.
FAILURE_REASONS = {
    "limit": "limit",
    "provider": "błąd providera",
    "no-handback": "brak hand-backu",
    "stuck": "utknięcie",
    "unavailable": "niedostępny",
}
STATE_FILE = "state.json"
# Claude Code ustawia id sesji w każdej komendzie Bash; inni klienci nie, wtedy koszt = n/d.
SESSION_ENV = "CLAUDE_CODE_SESSION_ID"
DEFAULT_HOURS = 8.0
# Tick co 60 min: szturchnięcie po 1. oknie bez postępu, anulowanie po 2. (jak stary watchdog, #780).
STUCK_TICKS = 1
CANCEL_TICKS = 2
# Watchdog T3 (osobne zadanie): ile kolejnych wznowień przerwanego wątku orkiestratora, zanim noc dostaje halt.
MAX_RESUMES = 3
# Stany wątku T3 po Stop albo błędzie: zakolejkowany tick przypięty do wątku ich nie wznawia (próba #780).
DEAD_THREAD = ("interrupted", "failed", "error")
# Pola, które zmienia sam tick: nie liczą się jako postęp ticketu bez worktree.
_TICK_FIELDS = ("idle_ticks", "fingerprint")
# Limit providera przy wyczerpanym zapasie: pauza do resetu (+5 min), bez godziny resetu +30 min (#778).
DEFAULT_MAX_PAUSES = 3
# Sesje ticketów naraz w trybie ``--parallel`` bez ``--sessions`` i bez ``parallel:`` w Profilu (#788).
DEFAULT_SESSIONS = 2
PAUSE_MARGIN = timedelta(minutes=5)
PAUSE_NO_RESET = timedelta(minutes=30)
# Dalszy reset to błąd odczytu: w trwałej pamięci limitów wyłączyłby providera na wiele nocy (#840).
MAX_LIMIT = timedelta(days=31)
_RISKY_TITLE = re.compile(
    r"\b(auth\w*|acl|permission\w*|payment\w*|stripe|billing|migration\w*|migracj\w*|security|bezpiecze\w*)\b",
    re.IGNORECASE,
)
# Kandydaci na ścieżki w body: token w backtickach albo dowolny token z „/”.
_BODY_PATHS = (
    re.compile(r"`([^`\s]+)`"),
    re.compile(r"[^\s`'\"()\[\]<>,;|]*/[^\s`'\"()\[\]<>,;|]*"),
)
_SMALL_TYPES = ("docs", "chore", "test", "style")

Clock = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(raw: str) -> datetime:
    return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


# Czas trwania z komunikatu Antigravity („… Resets in 4h5m19s.”), sam albo z całym zdaniem.
_RESET_IN = re.compile(r"(?:^|Resets in )((?:\d+[dhms])+)\.?$")
_UNITS = {"d": "days", "h": "hours", "m": "minutes", "s": "seconds"}


def _parse_reset(raw: str, now: datetime) -> datetime:
    """Godzina resetu limitu z komunikatu providera.

    Args:
        raw: ISO UTC (także z ułamkiem sekund, jak ``resetAt`` w T3) albo czas trwania ``4h5m19s``.
        now: Bieżący czas, od którego liczy się czas trwania.

    Returns:
        datetime: Godzina resetu w UTC.

    Raises:
        ValueError: Nieznany format albo reset dalej niż ``MAX_LIMIT``.
    """
    match = _RESET_IN.search(raw.strip())
    try:
        if match:
            parts = re.findall(r"(\d+)([dhms])", match.group(1))
            reset = now + sum((timedelta(**{_UNITS[unit]: int(num)}) for num, unit in parts), timedelta())
        else:
            reset = _parse_iso(re.sub(r"\.\d+Z$", "Z", raw.strip()))
    except (ValueError, OverflowError) as err:
        raise ValueError(f"--reset {raw!r}: oczekiwano ISO UTC, np. 2026-12-21T03:00:00Z, albo czasu, np. 4h5m19s") from err
    if reset > now + MAX_LIMIT:
        raise ValueError(f"--reset {raw!r}: reset dalej niż {MAX_LIMIT.days} dni; sprawdź komunikat albo pomiń --reset")
    return reset


# --- rozmiar i targety (#751) ---------------------------------------------------------


def _mentions_protected(body: str, protected: Sequence[str]) -> bool:
    for pattern in _BODY_PATHS:
        for token in pattern.findall(body):
            path = re.sub(r":\d+(-\d+)?$", "", token.rstrip(".:")).removeprefix("./").lstrip("/")
            if any(glob_match(glob, path) for glob in protected):
                return True
    return False


def size_of(issue: IssueInfo, protected: Sequence[str] = DEFAULT_PROTECTED) -> tuple[str, str]:
    """Rozmiar ticketu i jego źródło.

    Args:
        issue: Issue z etykietami i treścią.
        protected: Globy ścieżek chronionych (``merge_policy``).

    Returns:
        tuple[str, str]: ``(S|M|L, "etykieta"|"heurystyka")``. Etykieta ``size: X`` wygrywa;
        bez niej L przy ryzykownym tytule, ścieżce chronionej w body albo >4 kryteriach,
        S dla docs/chore/test/style z ≤2 kryteriami, reszta M.
    """
    if issue.size_label:
        return issue.size_label, "etykieta"
    kind = issue.issue_type
    criteria = issue.acceptance_criteria_count
    risky = _RISKY_TITLE.search(issue.title) or _mentions_protected(issue.body, protected)
    if kind == "security" or risky or criteria > 4:
        return "L", "heurystyka"
    if kind in _SMALL_TYPES and criteria <= 2:
        return "S", "heurystyka"
    return "M", "heurystyka"


def size_routing(profile: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Mapowanie rozmiaru na tier implementacji i agentów review: domyślne nadpisane blokiem ``sizes:`` z Profilu.

    Args:
        profile: Wczytany Profil.

    Returns:
        dict: ``{rozmiar: {"implement": tier, "reviews": [agent, …]}}``; ``reviews: none`` albo ``[]`` = bez review.
            Klucz ``review`` (tier wszystkich agentów review rozmiaru) tylko, gdy ustawia go Profil.

    Raises:
        ValueError: Nieznany rozmiar, pole albo tier w bloku ``sizes:`` (komunikat z nazwą klucza).
    """
    routing = {size: {"implement": tiers["implement"], "reviews": list(tiers["reviews"])} for size, tiers in DEFAULT_SIZES.items()}
    block = profile.get("sizes")
    if not isinstance(block, dict):
        return routing
    for size, fields in block.items():
        if str(size) not in SIZES:
            raise ValueError(f"sizes.{size}: nieznany rozmiar (S, M, L)")
        if not isinstance(fields, dict):
            raise ValueError(f"sizes.{size}: oczekiwano mapy z polami implement, review i reviews")
        for key, raw in fields.items():
            if key in ("implement", "review"):
                if str(raw).strip() not in TIERS:
                    raise ValueError(f"sizes.{size}.{key}: nieznany tier {raw!r} ({', '.join(TIERS)})")
                routing[str(size)][key] = str(raw).strip()
            elif key == "reviews":
                names = [] if raw in (None, False) or str(raw).strip().lower() == "none" else raw
                names = names.split(",") if isinstance(names, str) else names
                if not isinstance(names, list):
                    raise ValueError(f"sizes.{size}.reviews: oczekiwano listy agentów albo none, jest {raw!r}")
                routing[str(size)]["reviews"] = [str(name).strip() for name in names if str(name).strip()]
            else:
                raise ValueError(f"sizes.{size}.{key}: nieznane pole (implement, review, reviews)")
    return routing


def _target(chains: dict[str, dict[str, list[dict]]], ref: str | None) -> dict[str, Any] | None:
    """Target i zapas dla refu ``<klient>.<tier>``; ``None`` dla braku review."""
    if ref is None:
        return None
    client, _, tier = ref.partition(".")
    tiers = chains.get(client, {})
    tier = effective_tier(tiers, tier)
    ref = f"{client}.{tier}"
    entries = tiers.get(tier) or []
    if not entries:
        return {"ref": ref, "error": f"brak targets.{client}.{tier} w Profilu"}
    return {"ref": ref, "target": entries[0], "fallback": entries[1:]}


_REF = re.compile(rf"[a-z]+\.(?:{'|'.join(TIERS)})")
_EXPLICIT = re.compile(r"([a-z]+):([^@\s]+)(?:@(\S+))?")


def _overrides(flag: str, values: str | list[str] | None, listed: set[int]) -> tuple[str | None, dict[int, str]]:
    """Nadpisania ``--impl`` / ``--review``: globalne ``<wartość>`` i per ticket ``[#]N=<wartość>`` (#792).

    Args:
        flag: Nazwa flagi do komunikatu błędu.
        values: Jedna wartość albo lista z powtórzonej flagi.
        listed: Numery ticketów listy nocy.

    Returns:
        tuple: ``(globalna wartość albo None, {numer: wartość})``.

    Raises:
        ValueError: Numer spoza listy nocy.
    """
    found: str | None = None
    per_ticket: dict[int, str] = {}
    for value in [values] if isinstance(values, str) else values or []:
        match = re.fullmatch(r"#?(\d+)=(.+)", value.strip())
        if not match:
            found = value.strip()
            continue
        number = int(match.group(1))
        if number not in listed:
            raise ValueError(f"{flag} #{number}: ticketu nie ma na liście nocy")
        per_ticket[number] = match.group(2).strip()
    return found, per_ticket


def _resolve(
    chains: dict[str, dict[str, list[dict]]], value: str | None, tier: str | None, client: str, source: str, role: str
) -> dict[str, Any] | None:
    """Target roli z refu ``<klient>.<tier>``, jawnego modelu ``<klient>:<model>[@<effort>]`` albo tieru z rozmiaru.

    Jawny model idzie pierwszy, łańcuch tieru tego klienta zostaje zapasem (``explicit: True``).

    Args:
        chains: Łańcuchy ``targets`` z Profilu.
        value: Nadpisanie z argumentu, ``none`` albo ``None`` (tier z rozmiaru).
        tier: Tier z rozmiaru ticketu; ``None`` = bez review.
        client: Klient orkiestratora.
        source: Źródło do planu i raportu (``profil``, ``argument globalny``, ``argument #N``).
        role: ``implement`` albo ``review``; ``none`` tylko dla review.

    Returns:
        dict | None: Wpis ``{ref, source, target, fallback}`` albo ``{ref, source, error}``; ``None`` bez review.
    """
    if value is None:
        return None if tier is None else {**(_target(chains, f"{client}.{tier}") or {}), "source": source}
    if value == "none":
        return None if role == "review" else {"ref": value, "source": source, "error": "implementacja bez targetu"}
    explicit = _EXPLICIT.fullmatch(value)
    if explicit:
        name, model, effort = explicit.groups()
        tiers = chains.get(name, {})
        tier = effective_tier(tiers, tier or "standard")
        ref = f"{name}.{tier}"
        tail = tiers.get(tier) or []
        if not tail:
            return {"ref": value, "source": source, "error": f"brak targets.{ref} w Profilu (zapas jawnego modelu)"}
        entry: dict[str, Any] = {"target": ref, "model": model}
        if effort:
            key = next((opt["id"] for opt in tail[0].get("options") or []), "effort")
            entry["options"] = [{"id": key, "value": effort}]
        head, *rest = resolve_chain(entry, chains)
        return {"ref": value, "source": source, "explicit": True, "target": head, "fallback": rest}
    if not _REF.fullmatch(value):
        return {"ref": value, "source": source, "error": "nieznany ref: <klient>.<tier> albo <klient>:<model>[@<effort>]"}
    return {**(_target(chains, value) or {}), "source": source}


def _with_client(chains: dict[str, dict[str, list[dict]]], raw: str) -> str:
    """Klient z ``--with``: klucz ``targets`` z Profilu, alias jak w ``clients:`` (``agy`` → ``antigravity``) (#840).

    Raises:
        ValueError: Brak ``targets.<klient>`` w Profilu.
    """
    name = raw.strip().lower()
    name = CLIENT_ALIASES.get(name, name)
    if name not in chains:
        raise ValueError(f"--with {raw}: brak targets.{name} w Profilu (dostępne: {', '.join(sorted(chains)) or 'brak'})")
    return name


def _with_first(
    chains: dict[str, dict[str, list[dict]]], name: str, tier: str, usual: dict[str, Any]
) -> dict[str, Any] | None:
    """Target implementacji z ``--with``: łańcuch klienta, a za nim łańcuch, który ticket miałby bez flagi (#840).

    Args:
        chains: Łańcuchy ``targets`` z Profilu.
        name: Klient z ``_with_client``.
        tier: Tier implementacji z rozmiaru ticketu.
        usual: Wpis implementacji bez flagi.

    Returns:
        dict | None: Wpis ``{ref, source, target, fallback}``; ``None``, gdy klient nie ma targetu dla tieru.
    """
    entry: dict[str, Any] = {**(_target(chains, f"{name}.{tier}") or {}), "source": f"--with {name}"}
    if "error" in entry:
        return None
    if "target" in usual:
        own = [entry["target"], *entry["fallback"]]
        entry["fallback"] = [*own[1:], *(item for item in (usual["target"], *usual["fallback"]) if item not in own)]
    return entry


def branch_name(issue: IssueInfo) -> str:
    """Nazwa brancha ``<typ>/<N>-<slug>`` z konwencji ``git-start``."""
    kind = BRANCH_TYPES.get(issue.issue_type, "feat")
    ascii_title = unicodedata.normalize("NFKD", issue.title).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", ascii_title.lower())
    slug = "-".join(words[:6])[:50].strip("-") or "change"
    return f"{kind}/{issue.number}-{slug}"


# --- plan nocy (#752) -----------------------------------------------------------------


def _issue_from(item: dict[str, Any]) -> IssueInfo:
    labels = [
        str(lbl.get("name", "")) if isinstance(lbl, dict) else str(lbl) for lbl in item.get("labels") or []
    ]
    return IssueInfo(
        number=int(item["number"]),
        title=str(item.get("title", "")),
        labels=[lbl for lbl in labels if lbl],
        body=str(item.get("body") or ""),
        state=str(item.get("state", "OPEN")).lower(),
    )


def fetch_plan_issues(workspace: Path, numbers: list[int] | None, gh_run: GhRun = _gh_run) -> list[IssueInfo]:
    """Issue z listy (także zamknięte) albo kolejka ``ready-for-agent`` (w chmurze REST)."""
    if is_cloud_session():
        if numbers:
            return [
                _issue_from(
                    map_rest_issue(
                        json.loads(gh_run(["gh", "api", f"repos/{{owner}}/{{repo}}/issues/{num}"], workspace))
                    )
                )
                for num in numbers
            ]
        items = fetch_rest_pages(
            gh_run,
            workspace,
            "repos/{owner}/{repo}/issues?state=open&labels=ready-for-agent",
            limit=100,
            exclude_prs=True,
        )
        return [_issue_from(map_rest_issue(item)) for item in items]
    fields = "number,title,labels,body,state"
    if numbers:
        return [
            _issue_from(json.loads(gh_run(["gh", "issue", "view", str(num), "--json", fields], workspace)))
            for num in numbers
        ]
    raw = gh_run(
        ["gh", "issue", "list", "--state", "open", "--label", "ready-for-agent", "--limit", "100", "--json", fields],
        workspace,
    )
    return [_issue_from(item) for item in json.loads(raw or "[]")]


def _blockers(workspace: Path, issue: IssueInfo, gh_run: GhRun) -> dict[int, str]:
    """Otwarte i zamknięte blokujące z relacji ``blocked_by`` GitHuba; błąd API → zależności z treści."""
    try:
        raw = gh_run(
            ["gh", "api", f"repos/{{owner}}/{{repo}}/issues/{issue.number}/dependencies/blocked_by"],
            workspace,
        )
        data = json.loads(raw or "[]")
        return {int(item["number"]): str(item.get("state", "open")).lower() for item in data}
    except (RuntimeError, ValueError, KeyError, TypeError):
        return {num: "open" for num in issue.dependencies}


def _design_spec(workspace: Path, base: str, number: int) -> str | None:
    """Treść ``docs/design/<N>.md`` z ``origin/<base>``; ``None``, gdy speca nie ma na bazie."""
    proc = subprocess.run(
        ["git", "show", f"origin/{base}:docs/design/{number}.md"],
        cwd=workspace,
        capture_output=True,
        check=False,
    )
    return proc.stdout.decode("utf-8", "replace") if proc.returncode == 0 else None


_TOKENS_HEADING = re.compile(r"^#+\s*Nowe / zmienione tokeny", re.IGNORECASE)


def _tokens_pending(spec: str, workspace: Path, gh_run: GhRun) -> int | None:
    """Pierwsze otwarte issue z sekcji „Nowe / zmienione tokeny” speca (błąd odczytu = otwarte)."""
    section: list[str] = []
    inside = False
    for line in spec.splitlines():
        if _TOKENS_HEADING.match(line):
            inside = True
        elif inside and line.startswith("#"):
            break
        elif inside:
            section.append(line)
    for ref in re.findall(r"#(\d+)", "\n".join(section)):
        try:
            if is_cloud_session():
                state = map_rest_issue_state(
                    json.loads(gh_run(["gh", "api", f"repos/{{owner}}/{{repo}}/issues/{ref}"], workspace))
                )
            else:
                state = json.loads(gh_run(["gh", "issue", "view", ref, "--json", "state"], workspace))["state"]
        except (RuntimeError, ValueError, KeyError, TypeError):
            state = "OPEN"
        if str(state).upper() not in ("CLOSED", "MERGED"):
            return int(ref)
    return None


_CLOUD_HEADING = re.compile(r"[*_]*Sprawdzenie w chmurze(?!\w)", re.IGNORECASE)
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*)$")
# Znak ` w linii otwierającej oznacza kod w linii (```npm ci```), nie blok.
_FENCE = re.compile(r"^ {0,3}(`{3,}(?=[^`]*$)|~{3,})(.*)$")
_CLOUD_LANGS = ("", "bash", "sh", "shell")


def cloud_commands(body: str) -> list[str] | None:
    """Polecenia z bloków kodu sekcji ``## Sprawdzenie w chmurze`` w treści issue (#873).

    Args:
        body: Treść issue w markdownie.

    Returns:
        list[str] | None: Każda linia bloku ``bash``/``sh``/``shell`` albo bez języka to osobne
            polecenie, a linia zakończona ``\\`` łączy się z następną; puste linie i komentarze są
            pominięte. ``None`` bez sekcji; pusta lista, gdy sekcja nie ma poleceń. Nagłówek może mieć
            dopisek, a podnagłówki należą do sekcji. Nagłówki w blokach kodu i komentarze HTML się nie liczą.
    """
    found: list[str] | None = None
    level = 0  # Poziom nagłówka otwartej sekcji; 0 poza sekcją.
    shell = comment = False
    fence = pending = ""
    for line in body.splitlines():
        mark = _FENCE.match(line)
        if comment:
            comment = "-->" not in line
        elif fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
                if pending and found is not None:
                    found.append(pending)
                pending = ""
            elif level and shell and found is not None:
                text = line.strip()
                if not pending and text.startswith("#"):
                    continue
                joined = f"{pending} {text}".strip()
                if joined.endswith("\\"):
                    pending = joined[:-1].rstrip()
                else:
                    pending = ""
                    if joined:
                        found.append(joined)
        elif mark:
            fence = mark[1]
            shell = (mark[2].split() or [""])[0].lower() in _CLOUD_LANGS
        elif re.match(r" {0,3}<!--", line):
            comment = "-->" not in line
        elif heading := _HEADING.match(line):
            depth = len(heading[1])
            if _CLOUD_HEADING.match(heading[2]):
                level, found = min(level or depth, depth), found or []
            elif depth <= level:
                level = 0
    return found


def _load_profile(workspace: Path) -> tuple[dict[str, Any], str]:
    path = workspace / PROFILE_REL_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}, ""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        data = {}
    return (data if isinstance(data, dict) else {}), text


def _resolve_plan_tools(
    profile: dict[str, Any],
    tool_issues: dict[str, list[int]],
    tool_mode: str | None,
    ask_tools: str | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[int]]]:
    """Rozstrzygnij tryb uruchomienia narzędzi wykrytych w issue (#898).

    Kolejność: flaga ``--cloud`` / ``--local`` (nadpisuje wszystko) → ``run:`` z Profilu →
    ``--ask-tools`` (tylko dla narzędzi z ``tools_ask``) → pytanie (``ask`` albo brak wpisu).
    """
    parsed = parse_tools(profile)
    resolved: dict[str, dict[str, Any]] = {}
    ask: dict[str, list[int]] = {}
    for tool_id in KNOWN_TOOLS:
        issues = tool_issues.get(tool_id)
        if not issues:
            continue
        if tool_mode in ("local", "cloud"):
            resolved[tool_id] = {"mode": tool_mode, "source": f"flaga --{tool_mode}", "issues": issues}
            continue
        profile_mode = parsed.tools.get(tool_id)
        if profile_mode in ("local", "cloud"):
            resolved[tool_id] = {"mode": profile_mode, "source": "profil", "issues": issues}
            continue
        if ask_tools in ("local", "cloud"):
            resolved[tool_id] = {"mode": ask_tools, "source": "pytanie", "issues": issues}
            continue
        resolved[tool_id] = {
            "mode": "ask",
            "source": "profil" if tool_id in parsed.tools else "brak wpisu",
            "issues": issues,
        }
        ask[tool_id] = issues
    return resolved, ask


def _auto_resolve_tools(
    tools_ask: dict[str, list[int]],
    probe_fn: Callable[[str], ToolProbe],
    *,
    env_issues: set[int] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str], dict[int, dict[str, str]]]:
    """Bez obecnego użytkownika: lokalnie, a gdy programu brak — w chmurze (#898).

    Ticket z ``env`` (``--local-env``) wykonuje się na hoście ``local``, nie na hoście
    orkiestratora, więc nie jest sondowany lokalnie i dostaje ``local``.
    """
    env_set = env_issues or set()
    resolved: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    env_overrides: dict[int, dict[str, str]] = {}
    for tool_id, issues in tools_ask.items():
        if issues and all(num in env_set for num in issues):
            resolved[tool_id] = {"mode": "local", "source": "local-env", "issues": issues}
            continue
        probe = probe_fn(tool_id)
        if probe.status == "ok":
            resolved[tool_id] = {"mode": "local", "source": "auto (lokalnie)", "issues": issues}
        else:
            resolved[tool_id] = {"mode": "cloud", "source": "auto (brak lokalnie)", "issues": issues}
            if probe.warning:
                warnings.append(probe.warning)
            for num in issues:
                if num in env_set:
                    env_overrides.setdefault(num, {})[tool_id] = "local"
    return resolved, warnings, env_overrides


def _format_tools_prompt(tools_ask: dict[str, list[int]]) -> str:
    """Jedno pytanie o tryb uruchomienia narzędzi z numerami issue."""
    parts = [
        f"{', '.join(f'#{num}' for num in issues)} ({tool_id})"
        for tool_id, issues in tools_ask.items()
    ]
    return f"Narzędzia wymagane przez issue: {'; '.join(parts)} — uruchomić lokalnie czy w chmurze? [local/cloud]: "


_DEFAULT_INPUT = input


def _ask_tool_mode(
    tools_ask: dict[str, list[int]],
    *,
    input_fn: Callable[[str], str],
    probe_fn: Callable[[str], ToolProbe],
    env_issues: set[int] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str], dict[int, dict[str, str]]]:
    """Zadaj raz pytanie na stderr (bez psucia JSON na stdout); przy EOF — automat."""
    import builtins

    prompt = _format_tools_prompt(tools_ask)
    while True:
        try:
            if input_fn is builtins.input or input_fn is _DEFAULT_INPUT:
                sys.stderr.write(prompt)
                sys.stderr.flush()
                answer = input_fn("").strip().lower()
            else:
                answer = input_fn(prompt).strip().lower()
        except EOFError:
            return _auto_resolve_tools(tools_ask, probe_fn, env_issues=env_issues)
        if answer in ("local", "l", "lokalnie"):
            return (
                {
                    tool_id: {"mode": "local", "source": "pytanie", "issues": issues}
                    for tool_id, issues in tools_ask.items()
                },
                [],
                {},
            )
        if answer in ("cloud", "c", "chmura", "w chmurze"):
            return (
                {
                    tool_id: {"mode": "cloud", "source": "pytanie", "issues": issues}
                    for tool_id, issues in tools_ask.items()
                },
                [],
                {},
            )
        sys.stderr.write("Wpisz: local (lokalnie) albo cloud (w chmurze).\n")
        sys.stderr.flush()


def build_plan(
    workspace: Path,
    numbers: list[int] | None = None,
    *,
    client: str = "claude",
    impl: str | list[str] | None = None,
    review: str | list[str] | None = None,
    host: str | None = None,
    gh_run: GhRun = _gh_run,
    design_spec: Callable[[Path, str, int], str | None] = _design_spec,
    busy: dict[int, str] | None = None,
    local_env: str | None = None,
    with_client: str | None = None,
    parallel: bool = False,
    tool_mode: str | None = None,
    ask_tools: str | None = None,
) -> dict[str, Any]:
    """Plan nocy: baza, host, tickety w kolejności i pominięcia z powodem.

    Args:
        workspace: Repo aplikacji.
        numbers: Numery z argumentów; ``None`` = kolejka ``ready-for-agent``.
        client: Klient sesji orkiestratora (klucz ``targets``).
        impl: Nadpisanie implementacji: ``<wartość>`` dla wszystkich, ``N=<wartość>`` dla ticketu N
            (per ticket wygrywa); wartość ``<klient>.<tier>`` albo ``<klient>:<model>[@<effort>]``.
        review: Nadpisanie review jak ``impl`` dla każdego agenta review, wartość także ``none`` (bez review).
        host: ``local`` | ``vps``; ``None`` = wykryty.
        gh_run: Wywołanie ``gh`` (atrapa w testach).
        design_spec: Treść speca ``docs/design/<N>.md`` z bazy albo ``None``.
        busy: Tickety trwające w innej nocy: ``{numer: katalog}``.
        local_env: ``environmentId`` połączonego środowiska T3 na hoście ``local`` (#727): na ``vps`` bierze
            tickety ``needs-local`` zamiast je pomijać (pole ``env`` ticketu); na ``local`` bez znaczenia.
        with_client: Klient, który dostaje implementację (``targets.<klient>.<tier>``), a łańcuch bez flagi
            zostaje zapasem (#840); ``impl`` wygrywa, review bez zmian. Brak targetu dla tieru = zwykły
            łańcuch i linia w ``warnings``.
        parallel: Podział na fale jak w ``kit-ai issue waves`` (#788): pole ``waves``, tickety w kolejności
            fal, a wykluczone z planu fal trafiają do ``skipped`` z powodem.

    Returns:
        dict: Plan gotowy do JSON; ``implement`` i każdy wpis ``reviews`` (``{agent, ref, source, target,
            fallback}``, ref z ``sizes.X.review`` albo tieru agenta w ``agents:``, spoza bloku ``heavy``) mają ``source``;
            ``warnings`` z etykietami ``size:`` spoza S/M/L i brakami targetów ``with_client``. Przy ``cloud_check: true`` w Profilu i hoście
            ``vps`` ticket z sekcją ``## Sprawdzenie w chmurze`` ma ``cloud_check`` (lista poleceń, #873);
            sekcja bez poleceń trafia do ``skipped``. Ticket z ``env`` działa na ``local``, więc bez tego pola.

    Raises:
        ValueError: Błędny Profil, nadpisanie dla numeru spoza listy nocy albo nieznany ``with_client`` / ``tool_mode`` / ``ask_tools``.
    """
    if tool_mode not in (None, "local", "cloud"):
        raise ValueError(f"--cloud/--local: nieznany tryb {tool_mode!r} (oczekiwano local albo cloud)")
    if ask_tools not in (None, "local", "cloud"):
        raise ValueError(f"--ask-tools: nieznany tryb {ask_tools!r} (oczekiwano local albo cloud)")
    workspace = workspace.resolve()
    host = host or get_host_profile()
    try:
        overlay_text = (workspace / ".ai" / "project.md").read_text(encoding="utf-8")
    except OSError:
        overlay_text = ""
    base, base_reason = base_branch(workspace, overlay_text)
    profile, profile_text = _load_profile(workspace)
    routing = size_routing(profile)
    protected, protected_mode = merge_policy(profile)
    cloud_enabled = parse_cloud_check(profile_text) and host == VPS_PROFILE
    cloud: dict[int, list[str]] = {}
    try:
        chains = parse_target_chains(profile_text) if profile_text else {}
        agents = parse_profile(profile_text)[1] if profile_text else None
    except ProfileError as err:
        raise ValueError(f"Profil: {err}") from err
    helper = None if with_client is None else _with_client(chains, with_client)
    agent_tier = {name: tier for tier, names in (agents or {}).items() for name in names}
    issues = fetch_plan_issues(workspace, numbers, gh_run)
    listed = {issue.number for issue in issues}
    impl_all, impl_by = _overrides("--impl", impl, listed)
    review_all, review_by = _overrides("--review", review, listed)
    busy = busy or {}
    skipped: list[dict[str, Any]] = []
    candidates: list[IssueInfo] = []
    for issue in issues:
        reason = _skip_reason(
            issue,
            host=host,
            base=base,
            workspace=workspace,
            design_spec=design_spec,
            gh_run=gh_run,
            busy=busy,
            local_env=local_env,
        )
        if not reason and cloud_enabled and not (local_env and issue.needs_local):
            commands = cloud_commands(issue.body)
            if commands:
                cloud[issue.number] = commands
            elif commands is not None:
                # Bez poleceń nie ma czego sprawdzić, a merge bez sprawdzenia byłby cichy.
                reason = "sekcja „Sprawdzenie w chmurze” bez bloku poleceń"
        if reason:
            skipped.append({"number": issue.number, "title": issue.title, "reason": reason})
        else:
            candidates.append(issue)
    attach_sub_issues(candidates, workspace, gh_run)
    skipped += [
        {"number": issue.number, "title": issue.title, "reason": issue.parent_skip_reason}
        for issue in candidates
        if issue.parent_skip_reason
    ]
    candidates = [issue for issue in candidates if not issue.parent_skip_reason]
    blockers = {issue.number: _blockers(workspace, issue, gh_run) for issue in candidates}
    taken = _order(candidates, blockers, listed, skipped)
    waves: list[list[int]] = []
    merged_truncated = False
    if parallel and taken:
        merged_truncated = detect_merged_issues(taken, workspace, gh_run)
        waves, taken = _waves(workspace, taken, blockers, skipped, host="local" if local_env else host)
    tickets = []
    missing: list[str] = []
    tool_issues: dict[str, list[int]] = {}
    for issue in taken:
        size, source = size_of(issue, protected)
        tiers = routing[size]
        picked = {}
        for role, every, by in (("implement", impl_all, impl_by), ("review", review_all, review_by)):
            origin = f"argument #{issue.number}" if issue.number in by else "argument globalny" if every else "profil"
            picked[role] = (by.get(issue.number, every), origin)
        value, origin = picked["implement"]
        implement = _resolve(chains, value, tiers["implement"], client, origin, "implement")
        if helper and value is None:
            first = _with_first(chains, helper, tiers["implement"], implement or {})
            if first:
                implement = first
            else:
                missing.append(f"#{issue.number}: brak targets.{helper}.{tiers['implement']}, zwykły łańcuch")
        value, origin = picked["review"]
        reviews = [
            {
                "agent": agent,
                **(
                    _resolve(
                        chains,
                        value,
                        tiers.get("review") or agent_tier.get(agent, REVIEW_TIER_DEFAULT),
                        client,
                        origin,
                        "review",
                    )
                    or {}
                ),
            }
            for agent in ([] if value == "none" else tiers["reviews"])
        ]
        ticket = {
            "number": issue.number,
            "title": issue.title,
            "size": size,
            "size_source": source,
            "branch": branch_name(issue),
            "implement": implement,
            "reviews": reviews,
            # Przy ``parallel`` zależność z samego body też rozdziela fale, więc musi też pomijać zależne.
            "blocked_by": sorted(
                num for num in {*blockers[issue.number], *(issue.dependencies if parallel else ())} if num in listed
            ),
        }
        if local_env and host == "vps" and issue.needs_local:
            ticket["env"] = local_env
        if issue.number in cloud:
            ticket["cloud_check"] = cloud[issue.number]
        required_tools = detect_issue_tools(issue.title, issue.body, issue.labels)
        if required_tools:
            ticket["tools"] = required_tools
            for tool_id in required_tools:
                tool_issues.setdefault(tool_id, []).append(issue.number)
        if protected_mode == "review":
            # Ścieżki chronione w diffie dokładają review-security zawsze na ultra (bez wpisu: heavy), także przy `--review` (#776).
            ticket["protected_review"] = {
                "agent": PROTECTED_REVIEW,
                **(_resolve(chains, None, PROTECTED_REVIEW_TIER, client, "profil", "review") or {}),
            }
        tickets.append(ticket)
    parsed_tools = parse_tools(profile)
    tools_resolved, tools_ask = _resolve_plan_tools(profile, tool_issues, tool_mode, ask_tools)
    warnings = [
        f"#{issue.number}: etykieta `{label}` spoza S/M/L, pominięta"
        for issue in taken
        for label in issue.labels
        if label.startswith(SIZE_PREFIX) and label[len(SIZE_PREFIX) :] not in SIZES
    ]
    warnings.extend(parsed_tools.warnings)
    if merged_truncated:
        warnings.append("w sesji chmury sprawdzono pierwsze 1000 zamkniętych PR-ów — starsze scalone PR-y mogły nie zostać wykryte")
    return {
        "base": base,
        "base_reason": base_reason,
        "host": host,
        "client": client,
        "protected_mode": protected_mode,
        "tickets": tickets,
        "skipped": skipped,
        "warnings": warnings + missing,
        "tools": tools_resolved,
        "tools_ask": tools_ask,
        **({"waves": waves} if parallel else {}),
    }


def _waves(
    workspace: Path,
    taken: list[IssueInfo],
    blockers: dict[int, dict[int, str]],
    skipped: list[dict[str, Any]],
    *,
    host: str,
) -> tuple[list[list[int]], list[IssueInfo]]:
    """Podział ticketów nocy na fale przez ``build_wave_plan``, ten sam kod co ``kit-ai issue waves``.

    Args:
        workspace: Repo aplikacji.
        taken: Tickety nocy po ``_order``.
        blockers: Relacje ``blocked_by`` z GitHuba na ticket.
        skipped: Pominięte; dopisywane są wykluczone z planu fal.
        host: ``vps`` wyklucza tickety tylko lokalne. Ze środowiskiem ``local_env`` wołający podaje
            ``local``, bo noc wykonuje wtedy także te tickety.

    Returns:
        tuple: Numery ticketów per fala i tickety w kolejności fal.
    """
    for issue in taken:
        issue.linked_deps = set(blockers[issue.number])
    plan = build_wave_plan(taken, host=host, workspace=workspace, numbers=[issue.number for issue in taken])
    skipped += [
        {"number": issue.number, "title": issue.title, "reason": plan.excluded_reasons[issue.number]}
        for issue in plan.excluded
    ]
    waves = [wave.issues for wave in plan.waves]
    return [[issue.number for issue in wave] for wave in waves], [issue for wave in waves for issue in wave]


def _skip_reason(
    issue: IssueInfo,
    *,
    host: str,
    base: str,
    workspace: Path,
    design_spec: Callable[[Path, str, int], str | None],
    gh_run: GhRun,
    busy: dict[int, str],
    local_env: str | None,
) -> str | None:
    if issue.state != "open":
        return SKIP_CLOSED
    for label in STATE_SKIP:
        if label in issue.labels:
            return label
    if host == "vps" and issue.needs_local and not local_env:
        return "needs-local"
    if "design: tokens" in issue.labels:
        return "design: tokens"
    if "design: layout" in issue.labels:
        spec = design_spec(workspace, base, issue.number)
        if spec is None:
            return "brak specu designu na bazie"
        pending = _tokens_pending(spec, workspace, gh_run)
        if pending:
            return f"design tokens pending (#{pending})"
    if issue.number in busy:
        return f"w innej nocy {busy[issue.number]}"
    return None


def _order(
    candidates: list[IssueInfo],
    blockers: dict[int, dict[int, str]],
    listed: set[int],
    skipped: list[dict[str, Any]],
) -> list[IssueInfo]:
    """Kolejność topologiczna; otwarty blokujący spoza planu albo pominięty → pominięcie."""
    by_num = {issue.number: issue for issue in candidates}
    blocked: dict[int, str] = {}
    changed = True
    while changed:
        changed = False
        for issue in candidates:
            if issue.number in blocked:
                continue
            for num, state in blockers[issue.number].items():
                if num in by_num and num not in blocked:
                    continue
                if num in blocked or (state == "open" and num in listed):
                    blocked[issue.number] = f"zależność #{num} pominięta"
                elif state == "open":
                    blocked[issue.number] = f"zablokowane przez otwarte #{num}"
                else:
                    continue
                changed = True
                break
    for issue in candidates:
        if issue.number in blocked:
            skipped.append({"number": issue.number, "title": issue.title, "reason": blocked[issue.number]})
    ready = [issue for issue in candidates if issue.number not in blocked]
    ordered: list[IssueInfo] = []
    seen: set[int] = set()

    def visit(issue: IssueInfo, stack: tuple[int, ...] = ()) -> None:
        if issue.number in seen or issue.number in stack:
            return
        for num in sorted(blockers[issue.number]):
            if num in by_num and num not in blocked:
                visit(by_num[num], (*stack, issue.number))
        seen.add(issue.number)
        ordered.append(issue)

    for issue in ready:
        visit(issue)
    return ordered


# --- stan nocy (#753) -----------------------------------------------------------------


def cache_root() -> Path:
    """``$XDG_CACHE_HOME`` albo ``~/.cache`` — przeżywa restart hosta, w przeciwieństwie do ``/tmp``."""
    raw = os.environ.get("XDG_CACHE_HOME")
    return Path(raw) if raw else Path.home() / ".cache"


def repo_name(workspace: Path) -> str:
    """Nazwa repo z Profilu albo katalogu (ta sama co w ``night-ctx``)."""
    profile, _ = _load_profile(workspace)
    return str(profile.get("name") or workspace.resolve().name)


def read_state(ctx: Path) -> dict[str, Any]:
    """Stan nocy z ``<ctx>/state.json``; brak pliku → ``ValueError`` (komunikat CLI zamiast tracebacku)."""
    try:
        text = (ctx / STATE_FILE).read_text(encoding="utf-8")
    except FileNotFoundError as err:
        raise ValueError(f"brak stanu nocy w {ctx} — podaj pole ctx z `kit-ai run start`") from err
    return json.loads(text)


def write_state(ctx: Path, state: dict[str, Any]) -> None:
    """Zapis atomowy: plik tymczasowy i podmiana, żeby przerwany zapis nie zostawił pół JSON-a."""
    tmp = ctx / f"{STATE_FILE}.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, ctx / STATE_FILE)


def _active_nights(root: Path, repo: str) -> list[tuple[Path, dict[str, Any]]]:
    found = []
    for ctx in sorted(root.glob(f"issue-run-{repo}-*")):
        try:
            state = read_state(ctx)
        except (OSError, ValueError):
            continue
        if not state.get("finished"):
            found.append((ctx, state))
    return found


# --- pamięć limitów providerów (#840) --------------------------------------------------


def limits_path() -> Path:
    """Wspólny dla wszystkich nocy plik ``{klucz limitu: {"until", "reason"}}``."""
    return cache_root() / "kit-ai" / "provider-limits.json"


def _antigravity_family(model: str) -> str:
    """Rodzina modelu z osobnym limitem w Antigravity: ``gemini`` albo ``3p`` (prefiksy okien w T3)."""
    return "gemini" if model.startswith("gemini") else "3p"


def _limit_key(target: dict[str, Any]) -> str:
    """Zakres limitu: ``providerInstanceId``, w opencode z dostawcą modelu, w Antigravity z rodziną modelu.

    Jedna instancja opencode obsługuje wielu dostawców (``opencode/a``, ``nvidia/b``) z osobnymi limitami,
    a konto Antigravity ma osobne limity modeli Gemini i pozostałych.
    """
    instance = str(target.get("providerInstanceId") or "")
    model = str(target.get("model") or "")
    if instance.startswith("antigravity"):
        return f"{instance}/{_antigravity_family(model)}"
    vendor, slash, _ = model.partition("/")
    return f"{instance}/{vendor}" if slash and instance.startswith("opencode") else instance


def _limits_lock() -> contextlib.AbstractContextManager[None]:
    """Blokada pliku limitów między nocami."""
    return _file_lock(limits_path().with_suffix(".lock"))


@contextlib.contextmanager
def _file_lock(path: Path) -> Generator[None]:
    """Blokada systemowa na pliku ``path`` między procesami; system zwalnia ją także po śmierci procesu."""
    with path.open("ab") as handle:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def _load_limits(now: datetime) -> dict[str, dict[str, str]]:
    """Aktywne wpisy pliku limitów; brak pliku, uszkodzony plik albo wpis = brak limitu."""
    try:
        raw = json.loads(limits_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    active = {}
    for key, item in raw.items() if isinstance(raw, dict) else ():
        with contextlib.suppress(KeyError, TypeError, ValueError):
            if now < _parse_iso(item["until"]) <= now + MAX_LIMIT:
                active[key] = item
    return active


def active_limits(now: datetime) -> dict[str, datetime]:
    """Limity providerów trwające w chwili ``now``.

    Args:
        now: Bieżący czas; wpis z ``until`` nie późniejszym już nie obowiązuje.

    Returns:
        dict: ``{klucz limitu: until}``.
    """
    try:
        with _limits_lock():
            found = _load_limits(now)
    except OSError:
        return {}
    return {key: _parse_iso(item["until"]) for key, item in found.items()}


def remember_limit(key: str, until: datetime, reason: str, now: datetime) -> None:
    """Dopisuje limit providera do wspólnego pliku; wygasłe wpisy znikają, dłuższy limit zostaje.

    Args:
        key: Klucz z ``_limit_key``.
        until: Koniec limitu.
        reason: Powód do odczytu przez człowieka.
        now: Bieżący czas.
    """
    path = limits_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _limits_lock():
        limits = _load_limits(now)
        if key not in limits or _parse_iso(limits[key]["until"]) < until:
            limits[key] = {"until": _iso(until), "reason": reason}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(limits, indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, path)


USAGE_TIMEOUT = 20  # sekundy; `t3 usage limits` czyta tylko pamięć podręczną T3


def _t3_usage_accounts() -> list[Any]:
    """Konta z ``t3 usage limits``; brak CLI, stara wersja, timeout albo nieznane wyjście → pusta lista."""
    cli = os.environ.get("T3CODE_CLI_PATH") or shutil.which("t3")
    if not cli:
        return []
    try:
        # Plik zamiast potoku: po timeoucie wnuk (launcher `.cmd` → Electron) trzymałby potok otwarty.
        with tempfile.TemporaryFile() as out:
            subprocess.run(
                [cli, "usage", "limits"],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, timeout=USAGE_TIMEOUT, check=True,
            )
            out.seek(0)
            accounts = json.loads(out.read())["accounts"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, RecursionError):
        return []
    return accounts if isinstance(accounts, list) else []


def _antigravity_reset(account: dict[str, Any], model: str, now: datetime) -> datetime | None:
    """Koniec limitu konta dla rodziny modelu; ``None`` = konto wolne albo okna nie da się odczytać."""
    prefix = f"{_antigravity_family(model)}-"
    resets = []
    try:
        for window in account["limits"]["windows"]:
            if window["id"].startswith(prefix) and window["usedPercent"] >= 100:
                resets.append(_parse_reset(window["resetsAt"], now))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    until = max(resets, default=now)
    return until if until > now else None


def check_antigravity_limit(targets: Sequence[dict[str, Any]], now: datetime) -> None:
    """Zapisuje wyczerpany limit Antigravity w pamięci limitów, zanim ruszy pierwszy ticket (#840).

    Raport T3 nie podaje ``providerInstanceId``, więc przy kilku kontach limit obowiązuje dopiero,
    gdy wyczerpane są wszystkie, i trwa do najwcześniejszego resetu.

    Args:
        targets: Targety ticketów, które wybrała flaga ``--with agy``.
        now: Bieżący czas.
    """
    accounts = [a for a in _t3_usage_accounts() if isinstance(a, dict) and a.get("driver") == "antigravity"]
    for target in targets:
        resets = [_antigravity_reset(account, str(target.get("model") or ""), now) for account in accounts]
        known = [reset for reset in resets if reset]
        if known and len(known) == len(resets):
            with contextlib.suppress(OSError):
                remember_limit(_limit_key(target), min(known), "t3 usage limits", now)


# --- chudy zestaw MCP nocy w T3 (#783) ------------------------------------------------

LEAN_SETTINGS = Path(".claude") / "issue-run-settings.json"
LOCAL_SETTINGS = Path(".claude") / "settings.local.json"


def _lean_targets(workspace: Path) -> list[Path]:
    """``settings.local.json`` checkoutu orkiestratora i głównego checkoutu (T3 kopiuje go do nowych worktree)."""
    roots = [workspace.resolve()]
    try:
        top, common = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "--show-toplevel", "--git-common-dir"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout.split("\n")[:2]
    except (OSError, subprocess.CalledProcessError, ValueError):
        return [roots[0] / LOCAL_SETTINGS]
    main = Path(os.path.normpath(workspace / common)).parent.resolve()
    # Workspace musi być rootem repo, inaczej główny checkout to cudze repo nad katalogiem.
    if Path(top).resolve() == roots[0] and main != roots[0]:
        roots.append(main)
    return [root / LOCAL_SETTINGS for root in roots]


def _merge_lean(lean: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    merged = dict(current)
    for key, value in lean.items():
        have = current.get(key)
        if isinstance(value, list):
            have = have if isinstance(have, list) else []
            merged[key] = have + [item for item in value if item not in have]
        elif isinstance(value, dict):
            merged[key] = {**(have if isinstance(have, dict) else {}), **value}
        else:
            merged[key] = value
    return merged


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def apply_lean_settings(workspace: Path) -> dict[str, Any]:
    """Dopisz zestaw nocy (``.claude/issue-run-settings.json``) do ``.claude/settings.local.json``.

    Sesje Claude Code w T3 czytają ustawienia przy starcie procesu (świeża sesja, każda tura),
    więc od tej chwili sesje ticketu, review i kolejne tury orkiestratora nie ładują serwerów
    z ``deniedMcpServers`` ani konektorów claude.ai.

    Args:
        workspace: Checkout orkiestratora (root repo).

    Returns:
        dict: ``{ścieżka: {"before": {...}, "after": {...}}}`` dla ``revert_lean_settings``;
        pusty, gdy projekt nie ma zestawu albo pliku ustawień nie da się odczytać.
    """
    try:
        lean = json.loads((workspace / LEAN_SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(lean, dict):
        return {}
    applied: dict[str, Any] = {}
    for path in _lean_targets(workspace):
        try:
            current = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            continue  # nie nadpisujemy pliku, którego nie umiemy odczytać
        if not isinstance(current, dict):
            continue
        merged = _merge_lean(lean, current)
        applied[str(path)] = {
            "before": {key: current[key] for key in lean if key in current},
            "after": {key: merged[key] for key in lean},
        }
        _write_json(path, merged)
    return applied


def revert_lean_settings(applied: dict[str, Any]) -> None:
    """Przywróć klucze sprzed nocy; klucz zmieniony w trakcie nocy (inny niż zapisany) zostaje.

    W słowniku (``enabledPlugins``) liczy się każdy wpis osobno: przełączenie jednego pluginu w nocy
    nie zostawia pozostałych wyłączonych.

    Args:
        applied: Wynik ``apply_lean_settings`` zapisany w stanie nocy (``lean``).
    """
    for raw, entry in applied.items():
        path = Path(raw)
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key, after in entry["after"].items():
            have = current.get(key)
            if have != after:
                if isinstance(have, dict) and isinstance(after, dict):
                    old = entry["before"].get(key)
                    old = old if isinstance(old, dict) else {}
                    current[key] = {
                        name: old.get(name, value) if after.get(name) == value else value
                        for name, value in have.items()
                        if name in old or after.get(name) != value
                    }
                continue
            if key in entry["before"]:
                current[key] = entry["before"][key]
            else:
                current.pop(key, None)
        _write_json(path, current)


# Flagi `run start`, które działają tylko przy budowie planu; wznowienie je pomija z ostrzeżeniem (#887).
PLAN_FLAGS = {
    "with_client": "--with",
    "impl": "--impl",
    "review": "--review",
    "local_env": "--local-env",
    "host": "--host",
    "parallel": "--parallel",
    "sessions": "--sessions",
    "tool_mode": "--cloud/--local",
    "ask_tools": "--ask-tools",
}


def start_night(
    workspace: Path,
    numbers: list[int] | None = None,
    *,
    suffix: str | None = None,
    hours: float | None = DEFAULT_HOURS,
    max_pauses: int = DEFAULT_MAX_PAUSES,
    root: Path | None = None,
    clock: Clock = _now,
    plan_fn: Callable[..., dict[str, Any]] = build_plan,
    header_fn: Callable[[Path], str] = render_night_ctx,
    lean: bool | None = None,
    parallel: bool = False,
    sessions: int | None = None,
    interactive: bool | None = None,
    input_fn: Callable[[str], str] = input,
    probe_fn: Callable[[str], ToolProbe] = resolve_tool_executable,
    **plan_kwargs: Any,
) -> dict[str, Any]:
    """Start albo wznowienie nocy.

    Trwająca noc tego repo z tym samym sufiksem (także z poprzedniego dnia) jest wznawiana
    bez nadpisania stanu, gdy ``numbers`` to ``None`` albo te same numery; inne numery → błąd
    (#780), żeby nowa lista nie wznawiała po cichu starych ticketów. Nowa noc dostaje katalog ``issue-run-<repo>-<data>[-<sufiks>]``,
    ``context.md`` z nagłówkiem ``night-ctx`` i ``state.json`` z planem i sufitem.

    Args:
        workspace: Repo aplikacji.
        numbers: Numery issue albo ``None`` (kolejka).
        suffix: Sufiks katalogu dla równoległej nocy (``ctx: b``).
        hours: Sufit nocy w godzinach; ``None`` = bez sufitu.
        max_pauses: Ile pauz po limicie providera zniesie noc; kolejna to halt.
        root: Katalog cache (testy).
        clock: Zegar (testy).
        plan_fn: Budowa planu (testy).
        header_fn: Nagłówek ``night-ctx`` (testy).
        lean: Dopisać chudy zestaw MCP (``apply_lean_settings``); ``None`` = tylko w T3
            (``T3CODE_THREAD_ID``), gdzie każda tura i delegacja to nowy proces Claude Code.
        parallel: Fale równoległe (#788). Włącza je też ``parallel:`` w Profilu albo ``sessions``. Poza T3
            noc idzie szeregowo z linią w raporcie. Wznowiona noc zachowuje swój tryb, ale wznowiona
            poza T3 przechodzi na szeregowy.
        sessions: Limit sesji ticketów naraz; ``parallel:`` z Profilu jest jego sufitem.
        **plan_kwargs: Parametry dla ``build_plan``.

    Returns:
        dict: ``{"ctx", "resumed", "state"}``; wznowienie ma też ``warnings`` z flagami planu, które pominęło (#887).

    Raises:
        ValueError: Trwa noc z tym samym sufiksem, a ``numbers`` różnią się od jej ticketów, albo zły limit sesji.
    """
    if sessions is not None and sessions < 1:
        raise ValueError("--sessions: oczekiwano liczby ≥ 1")
    root = root or cache_root()
    root.mkdir(parents=True, exist_ok=True)
    repo = repo_name(workspace)
    active = _active_nights(root, repo)
    for ctx, state in active:
        if (state.get("suffix") or None) == (suffix or None):
            night_numbers = {int(num) for num in state.get("tickets", {})} | {
                int(item["number"]) for item in state.get("skipped", [])
            }
            if numbers is not None and set(numbers) != night_numbers:
                raise ValueError(
                    f"trwa noc {ctx.name} z ticketami {sorted(night_numbers)}, a podano {sorted(set(numbers))}: "
                    f"równoległa noc → `ctx: <sufiks>`; zakończenie tamtej → "
                    f"`kit-ai run set --ctx {ctx} finished=now`; wznowienie → bez numerów"
                )
            changed = _add_session(state, os.environ.get(SESSION_ENV))
            if state.get("halt"):
                # Ręczne wznowienie zatrzymanej nocy (#907): sufit i pauzy tick liczy od nowa, grupa wraca do koloru pracy.
                state |= {"halt": None, "resumes": 0}
                changed = True
            if state.get("parallel") and not os.environ.get("T3CODE_THREAD_ID"):
                state["parallel"] = None
                changed = True
            if changed:
                write_state(ctx, state)
            given = plan_kwargs | {"parallel": parallel, "sessions": sessions}
            ignored = [flag for key, flag in PLAN_FLAGS.items() if given.get(key)]
            warnings = (
                [f"wznowiona noc {ctx.name} zachowuje swój plan, pominięte flagi: {', '.join(ignored)}"] if ignored else []
            )
            return {"ctx": str(ctx), "resumed": True, "state": state, "warnings": warnings}
    busy = {
        int(num): ctx.name
        for ctx, state in active
        for num, ticket in state.get("tickets", {}).items()
        if ticket.get("status") not in DONE_STATUSES
    }
    now = clock()
    name = f"issue-run-{repo}-{now.strftime('%Y-%m-%d')}" + (f"-{suffix}" if suffix else "")
    ctx = root / name
    if (ctx / STATE_FILE).exists():
        # Zakończona noc o tej samej nazwie: nowy przebieg dostaje kolejną literę.
        for letter in "bcdefghijklmnopqrstuvwxyz":
            ctx = root / f"{name}-{letter}"
            if not (ctx / STATE_FILE).exists():
                break
    ceiling = parallel_ceiling(_load_profile(workspace)[0])
    wanted = parallel or sessions is not None or ceiling is not None
    in_t3 = bool(os.environ.get("T3CODE_THREAD_ID"))
    if wanted and in_t3:
        plan_kwargs["parallel"] = True
    plan = plan_fn(workspace, numbers, busy=busy, **plan_kwargs)
    plan_tools = dict(plan.get("tools") or {})
    tools_ask = dict(plan.get("tools_ask") or {})
    tool_warnings: list[str] = []
    env_overrides: dict[int, dict[str, str]] = {}
    if tools_ask:
        env_issues = {int(ticket["number"]) for ticket in plan["tickets"] if ticket.get("env")}
        can_ask = (sys.stdin.isatty() and sys.stderr.isatty()) if interactive is None else interactive
        resolved_ask, tool_warnings, env_overrides = (
            _ask_tool_mode(tools_ask, input_fn=input_fn, probe_fn=probe_fn, env_issues=env_issues)
            if can_ask
            else _auto_resolve_tools(tools_ask, probe_fn, env_issues=env_issues)
        )
        plan_tools.update(resolved_ask)
    implements = [ticket["implement"] for ticket in plan["tickets"]]
    agy_targets = [item["target"] for item in implements if item.get("source") == "--with antigravity"]
    if in_t3 and agy_targets:
        check_antigravity_limit(agy_targets, now)
    # Katalog dopiero po planie: błąd startu nie zostawia pustej nocy.
    ctx.mkdir(parents=True, exist_ok=True)
    tickets = {
        str(ticket["number"]): {
            **ticket,
            "status": "pending",
            "rounds": 0,
            "idle_ticks": 0,
            **({"tool_modes": env_overrides[int(ticket["number"])]} if int(ticket["number"]) in env_overrides else {}),
        }
        for ticket in plan["tickets"]
    }
    state = {
        "version": 1,
        "repo": repo,
        "suffix": suffix,
        "ctx": str(ctx),
        "started": _iso(now),
        "deadline": _iso(now + timedelta(hours=hours)) if hours else None,
        "finished": None,
        "halt": None,
        "pauses": 0,
        "max_pauses": max_pauses,
        "plan": {key: plan[key] for key in ("base", "base_reason", "host", "client")}
        | {
            "warnings": [*(plan.get("warnings") or []), *tool_warnings],
            "protected_mode": plan.get("protected_mode", PROTECTED_MODES[0]),
        }
        | ({"tools": plan_tools} if plan_tools else {}),
        "skipped": plan["skipped"],
        "tickets": tickets,
    }
    if wanted:
        asked = sessions or ceiling or DEFAULT_SESSIONS
        state["parallel"] = {"limit": min(asked, ceiling or asked), "waves": plan["waves"]} if in_t3 else None
    _add_session(state, os.environ.get(SESSION_ENV))
    if in_t3 if lean is None else lean:
        state["lean"] = apply_lean_settings(workspace)
    (ctx / "context.md").write_text(header_fn(workspace) + "\n", encoding="utf-8", newline="\n")
    write_state(ctx, state)
    return {"ctx": str(ctx), "resumed": False, "state": state}


def parallel_ceiling(profile: dict[str, Any]) -> int | None:
    """Pole ``parallel:`` Profilu: włącza fale równoległe i ogranicza liczbę sesji naraz (#788).

    Args:
        profile: Wczytany Profil.

    Returns:
        int | None: Limit sesji albo ``None`` (domyślnie noc szeregowa).

    Raises:
        ValueError: Wartość inna niż liczba całkowita ≥ 1.
    """
    raw = profile.get("parallel")
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        raise ValueError(f"parallel: oczekiwano liczby sesji ≥ 1, jest {raw!r}")
    return raw


def wave_view(state: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Bieżąca fala, tickety do startu i kolejka merge wyliczone ze statusów ticketów (#788).

    Nic nie zapisuje: fala i kolejka wynikają ze ``state.json``, więc po restarcie są te same.

    Args:
        state: Stan nocy z ``parallel``.
        now: Bieżący czas (testy); po suficie nocy nic już nie startuje.

    Returns:
        dict: ``wave`` (od 1; ``None`` po ostatniej), ``waves``, ``start`` (w limicie sesji, puste w pauzie
            i przy ``stopped``), ``merge`` (PR do merge teraz), ``queue`` (PR-y fali w kolejności planu),
            ``skipped`` (``{numer: nota}`` zależnych od niezmergowanego blokującego), ``paused``,
            ``stopped`` (powód halt albo minięty sufit, inaczej ``None``) i ``done``.

    Raises:
        ValueError: Noc szeregowa.
    """
    parallel = state.get("parallel")
    if not parallel:
        raise ValueError("noc szeregowa: `kit-ai run next` działa tylko w trybie --parallel")
    tickets = {int(num): ticket for num, ticket in state["tickets"].items()}
    waves = parallel["waves"]
    skipped: dict[int, str] = {}

    def closed(num: int) -> bool:
        ticket = tickets[num]
        # „bez merge”: PR zostaje otwarty i nie blokuje kolejki.
        held = ticket["status"] == "pr" and ticket.get("no_merge")
        return num in skipped or ticket["status"] in DONE_STATUSES or bool(held)

    # Kolejność fal: blokujący jest zawsze wcześniej, więc jedno przejście niesie pominięcie dalej.
    for num in (num for wave in waves for num in wave):
        if tickets[num]["status"] != "pending":
            continue
        for blocker in tickets[num].get("blocked_by") or []:
            if blocker in tickets and closed(blocker) and tickets[blocker]["status"] != "merged":
                skipped[num] = f"czeka na #{blocker}"
                break
    paused = any(ticket["status"] == "paused" for ticket in tickets.values())
    view = {"wave": None, "waves": len(waves), "start": [], "merge": None, "queue": [], "skipped": skipped}
    view["paused"] = paused
    deadline = state.get("deadline")
    late = f"sufit nocy minął {deadline}" if deadline and (now or _now()) >= _parse_iso(deadline) else None
    view["stopped"] = state.get("halt") or late
    index = next((i for i, wave in enumerate(waves) if not all(closed(num) for num in wave)), None)
    if index is None:
        return {**view, "done": True}
    left = [num for num in waves[index] if not closed(num)]
    busy = sum(ticket["status"] in (*ACTIVE_STATUSES, "review") for ticket in tickets.values())
    stopped = paused or view["stopped"] or state.get("finished")
    pending = [num for num in left if tickets[num]["status"] == "pending"]
    queue = [num for num in left if tickets[num]["status"] == "pr"]
    # Ticket w pauzie po limicie nie trzyma gotowych PR-ów fali: są od niego niezależne.
    first = next((num for num in left if tickets[num]["status"] != "paused"), None)
    return {
        **view,
        "wave": index + 1,
        "start": [] if stopped else pending[: max(parallel["limit"] - busy, 0)],
        # Kolejność planu: PR czeka na wcześniejszy ticket fali, który jeszcze pracuje.
        "merge": first if first in queue else None,
        "queue": queue,
        "done": False,
    }


def next_step(ctx: Path) -> dict[str, Any]:
    """Następny krok nocy ``--parallel``: ``wave_view`` z zapisem pominięć w stanie.

    Args:
        ctx: Katalog nocy.

    Returns:
        dict: Wynik ``wave_view``; ``skipped`` to pominięcia z tego wywołania.

    Raises:
        ValueError: Noc szeregowa.
    """
    state = read_state(ctx)
    view = wave_view(state)
    for num, note in view["skipped"].items():
        state["tickets"][str(num)].update(status="skipped", note=note)
    if view["skipped"]:
        write_state(ctx, state)
    return view


def _mode(state: dict[str, Any]) -> str:
    """Linia ``Tryb:`` raportu."""
    if "parallel" not in state:
        return "Tryb: szeregowy"
    if not state["parallel"]:
        return "Tryb: --parallel niedostępny poza T3 — szeregowo"
    waves = "; ".join(
        f"{index}: {' '.join(f'#{num}' for num in wave)}" for index, wave in enumerate(state["parallel"]["waves"], 1)
    )
    return f"Tryb: --parallel (fale: {waves or 'brak'}) · Sesje naraz: {state['parallel']['limit']}"


def _sessions(record: dict[str, Any]) -> list[str]:
    """Id sesji ticketu albo orkiestratora: lista z ``session+=`` albo tekst po przecinku z ``session=``."""
    raw = record.get("session") or []
    return [part.strip() for part in (raw.split(",") if isinstance(raw, str) else raw) if part.strip()]


def _add_session(record: dict[str, Any], session: str | None) -> bool:
    """Dopisz id sesji (także kilka po przecinku) bez powtórek i ``n/d``; ``True``, gdy lista się zmieniła."""
    known = _sessions(record)
    new = [item for item in _sessions({"session": session}) if item not in known and item.lower() != "n/d"]
    if new:
        record["session"] = [*known, *new]
    return bool(new)


def _coerce(key: str, raw: str, clock: Clock) -> Any:
    if raw == "now":
        return _iso(clock())
    if raw in ("null", "none", ""):
        return None
    if key in ("rounds", "idle_ticks", "pauses", "max_pauses", "no_merge") and raw.lstrip("-").isdigit():
        return int(raw)
    return raw


def set_fields(ctx: Path, number: int | None, pairs: list[str], *, clock: Clock = _now) -> dict[str, Any]:
    """Ustaw pola ticketu (``#N``) albo nocy (bez numeru); ``rounds+=1`` zwiększa licznik, ``session+=<id>`` dopisuje sesję.

    Args:
        ctx: Katalog nocy.
        number: Numer ticketu albo ``None`` (pola nocy, np. ``finished=now``, ``halt=<powód>``).
        pairs: ``klucz=wartość``; ``now`` = bieżący czas ISO, ``null`` = brak.
        clock: Zegar (testy).

    ``finished`` nocy zdejmuje chudy zestaw MCP (``revert_lean_settings``), jeśli start go dopisał.

    Returns:
        dict: Zmieniony fragment stanu.

    Raises:
        ValueError: Zły format pary albo nieznany ticket.
    """
    state = read_state(ctx)
    if number is None:
        target = state
    else:
        target = state["tickets"].get(str(number))
        if target is None:
            raise ValueError(f"ticket #{number} nie należy do tej nocy")
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ValueError(f"oczekiwano klucz=wartość, jest {pair!r}")
        if key.endswith("+"):
            key = key[:-1]
            if key == "session":
                _add_session(target, raw.strip())
                continue
            target[key] = int(target.get(key) or 0) + int(raw or 1)
        else:
            target[key] = _coerce(key, raw.strip(), clock)
    if number is None and state.get("finished") and "lean" in state:
        lean = state.pop("lean")
        # Równoległa noc (``ctx: <sufiks>``) dalej potrzebuje zestawu: przejmuje zapis stanu sprzed nocy.
        others = [
            (other_ctx, other)
            for other_ctx, other in _active_nights(ctx.resolve().parent, state.get("repo", ""))
            if other_ctx.resolve() != ctx.resolve() and "lean" in other
        ]
        if others:
            other_ctx, other = others[0]
            # Stan sprzed obu nocy zna zapis nocy, która wystartowała wcześniej.
            if state.get("started", "") < other.get("started", ""):
                other["lean"] = lean
                write_state(other_ctx, other)
        else:
            revert_lean_settings(lean)
    write_state(ctx, state)
    return target


def _pause_halt(state: dict[str, Any]) -> str | None:
    """Powód halt nocy z pauz: przekroczony limit pauz albo reset limitu po sufitie nocy."""
    pauses = int(state.get("pauses") or 0)
    ceiling = int(state.get("max_pauses", DEFAULT_MAX_PAUSES))
    if pauses > ceiling:
        return f"limit pauz nocy ({pauses} > {ceiling})"
    deadline = state.get("deadline")
    for num, ticket in state["tickets"].items():
        if ticket.get("status") == "paused" and deadline and _parse_iso(ticket["until"]) > _parse_iso(deadline):
            return f"reset limitu #{num} ({ticket['until']}) po sufitie nocy {deadline}"
    return None


def limit(
    ctx: Path,
    number: int,
    *,
    role: str = "implement",
    agent: str | None = None,
    reason: str = "limit",
    reset: str | None = None,
    clock: Clock = _now,
) -> dict[str, Any]:
    """Porażka wykonawcy ticketu albo review: następny wpis łańcucha targetu (#778, #793).

    Każdy powód z ``FAILURE_REASONS`` (limit, błąd providera, brak hand-backu, utknięcie,
    niedostępny model) przesuwa target na następny wpis i dopisuje przejście do ``transitions``.
    Po wyczerpaniu łańcucha: limit → pauza ticketu do resetu limitu (+5 min, bez godziny
    +30 min) liczona w ``pauses`` nocy, pauza ponad ``max_pauses`` albo reset po suficie nocy
    → halt; inny powód → needs-human. Limit trafia do wspólnej pamięci (``provider-limits.json``),
    a wpisy providerów na limicie są pomijane; dalej w łańcuchu same takie wpisy → pauza (#840).

    Args:
        ctx: Katalog nocy.
        number: Numer ticketu.
        role: ``implement`` albo ``review`` (który target zawiódł).
        agent: Agent review, którego target zawiódł; potrzebny przy kilku agentach review ticketu.
        reason: Klucz z ``FAILURE_REASONS``.
        reset: Reset z komunikatu limitu (ISO ``…Z`` albo czas ``4h5m19s``) albo ``None``.
        clock: Zegar (testy).

    Returns:
        dict: ``{"verdict": "fallback", "index": i, "target": …}``, ``{"verdict": "paused", "until": …}``,
            ``{"verdict": "needs-human", "reason": …}`` albo ``{"verdict": "halt", "reason": …}``.

    Raises:
        ValueError: Nieznany ticket, zakończony ticket, rola, agent review, powód albo format ``reset``.
    """
    if role not in ("implement", "review"):
        raise ValueError(f"rola {role!r}: oczekiwano implement albo review")
    if reason not in FAILURE_REASONS:
        raise ValueError(f"powód {reason!r}: oczekiwano {', '.join(FAILURE_REASONS)}")
    now = clock()
    reset_at = _parse_reset(reset, now) if reset else None
    state = read_state(ctx)
    ticket = state["tickets"].get(str(number))
    if ticket is None:
        raise ValueError(f"ticket #{number} nie należy do tej nocy")
    if ticket.get("status") in DONE_STATUSES:
        raise ValueError(f"ticket #{number} jest zakończony ({ticket['status']})")
    entry, counter = _role_entry(ticket, role, agent)
    who = entry.get("agent", role)
    chain = entry.get("fallback") or []
    used = int(ticket.get(counter) or 0)
    label = FAILURE_REASONS[reason]
    if reason == "unavailable" and used == 0 and entry.get("explicit"):
        # Jawny model z argumentu bez cichej zamiany na zapas (#792).
        note = f"jawny model {_target_label(entry['target'])} ({who}) spoza orchestrator_capabilities"
        ticket.update(status="needs-human", note=note)
        write_state(ctx, state)
        return {"verdict": "needs-human", "reason": note}
    limits = active_limits(now)
    current = [entry["target"], *chain][min(used, len(chain))]
    until = reset_at or now + PAUSE_NO_RESET
    key = _limit_key(current)
    if reason == "limit" and key and until > now:
        # Pamięć jest pomocnicza: błąd zapisu nie zatrzymuje nocy, a ten ticket i tak zna limit.
        with contextlib.suppress(OSError):
            remember_limit(key, until, _target_label(current), now)
        limits[key] = max(until, limits.get(key, until))
    # Wpisy opuszczone przez limit: gdy ich limit minie, pauza może do nich wrócić.
    left = set(ticket.get("limited") or []) - {key}
    ticket["limited"] = sorted(left | {key} if reason == "limit" and key else left)
    following = _next_open(state, ticket, entry, used + 1, limits)
    if following is not None:
        _switch(ticket, entry, counter, following, label)
        write_state(ctx, state)
        return {"verdict": "fallback", "index": following, "target": chain[following - 1]}
    if reason != "limit" and used >= len(chain):
        note = f"łańcuch wyczerpany ({who}): {label}"
        ticket.update(status="needs-human", note=note)
        write_state(ctx, state)
        return {"verdict": "needs-human", "reason": note}
    own = None
    if reason == "limit":
        own = reset_at + PAUSE_MARGIN if reset_at else until
        if limits.get(key, until) > until:
            # Pamięć zna dłuższy limit tego konta, np. z innej nocy.
            own = limits[key] + PAUSE_MARGIN
    return _pause(ctx, state, ticket, entry, counter, limits, now, own)


def _next_open(
    state: dict[str, Any], ticket: dict[str, Any], entry: dict[str, Any], start: int, limits: dict[str, datetime]
) -> int | None:
    """Pierwszy wpis łańcucha od ``start`` bez aktywnego limitu; pominięci providerzy trafiają do raportu.

    Args:
        state: Stan nocy (dopisywane ``limit_skips``).
        ticket: Ticket ze stanu (dopisywane ``limited``).
        entry: Wpis targetu roli.
        start: Indeks w łańcuchu (0 = ``target``).
        limits: Wynik ``active_limits``.

    Returns:
        int | None: Indeks wpisu albo ``None``, gdy żaden nie jest wolny.
    """
    chain = [entry["target"], *(entry.get("fallback") or [])]
    for index in range(start, len(chain)):
        key = _limit_key(chain[index])
        if key not in limits:
            return index
        state.setdefault("limit_skips", {})[key] = _iso(limits[key])
        ticket["limited"] = sorted({*(ticket.get("limited") or []), key})
    return None


def _switch(ticket: dict[str, Any], entry: dict[str, Any], counter: str, index: int, label: str) -> None:
    """Przestawia rolę ticketu na wpis ``index`` łańcucha i dopisuje przejście do raportu."""
    chain = [entry["target"], *(entry.get("fallback") or [])]
    current = chain[min(int(ticket.get(counter) or 0), len(chain) - 1)]
    implement = counter == "implement_fallback"
    ticket.setdefault("transitions", []).append(
        ("" if implement else f"{entry['agent']}: ") + f"{_target_label(current)} → {_target_label(chain[index])} ({label})"
    )
    ticket[counter] = index
    if implement:
        ticket["model"] = chain[index].get("model")
    # Nowa sesja zaczyna od zera w liczniku utknięcia, inaczej następny tick od razu ją anuluje.
    ticket.update(idle_ticks=0, fingerprint=None)


def _pause(
    ctx: Path,
    state: dict[str, Any],
    ticket: dict[str, Any],
    entry: dict[str, Any],
    counter: str,
    limits: dict[str, datetime],
    now: datetime,
    own: datetime | None = None,
) -> dict[str, Any]:
    """Pauza ticketu do najwcześniejszego końca limitu w łańcuchu i przejście na ten wpis.

    Args:
        ctx: Katalog nocy.
        state: Stan nocy (zapisywany).
        ticket: Ticket ze stanu.
        entry: Wpis targetu roli.
        counter: Klucz licznika zapasu.
        limits: Wynik ``active_limits``.
        now: Bieżący czas; wpis opuszczony przez limit, który już minął, rusza przy najbliższym ticku.
        own: Koniec pauzy bieżącego wpisu, gdy to on właśnie trafił na limit.

    Returns:
        dict: ``{"verdict": "paused", "until": …}`` albo ``{"verdict": "halt", "reason": …}``.
    """
    chain = [entry["target"], *(entry.get("fallback") or [])]
    used = min(int(ticket.get(counter) or 0), len(chain) - 1)
    ends = {i: limits[_limit_key(target)] + PAUSE_MARGIN for i, target in enumerate(chain) if _limit_key(target) in limits}
    freed = set(ticket.get("limited") or []) - set(limits)
    ends |= {i: now for i, target in enumerate(chain) if _limit_key(target) in freed}
    if own:
        # Ten sam provider ma jeden limit, więc wszystkie jego wpisy kończą pauzę razem.
        ends |= {i: own for i, target in enumerate(chain) if _limit_key(target) == _limit_key(chain[used])}
    # Przy równych godzinach zostaje bieżący wpis: jego sesję da się wznowić.
    index = min(ends, key=lambda i: (ends[i], i != used, i))
    if index != used:
        _switch(ticket, entry, counter, index, "limit")
    if counter == "implement_fallback" and (index != used or own is None):
        ticket["new_session"] = True
    if ticket.get("status") != "paused":
        ticket["paused_from"] = ticket.get("status")
    until = _iso(ends[index])
    # Fala na tym samym limicie to jedna pauza nocy, nie po jednej na sesję (#788). Kolejna pauza ticketu,
    # który pauzował już tyle razy co noc, liczy się zawsze: pauzy na zakładkę nie omijają ``max_pauses``.
    shared = (
        state.get("parallel")
        and int(ticket.get("pauses") or 0) < int(state.get("pauses") or 0)
        and any(other is not ticket and other.get("status") == "paused" for other in state["tickets"].values())
    )
    ticket.update(status="paused", until=until, idle_ticks=0, pauses=int(ticket.get("pauses") or 0) + 1)
    if not shared:
        state["pauses"] = int(state.get("pauses") or 0) + 1
    write_state(ctx, state)
    halt = _pause_halt(state)
    return {"verdict": "halt", "reason": halt} if halt else {"verdict": "paused", "until": until}


def _skip_limited(
    ctx: Path, state: dict[str, Any], ticket: dict[str, Any], entry: dict[str, Any], counter: str, now: datetime
) -> dict[str, Any] | None:
    """Przed startem sesji omija wpisy providerów na limicie, bez próby i bez błędu (#840).

    Args:
        ctx: Katalog nocy.
        state: Stan nocy (zapisywany przy zmianie).
        ticket: Ticket ze stanu.
        entry: Wpis targetu roli.
        counter: Klucz licznika zapasu.
        now: Bieżący czas.

    Returns:
        dict | None: Wynik pauzy, gdy cały pozostały łańcuch jest na limicie; ``None`` = można startować.
    """
    if "target" not in entry:
        return None
    used = min(int(ticket.get(counter) or 0), len(entry.get("fallback") or []))
    limits = active_limits(now)
    index = _next_open(state, ticket, entry, used, limits)
    if index is None:
        return _pause(ctx, state, ticket, entry, counter, limits, now)
    if index != used:
        _switch(ticket, entry, counter, index, "limit")
        write_state(ctx, state)
    return None


def fingerprint(worktree: str) -> str:
    """Odcisk postępu worktree: HEAD, status, diff i treść plików nieśledzonych; ``ERR`` przy błędzie odczytu."""
    digest = hashlib.sha256()
    for args in (["rev-parse", "HEAD"], ["status", "--porcelain"], ["diff", "HEAD"], ["ls-files", "-o", "--exclude-standard", "-z"]):
        proc = subprocess.run(["git", "-C", worktree, *args], capture_output=True, check=False)
        if proc.returncode != 0:
            return "ERR"
        digest.update(proc.stdout + b"\0")
    # Nieśledzony plik dopisywany przez sesję zmienia tylko treść, nie nazwę w statusie.
    for name in filter(None, proc.stdout.split(b"\0")):
        try:
            digest.update((Path(worktree) / os.fsdecode(name)).read_bytes())
        except OSError:
            digest.update(b"?")
    return digest.hexdigest()[:12]


def _state_fingerprint(ticket: dict[str, Any]) -> str:
    """Odcisk ticketu bez worktree (T3: ścieżka przychodzi z hand-backiem): zmienia go tylko zapis stanu."""
    fields = {key: value for key, value in ticket.items() if key not in _TICK_FIELDS}
    return "state:" + hashlib.sha256(json.dumps(fields, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def watchdog(ctx: Path, status: str) -> str:
    """Watchdog nocy w T3: decyzja po stanie wątku orkiestratora (``thread.status`` z ``t3_thread_read``).

    Args:
        ctx: Katalog nocy.
        status: Stan wątku orkiestratora.

    Returns:
        str: ``koniec`` (noc zakończona), ``ok`` (wątek żyje; zeruje licznik), ``resume (n/limit)``
            (wyślij „wznów noc”) albo ``halt: …`` po ``MAX_RESUMES`` kolejnych wznowieniach (zapis ``halt``).
    """
    state = read_state(ctx)
    if state.get("finished") or state.get("halt"):
        return "koniec"
    if status.strip().lower() not in DEAD_THREAD:
        state["resumes"] = 0
        write_state(ctx, state)
        return "ok"
    state["resumes"] = int(state.get("resumes") or 0) + 1
    if state["resumes"] > MAX_RESUMES:
        state["halt"] = f"orkiestrator nie wstaje po {MAX_RESUMES} wznowieniach watchdoga (stan {status})"
        write_state(ctx, state)
        return f"halt: {state['halt']}"
    write_state(ctx, state)
    return f"resume ({state['resumes']}/{MAX_RESUMES})"


def tick(ctx: Path, *, clock: Clock = _now, fp: Callable[[str], str] = fingerprint) -> list[str]:
    """Wybudzenie nocy: sufit, pauzy, koniec albo ticket bez postępu.

    Ticket bez ``worktree`` (T3 podaje ścieżkę dopiero w hand-backu) dostaje odcisk ze stanu
    ticketu, więc utknięcie w fazie ``working`` też jest widoczne (#780). Tak samo ticket z ``env``:
    jego worktree leży na innym hoście (#727).

    Returns:
        list[str]: ``["koniec"]``, ``["halt: …"]`` (sufit albo pauzy), linie ``resume #N (<stan>)``
            (z dopiskiem ``nowa sesja``, gdy pauza zmieniła wykonawcę albo sesja jeszcze nie ruszyła),
            ``stuck #N (k=…)`` (szturchnij sesję) i ``cancel #N (k=…)`` (anuluj, needs-human) albo ``["ok"]``.
    """
    state = read_state(ctx)
    if state.get("finished"):
        return ["koniec"]
    if state.get("halt"):
        return [f"halt: {state['halt']}"]
    now = clock()
    if state.get("deadline") and now >= _parse_iso(state["deadline"]):
        return [f"halt: sufit nocy minął {state['deadline']}"]
    reason = _pause_halt(state)
    if reason:
        return [f"halt: {reason}"]
    verdicts = [
        f"resume #{num} ({ticket.get('paused_from') or 'working'})" + (" nowa sesja" if ticket.get("new_session") else "")
        for num, ticket in state["tickets"].items()
        if ticket.get("status") == "paused" and now >= _parse_iso(ticket["until"])
    ]
    for num, ticket in state["tickets"].items():
        if ticket.get("status") not in ACTIVE_STATUSES:
            continue
        current = fp(ticket["worktree"]) if ticket.get("worktree") and not ticket.get("env") else _state_fingerprint(ticket)
        if current != "ERR" and current == ticket.get("fingerprint"):
            ticket["idle_ticks"] = int(ticket.get("idle_ticks") or 0) + 1
        else:
            ticket["idle_ticks"] = 0
        ticket["fingerprint"] = current
        if ticket["idle_ticks"] >= CANCEL_TICKS:
            verdicts.append(f"cancel #{num} (k={ticket['idle_ticks']})")
        elif ticket["idle_ticks"] >= STUCK_TICKS:
            verdicts.append(f"stuck #{num} (k={ticket['idle_ticks']})")
    write_state(ctx, state)
    return verdicts or ["ok"]


# --- zlecenia delegacji (#799) --------------------------------------------------------

BRIEF_ROLES = ("implement", "review", "resume", "fallback", "tick", "watchdog", "group")
TICK_EVERY_MS = 3_600_000
WATCHDOG_EVERY_MS = 1_800_000
# Kolory ikon T3 na czas pracy (#907): bez zieleni, żółci i czerwieni wyniku oraz ich bliskich odcieni.
GROUP_COLORS = ("blue", "violet", "orange", "cyan", "pink", "teal", "indigo", "fuchsia", "sky", "purple")
_CLAUDE_ALIAS = re.compile(r"^claude-(haiku|opus|sonnet|fable)\b")


def _cmd(client: str, name: str) -> str:
    """Wywołanie komendy kita w formie klienta orkiestratora (jak ``@KIT_CMD_PREFIX@`` w karcie)."""
    try:
        return load_manifest().command_prefix(client).resolve(f"{CMD_PLACEHOLDER}{name}")
    except (OSError, ValueError):
        return f"/{name}"


def _role_entry(ticket: dict[str, Any], role: str, agent: str | None = None) -> tuple[dict[str, Any], str]:
    """Wpis targetu roli i klucz licznika zapasu w tickecie; review wybiera agenta z ``reviews`` (#775).

    Args:
        ticket: Ticket ze stanu nocy.
        role: ``implement`` albo ``review``.
        agent: Agent review; bez niego tylko przy jednym agencie review ticketu.

    Returns:
        tuple: ``(wpis, klucz licznika)``; implementacja: ``implement_fallback``, review: ``review_fallback:<agent>``.

    Raises:
        ValueError: Ticket bez review, kilku agentów bez ``agent`` albo agent spoza review ticketu.
    """
    if role == "implement":
        return ticket.get("implement") or {}, "implement_fallback"
    reviews = list(ticket.get("reviews") or [])
    # review-security z `kit-ai gates` (`required_reviews`) spoza zestawu rozmiaru: wpis z planu (#776),
    # tylko po zapisie `protected` przez `kit-ai gates --ctx`.
    extra = ticket.get("protected_review")
    if agent == PROTECTED_REVIEW and extra and ticket.get("protected") and all(i.get("agent") != agent for i in reviews):
        reviews.append(extra)
    names = ", ".join(str(item.get("agent")) for item in reviews)
    if not reviews:
        raise ValueError(f"ticket #{ticket['number']} bez review")
    if agent is None and len(reviews) > 1:
        raise ValueError(f"ticket #{ticket['number']}: agenci review {names} — podaj --agent")
    entry = reviews[0] if agent is None else next((item for item in reviews if item.get("agent") == agent), None)
    if entry is None:
        raise ValueError(f"ticket #{ticket['number']}: {agent} spoza agentów review ({names})")
    return entry, f"review_fallback:{entry['agent']}"


def _current_target(ticket: dict[str, Any], entry: dict[str, Any], counter: str) -> dict[str, Any]:
    """Bieżący wpis łańcucha (po ``kit-ai run limit`` zapas) z opcjami jako obiekt ``{id: value}``."""
    if not entry:
        raise ValueError(f"ticket #{ticket['number']} bez targetu implementacji")
    if "error" in entry:
        raise ValueError(f"ticket #{ticket['number']}: {entry['error']}")
    chain = [entry["target"], *(entry.get("fallback") or [])]
    target = dict(chain[min(int(ticket.get(counter) or 0), len(chain) - 1)])
    target["options"] = {
        str(opt["id"]): opt.get("value") for opt in target.get("options") or [] if isinstance(opt, dict) and "id" in opt
    }
    if ticket.get("env"):
        target["environmentId"] = ticket["env"]
    return target


def _alias(model: str) -> str | None:
    """Alias modelu dla ``Agent`` w Claude Code poza T3 (``claude-opus-5-6`` → ``opus``)."""
    match = _CLAUDE_ALIAS.match(model)
    return match.group(1) if match else None


def _schedule(state: dict[str, Any], role: str, ctx: Path) -> dict[str, Any]:
    """Pola ``schedule_task`` ticku albo watchdoga nocy w T3."""
    name = ctx.name
    night = _cmd(state["plan"]["client"], "issue-run")
    if role == "tick":
        # Postęp na innym hoście widać tylko w wątku dziecka: bez zapisu `progress` tick anulowałby żywą sesję (#727).
        remote = ", ".join(f"#{num}" for num, ticket in state["tickets"].items() if ticket.get("env"))
        before = f"Najpierw postęp aktywnych ticketów z `env` ({remote}) wg `.ai/issue-run-reference.md` §8. " if remote else ""
        after = (
            f" Potem, poza `halt` i `koniec`, `kit-ai run next --ctx {ctx}` (`.ai/issue-run-reference.md` §9)."
            if state.get("parallel")
            else ""
        )
        return {
            "title": f"issue-run tick {name}",
            "clientRequestId": f"{name}-tick",
            "schedule": {"type": "interval", "everyMs": TICK_EVERY_MS},
            "bindToCurrentThread": True,
            "prompt": (
                f"{before}Tick nocy: uruchom `kit-ai run tick --ctx {ctx}` i postępuj wg `{night}`: `ok` → jedna linia, "
                "bez narzędzi; `resume #N (<stan>)` → wznów ticket (karta T3 §2); `stuck #N` → szturchnij sesję; "
                f"`cancel #N` → `task_cancel`, potem `kit-ai run limit --ctx {ctx} #N --reason stuck` (zapas albo needs-human); `halt` → koniec nocy; `koniec` → usuń ten tick.{after}"
            ),
        }
    thread = os.environ.get("T3CODE_THREAD_ID", "").strip()
    if not thread:
        raise ValueError("brak T3CODE_THREAD_ID: watchdog wznawia wątek orkiestratora, uruchom `brief` w jego sesji")
    return {
        "clientRequestId": f"{name}-watchdog",
        "schedule": {"type": "interval", "everyMs": WATCHDOG_EVERY_MS},
        "bindToCurrentThread": False,
        "freshSession": True,
        "prompt": (
            f"Watchdog nocy. Najpierw swój wątek do grupy runu: pola z `kit-ai run brief --ctx {ctx} --role group` → "
            "`t3_thread_group` bez `threadId` (inna grupa → najpierw `ungroup`; błąd pomijasz). "
            f"Potem `t3_thread_read(threadId: {thread}, limit: 1)` i "
            f"`kit-ai run watchdog --ctx {ctx} --status <thread.status>`: `ok` → jedna linia; `resume (…)` → "
            f"`t3_thread_send(threadId: {thread}, mode: \"auto\", message: „Wznów noc: `kit-ai run show --ctx {ctx}` "
            f"i kontynuuj wg {night}”)`; `halt`/`koniec` → `delete_scheduled_task` ticku i tego watchdoga, "
            "potem „Koniec grupy” z `.ai/issue-run-t3.md` §0."
        ),
    }


def _work_color(ctx: Path, taken: Sequence[str]) -> str:
    """Kolor grupy w trakcie pracy (#907): wylosowany raz i zapisany w stanie nocy.

    Args:
        ctx: Katalog nocy.
        taken: Kolory pozostałych grup w T3; kolory trwających nocy z cache (wszystkich repo) dochodzą same.

    Returns:
        str: Kolor z ``GROUP_COLORS``; po wyczerpaniu puli może się powtórzyć.
    """
    root = ctx.resolve().parent
    # Losowanie i zapis pod jedną blokadą: dwie noce startujące naraz nie wezmą tego samego koloru.
    with _file_lock(root / ".issue-run-colors.lock"):
        state = read_state(ctx)
        if not state.get("color"):
            used = {*taken, *(other.get("color") for _, other in _active_nights(root, "*"))}
            state["color"] = random.choice([color for color in GROUP_COLORS if color not in used] or GROUP_COLORS)
            write_state(ctx, state)
        return state["color"]


def _group_result(state: dict[str, Any]) -> tuple[str, bool] | None:
    """Kolor wyniku i zgoda na ``settle`` (#907, #912); ``None`` = noc trwa."""
    if not (state.get("finished") or state.get("halt")):
        return None
    statuses = [ticket.get("status") for ticket in state["tickets"].values()]
    statuses += ["skipped" for item in state.get("skipped") or [] if item.get("reason") != SKIP_CLOSED]
    if "needs-human" in statuses:
        return "yellow", False
    if statuses and all(status == "merged" for status in statuses):
        return "green", not state.get("halt")
    return "red", False


def _thread_group(state: dict[str, Any], ctx: Path, taken: Sequence[str] = ()) -> dict[str, Any]:
    """Pola ``t3_thread_group`` runu (#826): id i nazwa wynikają ze stanu startu, więc są stałe po wznowieniu.

    Args:
        state: Stan nocy.
        ctx: Katalog nocy.
        taken: Kolory zajęte przez inne grupy w T3 (pierwsze losowanie koloru pracy).

    Returns:
        dict: ``action`` i ``group``; po końcu albo halt kolor wyniku i ``settle`` (czy zamknąć wątki grupy).
    """
    seed = f"{state.get('ctx') or ctx}|{state['started']}"
    result = _group_result(state)
    color = result[0] if result else _work_color(ctx, taken)
    return {
        "action": "group",
        "group": {
            "id": str(uuid.uuid5(uuid.NAMESPACE_URL, seed)),
            "name": " ".join(["issue-run", *(f"#{num}" for num in state["tickets"])]),
            "icon": {"kind": "lucide", "name": "list-checks", "color": color},
        },
    } | ({"settle": result[1]} if result else {})


def _inline_handoffs(ctx: Path, numbers: list[int]) -> str:
    """Treść handoffów blokujących dla sesji na innym hoście.

    Args:
        ctx: Katalog nocy.
        numbers: Numery blokujących z listy nocy.

    Returns:
        str: ``brak`` albo bloki ``#N`` z treścią pliku.
    """
    blocks = []
    for num in numbers:
        path = ctx / f"handoff-{num}.md"
        text = path.read_text(encoding="utf-8").strip() if path.is_file() else "brak pliku"
        blocks.append(f"\n#{num}:\n{text}")
    return "".join(blocks) or "brak"


def brief(
    ctx: Path,
    number: int | None,
    role: str,
    *,
    workspace: Path,
    goal: str | None = None,
    agent: str | None = None,
    taken: Sequence[str] = (),
    clock: Clock = _now,
) -> dict[str, Any]:
    """Gotowe pola ``delegate_task`` / ``Agent`` / ``schedule_task`` / ``t3_thread_group`` dla kroku nocy (#799).

    Args:
        ctx: Katalog nocy.
        number: Numer ticketu (``None`` dla ``tick``, ``watchdog`` i ``group``).
        role: ``implement``, ``review``, ``resume`` (nowa sesja po pauzie), ``fallback`` (sesja na
            zapasie po ``kit-ai run limit``), ``tick``, ``watchdog`` albo ``group`` (grupa wątków runu).
        workspace: Repo aplikacji (język z Profilu).
        goal: Polecenia z tekstu celu dla tego ticketu.
        agent: Agent review z ``reviews`` ticketu (rola ``review``; bez niego tylko przy jednym agencie).
        taken: Kolory pozostałych grup w T3 (rola ``group``).
        clock: Zegar (testy).

    Returns:
        dict: Sesja ticketu: ``title``, ``clientRequestId``, ``isolation`` (``shared`` dla zapasu i
            wznowienia w znanym worktree ticketu, inaczej ``worktree``), ``target`` (``options`` jako
            obiekt), ``alias`` (model ``Agent`` poza T3) i ``task``; review z ``agent``, bez ``title``,
            ``clientRequestId`` i ``isolation``; ``tick``/``watchdog``: pola ``schedule_task``;
            ``group``: pola ``t3_thread_group`` bez ``threadId``, po końcu nocy z ``settle``. Cały łańcuch na limicie: ``verdict``
            jak w ``limit`` (``paused`` albo ``halt``) zamiast pól sesji.

    Raises:
        ValueError: Nieznana rola, brak numeru, brak targetu, agent review, review albo zapas bez worktree,
            zapas bez limitu.
    """
    if role not in BRIEF_ROLES:
        raise ValueError(f"rola {role!r}: oczekiwano {', '.join(BRIEF_ROLES)}")
    state = read_state(ctx)
    if role in ("tick", "watchdog"):
        return _schedule(state, role, ctx)
    if role == "group":
        return _thread_group(state, ctx, taken)
    if number is None:
        raise ValueError(f"rola {role}: podaj ticket #N")
    ticket = state["tickets"].get(str(number))
    if ticket is None:
        raise ValueError(f"ticket #{number} nie należy do tej nocy")
    base = state["plan"]["base"]
    profile, _ = _load_profile(workspace)
    language = normalize_language(str(profile.get("language", "pl")))
    if role == "review":
        entry, counter = _role_entry(ticket, "review", agent)
        worktree = ticket.get("worktree")
        if not worktree:
            raise ValueError(f"ticket #{number} bez worktree — najpierw `kit-ai run set --ctx {ctx} #{number} worktree=<ścieżka>`")
        paused = _skip_limited(ctx, state, ticket, entry, counter, clock())
        if paused:
            return paused
        target = _current_target(ticket, entry, counter)
        name = entry["agent"]
        skill = f"/{name}" if name in EXTERNAL_REVIEWERS else _cmd(state["plan"]["client"], name)
        task = "\n".join(
            (
                f"Review ticketu #{number} (rozmiar {ticket.get('size')}): worktree {worktree}, branch {ticket['branch']}, baza {base}.",
                f"Diff: `git diff origin/{base}...HEAD` w worktree ticketu.",
                f"Skill: `{skill}`.",
                "Zwróć tabelę `Severity | Location | Finding | Fix` (każdy finding: potwierdzony albo niepewny) i wiersze Spec: "
                f"każde kryterium z `Kryterium ukończenia` / `Kryteria akceptacji` issue #{number} "
                "(niespełnione = High, linie `Ręcznie:` = niesprawdzalne).",
                "Nie edytuj plików.",
                f"Język wyjścia: {language}",
            )
        )
        # Delegowane review trafia do stanu: `kit-ai gates --ctx` sprawdza nim `required_reviews` przed merge (#776).
        if name not in (ticket.get("reviewed") or []):
            ticket["reviewed"] = [*(ticket.get("reviewed") or []), name]
            write_state(ctx, state)
        return {"role": role, "agent": name, "target": target, "alias": _alias(str(target.get("model", ""))), "task": task}
    worktree = ticket.get("worktree")
    if role == "fallback":
        if not ticket.get("implement_fallback"):
            raise ValueError(f"ticket #{number} bez zapasu — najpierw `kit-ai run limit --ctx {ctx} #{number}`")
        if not worktree:
            raise ValueError(
                f"ticket #{number} bez worktree — zapas kontynuuje pracę poprzedniej sesji: "
                f"`t3_thread_read` dziecka, potem `kit-ai run set --ctx {ctx} #{number} worktree=<ścieżka>`"
            )
    paused = _skip_limited(ctx, state, ticket, *_role_entry(ticket, "implement"), clock())
    if paused:
        return paused
    fresh = ticket.pop("new_session", False)
    if fresh:
        write_state(ctx, state)
    request = f"{ctx.name}-{number}"
    if role == "fallback":
        request += f"-zapas-{ticket['implement_fallback']}"
        if ticket.get("pauses"):
            # Pauza cofa łańcuch, a powtórzone id zwróciłoby w T3 starą sesję zamiast nowej.
            request += f"-{ticket['pauses']}"
    elif role == "resume":
        request += f"-wznowienie-{int(ticket.get('pauses') or 0)}"
    target = _current_target(ticket, *_role_entry(ticket, "implement"))
    handoffs = ", ".join(str(ctx / f"handoff-{num}.md") for num in ticket.get("blocked_by") or []) or "brak"
    context = str(state.get("ctx") or ctx)
    if ticket.get("env"):
        # Katalog nocy leży na hoście orkiestratora: treść handoffów idzie w zleceniu (#727).
        context = "własny katalog tymczasowy (`mktemp -d`; bez context.md)"
        handoffs = _inline_handoffs(ctx, ticket.get("blocked_by") or [])
    lines = [
        "Wykonaj procedurę `issue-run-ticket`. Masz zgodę na dalszą delegację.",
        f"Ticket #{number}, baza {base}, CTX {context}, branch {ticket['branch']}, rozmiar {ticket.get('size')}",
        "Review: " + ("przez orkiestratora" if ticket.get("reviews") else "brak — sam sprawdzasz Spec"),
        f"Handoffy blokujących: {handoffs}",
        f"Polecenia z celu: {goal or 'brak'}",
        f"Język wyjścia: {language}",
    ]
    if ticket.get("env"):
        lines.append(
            f"Host wykonania: local ({ticket['env']}). Pierwszy krok: `kit-ai host`; wynik `vps` → hand-back "
            "needs-human bez zmian w repo. Przed hand-backiem `do-review` wypchnij branch: orkiestrator nie widzi Twojego worktree."
        )
        if role == "implement":
            # HEAD checkoutu na drugim hoście bywa branchem roboczym człowieka.
            lines.append(
                f"Krok 1 bez ufania HEAD: w czystym nowym worktree `git switch -c {ticket['branch']} origin/{base}` "
                "(worktree już stoi na tej nazwie → `-C`; nazwa zajęta gdzie indziej → needs-human)."
            )
    if ticket.get("cloud_check"):
        log = shlex.quote(str(_cloud_log(Path(context), number)))
        lines.append(
            "Sprawdzenie w chmurze (`.ai/issue-run-reference.md` §10), po pushu: "
            f"kit-ai cloud run --ref HEAD -- {shlex.join(ticket['cloud_check'])} > {log} 2>&1; echo \"EXIT=$?\" >> {log}"
        )
    plan_tools = (state.get("plan") or {}).get("tools") or {}
    ticket_overrides = ticket.get("tool_modes") or {}
    ticket_tools = list(ticket.get("tools") or []) or [
        tool_id for tool_id, entry in plan_tools.items() if number in (entry.get("issues") or [])
    ]
    tool_entries = [
        (
            tool_id,
            {"mode": ticket_overrides[tool_id], "source": "local-env"}
            if tool_id in ticket_overrides
            else plan_tools[tool_id],
        )
        for tool_id in ticket_tools
        if tool_id in plan_tools
    ]
    if tool_entries:
        formatted = ", ".join(
            f"{tool_id}={entry['mode']} ({entry['source']})" for tool_id, entry in tool_entries
        )
        lines.append(f"Narzędzia: {formatted}")
        if any(entry.get("mode") == "cloud" for _, entry in tool_entries):
            lines.append(
                f"Tryb chmury: przed uruchomieniem w chmurze wypchnij pliki na GitHub (origin/{ticket['branch']})."
            )
    # Pauza przed pierwszą sesją: nie ma brancha, z którego można kontynuować.
    if role == "resume" and (worktree or not fresh):
        lines.append(f"Limit providera minął: kontynuuj z brancha `{ticket['branch']}`.")
    # Zapas i wznowienie pracują w worktree poprzedniej sesji (#793): nowy worktree z HEAD orkiestratora gubi commity i WIP.
    if role in ("fallback", "resume") and worktree:
        lines.append(
            f"Kontynuacja: worktree {worktree}, branch {ticket['branch']} — pracuj tylko tam, nie zaczynaj od nowa. "
            "Niezacommitowany WIP poprzedniej sesji: najpierw testy dotkniętych modułów, potem commit WIP, potem dalej od kroku, na którym stanęła."
        )
    return {
        "role": role,
        "title": ticket["branch"],
        "clientRequestId": request,
        "isolation": "shared" if role in ("fallback", "resume") and worktree else "worktree",
        "target": target,
        "alias": _alias(str(target.get("model", ""))),
        "task": "\n".join(lines),
    }


def _short_time(raw: str, started: str) -> str:
    """Godzina ``19:33Z``, a w innym dniu niż start nocy z datą."""
    return f"{raw[11:16]}Z" if raw[:10] == started[:10] else f"{raw[:10]} {raw[11:16]}Z"


def _cell(value: Any) -> str:
    return "—" if value in (None, "") else str(value).replace("|", "\\|").replace("\n", " ")


def _model(entry: dict[str, Any] | None) -> str:
    if not entry:
        return "brak"
    if "error" in entry:
        return f"{entry['ref']} ({entry['error']})"
    return _target_label(entry["target"])


def _sourced(text: str, entry: dict[str, Any] | None) -> str:
    """Model i źródło targetu (``profil`` / ``argument globalny`` / ``argument #N``); stary stan bez źródła."""
    source = (entry or {}).get("source")
    return f"{text} · {source}" if source else text


def _target_label(target: dict[str, Any]) -> str:
    effort = next((opt.get("value") for opt in target.get("options") or [] if isinstance(opt, dict)), None)
    return f"{target.get('model', '?')}" + (f"@{effort}" if effort else "")


def _impl_model(ticket: dict[str, Any]) -> str:
    """Model implementacji w formacie ``model@effort`` także po zapisie ``model=`` z hand-backu (#780)."""
    entry = ticket.get("implement")
    model = ticket.get("model")
    if not model or "@" in str(model) or not entry or "target" not in entry:
        return str(model) if model else _model(entry)
    chain = [entry["target"], *(entry.get("fallback") or [])]
    used = int(ticket.get("implement_fallback") or 0)
    # Najpierw wpis łańcucha z ostatniego `kit-ai run limit`, bo zapas może mieć ten sam model z innym effort.
    for target in chain[used : used + 1] + chain:
        if target.get("model") == model:
            return _target_label(target)
    return str(model)


def _short(value: int) -> str:
    if value >= 999_500:
        return f"{value / 1_000_000:.1f}M"
    return f"{value / 1000:.0f}k" if value >= 1000 else str(value)


def _cost(files: list[Path]) -> str:
    """Koszt z ``retro`` (ADR-0016): tury / cache_read / output / maks. kontekst / czas od pierwszego do ostatniego wpisu."""
    parsed = parse_session(files, session_id=files[0].stem)
    m = parsed.metrics
    hours, minutes = divmod(round(parsed.duration_s / 60), 60)
    span = f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"
    return f"{m.api_calls} / {_short(m.cache_read_sum)} / {_short(m.output_tokens)} / {_short(m.max_context)} / {span}"


def _session_files(sessions: list[str], projects_root: Path) -> tuple[list[Path], list[str]]:
    """Transkrypty sesji i id bez transkryptu (inny klient, inny host, id spoza formatu)."""
    files: list[Path] = []
    missing: list[str] = []
    for session in sessions:
        try:
            # Poza T3 sesja ticketu to subagent: jego transkrypt leży w katalogu rodzica.
            found = find_session_files(projects_root, session) or sorted(
                projects_root.glob(f"*/*/subagents/agent-{session.removeprefix('agent-')}.jsonl")
            )[:1]
        except ValueError:
            found = []
        files += [path for path in found if path not in files]
        if not found:
            missing.append(session)
    return files, missing


def _cost_cell(files: list[Path], missing: list[str]) -> str:
    gap = f"brak transkryptu {', '.join(missing)}" if missing else "brak `session`"
    if not files:
        return f"n/d — {gap}"
    return _cost(files) + (f" ({gap})" if missing else "")


def _night_costs(state: dict[str, Any], projects_root: Path) -> tuple[dict[str, str], list[str]]:
    """Koszt per ticket i linie nagłówka: orkiestrator oraz suma nocy.

    Poza T3 sesje ticketów to subagenci orkiestratora, więc ich pliki odejmujemy od jego kosztu,
    a suma liczy każdy plik raz.

    Args:
        state: Stan nocy.
        projects_root: Katalog transkryptów Claude Code.

    Returns:
        tuple: ``{numer: komórka}`` i linie nagłówka raportu.
    """
    own = _sessions(state)
    cells: dict[str, str] = {}
    ticket_files: list[Path] = []
    gaps: list[str] = []
    for num, ticket in state["tickets"].items():
        # Subagent widzi w środowisku id rodzica: to nie jest koszt ticketu.
        sessions = [item for item in _sessions(ticket) if item not in own]
        files, missing = _session_files(sessions, projects_root)
        cells[num] = _cost_cell(files, missing)
        ticket_files += [path for path in files if path not in ticket_files]
        # Każdy fallback to dodatkowa sesja; padła bez hand-backu, więc jej id mogło nie trafić do stanu.
        lost = len(sessions) <= int(ticket.get("implement_fallback") or 0)
        if (missing or lost) and ticket.get("status") not in ("pending", "skipped"):
            gaps.append(f"#{num}")
    files, missing = _session_files(own, projects_root)
    rest = [path for path in files if path not in ticket_files]
    if missing or not rest:
        gaps.insert(0, "orkiestrator")
    everything = rest + ticket_files
    total = _cost(everything) if everything else "n/d"
    return cells, [
        f"Koszt orkiestratora (tury / cache_read / output / kontekst / czas): {_cost_cell(rest, missing)}",
        f"Suma nocy (orkiestrator + tickety, bez osobnych sesji review): {total}" + (f" · niepełna, brak: {', '.join(gaps)}" if gaps else ""),
    ]


_DEFERRED_HEADING = re.compile(r"(#+)\s*Odroczone\b[\s:]*(.*)", re.IGNORECASE)


def _split_deferred(text: str) -> tuple[str, str]:
    """Rozdziel handoff na fakty dla następców i treść sekcji ``Odroczone`` (do nagłówka tego samego poziomu).

    Args:
        text: Treść ``handoff-<N>.md``.

    Returns:
        tuple: ``(fakty, odroczone)``; ``odroczone`` puste, gdy brak sekcji albo jej treść to „brak”.
    """
    facts: list[str] = []
    deferred: list[str] = []
    level = 0
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        start = None if fenced else _DEFERRED_HEADING.match(line)
        heading = None if fenced else re.match(r"(#+)\s", line)
        if start:
            level = len(start.group(1))
            deferred.append(start.group(2))
            continue
        if level and heading and len(heading.group(1)) <= level:
            level = 0
        (deferred if level else facts).append(line)
    body = "\n".join(deferred).strip()
    return "\n".join(facts).strip(), "" if body.strip("-* .").lower() == "brak" else body


def render_report(ctx: Path, *, projects_root: Path | None = None) -> str:
    """ISSUE-RUN REPORT ze ``state.json``, ``handoff-*.md`` i kosztu sesji z ``retro``.

    Args:
        ctx: Katalog nocy.
        projects_root: Katalog transkryptów Claude Code (testy).

    Returns:
        str: Markdown raportu.
    """
    state = read_state(ctx)
    costs, cost_lines = _night_costs(state, projects_root or default_projects_root())
    plan = state["plan"]
    end = state.get("finished") or "w toku"
    skips = state.get("limit_skips") or {}
    lines = [
        "## ISSUE-RUN REPORT",
        f"Baza: `{plan['base']}` — {plan['base_reason']} · Host: `{plan['host']}` · Klient: `{plan['client']}`",
        f"Start: {state['started']} · Koniec: {end} · Sufit: {state.get('deadline') or 'brak'}"
        + f" · Pauzy: {state.get('pauses') or 0}/{state.get('max_pauses', DEFAULT_MAX_PAUSES)}"
        + (f" · Halt: {state['halt']}" if state.get("halt") else ""),
        _mode(state),
        *cost_lines,
        *(f"Uwaga: {line}" for line in plan.get("warnings") or []),
        *(f"{key} pominięty: limit do {_short_time(until, state['started'])}" for key, until in skips.items()),
        f"Katalog: `{ctx}`",
        *([] if state.get("tick") else ["Wznowienie: ręczne (poza T3 brak ticku i watchdoga) — `issue-run` bez numerów"]),
        "",
        "| # | Rozmiar | Stan | PR | Implementacja | Review | Rundy | Koszt (tury / cache_read / output / kontekst / czas) | Uwagi |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for num, ticket in state["tickets"].items():
        lines.append(
            "| #{num} | {size} ({src}) | {status} | {pr} | {impl} | {rev} | {rounds} | {cost} | {note} |".format(
                num=num,
                size=ticket.get("size"),
                src=ticket.get("size_source"),
                status=_cell(ticket.get("status")),
                pr=_cell(ticket.get("pr")),
                impl=_cell(_sourced(_impl_model(ticket), ticket.get("implement"))),
                rev=_cell(
                    "; ".join(f"{item['agent']}: {_sourced(_model(item), item)}" for item in ticket.get("reviews") or [])
                    or "bez review"
                ),
                rounds=_cell(ticket.get("rounds")),
                cost=_cell(costs[num]),
                note=_cell(
                    "; ".join(
                        part
                        for part in (
                            ticket.get("note"),
                            ticket.get("env") and f"host wykonania: local ({ticket['env']})",
                            ticket.get("pauses") and f"pauzy: {ticket['pauses']}",
                            ticket.get("transitions") and "przejścia: " + "; ".join(ticket["transitions"]),
                        )
                        if part
                    )
                ),
            )
        )
    design = [
        f"#{t.get('pr') or num} ({t['design_push']})"
        for num, t in state["tickets"].items()
        if t.get("design_push")
    ]
    lines += ["", f"Design: wymaga design-files push: {', '.join(design) or 'brak'}"]
    protected = [
        f"#{num} {t.get('pr') or '(bez PR)'} — {t['protected']}" for num, t in state["tickets"].items() if t.get("protected")
    ]
    lines.append(f"Ścieżki chronione ({plan.get('protected_mode', 'review')}): {'; '.join(protected) or 'brak'}")
    if state.get("skipped"):
        lines += ["", "### Pominięte", ""]
        lines += [f"- #{item['number']} {item['title']} — {item['reason']}" for item in state["skipped"]]
    handoffs = [
        (path.stem.removeprefix("handoff-"), *_split_deferred(path.read_text(encoding="utf-8")))
        for path in sorted(ctx.glob("handoff-*.md"))
    ]
    lines += ["", "## Odroczone", ""]
    for num, _, deferred in handoffs:
        if deferred:
            lines += [f"### #{num}", deferred, ""]
    if not any(deferred for _, _, deferred in handoffs):
        lines.append("brak")
    lines += ["", "## Przekazania", ""]
    for num, facts, _ in handoffs:
        if facts:
            lines += [f"### #{num}", facts, ""]
    if not any(facts for _, facts, _ in handoffs):
        lines.append("brak")
    return "\n".join(lines).rstrip() + "\n"


# --- bramki po ścieżkach (#754) -------------------------------------------------------


def _glob_regex(glob: str) -> re.Pattern[str]:
    out = ""
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif glob.startswith("**", i):
            out += ".*"
            i += 2
        elif glob[i] == "*":
            out += "[^/]*"
            i += 1
        elif glob[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(glob[i])
            i += 1
    return re.compile(out + r"\Z")


def glob_match(glob: str, path: str) -> bool:
    """Dopasowanie ścieżki repo do globu (``**`` = dowolna liczba katalogów)."""
    path = path.replace("\\", "/")
    if "/" not in glob:
        return bool(_glob_regex(glob).match(path.rsplit("/", 1)[-1]))
    return bool(_glob_regex(glob).match(path))


def merge_policy(profile: dict[str, Any]) -> tuple[list[str], str]:
    """Ścieżki chronione i tryb z bloku ``merge:`` Profilu; bez bloku ``DEFAULT_PROTECTED`` i ``review``.

    Args:
        profile: Wczytany Profil.

    Returns:
        tuple: ``(globy, tryb)``; ``merge.protected`` zastępuje listę domyślną w całości.

    Raises:
        ValueError: Zły typ, pusty glob, nieznany tryb albo pole (komunikat z nazwą klucza).
    """
    block = profile.get("merge")
    if block is None:
        return list(DEFAULT_PROTECTED), PROTECTED_MODES[0]
    if not isinstance(block, dict):
        raise ValueError("merge: oczekiwano mapy z polami protected i protected_mode")
    for key in block:
        if key not in MERGE_FIELDS:
            raise ValueError(f"merge.{key}: nieznane pole (protected, protected_mode)")
    globs = block.get("protected", list(DEFAULT_PROTECTED))
    if not isinstance(globs, list):
        raise ValueError("merge.protected: oczekiwano listy globów")
    for index, glob in enumerate(globs):
        if not isinstance(glob, str) or not glob.strip():
            raise ValueError(f"merge.protected[{index}]: pusty albo nietekstowy glob")
        check_glob(f"merge.protected[{index}]", glob)
    mode = block.get("protected_mode", PROTECTED_MODES[0])
    if mode not in PROTECTED_MODES:
        raise ValueError(f"merge.protected_mode: nieznany tryb {mode!r} (review, human)")
    return [glob.strip() for glob in globs], mode


def validate_gate_config(profile: dict[str, Any]) -> None:
    """Walidacja bloków ``merge:`` i ``gates:`` Profilu (doctor przy ``kit-ai reload``).

    Raises:
        ValueError: Pierwszy błąd z nazwą klucza.
    """
    merge_policy(profile)
    profile_gate_rules(profile)


def changed_files(workspace: Path, base: str) -> list[str]:
    """Pliki zmienione względem ``origin/<base>`` plus niezacommitowane, bez duplikatów.

    Rename daje obie ścieżki (przeniesienie pliku chronionego zostaje chronione), nazwy bez cytowania gita.

    Raises:
        ValueError: Błąd ``git`` (np. brak ``origin/<base>``): bez listy plików bramka nie przepuszcza merge.
    """
    files: list[str] = []
    for args in (
        ["diff", "--name-only", "--no-renames", f"origin/{base}...HEAD"],
        ["diff", "--name-only", "--no-renames", "HEAD"],
        ["ls-files", "--others", "--exclude-standard"],
    ):
        proc = subprocess.run(
            ["git", "-c", "core.quotePath=false", *args],
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            raise ValueError(f"git {' '.join(args)}: {proc.stderr.strip() or f'kod {proc.returncode}'}")
        for line in proc.stdout.splitlines():
            if line.strip() and line.strip() not in files:
                files.append(line.strip())
    return files


def evaluate_gates(
    files: list[str],
    base: str,
    *,
    profile: dict[str, Any] | None = None,
    overlay_text: str = "",
    fallback: list[str] | tuple[str, ...] = (),
    host: str | None = None,
) -> dict[str, Any]:
    """Bramki dla listy plików: dopasowane komendy, ścieżki chronione i decyzja o auto-merge (#776).

    Args:
        files: Zmienione pliki repo.
        base: Gałąź bazowa.
        profile: Wczytany Profil (bloki ``merge:`` i ``gates:``).
        overlay_text: Treść ``.ai/project.md`` (przestarzała sekcja bramek).
        fallback: Bramki wyprowadzone z overlayu i CI na pusty ``gates:``.
        host: ``local`` albo ``vps``; domyślnie host bieżący.

    Returns:
        dict: ``checks``, ``skipped`` (reguły innego hosta z ``reason``), ``gates_source``, ``warnings``,
            ``protected`` (pliki), ``protected_mode``, ``required_reviews`` (``review-security`` przy trybie
            ``review``), ``auto_merge``, ``auto_merge_reason``.

    Raises:
        ValueError: Błędny blok ``merge:`` albo ``gates:`` Profilu.
    """
    profile = profile or {}
    globs_protected, mode = merge_policy(profile)
    rules, source, warnings = gate_rules(profile, overlay_text, list(fallback))
    host = host or get_host_profile()
    checks: list[dict[str, Any]] = []
    other_host: list[dict[str, Any]] = []
    for globs, command, only_host in rules:
        hits = [path for path in files if any(glob_match(glob, path) for glob in globs)]
        entry = {"globs": globs, "command": command, "files": hits}
        target = checks
        if only_host not in (None, host):
            target = other_host
            reason = f"tylko host {only_host}" + (", weryfikuje CI" if host == VPS_PROFILE else "")
            entry |= {"host": only_host, "reason": reason}
        if hits and all(item["command"] != command for item in target):
            target.append(entry)
    running = {check["command"] for check in checks}
    # Zmiana samego Profilu (np. zdjęcie ochrony w tym samym PR) jest zawsze chroniona.
    protected = sorted(
        {path for path in files for glob in (*globs_protected, Path(PROFILE_REL_PATH).as_posix()) if glob_match(glob, path)}
    )
    human = bool(protected) and mode == "human"
    return {
        "base": base,
        "files": files,
        "checks": checks,
        "skipped": [item for item in other_host if item["command"] not in running],
        "gates_source": source,
        "warnings": warnings,
        "protected": protected,
        "protected_mode": mode,
        "required_reviews": [PROTECTED_REVIEW] if protected and mode == "review" else [],
        "auto_merge": not human,
        "auto_merge_reason": "ścieżki chronione (merge.protected_mode: human): " + ", ".join(protected) if human else None,
    }


def _cloud_log(ctx: Path, number: int) -> Path:
    """Log ``kit-ai cloud run`` ticketu: zapisuje go sesja ticketu, czyta bramka merge."""
    return ctx / f"cloud-{number}.log"


def _head_sha(workspace: Path) -> str:
    """Pełny SHA ``HEAD``; błąd gita → ``ValueError`` (bramka nie przepuszcza merge)."""
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=workspace, capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise ValueError(f"git rev-parse HEAD: {proc.stderr.strip() or f'kod {proc.returncode}'}")
    return proc.stdout.strip()


def _cloud_problem(log: Path, sha: str, count: int) -> str | None:
    """Powód, dla którego sprawdzenie w chmurze nie przepuszcza merge commita ``sha``, albo ``None``.

    Args:
        log: Log ``kit-ai cloud run`` ticketu.
        sha: Commit, który ma wejść.
        count: Liczba poleceń ticketu.

    Returns:
        str | None: „w toku”, gdy nie ma logu, linii ``EXIT=`` albo log dotyczy innego commita;
            „nieudane”, gdy przebieg skończył się bez zielonego wyniku; ``None`` przy zielonym.
    """
    try:
        lines = [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    except OSError:
        lines = []
    # Pierwsza taka linia to nagłówek `kit-ai cloud run`; dalsze mogą pochodzić z wyjścia poleceń.
    checked = next((match[1] for line in lines if (match := re.match(r"Commit:? ([0-9a-f]{40})\b", line))), sha)
    if not lines or not re.fullmatch(r"EXIT=\d+", lines[-1]) or checked != sha:
        return (
            f"sprawdzenie w chmurze w toku dla {sha[:7]}: czekaj na hand-back sesji ticketu, "
            "a gdy już oddała `pr`, zleć jej ponowienie (§10)"
        )
    if lines[-1] == "EXIT=0" and f"Commit {sha}: {count}/{count} poleceń przeszło" in lines:
        return None
    return f"sprawdzenie w chmurze nieudane dla {sha[:7]} ({lines[-1]})"


def gates_for(
    workspace: Path,
    base: str | None = None,
    *,
    ctx: Path | None = None,
    number: int | None = None,
    host: str | None = None,
) -> dict[str, Any]:
    """Bramki dla bieżącego diffu repo z Profilu (``merge:``, ``gates:``).

    Args:
        workspace: Worktree ticketu albo repo.
        base: Gałąź bazowa; domyślnie reguła bazy kita.
        ctx: Katalog nocy; z ``number`` zapisuje ``protected`` ticketu i sprawdza wykonane review.
        number: Ticket nocy.
        host: ``local`` albo ``vps``; domyślnie host bieżący.

    Returns:
        dict: Wynik ``evaluate_gates``; z nocą także ``head_sha`` (sprawdzony commit, jedyny do merge)
            i ``auto_merge: false``, dopóki ``required_reviews``
            nie ma w ``reviewed`` ticketu (``kit-ai run brief --role review``) albo, przy ``cloud_check``
            ticketu, ``<ctx>/cloud-<N>.log`` nie ma zielonego wyniku dla ``head_sha`` (#873).

    Raises:
        ValueError: Nieczytelny Profil, błędny blok, błąd gita albo ticket spoza nocy.
    """
    workspace = workspace.resolve()
    try:
        overlay_text = (workspace / ".ai" / "project.md").read_text(encoding="utf-8")
    except OSError:
        overlay_text = ""
    base = base or base_branch(workspace, overlay_text)[0]
    profile, text = _load_profile(workspace)
    if text.strip() and not profile:
        raise ValueError(f"{PROFILE_REL_PATH}: nieczytelny YAML — bramka nie przepuszcza merge")
    result = evaluate_gates(
        changed_files(workspace, base),
        base,
        profile=profile,
        overlay_text=overlay_text,
        fallback=derived_gates(workspace, overlay_text),
        host=host,
    )
    if ctx is None or number is None:
        return result
    state = read_state(ctx)
    ticket = state["tickets"].get(str(number))
    if ticket is None:
        raise ValueError(f"ticket #{number} nie należy do tej nocy")
    # Merge bierze ten commit (`--match-head-commit`): nowszy head PR nie wejdzie bez bramek.
    result["head_sha"] = _head_sha(workspace)
    if result["protected"]:
        ticket["protected"] = ", ".join(result["protected"])
        write_state(ctx, state)
    missing = [name for name in result["required_reviews"] if name not in (ticket.get("reviewed") or [])]
    reasons = ["brak review: " + ", ".join(missing)] if missing else []
    if commands := ticket.get("cloud_check"):
        if problem := _cloud_problem(_cloud_log(ctx, number), result["head_sha"], len(commands)):
            reasons.append(problem)
    if reasons and result["auto_merge"]:
        result["auto_merge"] = False
        result["auto_merge_reason"] = "; ".join(reasons)
    return result


def condense_gate_output(text: str, *, ok: bool) -> str:
    """Skróć wyjście bramki dla agenta; przy błędzie nie ucina żadnego komunikatu.

    Args:
        text: Połączone stdout i stderr komendy.
        ok: Czy komenda zwróciła 0.

    Returns:
        str: Zielona: ostatnie ``GREEN_TAIL`` niepustych linii. Czerwona: całość bez linii postępu
            i testów, które przeszły.
    """
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if ok:
        return "\n".join(lines[-GREEN_TAIL:])
    return "\n".join(line for line in lines if not PASS_NOISE.search(line))


def _run_condensed(command: str, workspace: Path, out: Callable[[str], None]) -> int:
    """Uruchom komendę bez zmian, z wyjściem do pliku; wypisz skrót, a przy błędzie ścieżkę całości."""
    # Plik zamiast potoku: proces w tle z odziedziczonym stdout nie zawiesza bramki.
    fd, name = tempfile.mkstemp(prefix="kit-ai-gate-", suffix=".log")
    log = Path(name)
    with os.fdopen(fd, "wb") as stream:
        proc = subprocess.run(
            command, cwd=workspace, shell=True, check=False, stdout=stream, stderr=subprocess.STDOUT
        )
    raw = log.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        # Windows: Python pisze do pliku w stronie kodowej systemu, nie w UTF-8.
        text = raw.decode(locale.getpreferredencoding(False), errors="replace")
    ok = proc.returncode == 0
    if summary := condense_gate_output(text, ok=ok):
        out(summary)
    if ok:
        with contextlib.suppress(OSError):
            log.unlink()
    else:
        out(f"Pełne wyjście: {log}")
    return proc.returncode


def run_gates(workspace: Path, result: dict[str, Any], *, out: Callable[[str], None] = print) -> int:
    """Uruchom dopasowane komendy po kolei; kod 1 przy pierwszym błędzie.

    Z ``rtk`` w PATH (host, który skraca wyjście komend) wyjście bramki jest skrócone (#786).
    Komenda nie idzie przez ``rtk test`` ani ``rtk pytest``: gubią nazwy testów, a na Windows
    psują cudzysłowy, więc skrót robi kit.
    """
    condense = shutil.which("rtk") is not None
    for check in result["checks"]:
        command = check["command"]
        out(f"$ {command}")
        if condense:
            code = _run_condensed(command, workspace, out)
        else:
            code = subprocess.run(command, cwd=workspace, shell=True, check=False).returncode
        if code != 0:
            out(f"BRAMKA CZERWONA (kod {code}): {command}")
            return 1
    summary = "Bramki zielone" if result["checks"] else "Brak bramek dla zmienionych ścieżek"
    skipped = [f"`{item['command']}` ({item['reason']})" for item in result.get("skipped") or []]
    out(summary + (f"; pominięte: {', '.join(skipped)}." if skipped else "."))
    return 0


def render_gates(result: dict[str, Any]) -> str:
    """Bramki w markdownie dla człowieka i agenta."""
    lines = [f"Baza: `{result['base']}` · zmienione pliki: {len(result['files'])}"]
    lines += [f"Ostrzeżenie: {warning}" for warning in result.get("warnings") or []]
    if result["checks"]:
        lines += [f"- `{check['command']}` ← {', '.join(check['files'][:5])}" for check in result["checks"]]
    elif not result.get("skipped"):
        lines.append("- brak bramek po ścieżkach dla tego diffu")
    lines += [f"- pominięte: `{item['command']}` — {item['reason']}" for item in result.get("skipped") or []]
    if result.get("protected"):
        lines.append(f"Ścieżki chronione ({result['protected_mode']}): {', '.join(result['protected'][:5])}")
    if not result["auto_merge"]:
        human = " (ready-for-human)" if result.get("protected_mode") == "human" else ""
        lines.append(f"Auto-merge: NIE — {result['auto_merge_reason']}{human}")
    elif result.get("required_reviews"):
        reviews = ", ".join(result["required_reviews"])
        lines.append(f"Auto-merge: tak, po {reviews} ({PROTECTED_REVIEW_TIER}, bez wpisu heavy) i Spec bez `niespełnione`")
    else:
        lines.append("Auto-merge: tak")
    if result.get("head_sha"):
        lines.append(f"Merge tylko tego commita: `--match-head-commit {result['head_sha']}`")
    return "\n".join(lines)
