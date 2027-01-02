"""Doctor — czy reguły projektu wskazują istniejące ścieżki i komendy (#242).

Reload kita odświeża pliki, ale nie sprawdza, czy proza reguł nie odwołuje się do
katalogów, plików i komend, których w repo już nie ma. Taki rozjazd nie boli przy
reloadzie — boli tygodnie później, gdy reguła review po cichu przestaje cokolwiek
łapać. Ten moduł czyta:

- ``BUGBOT.md``, ``.ai/project.md``, ``AGENTS.md``, ``CODING_STANDARDS.md`` —
  ścieżki w backtickach i komendy ``/nazwa``;
- ``templates/shared/agents/*.md`` kita — komendy, które agenci polecają;
- mapę ``paths:`` Profilu (oraz starą sekcję overlayu) — klucze Tierów i pozostałe wpisy;
- workspace'y Bun/npm, pnpm i uv — pakiety, których overlay nie opisuje;
- Kit Copy — ręczne zmiany plików kita względem hashy z Bootstrap Stamp (#613).

Wynik nigdy nie blokuje reloadu: to lista ``doctor:`` i kod wyjścia 0.
Moduł jest stdlib + PyYAML, bez zależności od basha i bez zapisu na dysk.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml

from guides.bugbot_md import (
    ASIDE_SECTIONS,
    BRIEF_CLOSE,
    BRIEF_OPEN,
    PATH_PLACEHOLDER,
    extract_brief,
    needs_migration,
    overlay_path_entries,
    path_defaults,
    propose_migration,
    read_template_history,
    render_paths,
    resolve_path,
)
from guides.agent_classes import MATCHER_KEY, procedure_agents
from guides import kit_copies
from guides.clients import expand_clients, parse_clients
from guides.command_selection import (
    effective_domains,
    DOCTOR_CHECK_COMMAND,
    DOCTOR_FIX_COMMAND,
    DOCTOR_MANUAL_FIX,
    SelectionError,
    filter_references,
    has_command,
    installed_commands,
    known_commands,
    selected_commands,
)
from guides.gamedev_catalog import load_gamedev_catalog, parse_game
from guides.issue_run import validate_gate_config
from guides.kit_status import STAMP_REL_PATH
from guides.night_ctx import GATES_MIGRATION, path_rules
from guides.project_paths import merge_paths, profile_path_entries
from guides.tools import parse_tools
from guides.worktree import (
    check_worktree_drift,
    check_worktree_hook,
    parse_worktree_section,
)

RULE_FILES: tuple[str, ...] = (
    "BUGBOT.md",
    ".ai/project.md",
    "AGENTS.md",
    "CODING_STANDARDS.md",
)
OVERLAY_FILE = ".ai/project.md"
PROFILE_FILE = ".ai/project.profile.yaml"
PATHS_MIGRATION = (
    "sekcja `## Ścieżki` w `.ai/project.md` jest przestarzała — ścieżki żyją w `paths:` "
    "w `.ai/project.profile.yaml`; przenosi je `kit-ai reload`, a klucze sporne przenieś ręcznie "
    "(w kolejnym wydaniu kit przestanie czytać tę sekcję)"
)

# Szablony kita, z których powstają pliki reguł. W repo aplikacji linie
# skopiowane z szablonu bez zmian pomijamy: to treść kita (np. komendy Tierów
# spoza Profilu), której użytkownik nie naprawi — doctor pilnuje jego reguł.
KIT_TEMPLATES: dict[str, str] = {
    "AGENTS.md": "templates/AGENTS.md",
    "BUGBOT.md": "templates/BUGBOT.md",
}
# Blok projektu pliku reguł z szablonu (``project:rules`` / ``project:agents``, #277).
PROJECT_BLOCKS: dict[str, str] = {"AGENTS.md": "agents", "BUGBOT.md": "rules"}
AGENT_TEMPLATES = "templates/shared/agents"

# Komendy z innych warstw (Matt, Superpowers, Cursor, OCR) i wbudowane w klienta (`/review`
# w Claude Code), których kit nie instaluje. Ich brak to brak warstwy zewnętrznej —
# nie rozjazd reguł projektu — więc doctor ich nie zgłasza. Komendy kita (`/kit-ai:review-*`,
# `/kit-ai:git-*`, …) muszą istnieć.
EXTERNAL_COMMANDS = frozenset(
    {
        "grill-me",
        "grill-with-docs",
        "implement",
        "tdd",
        "triage",
        "code-review",
        "review",
        "compact",
        "goal",
        "loop",
        "schedule",
        "handoff",
        "design-sync",
        "batch",
        "open-code-review",
        "open-code-review-delegate",
    }
)

# Komendy, które kit dokumentuje jako alias innej komendy.
COMMAND_ALIASES: dict[str, str] = {"git-pr": "git-end"}

# Placeholdery w prozie (``/nazwa``), nie komendy.
PLACEHOLDER_COMMANDS = frozenset({"nazwa", "name", "command", "komenda"})

# Pliki zależności wymieniane w regułach jako alternatywy („gdy zmienia się
# ``package.json``, ``bun.lock``, …”). Brak jednego z nich nie jest rozjazdem —
# projekt używa innego menedżera, a reguła odpala na tym, który istnieje.
OPTIONAL_MANIFESTS = frozenset(
    {
        "package.json",
        "package-lock.json",
        "bun.lock",
        "bun.lockb",
        "pnpm-lock.yaml",
        "yarn.lock",
        "requirements.txt",
        "requirements-dev.txt",
        "poetry.lock",
        "Pipfile",
        "Pipfile.lock",
        "pyproject.toml",
        "uv.lock",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
        "Gemfile",
        "Gemfile.lock",
        "composer.json",
        "composer.lock",
    }
)

# Segmenty ścieżek absolutnych, które wyglądają jak komenda (``/tmp``).
FILESYSTEM_ROOTS = frozenset(
    {
        "tmp",
        "dev",
        "etc",
        "usr",
        "var",
        "home",
        "mnt",
        "opt",
        "bin",
        "sbin",
        "root",
        "proc",
        "sys",
        "run",
        "media",
        "srv",
        "lib",
    }
)

# Pliki samego kita, które AGENTS.md repo aplikacji może wymieniać — w aplikacji
# ich nie ma i nie musi być. ``scripts/`` dzielone z aplikacją, więc tylko pliki
# istniejące w kicie.
KIT_ONLY_ROOTS = frozenset({"templates", "modules", "manifest.yaml"})

# Wyjścia komend kita (``design-link``, ``design-audit``): powstają dopiero po pierwszym
# uruchomieniu, więc ich brak przed tym to nie rozjazd ścieżki.
KIT_OUTPUT_PATHS = frozenset({".ai/design.json", "docs/design/audit.md"})

# Katalogi pomijane przy szukaniu gołej nazwy pliku: zależności i artefakty
# narzędzi (wolne, a plik z ``node_modules`` maskowałby brak w projekcie).
SEARCH_SKIP_DIRS = frozenset(
    {
        ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".tox",
        ".next", "target", "coverage", ".cache", ".mypy_cache", "vendor", ".turbo", "out",
    }
)

# Katalogi konfiguracji klientów. Ścieżkę klienta spoza ``clients:`` pomijamy —
# AGENTS.md opisuje wszystkie warstwy, ale w repo istnieją tylko wybrane. Katalogi klientów
# wycofanych (#699) zostają na liście, bo reguły projektów wciąż je wymieniają.
CLIENT_DIRS: dict[str, str] = {
    ".cursor": "cursor",
    ".claude": "claude",
    ".codex": "codex",
    ".vscode": "vscode",
    ".kiro": "kiro",
    ".kilocode": "kilo",
    ".opencode": "opencode",
    ".agents": "antigravity",
}

# Gdzie bootstrap kładzie agentów, komendy i skille u klienta. Nazwa komendy to
# nazwa pliku (bez ``.md`` / ``.prompt``) albo katalogu skilla.
COMMAND_SURFACES: dict[str, tuple[str, ...]] = {
    "claude": (
        ".claude/agents/*.md",
        ".claude/commands/*.md",
        ".claude/skills/*/SKILL.md",
        ".claude/skills/kit-ai/skills/*/SKILL.md",
    ),
    "codex": (".codex/skills/*/SKILL.md",),
    "antigravity": (".agents/skills/*/SKILL.md",),
    "opencode": (".opencode/commands/kit-ai/*.md", ".opencode/command/*.md"),
}

# Znane rozszerzenia plików (F3, #266): goła nazwa z kropką bez nich to zwykle
# atrybut albo wyrażenie (`request.user`), nie plik — liczy się tylko, gdy istnieje.
FILE_EXTENSIONS = frozenset(
    {
        "py", "pyi", "js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts", "vue",
        "svelte", "json", "jsonc", "yaml", "yml", "toml", "ini", "cfg", "conf", "env",
        "lock", "lockb", "md", "mdx", "mdc", "txt", "rst", "html", "css", "scss",
        "sass", "less", "sh", "bash", "ps1", "bat", "sql", "go", "rs", "java", "kt",
        "kts", "swift", "rb", "php", "cs", "c", "h", "cpp", "hpp", "dart", "xml",
        "gradle", "properties", "graphql", "gql", "prisma", "proto", "svg", "png",
        "jpg", "ipynb", "csv", "mod", "sum", "plist", "pem", "tf", "hcl", "ex", "lua",
        "scala", "astro", "gif", "webp", "jpeg", "pdf", "ico", "j2", "tpl", "example",
    }
)

# Moduły wbudowane Node — pierwszy segment specyfikatora importu (F2, #266).
NODE_BUILTINS = frozenset(
    {
        "assert", "buffer", "child_process", "crypto", "dns", "events", "fs", "http",
        "https", "net", "os", "path", "process", "readline", "stream", "timers",
        "url", "util", "worker_threads", "zlib",
    }
)

# Podkatalogi źródeł sprawdzane pod każdym rootem z `paths:` (F1, #266).
SOURCE_SUBDIRS = ("src", "app")

# Tiery, których klucz w `paths:` zawęża rozwiązywanie ścieżek (#268).
TIERS = ("backend", "web", "mobile")

_INLINE_CODE = re.compile(r"`([^`\n]+)`")
# F4: overlay dokumentuje, czego w repo NIE ma. Liczy się tylko jednoznaczna fraza
# tuż przed backtickiem (ewentualnie z dopowiedzeniem zakończonym dwukropkiem:
# „Nie istnieje po stronie web:** `x/`”) albo tuż za nim — bez gołego no/not.
_NEGATION_PHRASE = (
    r"(?:brak|nie istniej\w*|nie ma|nie zakładaj|does not exist|doesn't exist|"
    r"don't assume)"
)
# #278: „removed / usunięty / no longer exists” liczą się tylko jako całe zdanie
# o braku — bez dopowiedzenia (`x/` removed from CI, `x/` no longer uses Celery
# to zmiana zachowania, nie brak) i bez ogona „…:” (Removed X, moved to: `y/`).
_REMOVAL_PHRASE = r"(?:removed|usunięt[aeyo]|usunięci|no longer exists?)"
_NEGATION_BEFORE = re.compile(
    rf"\b(?:{_NEGATION_PHRASE}(?:[^`.;:→\n]{{0,40}}:)?|{_REMOVAL_PHRASE})[\s*:]*$",
    re.IGNORECASE,
)
# Dalsze pozycje tej samej listy (`a/`, `b/` removed) — fraza za ostatnią obejmuje całą listę.
_NEGATION_AFTER = re.compile(
    rf"^(?:\s*,\s*`[^`\n]*`)*[\s*]*"
    rf"(?:{_NEGATION_PHRASE}\b|{_REMOVAL_PHRASE}\s*(?:[.;,)]|$))",
    re.IGNORECASE,
)
# Wcześniejsze pozycje tej samej listy (`a/`, `b/`, `c/`) — zaprzeczenie obejmuje całą listę.
_CODE_LIST_TAIL = re.compile(r"(?:`[^`\n]*`\s*,\s*)+$")
# F5: linia o trasach URL / prefiksach API — segmenty to nie ścieżki repo. Całe
# słowa (``router``, ``Endpointy`` to nie kontekst trasy); segment ``api/…`` pomijamy
# osobno, bez wycinania całej linii.
_URL_CONTEXT = re.compile(
    r"(?i:\bprefiks\w*|\bendpoints?\b|\broutes?\b|\burl\b)"
    r"|\b(?:GET|POST|PUT|PATCH|DELETE)\b"
)
# Komenda: `/nazwa` albo `/nazwa-z-myslnikami`. Odrzuca fragmenty ścieżek
# (`src/foo`, `/dev/null`, `$(git dir)/plik`), wildcardy (`/kit-ai:review-*`)
# i URL-e (`https://`).
_COMMAND = re.compile(
    r"(?<![\w/.\-*?<>)\]}])/([a-z][a-z0-9]*(?:-[a-z0-9]+)*)(?![-\w/.*:]|\s*-->)"
)
_FILE_NAME = re.compile(r"[^/\\]+\.[A-Za-z][A-Za-z0-9]{0,5}")
_DOMAIN = re.compile(
    r"[a-z0-9-]+(\.[a-z0-9-]+)*\.(com|org|net|io|dev|ai|pl|co|app)(/.*)?$"
)
_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")
_WORD_CHARS = re.compile(r"[\W_]+")
# #268: kontekst Tieru — słowo w nagłówku Markdowna albo prefiks ``web:`` przed ścieżką.
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_TIER_WORD = re.compile(r"\b(backend|web|mobile)\b", re.IGNORECASE)
_TIER_PREFIX = re.compile(r"\b(backend|web|mobile)\**\s*:", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    """Jedno zgłoszenie doctora.

    Attributes:
        severity: ``warning`` (reguła wskazuje na coś, czego nie ma) albo ``info``.
        file: Ścieżka pliku względem repo aplikacji (albo kita dla szablonów agentów).
        line: Numer linii 1-based; ``None`` dla zgłoszeń o całym pliku.
        message: Co jest nie tak i co wskazuje.
        kind: Klasa zgłoszenia (``stale-path``, ``negated-path-exists``,
            ``missing-command``, ``undescribed-package``, ``invalid-clients``, …).
        suggestion: Proponowana poprawka (np. jedyny kandydat w drzewie) albo ``None``.
        value: Wartość z pliku, której dotyczy zgłoszenie (ścieżka) albo ``None``.
    """

    severity: str
    file: str
    line: int | None
    message: str
    kind: str
    suggestion: str | None = None
    value: str | None = None

    def render(self) -> str:
        """Linia raportu zaczynająca się od ``doctor:``."""
        where = f"{self.file}:{self.line}" if self.line else self.file
        label = "OSTRZEŻENIE" if self.severity == "warning" else "INFO"
        hint = f" (propozycja: `{self.suggestion}`)" if self.suggestion else ""
        return f"doctor: {label} {where} — {self.message}{hint}"


@dataclass(frozen=True)
class _Layout:
    """Struktura repo liczona raz na przebieg doctora (#266).

    Attributes:
        roots: Katalogi, względem których rozwiązujemy ścieżki (``paths:``,
            ich ``src/``/``app/`` i pakiety workspace'u).
        dependencies: Pierwsze segmenty specyfikatorów modułów (zależności JS + moduły Node).
        tree: Ścieżki względne repo bez katalogów narzędzi; katalogi z ``/`` na końcu.
        names: Ostatni segment ``tree`` → pełne ścieżki (bez ``/``) — szukanie gołej nazwy.
        tiers: Tier → katalog z klucza ``paths:`` (``{"backend": "backend"}``, #268).
    """

    roots: tuple[str, ...] = ()
    dependencies: frozenset[str] = frozenset()
    tree: tuple[str, ...] = ()
    names: dict[str, tuple[str, ...]] = field(default_factory=dict)
    tiers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class DoctorReport:
    """Wynik przebiegu doctora — nigdy nie rzuca i nigdy nie blokuje reloadu."""

    findings: tuple[Finding, ...] = ()

    @property
    def warnings(self) -> tuple[Finding, ...]:
        """Zgłoszenia, które łamią regułę (nieistniejąca ścieżka albo komenda)."""
        return tuple(finding for finding in self.findings if finding.severity == "warning")

    @property
    def fixable(self) -> tuple[Finding, ...]:
        """Ostrzeżenia, które naprawia tryb C — tylko one liczą się do autostartu.

        Od #269 także przestarzała treść ``AGENTS.md``: reload odświeża część kitową,
        a tryb C przenosi własne linie do bloku ``project:agents``. Ręczna zmiana Kit Copy
        (#613) i nieaktualnego Stampu (#822) tryb C nie naprawia, więc nie liczą się do autostartu.
        """
        skipped = {"kit-copy-drift", "kit-stamp-stale"}
        return tuple(finding for finding in self.warnings if finding.kind not in skipped)

    @property
    def infos(self) -> tuple[Finding, ...]:
        """Informacje bez blokowania — np. nieopisany pakiet workspace'u."""
        return tuple(finding for finding in self.findings if finding.severity == "info")

    def render(self) -> str:
        """Raport jako linie ``doctor:`` (czysty przebieg też ma jedną linię)."""
        if not self.findings:
            return "doctor: brak zgłoszeń — ścieżki i komendy w regułach projektu istnieją."
        header = (
            f"doctor: {_plural(len(self.warnings), 'ostrzeżenie', 'ostrzeżenia', 'ostrzeżeń')}, "
            f"{_plural(len(self.infos), 'informacja', 'informacje', 'informacji')}"
        )
        return "\n".join([header, *(finding.render() for finding in self.findings)])

    def to_json(self) -> str:
        """Wynik maszynowy dla trybu C i MCP (#266) — bez parsowania linii ``doctor:``."""
        return json.dumps(
            {
                "warnings": len(self.warnings),
                "infos": len(self.infos),
                "findings": [asdict(finding) for finding in self.findings],
            },
            ensure_ascii=False,
            indent=2,
        )


def _plural(count: int, one: str, few: str, many: str) -> str:
    """Odmiana rzeczownika po liczbie (1 ostrzeżenie, 2 ostrzeżenia, 5 ostrzeżeń)."""
    if count == 1:
        return f"{count} {one}"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return f"{count} {few}"
    return f"{count} {many}"


def _read(path: Path) -> str:
    """Treść pliku jako UTF-8 z LF (brak pliku → pusty string)."""
    try:
        return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    except OSError:
        return ""


def _read_template(path: Path) -> str:
    """Treść szablonu z podstawionymi placeholderami prefiksu (#525, #530)."""
    # shortcut: domyślny sigil "/" i pusty namespace dla shared; docelowo czytać z manifestu command_prefixes["shared"] (#525, #530)
    return _read(path).replace("@KIT_CMD_PREFIX@", "/").replace("@KIT_NAME_PREFIX@", "")


def _line_of(text: str, offset: int) -> int:
    """Numer linii 1-based dla pozycji w tekście."""
    return text.count("\n", 0, offset) + 1


def _normalise_path(raw: str) -> str | None:
    """
    Zamień kandydata z backticków na ścieżkę względną repo.

    Args:
        raw: Treść inline-code (bez backticków).

    Returns:
        str | None: Ścieżka z ``/`` albo ``None``, gdy to nie jest ścieżka repo
            (glob, placeholder, URL, komenda, nazwa pola, fragment kodu).
    """
    value = raw.strip()
    if not value or any(ch.isspace() for ch in value):
        return None
    if value.startswith(("/", "~", "-")) or _DRIVE_PATH.match(value):
        return None
    if any(ch in value for ch in "*?[]{}<>$|;=,`"):
        return None
    if "://" in value or "@" in value:
        return None
    value = re.sub(r":\d+$", "", value)
    value = value.replace("\\", "/")
    if value.startswith(".") and "/" not in value:
        return None
    if not ("/" in value or _FILE_NAME.fullmatch(value)):
        return None
    if _DOMAIN.fullmatch(value):
        return None
    return value


def _tree(workspace: Path) -> tuple[str, ...]:
    """Ścieżki względne repo (katalogi z ``/``), bez zależności i artefaktów narzędzi."""
    entries: list[str] = []
    # os.walk ignoruje błędy odczytu katalogów (onerror=None) — brak uprawnień
    # do podkatalogu nie wywraca doctora.
    for root, dirs, files in os.walk(workspace):
        dirs[:] = sorted(name for name in dirs if name not in SEARCH_SKIP_DIRS)
        base = Path(root).relative_to(workspace).as_posix()
        prefix = "" if base == "." else f"{base}/"
        entries.extend(f"{prefix}{name}/" for name in dirs)
        entries.extend(f"{prefix}{name}" for name in sorted(files))
    return tuple(entries)


def _candidates(
    workspace: Path, value: str, layout: _Layout, bases: tuple[str, ...] = ()
) -> list[str]:
    """
    Istniejące ścieżki, na które wskazuje wartość — od roota repo i względem rootów Tierów (F1).

    Goła nazwa pliku albo katalogu (``server.py``, ``ui/``) może leżeć w dowolnym
    podkatalogu (F6) — overlay używa ich jako skrótu. ``bases`` (#268) zostawia tylko
    kandydatów wewnątrz katalogów Tieru; ścieżka od roota repo jest jawna i zostaje zawsze.
    Pusta lista = ścieżki nie ma.
    """
    name = value.rstrip("/")
    found = [name] if (workspace / value).exists() else []
    if "/" not in name:
        found += layout.names.get(name, ())
    else:
        found += [f"{root}/{name}" for root in layout.roots if (workspace / root / value).exists()]
    if bases:
        found = [
            path
            for path in found
            if path == name or any(path == base or path.startswith(f"{base}/") for base in bases)
        ]
    return list(dict.fromkeys(found))


def _heading_tiers(text: str) -> list[frozenset[str]]:
    """
    Tiery z nagłówków Markdowna obejmujących każdą linię (indeks = numer linii - 1).

    ``## Backend`` → ``{"backend"}``, ``## Frontend (web / mobile)`` → ``{"web", "mobile"}``.
    Nagłówek bez Tieru na tym samym albo wyższym poziomie kończy zakres; podsekcja
    dziedziczy Tier rodzica. Linie w blokach kodu nie są nagłówkami.
    """
    stack: list[tuple[int, frozenset[str]]] = []
    tiers: list[frozenset[str]] = []
    in_fence = False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match:
            level = len(match.group(1))
            stack = [entry for entry in stack if entry[0] < level]
            found = frozenset(word.lower() for word in _TIER_WORD.findall(match.group(2)))
            stack.append((level, found))
        tiers.append(next((found for _, found in reversed(stack) if found), frozenset()))
    return tiers


def _suggest(value: str, layout: _Layout) -> str | None:
    """
    Jedyny kandydat w drzewie po najdłuższym pasującym ogonie ścieżki.

    ``frontend/web/components/ui/`` → ``frontend/web/src/components/ui/``, gdy
    ``components/ui/`` występuje w repo dokładnie raz. Kilku kandydatów → ``None``.
    """
    candidates = _tail_candidates(value, layout)
    return candidates[0] if len(candidates) == 1 else None


def _tail_candidates(value: str, layout: _Layout) -> list[str]:
    """Wpisy drzewa pasujące do najdłuższego ogona ścieżki, który w ogóle coś trafia."""
    segments = value.rstrip("/").split("/")
    want_dir = value.endswith("/")
    for size in range(len(segments), 0, -1):
        tail = "/".join(segments[-size:])
        candidates = [
            entry
            for entry in layout.tree
            if (not want_dir or entry.endswith("/"))
            and (entry.rstrip("/") == tail or entry.rstrip("/").endswith(f"/{tail}"))
        ]
        if candidates:
            return candidates
    return []


def _is_module_specifier(value: str, layout: _Layout) -> bool:
    """F2: ``next/navigation``, ``fs/promises`` — import zależności, nie ścieżka repo."""
    head, _, rest = value.partition("/")
    last = value.rstrip("/").rsplit("/", 1)[-1]
    return bool(rest) and head in layout.dependencies and not _FILE_NAME.fullmatch(last)


def _has_known_extension(value: str) -> bool:
    """F3: czy goła nazwa ma rozszerzenie pliku (a nie np. atrybut ``.user``)."""
    return value.rsplit(".", 1)[-1].lower() in FILE_EXTENSIONS


def _command_name(path: Path) -> str:
    """Nazwa komendy z pliku agenta/komendy/skilla."""
    if path.name == "SKILL.md":
        return path.parent.name
    for suffix in (".prompt.md", ".md"):
        if path.name.endswith(suffix):
            return path.name[: -len(suffix)]
    return path.stem


def _command_names(workspace: Path, clients: set[str], *, is_kit: bool) -> set[str]:
    """Nazwy komend u skonfigurowanych klientów (+ szablony, gdy to repo kita)."""
    patterns = [p for client in clients for p in COMMAND_SURFACES.get(client, ())]
    if is_kit:
        # W repo kita szablon = komenda kita, nawet gdy Tier/klient nie jest wybrany.
        patterns += [
            "templates/shared/agents/*.md",
            "templates/shared/skills/*/SKILL.md",
            "templates/opencode/commands/kit-ai/*.md",
        ]
    names = {
        _command_name(path)
        for pattern in patterns
        for path in workspace.glob(pattern)
        if path.is_file()
    }
    for alias, target in COMMAND_ALIASES.items():
        if target in names:
            names.add(alias)
    return names


def _path_findings(
    rel: str,
    text: str,
    workspace: Path,
    reported: set[tuple[str, int, str]],
    *,
    skip_lines: set[int],
    clients: set[str],
    kit_root: Path | None,
    is_kit: bool,
    layout: _Layout,
    verbose: bool = False,
) -> list[Finding]:
    """
    Ścieżki w backtickach, których nie ma w drzewie (bez klas F1–F6 z #266).

    ``verbose`` (#268): ścieżka pasująca do kilku miejsc dostaje ``info`` z listą kandydatów.
    """
    findings: list[Finding] = []
    heading_tiers = _heading_tiers(text)
    for match in _INLINE_CODE.finditer(text):
        value = _normalise_path(match.group(1))
        if value is None:
            continue
        line = _line_of(text, match.start())
        if line in skip_lines or (rel, line, value) in reported:
            continue
        if _skip_path(value, clients=clients, kit_root=kit_root, is_kit=is_kit):
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.start())
        line_text = text[line_start : None if line_end < 0 else line_end]
        # Prozę linii bez inline-code: `/api/` wewnątrz samej ścieżki to nie trasa.
        if _URL_CONTEXT.search(_INLINE_CODE.sub("", line_text)) or value.startswith("api/"):
            continue
        # #268: prefiks ``web:`` przed ścieżką wygrywa z nagłówkiem sekcji.
        prefix = _TIER_PREFIX.findall(_INLINE_CODE.sub("", text[line_start : match.start()]))
        tiers = {prefix[-1].lower()} if prefix else heading_tiers[line - 1]
        bases = tuple(layout.tiers[tier] for tier in sorted(tiers) if tier in layout.tiers)
        candidates = _candidates(workspace, value, layout, bases)
        exists = bool(candidates)
        before = _CODE_LIST_TAIL.sub("", text[line_start : match.start()])
        after = text[match.end() : None if line_end < 0 else line_end]
        if _NEGATION_BEFORE.search(before) or _NEGATION_AFTER.search(after):
            # „Overlay twierdzi, że nie istnieje” — tylko overlay opisuje brak celowo.
            if exists and rel == OVERLAY_FILE:
                reported.add((rel, line, value))
                findings.append(
                    Finding(
                        "warning",
                        rel,
                        line,
                        f"overlay twierdzi, że `{value}` nie istnieje, a istnieje",
                        "negated-path-exists",
                        value=value,
                    )
                )
            continue
        if exists and verbose and len(candidates) > 1:
            listed = ", ".join(f"`{candidate}`" for candidate in candidates)
            findings.append(
                Finding(
                    "info",
                    rel,
                    line,
                    f"ścieżka `{value}` pasuje do kilku miejsc: {listed}",
                    "path-candidates",
                    value=value,
                )
            )
        if exists or _is_module_specifier(value, layout):
            continue
        if "/" not in value and not _has_known_extension(value):
            continue
        reported.add((rel, line, value))
        findings.append(
            Finding(
                "warning",
                rel,
                line,
                f"ścieżka `{value}` nie istnieje",
                "stale-path",
                _suggest(value, layout),
                value,
            )
        )
    return findings


def _skip_path(
    value: str, *, clients: set[str], kit_root: Path | None, is_kit: bool
) -> bool:
    """
    Czy pominąć ścieżkę, bo nie należy do tego repo?

    AGENTS.md opisuje wszystkie warstwy naraz: ścieżki klientów spoza ``clients:``
    i pliki samego kita (``scripts/…``, ``manifest.yaml``) nie muszą tu istnieć.
    Gołe nazwy plików zależności (``bun.lock``, ``requirements.txt``) są
    alternatywami, nie ścieżkami projektu. Wyjścia komend kita (``KIT_OUTPUT_PATHS``)
    powstają dopiero po ich uruchomieniu.
    """
    if "/" not in value and value in OPTIONAL_MANIFESTS:
        return True
    if value in KIT_OUTPUT_PATHS:
        return True
    client = CLIENT_DIRS.get(value.split("/", 1)[0])
    if client is not None and client not in clients:
        return True
    if is_kit or kit_root is None:
        return False
    # Repo aplikacji: pomijamy tylko pliki wyłącznie kitowe, nigdy wspólnych
    # nazw (`src/`, `README.md`) — ich brak w aplikacji to realny rozjazd.
    head = value.split("/", 1)[0]
    if head in KIT_ONLY_ROOTS:
        return True
    return head == "scripts" and value != "scripts/" and (kit_root / value).is_file()


def _kit_template_lines(
    rel: str, text: str, kit_root: Path | None, *, is_kit: bool, paths: dict[str, str]
) -> set[int]:
    """Numery linii pliku reguł skopiowanych bez zmian z szablonu kita (repo aplikacji).

    Szablon porównujemy po podstawieniu ``{{path:…}}`` ścieżkami overlayu — tak, jak
    wyrenderował go reload (#266).
    """
    template = KIT_TEMPLATES.get(rel)
    if is_kit or kit_root is None or template is None:
        return set()
    kit_lines = {
        line.strip() for line in render_paths(_read_template(kit_root / template), paths).splitlines()
    }
    kit_lines.discard("")
    return {
        number
        for number, line in enumerate(text.splitlines(), start=1)
        if line.strip() in kit_lines
    }


def _filtered_template_lines(rel: str, text: str, workspace: Path, kit_root: Path | None) -> set[int]:
    """
    Numery linii kita, których nie zgłaszamy przy wyborze ``commands:`` w Profilu (#866).

    ``AGENTS.md``: linie skrócone przez reload. Overlay: linie szablonu z odznaczoną komendą, bo
    reload nie przepisuje go po zawężeniu wyboru; dotyczy tylko zgłoszeń o komendach.
    """
    profile = workspace / ".ai" / "project.profile.yaml"
    if rel not in ("AGENTS.md", ".ai/project.md") or kit_root is None or not profile.is_file():
        return set()
    try:
        selected = installed_commands(_read(profile), kit_root)
    except (OSError, ValueError):
        return set()
    if selected is None:
        return set()
    source = KIT_TEMPLATES.get(rel, "templates/project.md")
    template = _read_template(kit_root / source).replace("@KIT_CMD_PREFIX@", "/")
    shortened = filter_references(template, selected, known_commands(kit_root))
    kit_lines = {line.strip() for line in shortened.splitlines()} - {""}
    if rel != "AGENTS.md":
        kit_lines = {line.strip() for line in template.splitlines()} - kit_lines - {""}
    return {n for n, line in enumerate(text.splitlines(), start=1) if line.strip() in kit_lines}


def _stale_kit_lines(
    rel: str, text: str, kit_root: Path | None, *, is_kit: bool, paths: dict[str, str]
) -> set[int]:
    """
    Linie równe historycznej (nie aktualnej) wersji szablonu kita (#266, R2/R3).

    Plik zamrożony na starej wersji szablonu to przestarzała treść kita, a nie
    reguły użytkownika — historię czytamy z gita kita tylko, gdy plik ma linie
    spoza aktualnego szablonu (wyrenderowanego ścieżkami overlayu, jak robi to
    reload). Krótkie linie i sama interpunkcja Markdowna (`## Frontend`, `---`) nie
    są dowodem starej wersji.
    """
    template = KIT_TEMPLATES.get(rel)
    if is_kit or kit_root is None or template is None:
        return set()
    current = {
        line.strip() for line in render_paths(_read_template(kit_root / template), paths).splitlines()
    }
    own = {
        number: line.strip()
        for number, line in enumerate(text.splitlines(), start=1)
        if line.strip() not in current and len(_WORD_CHARS.sub("", line)) >= 12
    }
    if not own:
        return set()
    history = {
        line.strip()
        for version in read_template_history(kit_root, template)
        for line in render_paths(version, paths).splitlines()
    } - current
    return {number for number, line in own.items() if line in history}


def _uncertain_migration(
    rel: str, text: str, kit_root: Path | None, *, is_kit: bool, paths: dict[str, str], fix: str
) -> Finding | None:
    """
    Niepewna migracja pliku bez bloku projektu jako jedno zgłoszenie z propozycją (#277).

    Reload zostawia taki plik bez zmian; tu liczymy tę samą migrację i oddajemy trybowi C
    linie projektu w ``value`` (po jednej w linii). Bez historii szablonu — brak zgłoszenia.
    ``fix`` to wskazówka naprawy dopisana do komunikatu.
    """
    template = KIT_TEMPLATES.get(rel)
    block = PROJECT_BLOCKS.get(rel)
    if is_kit or kit_root is None or template is None or block is None:
        return None
    template_text = _read_template(kit_root / template)
    if not template_text or not needs_migration(text, template_text, block):
        return None
    history = read_template_history(kit_root, template)
    if not history:
        return None
    migration = propose_migration(text, template_text, history, paths, block)
    if migration.text is not None:
        return None
    if migration.proposal:
        count = _plural(len(migration.proposal), "linia", "linie", "linii")
        what = f"propozycja bloku: {count} w `value`"
    else:
        what = f"brak linii projektu — wstaw pusty blok project:{block} i zrób reload"
    return Finding(
        "warning",
        rel,
        None,
        f"niepewna migracja do bloku project:{block} ({migration.reason}) — {what} ({fix})",
        "uncertain-migration",
        value="\n".join(migration.proposal),
    )


BRIEF_RULES_OPEN = "<!-- kit:brief-rules -->"
BRIEF_RULES_CLOSE = "<!-- /kit:brief-rules -->"


def _brief_lines(text: str) -> set[int]:
    """Numery linii generowanych bloków briefu i reguł briefu — to treść kita, nie reguła projektu."""
    numbers: set[int] = set()
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped in (BRIEF_OPEN, BRIEF_RULES_OPEN):
            inside = True
        if inside:
            numbers.add(number)
        if stripped in (BRIEF_CLOSE, BRIEF_RULES_CLOSE):
            inside = False
    return numbers


def _stale_brief_finding(workspace: Path, kit_root: Path | None, *, is_kit: bool) -> Finding | None:
    """Brief w AGENTS.md inny niż render z bieżącego Profilu i overlayu (#307)."""
    if is_kit or kit_root is None:
        return None
    agents = workspace / "AGENTS.md"
    if not agents.is_file():
        return None
    current = extract_brief(_read(agents))
    if current is None:
        return None
    try:
        from guides.resolver import resolve_workspace_profile

        expected = resolve_workspace_profile(workspace, kit_root=kit_root).project_brief
    except Exception:
        # Doctor nigdy nie blokuje reloadu — brak manifestu/profilu to nie ten finding.
        return None
    if current.strip() == expected.strip():
        return None
    return Finding(
        "warning",
        "AGENTS.md",
        None,
        "brief projektu nieaktualny względem Profilu/overlayu — uruchom `kit-ai reload`",
        "stale-project-brief",
    )


def _aside_lines(rel: str, text: str) -> set[int]:
    """Numery linii sekcji kita spoza szablonu (``## Agent skills`` w ``AGENTS.md``)."""
    heading = ASIDE_SECTIONS.get(PROJECT_BLOCKS.get(rel, ""))
    lines: set[int] = set()
    inside = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.startswith("## "):
            inside = bool(heading and heading.match(line))
        if inside:
            lines.add(number)
    return lines


def _path_key_findings(
    workspace: Path, kit_root: Path | None, paths: dict[str, str], layout: _Layout
) -> list[Finding]:
    """
    Klucze ``paths:``, bez których reguła szablonu ``BUGBOT.md`` celuje w pustkę.

    Brak klucza → reload renderuje wartość domyślną; zgłaszamy to tylko, gdy
    domyślnej ścieżki nie ma w repo (reguła po cichu nigdy nie odpala, #266).
    """
    bugbot = workspace / "BUGBOT.md"
    if kit_root is None or not bugbot.is_file():
        return []
    rendered = {line.strip() for line in _read(bugbot).splitlines()}
    template = _read_template(kit_root / KIT_TEMPLATES["BUGBOT.md"])
    defaults = path_defaults(template)
    findings: list[Finding] = []
    for line in template.splitlines():
        for key, default in PATH_PLACEHOLDER.findall(line):
            value = resolve_path(key, default, paths, defaults)
            if (
                key in paths
                or render_paths(line, paths, defaults).strip() not in rendered
                or (workspace / value).exists()
            ):
                continue
            candidates = _tail_candidates(value, layout)
            message = (
                f"brak klucza `paths.{key}` w Profilu — reguła `BUGBOT.md` używa "
                f"domyślnej `{value}`, której nie ma w repo"
            )
            if len(candidates) > 1:
                listed = ", ".join(f"`{candidate}`" for candidate in candidates)
                message += f"; kandydaci w drzewie: {listed}"
            findings.append(
                Finding(
                    "warning",
                    PROFILE_FILE,
                    None,
                    message,
                    "missing-path-key",
                    candidates[0] if len(candidates) == 1 else None,
                    key,
                )
            )
    return findings


def _command_findings(
    rel: str,
    text: str,
    available: set[str],
    clients_label: str,
    skip_lines: frozenset[int] | set[int] = frozenset(),
) -> list[Finding]:
    """Komendy ``/nazwa``, których nie ma u żadnego skonfigurowanego klienta."""
    findings: list[Finding] = []
    seen: set[tuple[int, str]] = set()
    for match in _COMMAND.finditer(text):
        name = match.group(1)
        if (
            name in EXTERNAL_COMMANDS
            or name in PLACEHOLDER_COMMANDS
            or name in FILESYSTEM_ROOTS
            or name in available
        ):
            continue
        line = _line_of(text, match.start())
        if line in skip_lines or (line, name) in seen:
            continue
        seen.add((line, name))
        findings.append(
            Finding(
                "warning",
                rel,
                line,
                f"komenda `/{name}` nie ma agenta, komendy ani skilla "
                f"u klientów: {clients_label}",
                "missing-command",
            )
        )
    return findings


def _project_path_findings(
    workspace: Path,
    rel: str,
    entries: list[tuple[int, str, str]],
    reported: set[tuple[str, int, str]],
    tree: tuple[str, ...],
) -> tuple[list[Finding], list[str]]:
    """Walidacja ścieżek projektu z pliku ``rel`` (katalog albo plik, F7) + lista ścieżek."""
    findings: list[Finding] = []
    paths: list[str] = []
    for line, key, raw in entries:
        # Globy i placeholdery nie są ścieżkami do sprawdzenia.
        value = _normalise_path(raw)
        if value is None:
            continue
        paths.append(value)
        reported.add((rel, line, value))
        if (workspace / value).exists():
            continue
        findings.append(
            Finding(
                "warning",
                rel,
                line,
                f"klucz `{key}:` wskazuje nieistniejącą ścieżkę `{value}`",
                "stale-path",
                _suggest(value, _Layout(tree=tree)),
                value,
            )
        )
    return findings, paths


def _workspace_patterns(workspace: Path) -> list[str]:
    """Wzorce pakietów z ``package.json``, ``pnpm-workspace.yaml`` i uv."""
    patterns: list[str] = []

    package_json = workspace / "package.json"
    if package_json.is_file():
        try:
            data = json.loads(_read(package_json))
        except json.JSONDecodeError:
            data = {}
        workspaces = data.get("workspaces") if isinstance(data, dict) else None
        if isinstance(workspaces, dict):
            workspaces = workspaces.get("packages")
        patterns.extend(_str_list(workspaces))

    pnpm = workspace / "pnpm-workspace.yaml"
    if pnpm.is_file():
        try:
            data = yaml.safe_load(_read(pnpm)) or {}
        except yaml.YAMLError:
            data = {}
        if isinstance(data, dict):
            patterns.extend(_str_list(data.get("packages")))

    pyproject = workspace / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(_read(pyproject))
        except tomllib.TOMLDecodeError:
            data = {}
        for key in ("tool", "uv", "workspace"):
            data = data.get(key) if isinstance(data, dict) else None
        patterns.extend(_str_list(data.get("members") if isinstance(data, dict) else None))

    return patterns


def _str_list(value: object) -> list[str]:
    """Lista stringów z pola konfiguracji; inny typ (string, dict, None) → pusta."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _package_dirs(workspace: Path, patterns: list[str]) -> list[str]:
    """Katalogi pakietów rozwinięte z wzorców workspace'ów (bez negacji)."""
    found: list[str] = []
    for pattern in patterns:
        pattern = pattern.strip()
        if not pattern or pattern.startswith(("!", "/", "\\")) or _DRIVE_PATH.match(pattern):
            continue
        try:
            matches = sorted(workspace.glob(pattern))
        except (OSError, ValueError, NotImplementedError):
            continue
        for path in matches:
            if path.is_dir() and path != workspace:
                rel = path.relative_to(workspace).as_posix()
                if rel not in found:
                    found.append(rel)
    return found


def _dependency_names(workspace: Path, dirs: list[str]) -> set[str]:
    """Nazwy zależności JS z ``package.json`` rootu i katalogów pakietów."""
    names: set[str] = set()
    for rel in ["", *dirs]:
        package_json = workspace / rel / "package.json"
        if package_json.is_file():
            try:
                data = json.loads(_read(package_json))
            except json.JSONDecodeError:
                data = {}
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                section = data.get(key) if isinstance(data, dict) else None
                if isinstance(section, dict):
                    names.update(name for name in section if isinstance(name, str))
    return names


def _layout(
    workspace: Path,
    project_paths: list[str],
    tree: tuple[str, ...],
    path_keys: dict[str, str] | None = None,
) -> _Layout:
    """Rooty Tierów, zależności i drzewo repo dla jednego przebiegu (#266, #268)."""
    packages = _package_dirs(workspace, _workspace_patterns(workspace))
    roots: list[str] = []
    for value in [*project_paths, *packages]:
        base = value.rstrip("/")
        for rel in (base, *(f"{base}/{sub}" for sub in SOURCE_SUBDIRS)):
            if rel not in roots and (workspace / rel).is_dir():
                roots.append(rel)
    dependencies = _dependency_names(workspace, roots)
    # Bez stdlib i zależności Pythona: `util/`, `json/` to częściej katalogi projektu.
    dependencies |= NODE_BUILTINS
    index: dict[str, list[str]] = {}
    for entry in tree:
        path = entry.rstrip("/")
        index.setdefault(path.rsplit("/", 1)[-1], []).append(path)
    names = {name: tuple(paths) for name, paths in index.items()}
    tiers: dict[str, str] = {}
    for tier in TIERS:
        base = _normalise_path((path_keys or {}).get(tier, ""))
        if base and base.rstrip("/"):
            tiers[tier] = base.rstrip("/")
    return _Layout(tuple(roots), frozenset(dependencies), tree, names, tiers)


def _described(rel: str, overlay_text: str, project_paths: list[str]) -> bool:
    """Czy overlay albo `paths:` Profilu opisuje katalog pakietu (ścieżką, przodkiem albo globem)."""
    normalized = overlay_text.replace("\\", "/")
    if re.search(rf"(?<![\w-]){re.escape(rel)}/?(?![\w-])", normalized):
        return True
    for value in project_paths:
        value = value.rstrip("/")
        if rel == value or rel.startswith(f"{value}/"):
            return True
    for token in _INLINE_CODE.findall(normalized):
        token = token.rstrip("/")
        if any(ch in token for ch in "*?[") and fnmatch.fnmatch(rel, token):
            return True
    return False


def _package_infos(
    workspace: Path,
    overlay_text: str,
    project_paths: list[str],
) -> list[Finding]:
    """Pakiety workspace'u, których overlay ani Profil nie wymienia — informacja, nie ostrzeżenie."""
    findings: list[Finding] = []
    for rel in _package_dirs(workspace, _workspace_patterns(workspace)):
        if _described(rel, overlay_text, project_paths):
            continue
        findings.append(
            Finding(
                "info",
                OVERLAY_FILE,
                None,
                f"katalog `{rel}/` z workspace'u nie jest opisany w `.ai/project.md` ani w `paths:` Profilu",
                "undescribed-package",
            )
        )
    return findings


def _find_ponytail_hook_files(claude_home: Path) -> list[Path] | None:
    """Znajdź pliki hooków zainstalowanego pluginu ponytail w Claude Code."""
    installed_file = claude_home / "plugins" / "installed_plugins.json"
    if installed_file.is_file():
        try:
            data = json.loads(installed_file.read_text(encoding="utf-8"))
            plugins = data.get("plugins", {})
            for key, entries in plugins.items():
                if key == "ponytail" or key.startswith("ponytail@"):
                    if isinstance(entries, list):
                        for entry in entries:
                            install_path = entry.get("installPath")
                            if install_path:
                                hooks_dir = Path(install_path) / "hooks"
                                if hooks_dir.is_dir():
                                    return list(hooks_dir.glob("*.*")) or None
                                if Path(install_path).is_dir():
                                    return list(Path(install_path).glob("*.*")) or None
        except (OSError, ValueError):
            pass

    market_ponytail = claude_home / "plugins" / "marketplaces" / "ponytail"
    if (market_ponytail / "hooks").is_dir():
        return list((market_ponytail / "hooks").glob("*.*")) or None
    cache_ponytail = claude_home / "plugins" / "cache" / "ponytail"
    if cache_ponytail.is_dir():
        hooks = list(cache_ponytail.rglob("hooks/*.*"))
        if hooks:
            return hooks

    return None


def _check_ponytail(
    workspace: Path,
    kit_root: Path | None,
    claude_home: Path,
    configured_clients: set[str],
) -> list[Finding]:
    """
    Ostrzeżenia o zawężeniu pluginu ponytail w Claude Code (#316).

    Hooki zainstalowanego ponytaila bez `PONYTAIL_SUBAGENT_MATCHER` → zawężenie nie działa.
    Ręczny matcher (`.claude/settings.local.json`, potem `.claude/settings.json`), który przepuszcza agentów procedur kita albo
    nie jest poprawnym regexem → ostrzeżenie. Bez ponytaila i bez ręcznego matchera nic.
    """
    findings: list[Finding] = []
    if "claude" not in configured_clients:
        return findings

    hook_files = _find_ponytail_hook_files(claude_home)
    if hook_files is not None:
        has_matcher_ref = False
        for f in hook_files:
            try:
                if "PONYTAIL_SUBAGENT_MATCHER" in f.read_text(encoding="utf-8", errors="replace"):
                    has_matcher_ref = True
                    break
            except OSError:
                continue
        if not has_matcher_ref:
            findings.append(
                Finding(
                    severity="warning",
                    file=".claude/settings.local.json",
                    line=None,
                    message="zainstalowany plugin ponytail nie obsługuje PONYTAIL_SUBAGENT_MATCHER w swoich hookach — zawężenie do agentów kodu przestało działać",
                    kind="ponytail-matcher-unsupported",
                )
            )

    # Claude Code: settings.local.json (tu kit trzyma matcher) wygrywa z settings.json.
    source, user_matcher = None, None
    for rel in (".claude/settings.local.json", ".claude/settings.json"):
        try:
            data = json.loads((workspace / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        env = data.get("env") if isinstance(data, dict) else None
        if isinstance(env, dict) and MATCHER_KEY in env:
            source, user_matcher = rel, env[MATCHER_KEY]
            break
    if source is not None and isinstance(user_matcher, str) and user_matcher:
        procedures: list[str] = procedure_agents(kit_root / AGENT_TEMPLATES) if kit_root else []
        try:
            re_m: re.Pattern[str] = re.compile(str(user_matcher), re.IGNORECASE)
        except re.error:
            findings.append(
                Finding(
                    severity="warning",
                    file=source,
                    line=None,
                    message=f"nieprawidłowy regex w PONYTAIL_SUBAGENT_MATCHER: '{user_matcher}'",
                    kind="ponytail-matcher-invalid-regex",
                )
            )
        else:
            leaked = [p for p in procedures if re_m.search(p)]
            if leaked:
                sample = ", ".join(leaked[:3])
                findings.append(
                    Finding(
                        severity="warning",
                        file=source,
                        line=None,
                        message=f"ręczna wartość PONYTAIL_SUBAGENT_MATCHER nie wyklucza agentów procedur ({sample}) — ponytail trafi do procedur",
                        kind="ponytail-matcher-leaks-procedures",
                    )
                )

    return findings


def _kit_copy_findings(workspace: Path) -> list[Finding]:
    """Ręczna zmiana Kit Copy: bieżący hash różni się od Bootstrap Stamp i od ``HEAD`` (#613).

    Pliki zgodne z ``HEAD``, a niezgodne ze Stampem, przyszły z commitem (np. reload zrobiony
    w innym worktree), więc dają razem jedno ostrzeżenie o nieaktualnym Stampie (#822).
    Bez stampu, bez pola ``copies`` albo z nieczytelnym JSON-em nie ma zgłoszeń — stan
    nieznany nie blokuje (ADR-0020). Plik nieobecny albo objęty ``.gitignore`` pomijamy.

    Args:
        workspace: Root repo aplikacji.

    Returns:
        list[Finding]: Najwyżej jedno ostrzeżenie o Stampie, potem po jednym na zmienioną
            Kit Copy, posortowane po ścieżce.
    """
    try:
        stamp = json.loads((workspace / STAMP_REL_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    copies = stamp.get("copies") if isinstance(stamp, dict) else None
    if not isinstance(copies, dict) or not copies:
        return []
    current = kit_copies.current_hashes(workspace, sorted(copies))
    changed = [rel for rel in sorted(copies) if rel in current and current[rel] != copies[rel]]
    committed = kit_copies.head_hashes(workspace, changed)
    edited = [rel for rel in changed if committed.get(rel) != current[rel]]
    findings = []
    if stale := [rel for rel in changed if rel not in edited]:
        sample = ", ".join(stale[:5])
        if len(stale) > 5:
            sample += f" i {len(stale) - 5} więcej"
        findings.append(
            Finding(
                "warning",
                STAMP_REL_PATH,
                None,
                f"Bootstrap Stamp nieaktualny — Kit Copy zgodne z HEAD, ale nie ze stampem: {sample}; "
                "uruchom `kit-ai reload`. Jeśli zmiana w commicie była ręczna, reload ją nadpisze: "
                "sprawdź `git diff` po reloadzie",
                "kit-stamp-stale",
            )
        )
    for rel in edited:
        if rel in PROJECT_BLOCKS:
            hint = f"własne reguły trzymaj w bloku project:{PROJECT_BLOCKS[rel]}"
        else:
            hint = "poprawkę zrób w kicie (templates/) i zrób reload"
        findings.append(
            Finding(
                "warning",
                rel,
                None,
                f"Kit Copy zmieniona ręcznie — następny bootstrap nadpisze zmianę; {hint}",
                "kit-copy-drift",
            )
        )
    return findings


def run_doctor(
    workspace: Path,
    kit_root: Path | None = None,
    *,
    clients: str = "all",
    verbose: bool = False,
    claude_home: Path | None = None,
) -> DoctorReport:
    """
    Sprawdź, czy reguły projektu nie wskazują nieistniejących ścieżek i komend.

    Args:
        workspace: Root repo aplikacji.
        kit_root: Root kita. Równy ``workspace`` = repo kita (sprawdza też komendy
            w szablonach agentów); inny — repo aplikacji (pomija tylko pliki
            wyłącznie kitowe); ``None`` — bez wiedzy o kicie.
        clients: Wartość ``clients:`` z Profilu (``all`` albo lista po przecinku).
        verbose: ``info`` z listą kandydatów, gdy ścieżka pasuje do kilku miejsc (#268).
        claude_home: Katalog Claude Code z pluginami (domyślnie ``$CLAUDE_HOME`` albo
            ``~/.claude``) — do sprawdzenia ponytaila (#316).

    Returns:
        DoctorReport: Ostrzeżenia i informacje w kolejności plików; pusty raport,
            gdy wszystko się zgadza. Funkcja nie rzuca wyjątków od I/O.
    """
    workspace = workspace.resolve()
    findings: list[Finding] = []
    reported: set[tuple[str, int, str]] = set()
    is_kit = kit_root is not None and kit_root.resolve() == workspace
    if claude_home is None:
        claude_home = Path(os.environ["CLAUDE_HOME"]) if "CLAUDE_HOME" in os.environ else Path.home() / ".claude"

    try:
        configured = set(expand_clients(parse_clients(clients)))
    except ValueError:
        configured = set(expand_clients(parse_clients("all")))
        findings.append(
            Finding(
                "info",
                ".ai/project.profile.yaml",
                None,
                f"nieprawidłowe `clients: {clients}` — sprawdzam jak `all`",
                "invalid-clients",
            )
        )
    clients_label = ", ".join(sorted(configured))

    overlay_text = ""
    project_paths: list[str] = []
    profile_keys: dict[str, str] = {}
    tree = _tree(workspace)
    profile_file = workspace / PROFILE_FILE
    if profile_file.is_file():
        profile_text = _read(profile_file)
        try:
            entries = profile_path_entries(profile_text)
        except ValueError as err:
            findings.append(
                Finding("warning", PROFILE_FILE, None, f"Profil: {err}", "invalid-paths-config")
            )
        else:
            profile_keys = {key: value for _, key, value in entries}
            path_findings, project_paths = _project_path_findings(
                workspace, PROFILE_FILE, entries, reported, tree
            )
            findings.extend(path_findings)
    overlay = workspace / OVERLAY_FILE
    if overlay.is_file():
        overlay_text = _read(overlay)
        if entries := overlay_path_entries(overlay_text):
            findings.append(
                Finding(
                    "warning",
                    OVERLAY_FILE,
                    entries[0][0],
                    PATHS_MIGRATION,
                    "deprecated-overlay-paths",
                )
            )
        path_findings, legacy_paths = _project_path_findings(
            workspace, OVERLAY_FILE, entries, reported, tree
        )
        findings.extend(path_findings)
        project_paths.extend(legacy_paths)
    path_keys = merge_paths(profile_keys, overlay_text)
    layout = _layout(workspace, project_paths, tree, path_keys)
    findings.extend(_path_key_findings(workspace, kit_root, path_keys, layout))

    available = _command_names(workspace, configured, is_kit=is_kit)
    if has_command(workspace, kit_root, "kit-check"):
        fix = f"`{DOCTOR_CHECK_COMMAND}` (na czystym drzewie bez lokalnych commitów na bazie)"
    elif has_command(workspace, kit_root, "kit-project-edit"):
        fix = f"`{DOCTOR_FIX_COMMAND}`"
    else:
        fix = DOCTOR_MANUAL_FIX
    for rel in RULE_FILES:
        path = workspace / rel
        if not path.is_file():
            continue
        text = _read(path)
        skip_lines = _kit_template_lines(rel, text, kit_root, is_kit=is_kit, paths=path_keys)
        if rel == "AGENTS.md":
            # Brief jest generowany z Profilu — jego ``origin/dev`` czy ścieżki z overlayu
            # nie są regułami projektu, które doctor ma naprawiać (#307).
            skip_lines |= _brief_lines(text)
        filtered = set() if is_kit else _filtered_template_lines(rel, text, workspace, kit_root)
        if rel == "AGENTS.md":
            skip_lines |= filtered
        uncertain = _uncertain_migration(rel, text, kit_root, is_kit=is_kit, paths=path_keys, fix=fix)
        stale: set[int] = set()
        if uncertain is not None:
            # Jedno zbiorcze zgłoszenie: szablonową część pliku (wszystko poza
            # propozycją) wyciszamy — tę odświeży reload po przeniesieniu linii.
            findings.append(uncertain)
            # Sekcja odłożona przez migrację (``## Agent skills``) nie jest szablonem —
            # jej zgłoszenia zostają jak bez migracji.
            own = {line.strip() for line in (uncertain.value or "").splitlines()}
            aside = _aside_lines(rel, text)
            skip_lines = (skip_lines & aside) | {
                number
                for number, line in enumerate(text.splitlines(), start=1)
                if number not in aside and line.strip() not in own
            }
        else:
            stale = _stale_kit_lines(rel, text, kit_root, is_kit=is_kit, paths=path_keys) - filtered
        if stale:
            skip_lines |= stale
            findings.append(
                Finding(
                    "warning",
                    rel,
                    None,
                    f"{_plural(len(stale), 'linia', 'linie', 'linii')} ze starej wersji "
                    f"szablonu kita — odśwież plik ({fix})",
                    "stale-kit-content",
                )
            )
        findings.extend(
            _path_findings(
                rel,
                text,
                workspace,
                reported,
                skip_lines=skip_lines,
                clients=configured,
                kit_root=kit_root,
                is_kit=is_kit,
                layout=layout,
                verbose=verbose,
            )
        )
        findings.extend(_command_findings(rel, text, available, clients_label, skip_lines | filtered))

    stale_brief = _stale_brief_finding(workspace, kit_root, is_kit=is_kit)
    if stale_brief is not None:
        findings.append(stale_brief)

    if is_kit:
        templates = workspace / AGENT_TEMPLATES
        if templates.is_dir():
            for path in sorted(templates.glob("*.md")):
                rel = path.relative_to(workspace).as_posix()
                template_text = _read_template(path)
                findings.extend(
                    _command_findings(rel, template_text, available, clients_label)
                )

    findings.extend(_package_infos(workspace, overlay_text, project_paths))
    if path_rules(overlay_text):
        findings.append(Finding("warning", ".ai/project.md", None, GATES_MIGRATION, "deprecated-overlay-gates"))

    profile_path = workspace / ".ai" / "project.profile.yaml"
    if profile_path.is_file():
        profile_content = _read(profile_path)
        has_worktree = any(line.strip() == "worktree:" for line in profile_content.splitlines())
        try:
            profile_data = yaml.safe_load(profile_content)
        except yaml.YAMLError:
            profile_data = None
        if isinstance(profile_data, dict):
            try:
                validate_gate_config(profile_data)
            except ValueError as err:
                findings.append(
                    Finding("warning", ".ai/project.profile.yaml", None, f"Profil: {err}", "invalid-gates-config")
                )
            for warning in parse_tools(profile_data).warnings:
                findings.append(
                    Finding("warning", ".ai/project.profile.yaml", None, warning, "invalid-tools-config")
                )
            if kit_root is not None and "game" in profile_data:
                try:
                    catalog = load_gamedev_catalog(kit_root)
                    game_warnings = parse_game(profile_data, catalog).warnings
                except (FileNotFoundError, ValueError) as err:
                    game_warnings = (f"game: {err}",)
                for warning in game_warnings:
                    findings.append(
                        Finding("warning", ".ai/project.profile.yaml", None, warning, "invalid-game-config")
                    )
        if kit_root is not None:
            try:
                selected_commands(profile_content, kit_root)
                effective_domains(profile_content, kit_root, profile_path=profile_path)
            except SelectionError as err:
                findings.append(
                    Finding("warning", ".ai/project.profile.yaml", None, f"Profil: {err}", "invalid-commands-config")
                )
        parsed_wt = parse_worktree_section(profile_content)
        for warning in parsed_wt.get("warnings", []):
            findings.append(
                Finding(
                    "warning",
                    ".ai/project.profile.yaml",
                    None,
                    warning,
                    "invalid-worktree-config",
                )
            )
        if has_worktree or (workspace / ".ai" / "worktree.json").is_file():
            drift_msgs = check_worktree_drift(workspace, profile_path)
            for msg in drift_msgs:
                findings.append(
                    Finding(
                        "warning",
                        ".ai/worktree.json",
                        None,
                        msg,
                        "stale-worktree-config",
                    )
                )

    if (workspace / ".ai" / "worktree.mjs").is_file():
        for hook_path, msg in check_worktree_hook(workspace, kit_root):
            rel = hook_path.relative_to(workspace).as_posix() if hook_path.is_relative_to(workspace) else str(hook_path)
            findings.append(Finding("warning", rel, None, msg, "missing-worktree-hook"))

    findings.extend(_kit_copy_findings(workspace))
    findings.extend(
        _check_ponytail(
            workspace=workspace,
            kit_root=kit_root,
            claude_home=claude_home,
            configured_clients=configured,
        )
    )
    return DoctorReport(tuple(dict.fromkeys(findings)))
