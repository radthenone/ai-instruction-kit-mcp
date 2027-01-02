"""CLI ``kit-ai`` — instalacja, odświeżenie, usunięcie i status kita w repo aplikacji.

Konfiguracja projektu żyje wyłącznie w Profilu (`.ai/project.profile.yaml`, ADR-0007).
``install`` zakłada Profil i robi Bootstrap, ``reload`` robi Bootstrap z istniejącego
Profilu. Logika siedzi w funkcjach, które woła też serwer MCP (``reload_workspace``),
żeby CLI i narzędzie nie rozjechały się w tym, co zapisują.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from guides import configure_logging, get_version
from guides.bootstrap import (
    _STAMP_REL,
    _STAMP_TIME,
    KIT_SURFACE,
    BootstrapError,
    BootstrapPlan,
    plan_bootstrap,
    run_bootstrap,
)
from guides.clients import (
    KNOWN_CLIENTS,
    expand_clients,
    format_clients_arg,
    parse_clients,
    profile_clients_arg,
)
from guides.cloud import DEFAULT_TIMEOUT_MINUTES, CloudArgumentParser, run_cloud, timeout_minutes
from guides.command_selection import (
    DOCTOR_CHECK_COMMAND,
    DOCTOR_FIX_COMMAND,
    DOCTOR_MANUAL_FIX,
    SelectionError,
    has_command,
    selected_commands,
    validate_argument,
)
from guides.council import ProfileError
from guides.doctor import run_doctor
from guides.host_profile import get_host_profile
from guides.issue_stats import run_issue_stats, run_issue_waves
from guides.kit_env import server_args, sync_dependencies
from guides.kit_status import STAMP_REL_PATH, _git, check_kit_updates, direct_url_info
from guides.labels import LabelsError, ensure_labels
from guides.manifest import find_kit_root, load_manifest
from guides.issue_run import (
    BRIEF_ROLES,
    FAILURE_REASONS,
    brief,
    build_plan,
    gates_for,
    limit,
    next_step,
    read_state,
    render_gates,
    render_report,
    run_gates,
    set_fields,
    start_night,
    tick,
    watchdog,
    wave_view,
)
from guides.night_ctx import render_night_ctx
from guides.pr_stats import run_pr_stats
from guides.resolver import PROFILE_REL_PATH, normalize_language
from guides.retro import (
    default_cache_root,
    default_night_root,
    default_opencode_log,
    default_projects_root,
    scan_command,
)
from guides.retro_report import report_command

logger = logging.getLogger(__name__)

DEFAULT_GIT_SOURCE = "git+https://github.com/radthenone/ai-instruction-kit-mcp.git"
SERVER_NAME = "kit-ai-mcp"

# Gdzie Bootstrap kładzie konfigurację MCP każdego klienta.
CLIENT_MCP_FILES: dict[str, str] = {
    "claude": ".mcp.json",
    "codex": ".codex/config.toml",
    "antigravity": ".agents/mcp_config.json",
    "opencode": "opencode.json",
}

# Zacommitowany plik kita, po którym poznać klienta bez Profilu i stampu (stamp jest
# w .gitignore, więc świeży klon i worktree go nie mają). Ścieżki jak w
# `prune_tier_agents` w bootstrap-project.sh.
CLIENT_KIT_MARKERS: dict[str, str] = {
    "claude": ".claude/agents/git-start.md",
    "codex": ".codex/skills/git-start/SKILL.md",
    "antigravity": ".agents/hooks/invoke-hook.js",
    "opencode": ".opencode/commands/kit-ai/git-start.md",
}


# Klucze Profilu kopiowane przez `kit-ai install --from <repo>` (#915).
SHARED_PROFILE_KEYS: tuple[str, ...] = (
    "language",
    "clients",
    "codegraph_clients",
    "integrations",
    "targets",
    "agents",
    "sizes",
    "council",
    "parallel",
)

# Podzbiór kopiowany jako gotowe bloki YAML (`language` i `clients` mają osobną
# kolejność: flaga CLI → `--from` → szablon).
_SHARED_BLOCK_KEYS: tuple[str, ...] = (
    "codegraph_clients",
    "integrations",
    "targets",
    "agents",
    "sizes",
    "council",
    "parallel",
)


class SetupError(RuntimeError):
    """Instalacja albo odświeżenie kita nie może się wykonać."""


@dataclass(frozen=True)
class SharedProfile:
    """Wspólne ustawienia Profilu odczytane z innego projektu (``--from``)."""

    language: str | None
    clients: str | None
    blocks: dict[str, list[str]]
    values: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class KitSource:
    """Skąd klient MCP ma uruchamiać serwer: lokalny klon albo URL gita."""

    value: str
    is_clone: bool


@dataclass(frozen=True)
class WorkspaceSettings:
    """Ustawienia instalacji czytane z Profilu (albo ze starego stampu)."""

    language: str
    clients: str
    migrated: bool = False


def kit_source(kit_root: Path) -> KitSource:
    """
    Ustal źródło kita dla konfiguracji klienta.

    Klon (katalog z ``.git``) → ``uv run --no-sync --project <klon>``. Pakiet z koła → URL gita
    z metadanych instalacji (``direct_url.json``) z przypiętym ref-em, a gdy ich brak —
    domyślne repo kita.

    Args:
        kit_root: Root kita, z którego działa CLI.

    Returns:
        KitSource: Wartość dla ``--from`` w Bootstrapie i tryb.
    """
    if (kit_root / ".git").exists():
        return KitSource(value=str(kit_root), is_clone=True)
    info = direct_url_info()
    vcs = info.get("vcs_info") or {}
    url = str(info.get("url") or "")
    if vcs.get("vcs") == "git" and url:
        ref = vcs.get("requested_revision") or vcs.get("commit_id")
        source = f"git+{url}" if not url.startswith("git+") else url
        return KitSource(value=f"{source}@{ref}" if ref else source, is_clone=False)
    return KitSource(value=DEFAULT_GIT_SOURCE, is_clone=False)


def mcp_server_entry(source: KitSource, *, language: str, clients: str, workspace: Path) -> dict:
    """
    Wpis serwera MCP do wklejenia w konfigurację klienta (format ``mcpServers``).

    Bez Stacków i codegenu — te serwer czyta z Profilu, więc zmiana Profilu nie
    wymaga zmiany konfiguracji klienta.

    Args:
        source: Źródło kita (wynik :func:`kit_source`).
        language: Język prozy.
        clients: Wartość ``--clients``.
        workspace: Absolutna ścieżka repo aplikacji.

    Returns:
        dict: ``{"command": …, "args": [...]}``.
    """
    tail = ["--language", language, "--clients", clients]
    if source.is_clone:
        args = [*server_args(source.value), *tail, "--kit-root", source.value]
        command = "uv"
    else:
        args = ["--from", source.value, "guides-mcp", *tail]
        command = "uvx"
    return {"command": command, "args": [*args, "--workspace", workspace.as_posix()]}


def to_path(raw: str, *, windows: bool = os.name == "nt") -> Path:
    """
    Ścieżka z linii poleceń: ``M:/…``, Git Bash ``/m/…`` albo linuksowa.

    Python na Windows nie zna konwencji MSYS — ``/m/projects`` byłoby katalogiem
    ``\\m\\projects`` na bieżącym dysku, więc literę dysku odtwarzamy sami.
    """
    match = re.match(r"^/([a-zA-Z])(/.*)?$", raw)
    if windows and match:
        raw = f"{match.group(1).upper()}:{match.group(2) or '/'}"
    return Path(raw).expanduser()


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _committed_clients(workspace: Path) -> list[str]:
    return [cid for cid, rel in CLIENT_KIT_MARKERS.items() if (workspace / rel).is_file()]


def is_kit_repo(path: Path) -> bool:
    """Repo samego kita (rejestr modułów + szablony agentów), niezależnie od tego, skąd działa CLI."""
    return (path / "manifest.yaml").is_file() and (path / "templates" / "shared" / "agents").is_dir()


def own_kit_root(workspace: Path, kit_root: Path) -> Path:
    """
    Kit, z którym porównywać i z którego odświeżać ``workspace``.

    Repo kita jest źródłem samego siebie. Koło z ``uv tool`` bywa starsze od checkoutu —
    reload z niego cofnąłby kopie agentów, a status mówiłby "aktualny" wobec starego koła.
    """
    return workspace if is_kit_repo(workspace) else kit_root


def _has_kit(workspace: Path) -> bool:
    return (
        (workspace / PROFILE_REL_PATH).is_file()
        or (workspace / STAMP_REL_PATH).is_file()
        or bool(_committed_clients(workspace))
    )


def _continues_yaml_block(line: str) -> bool:
    return not line.strip() or line[0] in " \t#" or line.startswith("- ") or line == "-"


def _yaml_block_range(lines: list[str], key: str, *, last: bool = False) -> tuple[int, int] | None:
    """Zakres linii bloku ``key:`` najwyższego poziomu, bez pustych linii i komentarzy na końcu."""
    pattern = re.compile(rf"^{re.escape(key)}:(?:[ \t]|$)")
    matches = [i for i, line in enumerate(lines) if pattern.match(line)]
    if not matches:
        return None
    start = matches[-1] if last else matches[0]
    end = start + 1
    while end < len(lines) and _continues_yaml_block(lines[end]):
        end += 1
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
        end -= 1
    return start, end


def _yaml_values_equal(left: Any, right: Any) -> bool:
    """Porównaj wartości YAML bez mieszania ``bool`` z ``int``."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _yaml_values_equal(left[k], right[k]) for k in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _yaml_values_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return bool(left == right)


class _ProfileSafeDumper(yaml.SafeDumper):
    """SafeDumper zgodny z parserem ``model_tiers.py``: wcięte listy, ``options:`` inline, bez aliasów."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> Any:
        return super().increase_indent(flow, False)

    def ignore_aliases(self, data: Any) -> bool:
        return True


def _represent_profile_dict(dumper: _ProfileSafeDumper, data: dict[Any, Any]) -> yaml.MappingNode:
    items = []
    for k, v in data.items():
        key_node = dumper.represent_data(k)
        if k == "options" and isinstance(v, list):
            seq_items = [
                dumper.represent_mapping("tag:yaml.org,2002:map", item.items(), flow_style=True)
                if isinstance(item, dict)
                else dumper.represent_data(item)
                for item in v
            ]
            value_node = yaml.SequenceNode("tag:yaml.org,2002:seq", seq_items, flow_style=True)
        else:
            value_node = dumper.represent_data(v)
        items.append((key_node, value_node))
    return yaml.MappingNode("tag:yaml.org,2002:map", items)


_ProfileSafeDumper.add_representer(dict, _represent_profile_dict)


def _dump_yaml_block(key: str, value: Any) -> list[str]:
    dumped = yaml.dump(
        {key: value},
        Dumper=_ProfileSafeDumper,
        allow_unicode=True,
        sort_keys=False,
        width=100000,
    )
    return dumped.rstrip("\n").splitlines()


def _raw_block_matches(raw_block: list[str], key: str, expected: Any) -> bool:
    try:
        parsed = yaml.safe_load("\n".join(raw_block))
    except yaml.YAMLError:
        return False
    return isinstance(parsed, dict) and key in parsed and _yaml_values_equal(parsed[key], expected)


def _validate_bootstrap_profile(profile_text: str, source_path: Path | None) -> None:
    """Sprawdź bloki ``targets``/``agents`` tym samym parserem, którego używa Bootstrap."""
    from model_tiers import parse_profile

    try:
        parse_profile(profile_text)
    except ProfileError as exc:
        where = f" (źródło: `{source_path}`)" if source_path is not None else ""
        raise SetupError(f"Profil odrzucony przez walidator Bootstrapu{where}: {exc}") from exc


def read_shared_profile(source_repo: Path) -> SharedProfile:
    """
    Odczytaj i zwaliduj wspólne ustawienia Profilu z innego projektu (``--from``).

    Args:
        source_repo: Ścieżka repo źródłowego (katalog zawierający ``.ai/project.profile.yaml``).

    Returns:
        SharedProfile: Znormalizowane ``language`` / ``clients`` (lub ``None``), linie bloków
            YAML z :data:`_SHARED_BLOCK_KEYS` oraz ich sparsowane wartości do weryfikacji.

    Raises:
        SetupError: Brak Profilu w źródle, nieczytelny plik, błędny YAML, niepoprawne typy
            ``language`` / ``clients`` albo ``targets`` / ``agents`` odrzucone przez Bootstrap.
    """
    root = source_repo.resolve()
    profile_path = root / PROFILE_REL_PATH
    if not profile_path.is_file():
        raise SetupError(
            f"Brak Profilu w źródle `{root}` (oczekiwano `{PROFILE_REL_PATH.as_posix()}`). "
            "Nie zapisano żadnych plików."
        )
    try:
        text = profile_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise SetupError(f"Nie można odczytać Profilu `{profile_path}`: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SetupError(f"Nieprawidłowy YAML w `{profile_path}`: {exc}") from exc
    if not isinstance(data, dict):
        raise SetupError(
            f"Nieprawidłowy YAML w `{profile_path}`: Profil musi być mapą klucz: wartość."
        )

    language: str | None = None
    if "language" in data and data["language"] is not None:
        if not isinstance(data["language"], str):
            raise SetupError(
                f"Nieprawidłowa wartość `language` w `{profile_path}`: oczekiwano napisu."
            )
        language = normalize_language(data["language"])

    clients: str | None = None
    if "clients" in data and data["clients"] is not None:
        if not isinstance(data["clients"], (str, list)):
            raise SetupError(
                f"Nieprawidłowa wartość `clients` w `{profile_path}`: oczekiwano napisu lub listy."
            )
        try:
            clients = profile_clients_arg(data["clients"])
        except ValueError as exc:
            raise SetupError(f"Nieprawidłowe `clients` w `{profile_path}`: {exc}") from exc

    lines = text.splitlines()
    blocks: dict[str, list[str]] = {}
    values: dict[str, Any] = {}
    for key in _SHARED_BLOCK_KEYS:
        if key not in data or data[key] is None:
            continue
        expected = data[key]
        values[key] = expected
        span = _yaml_block_range(lines, key, last=True)
        if span is not None:
            raw_block = lines[span[0] : span[1]]
            if _raw_block_matches(raw_block, key, expected):
                blocks[key] = raw_block
                continue
        blocks[key] = _dump_yaml_block(key, expected)

    checked_lines = [*blocks.get("targets", []), *blocks.get("agents", [])]
    if checked_lines:
        _validate_bootstrap_profile("\n".join(checked_lines) + "\n", profile_path)
    return SharedProfile(language=language, clients=clients, blocks=blocks, values=values)


def _apply_shared_blocks(lines: list[str], blocks: dict[str, list[str]]) -> list[str]:
    """Podmień albo wstaw skopiowane bloki YAML z zachowaniem komentarzy szablonu."""
    result = list(lines)
    missing: list[list[str]] = []
    for key in _SHARED_BLOCK_KEYS:
        block = blocks.get(key)
        if not block:
            continue
        span = _yaml_block_range(result, key)
        if span is not None:
            result[span[0] : span[1]] = block
        else:
            missing.append(block)
    if missing:
        insertion: list[str] = []
        for block in missing:
            if insertion:
                insertion.append("")
            insertion.extend(block)
        overlays_span = _yaml_block_range(result, "overlays")
        if overlays_span is not None:
            idx = overlays_span[0]
            result[idx:idx] = [*insertion, ""]
        else:
            if result and result[-1].strip():
                result.append("")
            result.extend(insertion)
    return result


def _compose_profile_text(
    workspace: Path,
    kit_root: Path,
    *,
    language: str,
    clients: str,
    commands: str,
    blocks: dict[str, list[str]] | None,
) -> str:
    lines = []
    template = (kit_root / "templates" / "project.profile.yaml").read_text(encoding="utf-8")
    manifest_path = kit_root / "manifest.yaml"
    if manifest_path.is_file():
        template = load_manifest(kit_root).resolve_text(template, "shared")
    else:
        template = template.replace("@KIT_CMD_PREFIX@", "/").replace("@KIT_NAME_PREFIX@", "")
    for line in template.splitlines():
        if line.startswith("name: "):
            line = f"name: {workspace.name}"
        elif line.startswith("language: "):
            line = f"language: {language}"
        elif line.startswith("clients: "):
            line = f"clients: {clients}"
            if commands != "all":
                line += f"\ncommands: [{', '.join(commands.split(','))}]"
        lines.append(line)
    if blocks:
        lines = _apply_shared_blocks(lines, blocks)
    return "\n".join(lines) + "\n"


def render_profile(
    workspace: Path,
    kit_root: Path,
    *,
    language: str,
    clients: str,
    commands: str = "all",
    shared: SharedProfile | None = None,
    shared_blocks: dict[str, list[str]] | None = None,
    source_path: Path | None = None,
) -> str:
    """
    Złóż i zweryfikuj treść nowego Profilu bez zapisu na dysk.

    Dla ``shared`` (``--from``) parsuje złożony YAML, porównuje każdy kopiowany klucz
    ze źródłem (przy różnicy lub błędzie zastępuje go przez ``yaml.safe_dump`` i sprawdza
    ponownie) oraz waliduje bloki ``targets`` / ``agents`` parserem Bootstrapu.
    """
    blocks = dict(shared.blocks if shared is not None else (shared_blocks or {}))
    rendered = _compose_profile_text(
        workspace,
        kit_root,
        language=language,
        clients=clients,
        commands=commands,
        blocks=blocks or None,
    )
    if shared is not None and shared.values:
        try:
            composed = yaml.safe_load(rendered)
        except yaml.YAMLError:
            composed = None
        if not isinstance(composed, dict):
            mismatched = list(shared.values)
        else:
            mismatched = [
                key
                for key, expected in shared.values.items()
                if key not in composed or not _yaml_values_equal(composed[key], expected)
            ]
        if mismatched:
            for key in mismatched:
                blocks[key] = _dump_yaml_block(key, shared.values[key])
            rendered = _compose_profile_text(
                workspace,
                kit_root,
                language=language,
                clients=clients,
                commands=commands,
                blocks=blocks,
            )
            try:
                composed = yaml.safe_load(rendered)
            except yaml.YAMLError as exc:
                raise SetupError(
                    f"Nie można bezpiecznie złożyć Profilu z `{source_path}`: {exc}"
                ) from exc
            if not isinstance(composed, dict):
                raise SetupError(
                    f"Nie można bezpiecznie złożyć Profilu z `{source_path}`: wynik nie jest mapą YAML."
                )
            still_bad = [
                key
                for key, expected in shared.values.items()
                if key not in composed or not _yaml_values_equal(composed[key], expected)
            ]
            if still_bad:
                raise SetupError(
                    f"Wynikowy Profil różni się od źródła `{source_path}` dla kluczy: "
                    + ", ".join(still_bad)
                )
    if shared is not None:
        _validate_bootstrap_profile(rendered, source_path)
    return rendered


def write_profile(
    workspace: Path,
    kit_root: Path,
    *,
    language: str,
    clients: str,
    commands: str = "all",
    shared: SharedProfile | None = None,
    shared_blocks: dict[str, list[str]] | None = None,
    source_path: Path | None = None,
) -> Path:
    """
    Zapisz Profil z szablonu kita: wszystkie Tiery ``none`` (sam core).

    Args:
        workspace: Repo aplikacji.
        kit_root: Root kita (szablon ``templates/project.profile.yaml``).
        language: Język prozy.
        clients: Wartość ``--clients``.
        commands: Wartość ``--commands`` (#866); ``all`` nie dopisuje klucza.
        shared: Opcjonalny wynik :func:`read_shared_profile` (``--from``) z weryfikacją YAML.
        shared_blocks: Opcjonalne bloki YAML (zgodność wsteczna).
        source_path: Ścieżka Profilu źródłowego do komunikatów błędów.

    Returns:
        Path: Ścieżka zapisanego Profilu.
    """
    rendered = render_profile(
        workspace,
        kit_root,
        language=language,
        clients=clients,
        commands=commands,
        shared=shared,
        shared_blocks=shared_blocks,
        source_path=source_path,
    )
    path = workspace / PROFILE_REL_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rendered, encoding="utf-8", newline="\n")
    return path


def workspace_settings(workspace: Path) -> WorkspaceSettings:
    """
    Język i klienci istniejącej instalacji.

    Profil wygrywa. Bez Profilu — stara konfiguracja (stamp z czasów presetów):
    język i klienci ze stampu, ``migrated=True``. Bez stampu (świeży klon) — klienci
    z zacommitowanych plików kita, język ``pl``.

    Args:
        workspace: Repo aplikacji.

    Returns:
        WorkspaceSettings: Ustawienia do Bootstrapu.

    Raises:
        SetupError: Repo bez Profilu i bez stampu — kit nie był instalowany.
    """
    profile_path = workspace / PROFILE_REL_PATH
    stamp_path = workspace / STAMP_REL_PATH
    profile = _read_yaml(profile_path) if profile_path.is_file() else None
    # Profil sprzed `kit-ai` nie ma `clients:`, a jego `language:` to zawsze `pl` z szablonu
    # — prawdziwe wartości są wtedy tylko w stampie.
    if profile is not None and ("clients" in profile or not stamp_path.is_file()):
        return WorkspaceSettings(
            language=normalize_language(str(profile.get("language") or "pl")),
            clients=profile_clients_arg(profile.get("clients")),
        )
    if stamp_path.is_file():
        try:
            stamp = json.loads(stamp_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            stamp = {}
        stamp = stamp if isinstance(stamp, dict) else {}
        return WorkspaceSettings(
            language=normalize_language(str(stamp.get("language") or "pl")),
            clients=profile_clients_arg(stamp.get("clients")),
            migrated=profile is None,
        )
    # Świeży klon: tylko zacommitowane pliki kita. Języka nie ma skąd wziąć — `pl` jak w install.
    clients = _committed_clients(workspace)
    if clients:
        return WorkspaceSettings(language="pl", clients=profile_clients_arg(clients), migrated=True)
    raise SetupError(
        f"`{workspace}` nie ma kita (brak `{PROFILE_REL_PATH.as_posix()}`, `{STAMP_REL_PATH}` "
        f"i plików kita klientów). Zainstaluj: kit-ai install {workspace}"
    )


def _status_paths(workspace: Path) -> list[str]:
    """Zwróć wszystkie niezacommitowane ścieżki (zmienione, usunięte, nowe; w tym obie z rename)."""
    proc = subprocess.run(
        ["git", "-C", str(workspace), "-c", "core.quotePath=false", "status", "--porcelain=v1", "-z", "-uall"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip() or f"kod {proc.returncode}"
        raise SetupError(f"git status nie powiódł się w `{workspace}`: {detail}")
    tokens = proc.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    paths: set[str] = set()
    idx = 0
    while idx < len(tokens):
        entry = tokens[idx]
        idx += 1
        if len(entry) < 4:
            continue
        status = entry[:2]
        paths.add(entry[3:])
        if "R" in status or "C" in status:
            if idx < len(tokens) and tokens[idx]:
                paths.add(tokens[idx])
            idx += 1
    return sorted(paths)


def _is_kit_surface_path(rel: str) -> bool:
    """Czy ścieżka względna należy do powierzchni kita (``KIT_SURFACE``)."""
    return any(rel == entry or rel.startswith(entry + "/") for entry in KIT_SURFACE)


def _entry_state(path: Path) -> tuple[str, bytes]:
    """Stan wpisu na dysku do dokładnego porównania wyniku reloadu."""
    if path.is_symlink():
        return ("symlink", os.readlink(path).encode("utf-8", errors="surrogateescape"))
    if path.is_file():
        return ("file", path.read_bytes())
    if not path.exists():
        return ("missing", b"")
    return ("other", b"")


def _index_state(workspace: Path, rel: str) -> tuple[str, bytes]:
    """Stan wpisu w indeksie gita (do wykrywania staged zmian użytkownika, np. ``MM``)."""
    staged = subprocess.run(
        ["git", "-C", str(workspace), "ls-files", "--stage", "-z", "--", rel],
        capture_output=True,
        check=False,
    )
    if staged.returncode != 0:
        detail = staged.stderr.decode("utf-8", errors="replace").strip() or f"kod {staged.returncode}"
        raise SetupError(f"git ls-files --stage nie powiódł się w `{workspace}`: {detail}")
    entries = [item for item in staged.stdout.decode("utf-8", errors="surrogateescape").split("\0") if item]
    if not entries:
        return ("missing", b"")
    if len(entries) > 1:
        # Konflikt (stage 1/2/3) — zawsze traktuj jako obcy stan.
        return ("conflict", b"")
    meta, _, _ = entries[0].partition("\t")
    parts = meta.split()
    if len(parts) < 2:
        return ("other", b"")
    mode, oid = parts[0], parts[1]
    if mode not in {"100644", "100755", "120000"}:
        return ("other", b"")
    blob = subprocess.run(
        ["git", "-C", str(workspace), "cat-file", "blob", oid],
        capture_output=True,
        check=False,
    )
    if blob.returncode != 0:
        detail = blob.stderr.decode("utf-8", errors="replace").strip() or f"kod {blob.returncode}"
        raise SetupError(f"git cat-file blob nie powiódł się w `{workspace}`: {detail}")
    kind = "symlink" if mode == "120000" else "file"
    return (kind, blob.stdout)


def _normalise_state(rel: str, state: tuple[str, bytes]) -> tuple[str, bytes]:
    """Dla śledzonego stampu ignoruj ``bootstrapped_at``, tak jak ``plan_bootstrap``."""
    if rel == _STAMP_REL and state[0] == "file":
        return ("file", _STAMP_TIME.sub(b"", state[1]))
    return state


def _safe_extract_tar(tar: tarfile.TarFile, dest: Path, *, use_data_filter: bool = True) -> None:
    """Rozpakuj archiwum tar wyłącznie w obrębie ``dest`` (z bezpiecznym fallbackiem dla Pythona 3.11)."""
    if use_data_filter and hasattr(tarfile, "data_filter"):
        tar.extractall(dest, filter="data")
        return
    dest_root = dest.resolve()
    members = tar.getmembers()
    for member in members:
        member_path = Path(member.name)
        if member_path.is_absolute() or ".." in member_path.parts or member.isdev() or member.isfifo():
            raise SetupError(f"niebezpieczny wpis w archiwum HEAD: `{member.name}`")
        target = (dest_root / member_path).resolve()
        if not target.is_relative_to(dest_root):
            raise SetupError(f"wpis wychodzi poza katalog tymczasowy: `{member.name}`")
        if member.issym():
            link_path = Path(member.linkname)
            if link_path.is_absolute():
                raise SetupError(f"absolutny symlink w archiwum HEAD: `{member.name}`")
            link_target = (target.parent / link_path).resolve()
            if not link_target.is_relative_to(dest_root):
                raise SetupError(f"symlink wychodzi poza katalog tymczasowy: `{member.name}`")
        elif member.islnk():
            link_path = Path(member.linkname)
            if link_path.is_absolute() or ".." in link_path.parts:
                raise SetupError(f"niebezpieczny hardlink w archiwum HEAD: `{member.name}`")
            link_target = (dest_root / link_path).resolve()
            if not link_target.is_relative_to(dest_root):
                raise SetupError(f"hardlink wychodzi poza katalog tymczasowy: `{member.name}`")
    tar.extractall(dest, members=members)


def _extract_head_surface(workspace: Path, dest: Path) -> None:
    """Rozpakuj do ``dest`` istniejące w ``HEAD`` wpisy ``KIT_SURFACE`` bez dotykania drzewa."""
    listed = subprocess.run(
        ["git", "-C", str(workspace), "ls-tree", "--name-only", "-z", "HEAD", "--", *KIT_SURFACE],
        capture_output=True,
        check=False,
    )
    if listed.returncode != 0:
        detail = listed.stderr.decode("utf-8", errors="replace").strip() or f"kod {listed.returncode}"
        raise SetupError(f"git ls-tree HEAD nie powiódł się w `{workspace}`: {detail}")
    existing = [item for item in listed.stdout.decode("utf-8", errors="surrogateescape").split("\0") if item]
    if not existing:
        return
    archive = subprocess.run(
        ["git", "-C", str(workspace), "archive", "--format=tar", "HEAD", "--", *existing],
        capture_output=True,
        check=False,
    )
    if archive.returncode != 0:
        detail = archive.stderr.decode("utf-8", errors="replace").strip() or f"kod {archive.returncode}"
        raise SetupError(f"git archive HEAD nie powiódł się w `{workspace}`: {detail}")
    with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as tar:
        _safe_extract_tar(tar, dest)


def check_dirty_reload(workspace: Path, kit_root: Path) -> dict[str, Any]:
    """
    Sprawdź, czy wszystkie niezacommitowane zmiany pochodzą wyłącznie z ``kit-ai reload``.

    Porównuje każdy zmieniony, usunięty i nieśledzony plik z wynikiem bootstrapu uruchomionego
    w sandboxie na czystym stanie ``HEAD`` (dla ``KIT_SURFACE``). Obejmuje kopie kita, pliki
    scalane (np. ``.claude/settings.json``, ``.agents/hooks.json``, ``.gitattributes``,
    ``.gitignore``, ``CLAUDE.md``, ``docs/agents/*``) oraz pliki usunięte przez reload. Każda
    różnica względem wyniku reloadu — w tym dopisana zmiana użytkownika w pliku scalanym lub
    bloku ``project:*`` albo staged revert — trafia do ``unexpected``.

    Args:
        workspace: Repo aplikacji.
        kit_root: Root kita.

    Returns:
        dict[str, Any]: ``{"clean": bool, "files": list[str], "unexpected": list[str]}``.

    Raises:
        SetupError: Poza repo gita, brak commita ``HEAD`` albo błąd odczytu ``HEAD``.
        BootstrapError: Skrypt Bootstrapu w sandboxie nie wykonał się.
    """
    workspace = workspace.resolve()
    kit_root = own_kit_root(workspace, kit_root)
    dirty = _status_paths(workspace)
    if not dirty:
        return {"clean": True, "files": [], "unexpected": []}

    on_surface: list[str] = []
    unexpected: list[str] = []
    for rel in dirty:
        (on_surface if _is_kit_surface_path(rel) else unexpected).append(rel)
    if not on_surface:
        return {"clean": False, "files": [], "unexpected": sorted(unexpected)}

    head_check = subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", "--verify", "HEAD"],
        capture_output=True,
        check=False,
    )
    if head_check.returncode != 0:
        raise SetupError(f"`{workspace}` nie ma commita HEAD do porównania zmian z reloadem.")

    files: list[str] = []
    with (
        tempfile.TemporaryDirectory(prefix="guides-head-surface-") as head_tmp,
        tempfile.TemporaryDirectory(prefix="guides-reload-check-") as sandbox_tmp,
    ):
        head_dir = Path(head_tmp) / "head"
        sandbox = Path(sandbox_tmp) / "workspace"
        head_dir.mkdir(parents=True)
        _extract_head_surface(workspace, head_dir)
        shutil.copytree(head_dir, sandbox, symlinks=True)

        if not (sandbox / PROFILE_REL_PATH).is_file() and (workspace / STAMP_REL_PATH).is_file():
            (sandbox / STAMP_REL_PATH).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(workspace / STAMP_REL_PATH, sandbox / STAMP_REL_PATH)
        settings = workspace_settings(sandbox)
        if settings.migrated:
            write_profile(sandbox, kit_root, language=settings.language, clients=settings.clients)
        run_bootstrap(
            target=sandbox,
            workspace=workspace,
            kit_root=kit_root,
            clients=settings.clients,
            language=settings.language,
            from_src=kit_source(kit_root).value,
        )

        for rel in on_surface:
            head_state = _normalise_state(rel, _entry_state(head_dir / rel))
            sandbox_state = _normalise_state(rel, _entry_state(sandbox / rel))
            work_state = _normalise_state(rel, _entry_state(workspace / rel))
            index_state = _normalise_state(rel, _index_state(workspace, rel))
            index_ok = index_state in (head_state, sandbox_state)
            if rel == _STAMP_REL and sandbox_state == head_state and work_state == sandbox_state and index_ok:
                # Śledzony stamp różni się wyłącznie polem `bootstrapped_at`.
                continue
            if sandbox_state != head_state and work_state == sandbox_state and index_ok:
                files.append(rel)
            else:
                unexpected.append(rel)

    return {
        "clean": not unexpected,
        "files": sorted(files),
        "unexpected": sorted(unexpected),
    }


def reload_workspace(
    workspace: Path,
    kit_root: Path,
    *,
    dry_run: bool = False,
) -> tuple[WorkspaceSettings, BootstrapPlan | str, str]:
    """
    Bootstrap z istniejącego Profilu — wspólny kod ``kit-ai reload`` i MCP.

    Nie rusza ``.ai/project.md``. Stara konfiguracja (stamp z presetem, brak Profilu)
    dostaje Profil core + none z językiem i klientami ze stampu. W repo kita odświeża
    jego własne kopie agentów z jego własnego drzewa (:func:`own_kit_root`).

    Args:
        workspace: Repo aplikacji albo repo kita.
        kit_root: Root kita.
        dry_run: ``True`` — tylko plan z sandboxu, nic nie zapisuje.

    Returns:
        tuple: ``(ustawienia, plan albo stdout Bootstrapu, podpowiedź commita)``. Podpowiedź
            (:func:`_commit_hint`) jest pusta w dry-runie, poza gitem i gdy reload nic nie zmienił;
            wołający drukuje ją na samym końcu wydruku.

    Raises:
        SetupError: Brak kita w repo.
        BootstrapError: Skrypt Bootstrapu się nie wykonał.
    """
    workspace = workspace.resolve()
    kit_root = own_kit_root(workspace, kit_root)
    settings = workspace_settings(workspace)
    kwargs = {
        "kit_root": kit_root,
        "clients": settings.clients,
        "language": settings.language,
        "from_src": kit_source(kit_root).value,
    }
    if dry_run:
        return settings, plan_bootstrap(workspace_root=workspace, **kwargs), ""
    before = _dirty_kit_files(workspace)
    if settings.migrated:
        write_profile(workspace, kit_root, language=settings.language, clients=settings.clients)
    output = _with_dependencies(run_bootstrap(target=workspace, **kwargs), kit_root)
    return settings, output, _commit_hint(workspace, before, kit_root=kit_root)


def _with_dependencies(output: str, kit_root: Path) -> str:
    """Dograj zależności klonu (start serwera ich nie instaluje, #853) i dopisz komunikat."""
    note = sync_dependencies(kit_root) if kit_source(kit_root).is_clone else ""
    return f"{output.rstrip()}\n\n{note}" if note else output


def _dirty_kit_files(workspace: Path) -> dict[str, bytes | None] | None:
    """
    Niezacommitowane pliki kitowej powierzchni z treścią (``None`` = usunięty).

    Ignorowane przez gita (stamp, konfigi MCP) pomijamy — nie ma czego commitować.

    Returns:
        dict | None: ``{ścieżka: treść}`` albo ``None`` poza repo gita.
    """
    listed = _git(
        workspace, "ls-files", "-z", "--modified", "--deleted", "--others",
        "--exclude-standard", "--", *KIT_SURFACE,
    )
    if listed is None:
        return None
    return {
        rel: (workspace / rel).read_bytes() if (workspace / rel).is_file() else None
        for rel in filter(None, listed.split("\0"))
    }


def _commit_hint(
    workspace: Path, before: dict[str, bytes | None] | None, *, kit_root: Path | None = None
) -> str:
    """Pliki kita, które zmienił ten reload, z podpowiedzią `kit-check` i commita (#281, #914)."""
    after = _dirty_kit_files(workspace)
    if before is None or after is None:
        return ""
    changed = sorted(rel for rel, data in after.items() if rel not in before or before[rel] != data)
    if not changed:
        return ""
    lines = ["Reload zmienił pliki kita:", *(f"  {rel}" for rel in changed)]
    if kit_root is not None and has_command(workspace, kit_root, "kit-check"):
        lines.append(
            "Uruchom `/kit-ai:kit-check`, żeby dowieźć je osobnym PR-em, "
            'albo zacommituj przed następnym `git pull`, np. `git commit -m "chore: sync kit files"`.'
        )
    else:
        lines.append('Zacommituj je przed następnym `git pull`, np. `git commit -m "chore: sync kit files"`.')
    return "\n".join(lines)


def _check_install_target(workspace: Path) -> None:
    """Sprawdź przed zapisem i pytaniami, czy w ``workspace`` wolno zainstalować kita."""
    if is_kit_repo(workspace):
        raise SetupError(f"`{workspace}` to repo kita — instaluj w repo aplikacji.")
    if (workspace / PROFILE_REL_PATH).is_file():
        raise SetupError(
            f"`{workspace}` ma już kita i Profil (`{PROFILE_REL_PATH.as_posix()}`). "
            f"Zmień ustawienia przez `kit-project-edit` albo edytuj plik i uruchom: kit-ai reload {workspace}"
        )
    if _has_kit(workspace):
        raise SetupError(
            f"`{workspace}` ma już kita. Zmień język/klientów/Stacki w "
            f"`{PROFILE_REL_PATH.as_posix()}` i uruchom: kit-ai reload {workspace}"
        )


def install_workspace(
    workspace: Path,
    kit_root: Path,
    *,
    language: str | None = None,
    clients: str | None = None,
    commands: str = "all",
    from_repo: Path | None = None,
) -> str:
    """
    Pierwsza instalacja: Profil core + none, Bootstrap, szablon overlayu.

    Args:
        workspace: Repo aplikacji (zostanie utworzone, gdy go brak).
        kit_root: Root kita.
        language: Język prozy (``None`` → z ``from_repo`` albo ``pl``).
        clients: Wartość ``--clients`` (``None`` → z ``from_repo`` albo ``all``).
        commands: Wartość ``--commands``: grupy, komendy i skille po przecinku albo ``all``.
        from_repo: Opcjonalne repo źródłowe z wspólnymi ustawieniami Profilu (``--from``).

    Returns:
        str: Stdout Bootstrapu.

    Raises:
        SetupError: Repo już ma kita, to repo samego kita, ``commands`` albo Profil w ``from_repo``
            jest niepoprawny.
        BootstrapError: Skrypt Bootstrapu się nie wykonał.
    """
    workspace = workspace.resolve()
    _check_install_target(workspace)
    try:
        commands = validate_argument(commands, kit_root)
    except SelectionError as exc:
        raise SetupError(str(exc)) from exc
    shared = read_shared_profile(from_repo) if from_repo is not None else None
    effective_language = normalize_language(
        language if language is not None else (shared.language if shared else "pl")
    )
    effective_clients = format_clients_arg(
        parse_clients(clients if clients is not None else (shared.clients if shared else "all"))
    )
    source_path = from_repo.resolve() / PROFILE_REL_PATH if from_repo is not None else None
    write_profile(
        workspace,
        kit_root,
        language=effective_language,
        clients=effective_clients,
        commands=commands,
        shared=shared,
        source_path=source_path,
    )
    output = run_bootstrap(
        target=workspace,
        kit_root=kit_root,
        clients=effective_clients,
        language=effective_language,
        from_src=kit_source(kit_root).value,
        with_overlay=True,
    )
    return _with_dependencies(output, kit_root)


def remove_workspace(workspace: Path, kit_root: Path, *, dry_run: bool = False) -> BootstrapPlan | str:
    """
    Usuń z repo pliki kita (``bootstrap-project.sh --remove``).

    Zostają ``.ai/project.md``, pliki użytkownika i pliki tworzone raz, które
    różnią się od szablonu kita.

    Args:
        workspace: Repo aplikacji.
        kit_root: Root kita.
        dry_run: ``True`` — tylko plan z sandboxu, nic nie usuwa.

    Returns:
        BootstrapPlan | str: Plan (dry-run) albo stdout skryptu.

    Raises:
        SetupError: Repo bez kita albo repo to sam kit.
        BootstrapError: Skrypt się nie wykonał.
    """
    workspace = workspace.resolve()
    if is_kit_repo(workspace):
        raise SetupError(f"`{workspace}` to repo kita — remove działa w repo aplikacji.")
    if not _has_kit(workspace):
        raise SetupError(f"`{workspace}` nie ma kita — nie ma czego usuwać.")
    if dry_run:
        return plan_bootstrap(workspace_root=workspace, kit_root=kit_root, remove=True)
    return run_bootstrap(target=workspace, kit_root=kit_root, remove=True)


def install_summary(workspace: Path, kit_root: Path, *, language: str, clients: str) -> str:
    """Podsumowanie po instalacji: JSON serwera MCP i gdzie leży per klient."""
    entry = mcp_server_entry(
        kit_source(kit_root), language=language, clients=clients, workspace=workspace.resolve()
    )
    snippet = json.dumps({"mcpServers": {SERVER_NAME: entry}}, indent=2)
    lines = [
        "",
        "Serwer MCP (JSON do konfiguracji klienta):",
        "",
        snippet,
        "",
        "Gdzie (Bootstrap już to zapisał w repo; wklej ręcznie tylko do konfiguracji globalnej):",
    ]
    lines.extend(
        f"  - {client}: {CLIENT_MCP_FILES[client]}"
        for client in expand_clients(parse_clients(clients))
    )
    lines.extend(
        [
            "",
            "Dalej (przeładuj okno klienta):",
            "  1. Superpowers — Claude Code zaproponuje sam (wpis w .claude/settings.json);",
            "     w pozostałych klientach albo gdy pytanie nie padło:",
            "       /plugin marketplace add obra/superpowers-marketplace",
            "       /plugin install superpowers@superpowers-marketplace",
        ]
    )
    selected = selected_commands((workspace / PROFILE_REL_PATH).read_text(encoding="utf-8"), kit_root)
    if selected is None or "kit-project-begin" in selected:
        lines.append(
            "  2. /kit-ai:kit-project-begin — konfiguracja projektu (Stacki, codegen, .ai/project.md)"
        )
    else:
        lines.append(f"  2. Uzupełnij {PROFILE_REL_PATH.as_posix()} (Stacki, codegen) i .ai/project.md")
    return "\n".join(lines)


def _ask(prompt: str, default: str, valid: Callable[[str], bool], input_fn: Callable[[str], str]) -> str:
    """Zadaj pytanie, aż odpowiedź będzie poprawna; puste albo koniec wejścia = domyślna."""
    while True:
        try:
            answer = input_fn(f"{prompt} ({default}): ").strip() or default
        except EOFError:
            # Windows: stdin z NUL ma isatty() == True, więc pytanie pada bez wejścia.
            print()
            return default
        if valid(answer):
            return answer
        print(f"  Nieprawidłowa wartość: {answer}")


def _valid_clients(value: str) -> bool:
    try:
        parse_clients(value)
    except ValueError:
        return False
    return True


def ask_settings(
    language: str | None,
    clients: str | None,
    *,
    interactive: bool,
    input_fn: Callable[[str], str] = input,
) -> tuple[str, str]:
    """
    Uzupełnij język i klientów: flagi wygrywają, bez TTY — domyślne bez pytań.

    Returns:
        tuple[str, str]: ``(język, wartość --clients)``.
    """
    if language is None and interactive:
        print("1. Język [pl/en]")
        language = _ask("   Język", "pl", lambda v: v.lower() in {"pl", "en"}, input_fn)
        print()
    if clients is None and interactive:
        print(f"2. Klienci ({', '.join(('all', *KNOWN_CLIENTS))} — po przecinku)")
        clients = _ask("   Klienci", "all", _valid_clients, input_fn)
        print()
    return normalize_language(language or "pl"), format_clients_arg(parse_clients(clients))


def _plan_report(plan: BootstrapPlan) -> str:
    lines = ["Dry run — nic nie zapisano."]
    for title, paths in (
        ("Nowe", plan.created),
        ("Nadpisane", plan.modified),
        ("Usunięte", plan.deleted),
    ):
        if paths:
            lines.append(f"{title} ({len(paths)}):")
            lines.extend(f"  - {path}" for path in paths)
    if not plan.touches_disk:
        lines.append("Nic by się nie zmieniło.")
    lines.extend(line for line in plan.script_output.splitlines() if "! commands:" in line)
    return "\n".join(lines)


def doctor_report(
    workspace: Path,
    kit_root: Path,
    clients: str | None = None,
    *,
    as_json: bool = False,
    verbose: bool = False,
) -> str:
    """
    Raport doctora dla repo aplikacji — czytany na końcu reloadu i w statusie.

    Doctor tylko czyta; wynik nigdy nie zmienia kodu wyjścia (issue #242).

    Args:
        workspace: Repo aplikacji.
        kit_root: Root kita (szablony agentów do sprawdzenia komend).
        clients: Wartość ``clients:``; ``None`` — z Profilu, a bez niego ``all``.
        as_json: Wynik maszynowy (``kit-ai doctor --json``, #266) zamiast linii.
        verbose: Lista kandydatów przy ścieżce pasującej do kilku miejsc (``--verbose``, #268).

    Returns:
        str: Linie ``doctor:`` — ostrzeżenia i informacje albo jedna linia o czystym
            wyniku; każdy błąd to linia ``doctor: błąd …``, nigdy wyjątek.
    """
    try:
        if clients is None:
            try:
                clients = workspace_settings(workspace).clients
            except SetupError:
                clients = "all"
        report = run_doctor(
            workspace,
            kit_root=own_kit_root(workspace, kit_root),
            clients=clients,
            verbose=verbose,
        )
        return report.to_json() if as_json else report.render()
    except Exception as exc:  # noqa: BLE001 — doctor nigdy nie blokuje reloadu
        if as_json:
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
        return f"doctor: błąd {type(exc).__name__}: {exc}"


DOCTOR_STATE = ".ai/.kit-doctor.json"


def reload_doctor(
    workspace: Path, kit_root: Path, clients: str, *, dry_run: bool = False
) -> tuple[str, int]:
    """
    Doctor po reloadzie: raport, linia trybu C i plik stanu partii (#266).

    Zgłoszenia do naprawy trafiają do ``.ai/.kit-doctor.json`` (wynik ``--json``), z którego
    tryb C ``/kit-ai:kit-project-edit`` bierze partię; czysty przebieg plik usuwa. Bez tej
    komendy w ``commands:`` (#866) stan ma ``manual_fix``, a linia mówi o ręcznej poprawce.

    Args:
        workspace: Repo aplikacji.
        kit_root: Root kita.
        clients: Wartość ``clients:`` z Profilu.
        dry_run: Bez zapisu pliku stanu.

    Returns:
        tuple[str, int]: Linie ``doctor:`` (z ostatnią „N do naprawy → …”, gdy są
            zgłoszenia do naprawy) i liczba zgłoszeń dla trybu C. Nigdy nie rzuca.
    """
    try:
        report = run_doctor(
            workspace, kit_root=own_kit_root(workspace, kit_root), clients=clients
        )
    except Exception as exc:  # noqa: BLE001 — doctor nigdy nie blokuje reloadu
        return f"doctor: błąd {type(exc).__name__}: {exc}", 0
    # Tylko zgłoszenia, które tryb C naprawia — inaczej przypomnienie wraca po każdym reloadzie.
    count = len(report.fixable)
    resolved_kit = own_kit_root(workspace, kit_root)
    mode_c = has_command(workspace, resolved_kit, "kit-project-edit")
    check_cmd = has_command(workspace, resolved_kit, "kit-check")
    if not dry_run:
        state = workspace / DOCTOR_STATE
        try:
            if count:
                state.parent.mkdir(parents=True, exist_ok=True)
                content = report.to_json()
                extra: dict[str, bool] = {}
                if not mode_c:
                    extra["manual_fix"] = True
                if not check_cmd:
                    extra["has_kit_check"] = False
                elif not mode_c:
                    extra["has_kit_check"] = True
                if extra:
                    content = json.dumps({**extra, **json.loads(content)}, ensure_ascii=False, indent=2)
                state.write_text(content + "\n", encoding="utf-8", newline="\n")
            else:
                state.unlink(missing_ok=True)
        except OSError:
            pass
    text = report.render()
    if count:
        if check_cmd:
            target = DOCTOR_CHECK_COMMAND
        elif mode_c:
            target = DOCTOR_FIX_COMMAND
        else:
            target = DOCTOR_MANUAL_FIX
        text += f"\ndoctor: {count} do naprawy → {target}"
    return text, count


def _issue_numbers(raw: list[str]) -> list[int]:
    """Numery issue z argumentów `#N` albo `N`."""
    invalid = [item for item in raw if not re.fullmatch(r"#?\d+", item.strip())]
    if invalid:
        raise ValueError("nieprawidłowe numery issues: " + ", ".join(invalid) + " (oczekiwano #N albo N)")
    return [int(item.strip().lstrip("#")) for item in raw]


def _run_command(args: argparse.Namespace, workspace: Path) -> int:
    """Obsługa `kit-ai run <plan|start|show|next|set|limit|brief|tick|watchdog|report>`."""
    command = args.run_command
    if command in ("plan", "start"):
        numbers = _issue_numbers(args.numbers) or None
        host = None if args.host == "auto" else args.host
        if command == "plan":
            result = build_plan(
                workspace,
                numbers,
                client=args.client,
                impl=args.impl,
                review=args.review,
                host=host,
                local_env=args.local_env,
                with_client=args.with_client,
                parallel=args.parallel,
            )
        else:
            if args.pauses < 0:
                raise ValueError("--pauses: oczekiwano liczby ≥ 0")
            result = start_night(
                workspace,
                numbers,
                suffix=args.suffix,
                hours=args.hours or None,
                max_pauses=args.pauses,
                parallel=args.parallel,
                sessions=args.sessions,
                local_env=args.local_env,
                with_client=args.with_client,
                client=args.client,
                impl=args.impl,
                review=args.review,
                host=host,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    ctx = to_path(args.ctx)
    if command == "show":
        state = read_state(ctx)
        if state.get("parallel"):
            state["next"] = wave_view(state)
        print(json.dumps(state, ensure_ascii=False, indent=2))
    elif command == "next":
        print(json.dumps(next_step(ctx), ensure_ascii=False, indent=2))
    elif command == "set":
        pairs = list(args.pairs)
        number = _issue_numbers([pairs.pop(0)])[0] if pairs and re.fullmatch(r"#?\d+", pairs[0]) else None
        print(json.dumps(set_fields(ctx, number, pairs), ensure_ascii=False, indent=2))
    elif command == "limit":
        number = _issue_numbers([args.number])[0]
        result = limit(ctx, number, role=args.role, agent=args.agent, reason=args.reason, reset=args.reset)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif command == "brief":
        number = _issue_numbers([args.number])[0] if args.number else None
        taken = [color.strip() for color in args.taken.split(",")]
        result = brief(ctx, number, args.role, workspace=workspace, goal=args.goal, agent=args.agent, taken=taken)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif command == "tick":
        print("\n".join(tick(ctx)))
    elif command == "watchdog":
        print(watchdog(ctx, args.status))
    else:
        print(render_report(ctx), end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entrypoint ``kit-ai``."""
    # Windows bez konsoli (potok, agent) pisze w cp1252 i wywraca się na `→` z Bootstrapu.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    configure_logging()
    parser = argparse.ArgumentParser(prog="kit-ai", description="Instalacja kita w repo aplikacji")
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {get_version()}",
        help="Pokaż wersję pakietu i zakończ",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser("install", help="Pierwsza instalacja kita w repo")
    install.add_argument(
        "path", nargs="?", default=".", help="Repo aplikacji (M:/…, /m/…, linuksowa; domyślnie: .)"
    )
    install.add_argument("--language", choices=("pl", "en", "PL", "EN"))
    install.add_argument("--clients", help="all | " + " | ".join(KNOWN_CLIENTS) + " (po przecinku)")
    install.add_argument(
        "--commands",
        default="all",
        help="all | grupy z manifestu (git, config, tasks, autonomous) i nazwy komend albo skilli (po przecinku)",
    )
    install.add_argument(
        "--from",
        dest="from_repo",
        metavar="REPO",
        help="Kopiuj wspólne ustawienia Profilu z innego projektu ("
        + ", ".join(SHARED_PROFILE_KEYS)
        + ")",
    )

    reload = sub.add_parser("reload", help="Odśwież pliki kita z Profilu repo")
    reload.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")
    reload.add_argument("--dry-run", action="store_true", help="Pokaż plan, nic nie zapisuj")
    reload.add_argument(
        "--check-dirty",
        action="store_true",
        help="Sprawdź (JSON), czy niezacommitowane zmiany pochodzą wyłącznie z reloadu; kod 1 przy obcych",
    )

    remove = sub.add_parser("remove", help="Usuń pliki kita z repo (własne pliki zostają)")
    remove.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")
    remove.add_argument("--dry-run", action="store_true", help="Pokaż, co zniknie, nic nie usuwaj")

    labels = sub.add_parser("labels", help="Załóż brakujące etykiety kita w repo GitHuba")
    labels.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")
    labels.add_argument("--apply", action="store_true", help="Załóż (bez flagi: tylko plan)")

    status = sub.add_parser("status", help="Czy kit zmienił się od ostatniego Bootstrapu")
    status.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")

    sub.add_parser(
        "host",
        help="Profil bieżącego hosta: vps | local (wynik detect_host_profile())",
    )

    night_ctx = sub.add_parser(
        "night-ctx", help="Nagłówek kontekstu nocy (BASE, Host, bramki, język, znacznik)"
    )
    night_ctx.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")

    night = sub.add_parser(
        "run",
        help="Kroki procedury issue-run: plan, start, show, next, set, limit, brief, tick, watchdog, report",
    )
    night_sub = night.add_subparsers(dest="run_command", required=True)
    for name, help_text in (
        ("plan", "Plan nocy w JSON: kolejka, pominięcia, rozmiary i modele"),
        ("start", "Start albo wznowienie nocy: katalog CTX, context.md, state.json"),
    ):
        night_parser = night_sub.add_parser(name, help=help_text)
        night_parser.add_argument("numbers", nargs="*", help="Numery issues (#N albo N; puste = ready-for-agent)")
        night_parser.add_argument("--client", default="claude", help="Klient orkiestratora w targets (domyślnie: claude)")
        night_parser.add_argument(
            "--impl",
            action="append",
            help="Nadpisanie implementacji (powtarzalne): [N=]<klient>.<tier> albo [N=]<klient>:<model>[@<effort>]",
        )
        night_parser.add_argument(
            "--review", action="append", help="Nadpisanie review (powtarzalne): jak --impl albo [N=]none"
        )
        night_parser.add_argument(
            "--with",
            dest="with_client",
            metavar="KLIENT",
            help="Implementacja na targets.<klient>.<tier z sizes>, zwykły łańcuch zostaje zapasem (--impl wygrywa); agy = antigravity",
        )
        night_parser.add_argument(
            "--parallel",
            action="store_true",
            help="Fale równoległe jak w `kit-ai issue waves` (start: tylko T3, poza T3 noc szeregowa)",
        )
        night_parser.add_argument("--host", choices=("auto", "vps", "local"), default="auto", help="Host (domyślnie wykryty)")
        night_parser.add_argument(
            "--local-env",
            metavar="ENVIRONMENT_ID",
            help="T3: połączone środowisko local, które na hoście vps wykona tickety needs-local zamiast je pomijać",
        )
        night_parser.add_argument("--path", default=".", help="Repo aplikacji (domyślnie: .)")
        if name == "start":
            night_parser.add_argument("--ctx", dest="suffix", help="Sufiks katalogu równoległej nocy (np. b)")
            night_parser.add_argument("--hours", type=float, default=8.0, help="Sufit nocy w godzinach; 0 = bez sufitu")
            night_parser.add_argument("--pauses", type=int, default=3, help="Pauzy po limicie providera na noc (domyślnie: 3)")
            night_parser.add_argument(
                "--sessions",
                type=int,
                metavar="K",
                help="Sesje ticketów naraz, włącza --parallel (domyślnie 2; `parallel:` z Profilu to wartość domyślna i sufit)",
            )
    for name, help_text in (
        ("show", "Stan nocy (state.json)"),
        ("next", "Noc --parallel: fala, tickety do startu w limicie sesji, PR do merge, pominięcia"),
        ("set", "Ustaw pola: [#N] klucz=wartość … (now, null, rounds+=1)"),
        ("limit", "Porażka wykonawcy ticketu: następny wpis łańcucha, pauza do resetu, needs-human albo halt"),
        ("brief", "Pola delegate_task / Agent / schedule_task dla roli: zlecenie, target, clientRequestId"),
        ("tick", "Wybudzenie: ok / resume #N / stuck #N / cancel #N / halt / koniec"),
        ("watchdog", "T3: stan wątku orkiestratora → ok / resume / halt / koniec"),
        ("report", "ISSUE-RUN REPORT ze stanu i handoffów"),
    ):
        night_parser = night_sub.add_parser(name, help=help_text)
        night_parser.add_argument("--ctx", required=True, help="Katalog przebiegu (pole ctx z run start)")
        night_parser.add_argument("--path", default=".", help="Repo aplikacji (domyślnie: .)")
        if name == "set":
            night_parser.add_argument("pairs", nargs="+", help="[#N] klucz=wartość …")
        if name == "limit":
            night_parser.add_argument("number", help="Ticket (#N albo N)")
            night_parser.add_argument("--role", choices=("implement", "review"), default="implement", help="Który target zawiódł")
            night_parser.add_argument("--agent", help="Agent review, którego target zawiódł (przy kilku agentach review)")
            night_parser.add_argument("--reason", choices=tuple(FAILURE_REASONS), default="limit", help="Powód porażki wykonawcy (domyślnie: limit)")
            night_parser.add_argument("--reset", help="Reset z komunikatu limitu: ISO (2026-12-21T03:00:00Z) albo czas (4h5m19s)")
        if name == "brief":
            night_parser.add_argument("number", nargs="?", help="Ticket (#N albo N); bez numeru dla tick, watchdog i group")
            night_parser.add_argument("--role", choices=BRIEF_ROLES, required=True, help="Rola delegacji albo zadania T3")
            night_parser.add_argument("--goal", help="Polecenia z tekstu celu dla tego ticketu")
            night_parser.add_argument("--agent", help="Agent review z reviews ticketu (rola review)")
            night_parser.add_argument("--taken", default="", help="Kolory pozostałych grup T3 po przecinku (rola group)")
        if name == "watchdog":
            night_parser.add_argument("--status", required=True, help="thread.status wątku orkiestratora (t3_thread_read)")

    gates = sub.add_parser("gates", help="Bramki po zmienionych ścieżkach i decyzja auto-merge")
    gates.add_argument("--base", help="Gałąź bazowa (domyślnie: reguła bazy kita)")
    gates.add_argument("--run", action="store_true", help="Uruchom dopasowane komendy; kod 1 przy błędzie")
    gates.add_argument("--format", choices=("md", "json"), default="md", help="Format wyniku")
    gates.add_argument("--path", default=".", help="Repo aplikacji (domyślnie: .)")
    gates.add_argument("--ctx", help="Katalog nocy: zapis `protected` ticketu i sprawdzenie wykonanych `required_reviews`")
    gates.add_argument("--ticket", help="Ticket nocy (#N) dla --ctx")

    doctor = sub.add_parser(
        "doctor", help="Czy reguły projektu wskazują istniejące ścieżki i komendy"
    )
    doctor.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")
    doctor.add_argument("--json", action="store_true", help="Wynik maszynowy (kind, suggestion)")
    doctor.add_argument(
        "--verbose", action="store_true", help="Kandydaci, gdy ścieżka pasuje do kilku miejsc"
    )

    retro = sub.add_parser(
        "retro",
        description="Skaner zapisuje wyniki w katalogu cache: $XDG_CACHE_HOME/kit-ai/retro "
        "albo ~/.cache/kit-ai/retro.",
        help="Skaner sesji Claude Code: sygnały i koszt w $XDG_CACHE_HOME/kit-ai/retro "
        "albo ~/.cache/kit-ai/retro",
    )
    retro_sub = retro.add_subparsers(dest="retro_command", required=True)
    retro_scan = retro_sub.add_parser(
        "scan",
        description="Skanuje sesje Claude Code tego repo albo jedną sesję podaną w --session.",
        help="Przeskanuj sesje Claude Code tego repo albo jedną sesję (--session)",
    )
    retro_scan.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")
    retro_scan.add_argument("--session", help="ID sesji Claude (np. z hooka SessionEnd)")
    retro_scan.add_argument(
        "--since", help="Bez --session: tylko sesje zmienione od YYYY-MM-DD albo w ostatnich Nd"
    )
    retro_report_parser = retro_sub.add_parser(
        "report",
        description="Zestawia propozycje z wielu repo ponad progami i pomija znaleziska, "
        "które mają już issue z markerem.",
        help="Propozycje z wielu repo ponad progami; pomija znaleziska, które mają już "
        "issue z markerem",
    )
    retro_report_parser.add_argument(
        "path", nargs="?", default=".", help="Repo, z którego czytane są issue z markerem, w każdym stanie (domyślnie: .)"
    )

    issue = sub.add_parser("issue", help="Narzędzia do analizy issues")
    issue_sub = issue.add_subparsers(dest="issue_command", required=True)
    issue_stats_parser = issue_sub.add_parser(
        "stats", help="Analiza i priorytetyzacja otwartych issues (#453)"
    )
    issue_stats_parser.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")
    issue_waves_parser = issue_sub.add_parser(
        "waves", help="Plan fal równoległych/szeregowych, VPS vs local i komendy (#708)"
    )
    issue_waves_parser.add_argument(
        "numbers", nargs="*", help="Numery issues do zaplanowania (#N albo N; puste = backlog)"
    )
    issue_waves_parser.add_argument("--format", choices=("md", "json"), default="md", help="Format wyniku")
    issue_waves_parser.add_argument(
        "--host", choices=("auto", "vps", "local"), default="auto",
        help="auto = wykryty host; vps = tylko VPS-ready; local = wszystko",
    )
    issue_waves_parser.add_argument("--path", default=".", help="Repo aplikacji (domyślnie: .)")

    pr = sub.add_parser("pr", help="Narzędzia do analizy PR-ów")
    pr_sub = pr.add_subparsers(dest="pr_command", required=True)
    pr_stats_parser = pr_sub.add_parser(
        "stats", help="Inspekcja otwartych PR-ów, ryzyka, rekomendacje (#453)"
    )
    pr_stats_parser.add_argument("path", nargs="?", default=".", help="Repo aplikacji (domyślnie: .)")

    cloud = sub.add_parser("cloud", help="Polecenia w sesji chmury Claude")
    cloud_sub = cloud.add_subparsers(
        dest="cloud_command", required=True, parser_class=CloudArgumentParser
    )
    cloud_run = cloud_sub.add_parser(
        "run",
        description="Uruchamia polecenia w sesji chmury Claude na commicie z origin i czeka na wynik. "
        "Kody wyjścia: 0 wszystkie przeszły; 1 któreś nie przeszło albo wynik jest niewiarygodny; "
        "2 przekroczony czas; 3 nie dało się wystartować; 130 przerwane (Ctrl+C).",
        help="Uruchom polecenia w chmurze na wskazanym commicie i poczekaj na wynik",
    )
    cloud_run.add_argument("--ref", default="HEAD", help="Commit do sprawdzenia, obecny na origin (domyślnie: HEAD)")
    cloud_run.add_argument(
        "--timeout", type=timeout_minutes, default=DEFAULT_TIMEOUT_MINUTES, metavar="MINUTY",
        help="Limit czekania na wynik (domyślnie: %(default)g)",
    )
    cloud_run.add_argument("commands", nargs="+", metavar="polecenie", help="Polecenia powłoki, każde w cudzysłowie, po `--`")

    args = parser.parse_args(argv)
    if args.command == "host":
        print(get_host_profile())
        return 0
    if args.command == "cloud":
        return run_cloud(
            Path.cwd(), args.commands, ref=args.ref, timeout_seconds=args.timeout * 60
        )
    kit_root = find_kit_root()
    workspace = to_path(args.path).resolve()

    try:
        if args.command == "install":
            from_repo = to_path(args.from_repo) if args.from_repo is not None else None
            shared = None
            if from_repo is not None:
                _check_install_target(workspace)
                shared = read_shared_profile(from_repo)
            language, clients = ask_settings(
                args.language if args.language is not None else (shared.language if shared else None),
                args.clients if args.clients is not None else (shared.clients if shared else None),
                interactive=sys.stdin.isatty(),
            )
            print(
                install_workspace(
                    workspace,
                    kit_root,
                    language=language,
                    clients=clients,
                    commands=args.commands,
                    from_repo=from_repo,
                )
            )
            print(install_summary(workspace, kit_root, language=language, clients=clients))
        elif args.command == "reload":
            if args.check_dirty:
                check = check_dirty_reload(workspace, kit_root)
                print(json.dumps(check, ensure_ascii=False, indent=2))
                return 0 if check["clean"] else 1
            settings, result, hint = reload_workspace(workspace, kit_root, dry_run=args.dry_run)
            if settings.migrated:
                print("Stara konfiguracja (preset) → Profil core + none, nowy mcp.json.")
            print(_plan_report(result) if isinstance(result, BootstrapPlan) else result)
            print(reload_doctor(workspace, kit_root, settings.clients, dry_run=args.dry_run)[0])
            if hint:
                print(hint)
        elif args.command == "remove":
            result = remove_workspace(workspace, kit_root, dry_run=args.dry_run)
            print(_plan_report(result) if isinstance(result, BootstrapPlan) else result)
        elif args.command == "labels":
            print(ensure_labels(workspace, kit_root, dry_run=not args.apply))
        elif args.command == "night-ctx":
            print(render_night_ctx(workspace))
        elif args.command == "run":
            return _run_command(args, workspace)
        elif args.command == "gates":
            if bool(args.ctx) != bool(args.ticket):
                raise ValueError("--ctx i --ticket podaje się razem")
            number = int(args.ticket.lstrip("#")) if args.ticket else None
            result = gates_for(workspace, args.base, ctx=Path(args.ctx) if args.ctx else None, number=number)
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.format == "json" else render_gates(result))
            if args.run:
                return run_gates(workspace, result)
        elif args.command == "doctor":
            print(doctor_report(workspace, kit_root, as_json=args.json, verbose=args.verbose))
        elif args.command == "retro":
            if args.retro_command == "report":
                print(report_command(workspace, cache_root=default_cache_root()))
            else:
                print(
                    scan_command(
                        workspace,
                        session=args.session,
                        since=args.since,
                        projects_root=default_projects_root(),
                        cache_root=default_cache_root(),
                        kit_root=kit_root,
                        night_root=default_night_root(),
                        opencode_log=default_opencode_log(),
                    )
                )
        elif args.command == "issue":
            if args.issue_command == "waves":
                invalid = [
                    raw for raw in args.numbers if not re.fullmatch(r"#?\d+", raw.strip())
                ]
                if invalid:
                    issue_waves_parser.error(
                        "nieprawidłowe numery issues: "
                        + ", ".join(invalid)
                        + " (oczekiwano #N albo N)"
                    )
                numbers = [int(raw.strip().lstrip("#")) for raw in args.numbers]
                host = args.host if args.host != "auto" else get_host_profile()
                print(
                    run_issue_waves(
                        workspace, numbers=numbers or None, fmt=args.format, host=host
                    )
                )
            else:
                print(run_issue_stats(workspace))
        elif args.command == "pr":
            print(run_pr_stats(workspace))
        else:
            print(check_kit_updates(kit_root=own_kit_root(workspace, kit_root), workspace_root=workspace))
            print(doctor_report(workspace, kit_root))
    except (SetupError, BootstrapError, LabelsError, ValueError) as exc:
        logger.error("kit-ai: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
