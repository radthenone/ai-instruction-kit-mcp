"""``kit-ai retro report`` — agregacja znalezisk z wielu repo i progi propozycji (#373, część (c) #338).

Czyta zapisy ``kit-ai retro scan`` w ``<cache>/<repo>/<sesja>.jsonl``. Raport niczego nie zapisuje
i niczego nie zakłada: pokazuje propozycje, które człowiek musi zaakceptować.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from guides.command_selection import has_command
from guides.manifest import find_kit_root

# Próg propozycji z #338 (część (c)): znalezisko w co najmniej tylu sesjach albo tylu repo.
REPORT_SESSION_THRESHOLD = 3
REPORT_REPO_THRESHOLD = 2
# Dedup po markerze z ADR-0015, ADR-0017 i #706: fingerprint w body issue jako ukryty komentarz HTML.
# Otwarte issue i etykieta ``wontfix`` wyciszają zawsze; zwykłe zamknięte — tylko sygnały sprzed zamknięcia.
_MARKER = re.compile(r"<!--\s*retro-fingerprint:\s*([0-9a-f]{16})\s*-->")
# Pola itemu z ``gh api``: stan, etykiety, czas zamknięcia i body (marker jest w body).
_ISSUES_JQ = ".[] | {state, closed_at, labels: [(.labels // [])[].name], body}"

GhRun = Callable[[list[str], Path], str]


@dataclass(frozen=True)
class IssueMarker:
    """Marker z jednego issue: stan i etykiety rozstrzygają, czy fingerprint jest wyciszony (#706)."""

    fingerprint: str
    state: str
    labels: frozenset[str] = frozenset()
    closed_at: str | None = None


@dataclass
class Group:
    """Znalezisko z wielu repo: wszystkie zapisy o tym samym fingerprincie (termin „Znalezisko”)."""

    fingerprint: str
    kind: str
    evidence: str
    guard: str | None = None
    tool: str | None = None
    sessions: set[tuple[str, str]] = field(default_factory=set)
    repos: set[str] = field(default_factory=set)
    replays: set[str] = field(default_factory=set)
    kit_shas: set[str] = field(default_factory=set)
    scanned_ats: set[str] = field(default_factory=set)
    count: int = 0


def read_findings(cache_root: Path) -> list[tuple[str, dict]]:
    """Rekordy ``finding`` jako pary (repo, rekord).

    Do rekordu dopisujemy ``_scanned_at`` z rekordu ``session`` tego samego pliku (``scanned_at`` skanu);
    bez niego wiek sygnału jest nieznany. Uszkodzone linie i obce typy są pomijane.
    """
    found: list[tuple[str, dict]] = []
    for path in sorted(cache_root.glob("*/*.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        scanned_at: str | None = None
        records: list[dict] = []
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if not isinstance(record, dict):
                continue
            if record.get("type") == "session" and isinstance(record.get("scanned_at"), str):
                scanned_at = record["scanned_at"]
            elif record.get("type") == "finding":
                records.append(record)
        for record in records:
            if scanned_at is not None:
                record["_scanned_at"] = scanned_at
            found.append((path.parent.name, record))
    return found


def group_findings(findings: list[tuple[str, dict]]) -> list[Group]:
    """Grupuje zapisy po fingerprincie; każda sesja liczy się raz na znalezisko."""
    groups: dict[str, Group] = {}
    for repo, record in findings:
        fingerprint = record.get("fingerprint")
        kind = record.get("kind")
        if not isinstance(fingerprint, str) or not isinstance(kind, str):
            continue
        group = groups.get(fingerprint)
        if group is None:
            guard, tool = record.get("guard"), record.get("tool")
            group = Group(
                fingerprint=fingerprint,
                kind=kind,
                evidence=str(record.get("evidence", "")),
                guard=guard if isinstance(guard, str) else None,
                tool=tool if isinstance(tool, str) else None,
            )
            groups[fingerprint] = group
        group.sessions.add((repo, str(record.get("session", ""))))
        group.repos.add(repo)
        group.replays.add(str(record.get("replay", "n/a")))
        group.kit_shas.add(str(record.get("kit_sha", "unknown")))
        scanned_at = record.get("_scanned_at")
        if isinstance(scanned_at, str):
            group.scanned_ats.add(scanned_at)
        count = record.get("count")
        group.count += count if isinstance(count, int) else 1
    return sorted(groups.values(), key=lambda group: (group.kind, group.fingerprint))


def is_candidate(group: Group) -> bool:
    """Próg z #338: co najmniej 3 sesje albo co najmniej 2 repo."""
    return len(group.sessions) >= REPORT_SESSION_THRESHOLD or len(group.repos) >= REPORT_REPO_THRESHOLD


def _run_gh(argv: list[str], cwd: Path) -> str:
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, cwd=str(cwd)
        )
    except OSError as exc:
        raise ValueError(f"dedup z issue wymaga gh, a nie udało się go uruchomić: {exc}") from exc
    if proc.returncode != 0:
        raise ValueError(f"gh nie powiódł się: {proc.stderr.strip() or proc.returncode}")
    return proc.stdout


def parse_issue_markers(output: str) -> set[str]:
    """Fingerprinty z markerów w dowolnym tekście (body issue).

    Args:
        output: Tekst ze wszystkich stron listy issue.

    Returns:
        Zbiór fingerprintów z pełnych markerów; tekst bez markera nic nie wnosi.
    """
    return set(_MARKER.findall(output))


def parse_issues(output: str) -> list[IssueMarker]:
    """Markery ze stanem i etykietami z wyjścia ``gh api --jq`` (obiekt JSON na issue).

    Args:
        output: Sklejone strony listy issue ``state=all``.

    Returns:
        Jeden :class:`IssueMarker` na marker w body; strony bez JSON nie wnoszą nic.
    """
    markers: list[IssueMarker] = []
    decoder = json.JSONDecoder()
    rest = output.strip()
    while rest:
        try:
            page, end = decoder.raw_decode(rest)
        except ValueError:
            break
        rest = rest[end:].strip()
        items = page if isinstance(page, list) else [page] if isinstance(page, dict) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            body = item.get("body")
            if not isinstance(body, str):
                continue
            labels = item.get("labels")
            names = frozenset(
                label["name"] if isinstance(label, dict) else label
                for label in labels or []
                if isinstance(label, (dict, str))
            )
            names = frozenset(name for name in names if isinstance(name, str))
            closed_at = item.get("closed_at")
            for fingerprint in _MARKER.findall(body):
                markers.append(
                    IssueMarker(
                        fingerprint=fingerprint,
                        state=str(item.get("state", "")),
                        labels=names,
                        closed_at=closed_at if isinstance(closed_at, str) else None,
                    )
                )
    return markers


def issue_markers(workspace: Path, *, gh_run: GhRun | None = None) -> list[IssueMarker]:
    """Markery z body issue repo w ``workspace``, we wszystkich stanach i stronach (ADR-0017, #706).

    Args:
        workspace: Klon repo, z którego ``gh`` bierze ``{owner}/{repo}``.
        gh_run: Uruchamianie ``gh`` (w testach podmiana); domyślnie podproces.

    Returns:
        Markery ze stanem, etykietami i czasem zamknięcia każdego issue z markerem.
    """
    argv = [
        "gh", "api", "--paginate",
        "repos/{owner}/{repo}/issues?state=all&per_page=100",
        "--jq", _ISSUES_JQ,
    ]
    return parse_issues((gh_run or _run_gh)(argv, workspace))


def _parse_ts(value: str | None) -> datetime | None:
    """Znacznik ISO (``Z`` albo offset) jako aware ``datetime``; None, gdy się nie da."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def is_silenced(group: Group, markers: list[IssueMarker]) -> bool:
    """Czy issue z markerem wycisza to znalezisko (#706).

    Args:
        group: Znalezisko z czasami skanów (``scanned_ats``) i wersjami kita.
        markers: Markery ze wszystkich issue repo.

    Returns:
        ``True`` dla otwartego issue i dla etykiety ``wontfix`` zawsze; dla zwykłego zamkniętego
        issue tylko, gdy wszystkie sygnały są sprzed ``closed_at``. Brak znanego czasu sygnałów
        liczy się jak „sprzed zamknięcia” (bez fałszywych regresji ze starego cache, ADR-0017).
    """
    stamps = {stamp for stamp in (_parse_ts(value) for value in group.scanned_ats) if stamp is not None}
    for marker in markers:
        if marker.fingerprint != group.fingerprint:
            continue
        if "wontfix" in marker.labels or marker.state == "open":
            return True
        if marker.state == "closed":
            closed = _parse_ts(marker.closed_at)
            if closed is None or not stamps or all(stamp <= closed for stamp in stamps):
                return True
    return False


def _proposal_lines(group: Group) -> list[str]:
    lines = [f"Propozycja {group.kind} · fingerprint {group.fingerprint}"]
    lines.append(
        f"  sesje: {len(group.sessions)} · repo: {', '.join(sorted(group.repos))} · "
        f"wystąpienia: {group.count} · replay: {', '.join(sorted(group.replays))} · "
        f"kit: {', '.join(sorted(group.kit_shas))}"
    )
    if group.guard or group.tool:
        lines.append(f"  guard: {group.guard or '-'} · narzędzie: {group.tool or '-'}")
    lines.append(f"  dowód: {group.evidence}")
    lines.append(f"  marker do karty: <!-- retro-fingerprint: {group.fingerprint} -->")
    return lines


def report_command(
    workspace: Path,
    *,
    cache_root: Path,
    gh_run: GhRun | None = None,
    kit_root: Path | None = None,
) -> str:
    """Tekst ``kit-ai retro report``: propozycje ponad progami, bez znalezisk z issue z markerem."""
    findings = read_findings(cache_root)
    if not findings:
        return f"retro report: brak znalezisk w {cache_root}"
    groups = group_findings(findings)
    candidates = [group for group in groups if is_candidate(group)]
    # gh pytamy tylko przy kandydatach; bez dedupu nie pokazujemy propozycji (fail-closed).
    markers = issue_markers(workspace, gh_run=gh_run) if candidates else []
    proposals = [group for group in candidates if not is_silenced(group, markers)]
    skipped = len(candidates) - len(proposals)
    repos = {repo for repo, _ in findings}
    lines = [
        f"retro report: repo {len(repos)} · znaleziska {len(groups)} · powyżej progów {len(candidates)} · "
        f"pominięte (issue z markerem): {skipped} · propozycje {len(proposals)}"
    ]
    if not proposals:
        lines.append("Brak propozycji do zaakceptowania (progi: sesje ≥3 albo repo ≥2).")
    for group in proposals:
        lines += _proposal_lines(group)
    if proposals:
        resolved_kit_root = kit_root
        if resolved_kit_root is None:
            try:
                resolved_kit_root = find_kit_root()
            except FileNotFoundError:
                resolved_kit_root = None
        project_route = (
            "/kit-ai:kit-project-edit"
            if has_command(workspace, resolved_kit_root, "kit-project-edit")
            else "ręczna edycja"
        )
        lines.append(
            "Karty zakłada człowiek po akceptacji: /kit-ai:create-task (zmiana kitu) albo "
            f"{project_route} (zmiana w projekcie). Raport niczego nie zakłada."
        )
    return "\n".join(lines)
