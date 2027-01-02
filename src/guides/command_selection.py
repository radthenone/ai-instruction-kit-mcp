"""Wybór komend i skilli kita z klucza ``commands:`` Profilu (#866) i domen (#868).

Brak klucza albo ``all`` instaluje wszystko (poza skillami wymagającymi niewłączonej
domeny z ``domain_skills`` w ``manifest.yaml``). Lista zawiera nazwy grup
(``command_groups`` w ``manifest.yaml``) i pojedynczych komend albo skilli; skille
aktywnej domeny z ``domain_skills`` są do niej dołączane automatycznie. Moduł działa
bez PyYAML, bo woła go bootstrap na systemowym Pythonie.

Użycie (z ``scripts/bootstrap-project.sh``)::

    python -m guides.command_selection names KIT_ROOT PROFIL
    python -m guides.command_selection domain-all KIT_ROOT
    python -m guides.command_selection domain-blocked KIT_ROOT PROFIL
    python -m guides.command_selection has-deselected KIT_ROOT PROFIL REPO
    python -m guides.command_selection unverified-domain-files KIT_ROOT REPO [WZORZEC]
    python -m guides.command_selection prune KIT_ROOT PROFIL REPO WZORZEC
    python -m guides.command_selection installed KIT_ROOT PROFIL KLIENCI
    python -m guides.command_selection filter KIT_ROOT PROFIL PLIK KLIENCI
"""

from __future__ import annotations

import contextlib
import difflib
import json
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from guides.bootstrap import detect_profile_tiers
from guides.clients import expand_clients, parse_clients
from guides.kit_copies import STAMP_REL, copy_hash

GROUPS_SECTION = "command_groups"
DOMAIN_SKILLS_SECTION = "domain_skills"
DOMAIN_SKILL_MARKER = "<!-- instruction-kit:managed domain-skill -->"
# Agenci review kita z ``guides.issue_run.DEFAULT_SIZES`` (tamten moduł wymaga PyYAML);
# zgodność pilnuje tests/test_command_selection.py.
ISSUE_RUN_REVIEWERS = ("review-bugbot", "review-edge")
# Komenda → komendy, bez których jej procedura się zatrzyma.
REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "issue-run": ("issue-run-ticket", *ISSUE_RUN_REVIEWERS),
    "wave-run": ("issue-run", "issue-run-ticket", *ISSUE_RUN_REVIEWERS),
    "night-run": ("issue-run",),
    "thread-pause": ("thread-resume",),
    "create-prompt": ("issue-run",),
    "design-audit": ("design-files",),
}
# Klienci, którym headless zleca pracę (jak HEADLESS_EXECUTORS w bootstrapie); potrzebnych jest dwóch.
HEADLESS_EXECUTORS = frozenset({"claude", "opencode", "antigravity"})
DOCTOR_CHECK_COMMAND = "/kit-ai:kit-check"
DOCTOR_FIX_COMMAND = '/kit-ai:kit-project-edit "napraw zgłoszenia doctora"'
# Gdy `kit-check` i `kit-project-edit` nie są zainstalowane.
DOCTOR_MANUAL_FIX = "popraw wskazane pliki ręcznie i uruchom `kit-ai reload`"
OPENCODE_LOOP_COMMANDS = frozenset({"goal", "loop"})
OPENCODE_LOOP_PLUGIN = ".opencode/plugins/kit-loop.js"

_GROUP_LINE = re.compile(r"^  ([A-Za-z0-9_-]+): \[([^\]]*)\]\s*(?:#.*)?$")
_FILE_SURFACES = (
    ".claude/agents/{name}.md",
    ".agents/workflows/{name}.md",
    ".opencode/commands/kit-ai/{name}.md",
    # Ścieżki ze starszych wersji kita.
    ".claude/commands/{name}.md",
    ".opencode/command/{name}.md",
    ".codex/agents/{name}.toml",
)
_DIR_SURFACES = (
    ".claude/skills/kit-ai/skills/{name}",
    ".claude/skills/{name}",
    ".codex/skills/{name}",
    ".agents/skills/{name}",
)


class SelectionError(ValueError):
    """Niepoprawna wartość ``commands:``, ``domains:`` albo brak pliku ``extends:``."""


def _split(value: str) -> list[str]:
    """Podziel listę po przecinkach i zdejmij cudzysłowy."""
    return [name for part in value.split(",") if (name := part.strip().strip("\"'").strip())]


def _strip_comment(line: str) -> str:
    """Usuń komentarz YAML (``#`` na początku albo po białym znaku)."""
    return re.sub(r"(^|\s)#.*$", "", line).rstrip()


def _read_manifest_lists(kit_root: Path, section: str) -> dict[str, tuple[str, ...]]:
    """
    Wczytaj mapę ``klucz: [a, b]`` z sekcji ``manifest.yaml`` bez PyYAML.

    Args:
        kit_root: Root kita.
        section: Nazwa sekcji najwyższego poziomu.

    Returns:
        dict[str, tuple[str, ...]]: Klucz → krotka wartości.
    """
    mapping: dict[str, tuple[str, ...]] = {}
    inside = False
    for line in (kit_root / "manifest.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{section}:"):
            inside = True
        elif inside and line and not line.startswith((" ", "#")):
            break
        elif inside and (match := _GROUP_LINE.match(line)):
            mapping[match.group(1)] = tuple(_split(match.group(2)))
    return mapping


def read_groups(kit_root: Path) -> dict[str, tuple[str, ...]]:
    """
    Wczytaj grupy komend z ``manifest.yaml`` bez PyYAML (jedna grupa = jedna linia).

    Args:
        kit_root: Root kita.

    Returns:
        dict[str, tuple[str, ...]]: Grupa → nazwy komend.
    """
    return _read_manifest_lists(kit_root, GROUPS_SECTION)


def read_domain_skills(kit_root: Path) -> dict[str, tuple[str, ...]]:
    """
    Wczytaj mapę domena → skille z sekcji ``domain_skills`` w ``manifest.yaml`` bez PyYAML.

    Args:
        kit_root: Root kita.

    Returns:
        dict[str, tuple[str, ...]]: Domena → nazwy skilli.
    """
    return _read_manifest_lists(kit_root, DOMAIN_SKILLS_SECTION)


def skill_domains(kit_root: Path) -> dict[str, set[str]]:
    """
    Odwrócona mapa ``domain_skills``: skill → zbiór domen, które go włączają.

    Args:
        kit_root: Root kita.

    Returns:
        dict[str, set[str]]: Nazwa skilla → wymagane domeny (wystarczy jedna).
    """
    inverted: dict[str, set[str]] = {}
    for domain, skills in read_domain_skills(kit_root).items():
        for skill in skills:
            inverted.setdefault(skill, set()).add(domain)
    return inverted


def known_commands(kit_root: Path) -> set[str]:
    """Nazwy wszystkich komend i skilli w szablonach kita."""
    templates = kit_root / "templates"
    return (
        {path.stem for path in (templates / "shared" / "agents").glob("*.md")}
        | {path.parent.name for path in (templates / "shared" / "skills").glob("*/SKILL.md")}
        | {path.stem for path in (templates / "opencode" / "commands" / "kit-ai").glob("*.md")}
    )


def _parse_list(
    profile_text: str, key: str, *, allow_all: bool = True, allow_empty: bool = False
) -> list[str] | None:
    """
    Odczytaj listę spod klucza Profilu: ``a, b``, ``[a, b]`` albo lista ``- a``.

    Args:
        profile_text: Treść ``.ai/project.profile.yaml``.
        key: Klucz najwyższego poziomu.
        allow_all: Czy ``all`` oznacza „wszystkie” (``None``).
        allow_empty: Czy ``key: []`` oznacza pustą listę (``[]``) zamiast błędu.

    Returns:
        list[str] | None: Nazwy; ``None`` = brak klucza, pusty klucz albo ``all``.

    Raises:
        SelectionError: Pusta lista (gdy ``allow_empty=False``), niedomknięty nawias albo nie-lista.
    """
    lines = [_strip_comment(line) for line in profile_text.lstrip("\ufeff").splitlines()]
    start = next((i for i, line in enumerate(lines) if re.match(rf"{key}\s*:(\s|$)", line)), None)
    if start is None:
        return None
    value = lines[start].partition(":")[2].strip()
    if value.startswith("["):
        rest = iter(lines[start + 1 :])
        while "]" not in value:
            following = next(rest, None)
            if following is None or re.match(r"[\w-]+\s*:", following):
                raise SelectionError(f"{key}: niedomknięty nawias `[`")
            value += " " + following.strip()
        inner, _, tail = value[1:].partition("]")
        if tail.strip():
            raise SelectionError(f"{key}: nieoczekiwany tekst po `]`: {tail.strip()}")
        names = _split(inner)
    elif value:
        names = _split(value)
    else:
        names = []
        for line in lines[start + 1 :]:
            if not line.strip():
                continue
            item = re.match(r"\s*-\s+(.+)$", line)
            if item:
                names.extend(_split(item.group(1)))
            elif line[0].isspace():
                raise SelectionError(f"{key}: oczekiwano listy nazw, jest `{line.strip()}`")
            else:
                break
        if not names:
            return None
    if not names:
        if allow_empty:
            return []
        hint = " albo wpisz `all`, żeby mieć wszystkie" if allow_all else ""
        raise SelectionError(f"{key}: pusta lista; usuń klucz{hint}")
    if "all" in names:
        if allow_all:
            return None
        raise SelectionError(f"{key}: wartość `all` nie jest obsługiwana; wpisz nazwy albo usuń klucz")
    return names


def _parse_extends(profile_text: str) -> str | None:
    """Wartość skalarnego klucza ``extends:`` z tekstu Profilu bez PyYAML."""
    for raw in profile_text.lstrip("\ufeff").splitlines():
        line = _strip_comment(raw)
        if re.match(r"extends\s*:", line):
            value = line.partition(":")[2].strip().strip("\"'").strip()
            return value or None
    return None


def parse_domains(profile_text: str) -> set[str]:
    """
    Zbiór domen z klucza ``domains:`` Profilu bez PyYAML.

    Args:
        profile_text: Treść ``.ai/project.profile.yaml``.

    Returns:
        set[str]: Nazwy domen (małe litery); pusty zbiór przy braku, pustym kluczu lub ``[]``.

    Raises:
        SelectionError: Niepoprawna składnia ``domains:``.
    """
    names = _parse_list(profile_text, "domains", allow_all=False, allow_empty=True)
    return {name.lower() for name in names or () if name.lower() != "none"}


def effective_domains(
    profile_text: str,
    kit_root: Path,
    *,
    profile_path: Path | None = None,
    visited: set[Path] | None = None,
) -> set[str]:
    """
    Efektywne domeny Profilu z uwzględnieniem łańcucha ``extends:`` (jak w ``resolver.py``).

    Args:
        profile_text: Treść bieżącego Profilu.
        kit_root: Root kita (baza dla względnych ścieżek ``extends:``).
        profile_path: Ścieżka bieżącego Profilu (do ochrony przed cyklem).
        visited: Zbiór odwiedzonych plików w łańcuchu ``extends:``.

    Returns:
        set[str]: Unia domen (małe litery) z całego łańcucha ``extends:``.

    Raises:
        SelectionError: Niepoprawna składnia ``domains:``, cykliczne albo brakujące ``extends:``.
    """
    seen = set(visited or ())
    if profile_path is not None:
        resolved_self = profile_path.resolve()
        if resolved_self in seen:
            raise SelectionError(f"domains: cykliczne extends w profilu: {resolved_self}")
        seen.add(resolved_self)
    own = parse_domains(profile_text)
    extends = _parse_extends(profile_text)
    if not extends:
        return own
    base_path = Path(extends)
    if not base_path.is_absolute():
        base_path = kit_root / base_path
    base_path = base_path.resolve()
    if base_path in seen:
        raise SelectionError(f"domains: cykliczne extends w profilu: {base_path}")
    if not base_path.is_file():
        raise SelectionError(f"extends: nie znaleziono pliku profilu bazowego: {base_path}")
    base_text = base_path.read_text(encoding="utf-8")
    return effective_domains(base_text, kit_root, profile_path=base_path, visited=seen) | own


def allowed_domain_skills(
    profile_text: str, kit_root: Path, *, profile_path: Path | None = None
) -> set[str]:
    """
    Skille z ``domain_skills`` w manifeście włączone przez aktywne domeny w Profilu.

    Args:
        profile_text: Treść ``.ai/project.profile.yaml``.
        kit_root: Root kita.
        profile_path: Opcjonalna ścieżka Profilu (dla ``extends:``).

    Returns:
        set[str]: Nazwy skilli dołączanych automatycznie dla aktywnych domen.
    """
    active = effective_domains(profile_text, kit_root, profile_path=profile_path)
    return {
        skill
        for skill, required in skill_domains(kit_root).items()
        if active & {domain.lower() for domain in required}
    }


def blocked_domain_skills(
    profile_text: str, kit_root: Path, *, profile_path: Path | None = None
) -> set[str]:
    """
    Skille z ``domain_skills`` w manifeście, których domeny nie ma w Profilu.

    Args:
        profile_text: Treść ``.ai/project.profile.yaml``.
        kit_root: Root kita.
        profile_path: Opcjonalna ścieżka Profilu (dla ``extends:``).

    Returns:
        set[str]: Nazwy skilli do pominięcia i sprzątnięcia.
    """
    active = effective_domains(profile_text, kit_root, profile_path=profile_path)
    return {
        skill
        for skill, required in skill_domains(kit_root).items()
        if not (active & {domain.lower() for domain in required})
    }


def _domain_reason(required: Iterable[str]) -> str:
    """Czytelny powód braku domeny w Profilu."""
    listed = ", ".join(f"`{domain}`" for domain in sorted(required))
    return f"brak domeny {listed} w Profilu"


def parse_commands(profile_text: str) -> list[str] | None:
    """``commands:`` z tekstu Profilu; ``None`` = wszystkie. Błędy jak w :func:`_parse_list`."""
    return _parse_list(profile_text, "commands")


def expand_commands(names: Iterable[str], kit_root: Path) -> set[str]:
    """
    Rozwiń grupy i sprawdź nazwy oraz zależności między komendami.

    Args:
        names: Nazwy grup, komend i skilli.
        kit_root: Root kita.

    Returns:
        set[str]: Nazwy komend i skilli do zainstalowania.

    Raises:
        SelectionError: Nieznana nazwa albo niepełny zestaw ``issue-run``.
    """
    groups = read_groups(kit_root)
    known = known_commands(kit_root)
    selected: set[str] = set()
    for name in names:
        if name in groups:
            selected.update(groups[name])
        elif name in known:
            selected.add(name)
        else:
            close = difflib.get_close_matches(name, sorted(known | groups.keys()), n=1)
            hint = f" Czy chodziło o `{close[0]}`?" if close else ""
            raise SelectionError(
                f"commands: nieznana nazwa `{name}`.{hint} Grupy: {', '.join(groups)}; "
                "poza grupami podaj nazwę komendy albo skilla kita."
            )
    for command, needed in REQUIREMENTS.items():
        missing = [name for name in needed if name not in selected]
        if command in selected and missing:
            raise SelectionError(
                f"commands: `{command}` wymaga też: {', '.join(missing)}. "
                f"Dopisz je do listy albo usuń `{command}`."
            )
    return selected


def selected_commands(
    profile_text: str, kit_root: Path, *, profile_path: Path | None = None
) -> set[str] | None:
    """Komendy wybrane w Profilu + skille aktywnych domen; ``None`` = wszystkie."""
    names = parse_commands(profile_text)
    if names is None:
        return None
    return expand_commands(names, kit_root) | allowed_domain_skills(
        profile_text, kit_root, profile_path=profile_path
    )


def _frontmatter(path: Path) -> dict[str, str]:
    """Proste pola ``klucz: wartość`` z frontmattera; brak pliku → pusty słownik."""
    if not path.is_file():
        return {}
    head = path.read_text(encoding="utf-8").split("\n---", 1)[0]
    return {key: value.strip() for key, _, value in (line.partition(":") for line in head.splitlines()[1:])}


def skipped_commands(
    names: Iterable[str],
    profile_text: str,
    kit_root: Path,
    clients: str | None = None,
    *,
    profile_path: Path | None = None,
) -> dict[str, str]:
    """
    Wybrane komendy, których bootstrap i tak nie zainstaluje, z powodem.

    Te same warunki co ``guides.bootstrap.stage_shared_agents`` i instalatory klientów;
    zgodność pilnuje tests/test_bootstrap_commands.py.

    Args:
        names: Wybrane komendy.
        profile_text: Treść Profilu (Tiery, domeny, zapasowo ``clients:``).
        kit_root: Root kita.
        clients: Wartość ``--clients``; ``None`` = z Profilu.
        profile_path: Opcjonalna ścieżka Profilu (dla ``extends:``).

    Returns:
        dict[str, str]: Komenda → powód pominięcia.
    """
    if clients is None:
        clients = ",".join(_parse_list(profile_text, "clients") or ["all"])
    active = set(expand_clients(parse_clients(clients)))
    tiers = set(detect_profile_tiers(profile_text))
    domains_by_skill = skill_domains(kit_root)
    blocked = blocked_domain_skills(profile_text, kit_root, profile_path=profile_path)
    skipped: dict[str, str] = {}
    for name in sorted(names):
        meta = _frontmatter(kit_root / "templates" / "shared" / "agents" / f"{name}.md")
        tier, only = meta.get("tier"), meta.get("clients")
        if name in blocked:
            skipped[name] = _domain_reason(domains_by_skill[name]).replace("brak ", "wymaga ", 1)
        elif tier and tier not in tiers:
            keys = "`backend:`" if tier == "backend" else "`web:` albo `mobile:`"
            skipped[name] = f"wymaga ustawionego {keys} w Profilu"
        elif only and not active & {client.strip() for client in only.split(",")}:
            skipped[name] = f"działa tylko u klienta: {only}"
        elif name == "headless" and len(active & HEADLESS_EXECUTORS) < 2:
            skipped[name] = f"wymaga dwóch klientów z: {', '.join(sorted(HEADLESS_EXECUTORS))}"
        elif name in OPENCODE_LOOP_COMMANDS and "opencode" not in active:
            skipped[name] = "działa tylko u klienta: opencode"
    return skipped


def installed_commands(
    profile_text: str,
    kit_root: Path,
    clients: str | None = None,
    *,
    profile_path: Path | None = None,
) -> set[str] | None:
    """Wybrane komendy bez :func:`skipped_commands`; ``None`` = brak wyboru w Profilu."""
    selected = selected_commands(profile_text, kit_root, profile_path=profile_path)
    if selected is None:
        return None
    return selected - skipped_commands(
        selected, profile_text, kit_root, clients, profile_path=profile_path
    ).keys()


def has_command(workspace: Path, kit_root: Path | None, name: str) -> bool:
    """Czy Profil repo ma komendę; bez kita, Profilu albo z błędnym wyborem odpowiedź to tak."""
    if kit_root is None:
        return True
    try:
        profile_path = workspace / ".ai" / "project.profile.yaml"
        text = profile_path.read_text(encoding="utf-8")
        installed = installed_commands(text, kit_root, profile_path=profile_path)
    except (OSError, ValueError):
        return True
    return installed is None or name in installed


def validate_argument(value: str, kit_root: Path) -> str:
    """
    Sprawdź wartość ``--commands`` i zwróć ją w postaci zapisywanej w Profilu.

    Args:
        value: Lista po przecinkach albo ``all``.
        kit_root: Root kita.

    Returns:
        str: Znormalizowana lista albo ``all``.

    Raises:
        SelectionError: Pusta lista, nieznana nazwa albo niepełny zestaw ``issue-run``.
    """
    names = _split(value)
    if not names:
        raise SelectionError("--commands: pusta lista; podaj grupy, komendy albo `all`")
    if "all" in names:
        return "all"
    expand_commands(names, kit_root)
    return ",".join(dict.fromkeys(names))


# ─── Odsyłacze w AGENTS.md ───────────────────────────────

_TOKEN = r"`[^`\n]+`"
_TOKEN_LIST = re.compile(rf"{_TOKEN}(?:(?:, | / | \+ | i/lub ){_TOKEN})*")
_SEPARATOR = re.compile(r"(, | / | \+ | i/lub )(?=`)")
_HOLE = "\0"


def _is_removed(name: str, installed: set[str], known: set[str]) -> bool:
    """Czy nazwa (albo wzorzec ``git-*``) wskazuje wyłącznie niezainstalowane komendy kita."""
    if name.startswith("/") and name[1:] not in OPENCODE_LOOP_COMMANDS:
        # Overlay ma komendy z ukośnikiem; `/goal` i `/loop` to też komendy samego klienta.
        name = name[1:]
    if name.endswith("-*"):
        matching = {item for item in known if item.startswith(name[:-1])}
        return bool(matching) and not matching & installed
    return name in known and name not in installed


def _filter_flow(line: str, installed: set[str], known: set[str]) -> str:
    """Usuń z linii schematu ``a → b → c`` kroki z niezainstalowanymi komendami."""
    steps = []
    for step in line.split(" → "):
        options = [
            option
            for option in step.split(" | ")
            if not any(_is_removed(word, installed, known) for word in re.findall(r"[a-z][a-z-]+", option))
        ]
        if options:
            steps.append(" | ".join(options))
    return " → ".join(steps)


def _filter_line(line: str, installed: set[str], known: set[str]) -> str | None:
    """Usuń z linii odsyłacze do niezainstalowanych komend; ``None`` = cała linia odpada."""

    def prune(match: re.Match[str]) -> str:
        parts = _SEPARATOR.split(match.group(0))
        kept = [
            (parts[i - 1] if i else "", parts[i])
            for i in range(0, len(parts), 2)
            if not _is_removed(parts[i].strip("`").split(" ", 1)[0], installed, known)
        ]
        if not kept:
            return _HOLE
        return kept[0][1] + "".join(separator + token for separator, token in kept[1:])

    pruned = _TOKEN_LIST.sub(prune, line)
    if _HOLE not in pruned:
        return pruned
    # Wiersz tabeli albo punkt o samej niezainstalowanej komendzie.
    if re.match(rf"\s*(?:\||[-*]|\d+\.)\s+(?:\(Opc\.\) )?(?:\*\*)?{_HOLE}", pruned):
        return None
    if pruned.startswith("|"):
        # `review-*` zostaje, ale przykłady odpadły: pokaż te, które są.
        prefix = re.match(r"\| `([\w-]+-)\*`", pruned)
        if prefix:
            names = sorted(name for name in installed if name.startswith(prefix.group(1)))
            pruned = pruned.replace(_HOLE, ", ".join(f"`{name}`" for name in names), 1)
        pruned = pruned.replace(f" + {_HOLE}", "")
    pruned = re.sub(rf" ?\([^()]*{_HOLE}[^()]*\)", "", pruned)
    if _HOLE not in pruned:
        return pruned
    ending = pruned[len(pruned.rstrip()) :]
    clauses = re.split(r"(?<=[.;])\s+", pruned.strip())
    kept = " ".join(clause for clause in clauses if _HOLE not in clause)
    if not kept:
        return None
    return re.sub(r";$", ".", kept) + ending


def filter_references(text: str, installed: set[str] | None, known: set[str]) -> str:
    """
    Usuń z tekstu kita odsyłacze do komend, których nie ma w repo.

    Args:
        text: Szablon ``AGENTS.md`` albo reguły briefu.
        installed: Zainstalowane komendy; ``None`` = wszystkie, tekst bez zmian.
        known: Wszystkie komendy kita.

    Returns:
        str: Tekst bez odsyłaczy do niezainstalowanych komend.
    """
    if installed is None:
        return text
    lines: list[str] = []
    fenced = False
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\n")
        if body.startswith("```"):
            fenced = not fenced
            lines.append(line)
            continue
        kept = _filter_flow(body, installed, known) if fenced else _filter_line(body, installed, known)
        if kept is not None:
            lines.append(kept + line[len(body) :])
    return "".join(lines)


# ─── Sprzątanie i pochodzenie plików skilli domeny ───────


def _load_stamp_copies(target: Path) -> dict[str, str]:
    """Odczytaj mapę ``{ścieżka: hash}`` z Bootstrap Stampu; brak lub błąd = pusty słownik."""
    try:
        copies = json.loads((target / STAMP_REL).read_text(encoding="utf-8")).get("copies")
    except (OSError, ValueError, AttributeError):
        return {}
    return copies if isinstance(copies, dict) else {}


def _has_domain_marker(path: Path) -> bool:
    """Czy plik zawiera trwały znacznik pochodzenia kita."""
    if not path.is_file() or path.is_symlink():
        return False
    try:
        return DOMAIN_SKILL_MARKER in path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def _domain_skill_from_rel(rel: str, domain_names: set[str]) -> str | None:
    """Nazwa skilla z ``domain_skills``, gdy ``rel`` leży na jego ścieżce instalacji."""
    norm = Path(rel).as_posix()
    for prefix in (".claude/skills/", ".codex/skills/", ".agents/skills/"):
        if norm.startswith(prefix):
            name = norm[len(prefix) :].split("/", 1)[0]
            return name if name in domain_names else None
    if norm.startswith(".opencode/commands/kit-ai/") and norm.endswith(".md"):
        name = norm[len(".opencode/commands/kit-ai/") : -3]
        return name if name in domain_names else None
    return None


def _domain_container_managed(target: Path, rel: str, domain_names: set[str]) -> bool:
    """Czy katalog skilla / plik komendy OpenCode pod ``rel`` niesie znacznik kita."""
    norm = Path(rel).as_posix()
    for prefix in (".claude/skills/", ".codex/skills/", ".agents/skills/"):
        if norm.startswith(prefix):
            name = norm[len(prefix) :].split("/", 1)[0]
            if name in domain_names:
                return _has_domain_marker(target / f"{prefix}{name}/SKILL.md")
    if norm.startswith(".opencode/commands/kit-ai/") and norm.endswith(".md"):
        name = norm[len(".opencode/commands/kit-ai/") : -3]
        if name in domain_names:
            return _has_domain_marker(target / norm)
    return False


def unverified_domain_files(
    kit_root: Path, target: Path, rels: Iterable[str], *, reference: Path | None = None
) -> list[str]:
    """
    Spośród ``rels`` zwróć pliki z ``domain_skills``, których nie wolno usunąć.

    Jedna reguła pochodzenia wszędzie: plik wolno usunąć wyłącznie wtedy, gdy jego
    kontener (``SKILL.md`` albo komenda OpenCode) ma znacznik ``DOMAIN_SKILL_MARKER``
    oraz treść zgadza się ze stampem albo z pełnym renderem wzorcowym ``reference``.

    Args:
        kit_root: Root kita.
        target: Repo aplikacji.
        rels: Ścieżki względne do sprawdzenia.
        reference: Opcjonalny katalog z pełnym renderem wzorcowym.

    Returns:
        list[str]: Ścieżki do pozostawienia z komunikatem.
    """
    domain_names = set(skill_domains(kit_root))
    if not domain_names:
        return []
    copies = _load_stamp_copies(target)
    flagged: list[str] = []
    for rel in rels:
        rel_clean = rel.strip()
        if not rel_clean or _domain_skill_from_rel(rel_clean, domain_names) is None:
            continue
        path = target / rel_clean
        if not path.is_file() or path.is_symlink():
            flagged.append(rel_clean)
            continue
        if not _domain_container_managed(target, rel_clean, domain_names):
            flagged.append(rel_clean)
            continue
        norm = Path(rel_clean).as_posix()
        digest = copy_hash(path.read_bytes())
        rendered = reference / norm if reference is not None else None
        if copies.get(norm) == digest or (
            rendered is not None and rendered.is_file() and copy_hash(rendered.read_bytes()) == digest
        ):
            continue
        flagged.append(rel_clean)
    return flagged


def _candidate_files(target: Path, name: str) -> list[Path]:
    """Pliki pod nazwą komendy u wszystkich klientów; dowiązania należą do użytkownika."""
    files = [target / surface.format(name=name) for surface in _FILE_SURFACES]
    for surface in _DIR_SURFACES:
        directory = target / surface.format(name=name)
        if directory.is_dir() and not directory.is_symlink():
            files.extend(sorted(directory.rglob("*")))
    root = target.resolve()
    return [
        path
        for path in files
        if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root)
    ]


def _deselected_names(
    selected: set[str] | None, blocked: set[str], kit_root: Path
) -> set[str]:
    """Komendy i skille do sprzątnięcia: odznaczone w ``commands:`` oraz zablokowane domeną."""
    if selected is None:
        return set(blocked)
    return (known_commands(kit_root) - selected) | blocked


def has_deselected_files(target: Path, deselected: Iterable[str]) -> bool:
    """Czy w ``target`` istnieje jakikolwiek plik kandydata do sprzątnięcia."""
    names = set(deselected)
    if not names:
        return False
    plugin = target / OPENCODE_LOOP_PLUGIN
    if names >= OPENCODE_LOOP_COMMANDS and plugin.is_file() and not plugin.is_symlink():
        return True
    return any(_candidate_files(target, name) for name in names)


def prune_deselected(
    target: Path,
    reference: Path,
    deselected: Iterable[str],
    *,
    domain_names: Iterable[str] = (),
    domain_reasons: Mapping[str, str] | None = None,
) -> list[str]:
    """
    Usuń pliki kita odznaczonych komend i wyłączonych skilli domeny. Pliki użytkownika zostają.

    Dla ``domain_names`` obowiązuje trwały znacznik ``DOMAIN_SKILL_MARKER``:
    - katalog / plik bez znacznika: kolizja — kit niczego w nim nie usuwa;
    - katalog / plik ze znacznikiem: usuwa tylko swoje niezmienione pliki (zgodne ze
      stampem albo pełnym renderem), zmienione i obce zostają z komunikatem.

    Args:
        target: Repo aplikacji.
        reference: Katalog z pełnym renderem kita (wszystkie komendy, wszyscy klienci).
        deselected: Nazwy komend i skilli spoza wyboru.
        domain_names: Nazwy skilli objętych regułą znacznika domeny.
        domain_reasons: Powód w komunikacie dla nazw z ``domain_names``.

    Returns:
        list[str]: Linie raportu dla reloadu.
    """
    copies = _load_stamp_copies(target)
    names = set(deselected)
    managed_domain_names = set(domain_names)
    reasons = domain_reasons or {}
    paths: list[tuple[Path, str]] = [
        (path, name) for name in sorted(names) for path in _candidate_files(target, name)
    ]
    plugin = target / OPENCODE_LOOP_PLUGIN
    if names >= OPENCODE_LOOP_COMMANDS and plugin.is_file() and not plugin.is_symlink():
        paths.append((plugin, ""))
    # Katalog klienta dowiązany do katalogu innego klienta daje ten sam plik pod dwiema ścieżkami.
    aliases: dict[Path, list[tuple[Path, str]]] = {}
    for path, name in paths:
        aliases.setdefault(path.resolve(), []).append((path, name))

    def is_kit_copy(path: Path, digest: str) -> bool:
        rel = path.relative_to(target).as_posix()
        if copies.get(rel) == digest:
            return True
        rendered = reference / rel
        return rendered.is_file() and copy_hash(rendered.read_bytes()) == digest

    # Wyznacz znaczniki przed usuwaniem: skasowanie `SKILL.md` nie może pozbawić
    # znacznika pozostałych plików tego samego katalogu (np. `references/`, `scripts/`).
    marked_aliases: dict[Path, bool] = {
        resolved: any(
            _domain_container_managed(target, alias.relative_to(target).as_posix(), managed_domain_names)
            for alias, _ in same_file
        )
        for resolved, same_file in aliases.items()
    }
    report: list[str] = []
    warned_unmarked: set[str] = set()
    for resolved, same_file in aliases.items():
        path = same_file[0][0]
        rel = path.relative_to(target).as_posix()
        domain_name = next((n for _, n in same_file if n in managed_domain_names), None)
        if domain_name is not None:
            reason = reasons.get(domain_name, "brak domeny w Profilu")
            is_marked = marked_aliases[resolved]
            if not is_marked:
                container = _domain_container_label(rel, domain_name)
                if container not in warned_unmarked:
                    warned_unmarked.add(container)
                    report.append(
                        f"! {container} zostaje: kolizja — brak znacznika kita ({reason})"
                    )
                continue
        digest = copy_hash(path.read_bytes())
        if not any(is_kit_copy(alias, digest) for alias, _ in same_file):
            if domain_name is not None:
                reason = reasons.get(domain_name, "brak domeny w Profilu")
                report.append(
                    f"! {rel} zostaje: treść inna niż kopia kita ({reason})"
                )
            else:
                report.append(
                    f"! {rel} zostaje: treść inna niż kopia kita (komenda odznaczona w `commands:`)"
                )
            continue
        path.unlink(missing_ok=True)
        report.append(f"- {rel}")
        # Jak `kit_rm` w bootstrapie: niepusty katalog, dowiązanie i każdy inny błąd kończą sprzątanie.
        parent = path.parent
        with contextlib.suppress(OSError):
            while parent != target:
                parent.rmdir()
                parent = parent.parent
    return report


def _domain_container_label(rel: str, name: str) -> str:
    """Czytelna nazwa katalogu skilla albo pliku komendy OpenCode."""
    for prefix in (".claude/skills/", ".codex/skills/", ".agents/skills/"):
        if rel.startswith(f"{prefix}{name}/"):
            return f"{prefix}{name}"
    return rel


def main(argv: list[str]) -> int:
    """Wejście z bootstrapu; błąd wyboru = kod 1 i komunikat na stderr."""
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    action = argv[1]
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    if action == "domain-all" and len(argv) == 3:
        for name in sorted(skill_domains(Path(argv[2]))):
            print(name)
        return 0
    if action == "unverified-domain-files" and len(argv) in (4, 5):
        ref = Path(argv[4]) if len(argv) == 5 else None
        for rel in unverified_domain_files(
            Path(argv[2]), Path(argv[3]), sys.stdin.read().splitlines(), reference=ref
        ):
            print(rel)
        return 0
    if len(argv) < 4:
        print(__doc__, file=sys.stderr)
        return 2
    kit_root, profile = Path(argv[2]), Path(argv[3])
    try:
        text = profile.read_text(encoding="utf-8") if profile.is_file() else ""
        selected = selected_commands(text, kit_root, profile_path=profile)
        blocked = blocked_domain_skills(text, kit_root, profile_path=profile)
    except SelectionError as exc:
        print(f"{exc} (plik: .ai/project.profile.yaml)", file=sys.stderr)
        return 1
    if action == "names" and len(argv) == 4:
        for name in sorted(selected or ()):
            print(name)
        return 0
    if action == "domain-blocked" and len(argv) == 4:
        for name in sorted(blocked):
            print(name)
        return 0
    if action == "has-deselected" and len(argv) == 5:
        deselected = _deselected_names(selected, blocked, kit_root)
        return 0 if has_deselected_files(Path(argv[4]), deselected) else 1
    if action == "prune" and len(argv) == 6:
        deselected = _deselected_names(selected, blocked, kit_root)
        if deselected:
            target = Path(argv[4])
            domains_by_skill = skill_domains(kit_root)
            reasons = {
                name: _domain_reason(domains_by_skill[name]) for name in blocked
            }
            for line in prune_deselected(
                target,
                Path(argv[5]),
                deselected,
                domain_names=blocked,
                domain_reasons=reasons,
            ):
                print(f"  {line}")
        return 0
    if action == "installed" and len(argv) == 5:
        skipped = skipped_commands(
            selected or (), text, kit_root, argv[4] or None, profile_path=profile
        )
        # Pierwsza linia: nazwy. Dalej ostrzeżenia, też na stdout: po udanym bootstrapie
        # `run_bootstrap` pokazuje użytkownikowi tylko stdout.
        print(*sorted((selected or set()) - skipped.keys()))
        for name, reason in skipped.items():
            print(f"  ! commands: `{name}` pominięte — {reason}")
        return 0
    if action == "filter" and len(argv) == 6:
        path = Path(argv[4])
        content = path.read_text(encoding="utf-8")
        path.write_text(
            filter_references(
                content,
                installed_commands(text, kit_root, argv[5] or None, profile_path=profile),
                known_commands(kit_root),
            ),
            encoding="utf-8",
            newline="\n",
        )
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
