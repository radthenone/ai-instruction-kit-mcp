"""Nagłówek kontekstu nocy ``/kit-ai:night-run`` — jedno deterministyczne źródło (#314).

Orkiestrator nie wnioskuje już ``Host`` z treści bundla: uruchamia ``kit-ai night-ctx``
i wkleja wynik bez zmian. Ten sam moduł liczy BASE wspólną regułą bazy, bramki szybkie
z overlayu albo CI i język z Profilu. Watchdog nocy porównuje ``host=`` ze znacznika
z bieżącym ``kit-ai host``.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import yaml

from guides.host_profile import LOCAL_PROFILE, VPS_PROFILE, get_host_profile
from guides.resolver import (
    PROFILE_REL_PATH,
    normalize_language,
    overlay_base,
    overlay_commands,
)

NIGHT_CTX_VERSION = "v1"
DEFAULT_TEST_GATE = "pytest <pliki dotknięte ticketem>"
CI_TRIGGERS = ("pull_request", "pull_request_target", "push")
_CI_EXCLUDE = re.compile(r"\b(deploy|publish|release|secret)\b", re.IGNORECASE)
# Krok testowy CI puszcza cały zestaw — lokalnie zastępuje go `test-fast` z overlayu (#647).
# Na komendzie bez `tests`: `ruff check src tests` to lint, nie krok testowy.
_CI_TEST = re.compile(r"\b(test|pytest|unittest|jest|vitest|playwright|cypress)\b", re.IGNORECASE)
_CI_TEST_NAME = re.compile(r"\b(tests?|pytest|unittest|jest|vitest|playwright|cypress)\b", re.IGNORECASE)
# Przygotowanie środowiska (apt, instalacja zależności) — nie bramka; wycinane przed limitem (#650).
_CI_SETUP = re.compile(
    r"\bapt(?:-get)?\b"
    r"|\buv\s+(?:sync|pip\s+install)\b"
    r"|\bpip3?\s+install\b"
    r"|\b(?:npm\s+(?:ci|install)|pnpm\s+install|bun\s+install|yarn\s+install|poetry\s+install)\b"
    r"|\bcorepack\s+enable\b",
    re.IGNORECASE,
)
_CI_SETUP_NAME = re.compile(r"install|setup", re.IGNORECASE)
# Etykieta wpisu `test-fast <tier>:` / `test-full <tier>:`, także w backtickach albo pogrubieniu.
_TEST_ENTRY_LABEL = re.compile(r"^[`*\s]*test-(fast|full)\b[^:]*:\s*", re.IGNORECASE)
_GATE_LIMIT = 4
_GATE_TICK = re.compile(r"`([^`]+)`")
_GATES_HEADER = re.compile(r"^##\s+Bramki po ścieżkach\s*$", re.IGNORECASE)
_GATE_LINE = re.compile(r"^\s*[-*]\s+(?P<globs>`[^`]+`(?:\s*,\s*`[^`]+`)*)\s*:\s*`(?P<cmd>[^`]+)`")
# Sekcja overlayu z bramkami działa jeszcze jedno wydanie, potem znika (#776).
GATES_MIGRATION = (
    "sekcja `## Bramki po ścieżkach` w `.ai/project.md` jest przestarzała — przenieś reguły do bloku "
    "`gates:` w `.ai/project.profile.yaml` (w kolejnym wydaniu kit przestanie ją czytać)"
)
GATES_FALLBACK = (
    "pusty `gates:` w `.ai/project.profile.yaml` — bramki wyprowadzone z `## Komendy` overlayu i kroków CI "
    "dla każdej zmiany; dopisz bloki `{paths, run}` do `gates:`"
)
GATE_FIELDS = ("paths", "run", "host")
GATE_HOSTS = (LOCAL_PROFILE, VPS_PROFILE)
# Reguła bramki: globy, komenda, host (``None`` = każdy).
GateRule = tuple[list[str], str, str | None]


def marker(host: str) -> str:
    """Linia-znacznik generatora nagłówka (watchdog czyta z niej ``host=``)."""
    return f"<!-- kit-ai night-ctx {NIGHT_CTX_VERSION} host={host} -->"


def _git(repo: Path, *args: str) -> str | None:
    """Wynik ``git`` w repo albo ``None`` (brak repo / błąd komendy)."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def _default_branch(repo: Path) -> str:
    """Gałąź domyślna z ``origin/HEAD``; bez niej ``main`` / ``master``."""
    ref = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if ref and "/" in ref:
        return ref.split("/", 1)[1]
    for candidate in ("main", "master"):
        if _git(repo, "rev-parse", "--verify", "--quiet", f"origin/{candidate}"):
            return candidate
    return "main"


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    """Czy ``ancestor`` jest przodkiem ``descendant`` (``git merge-base``)."""
    return _git(repo, "merge-base", "--is-ancestor", ancestor, descendant) is not None


def _is_strict_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    """Czy ``ancestor`` jest ścisłym przodkiem ``descendant`` (nie tym samym commitem)."""
    if not _is_ancestor(repo, ancestor, descendant):
        return False
    left = _git(repo, "rev-parse", "--verify", "--quiet", ancestor)
    right = _git(repo, "rev-parse", "--verify", "--quiet", descendant)
    return bool(left and right and left != right)


def base_branch(workspace: Path, overlay_text: str) -> tuple[str, str]:
    """BASE i powód — ta sama reguła co w ``/kit-ai:git-start`` i ``/kit-ai:night-run``.

    Returns:
        tuple: ``(gałąź, powód)`` — ``base: z project.md``, ``dev aktywny``,
            ``dev w tyle`` albo ``brak dev``.
    """
    forced = overlay_base(overlay_text)
    if forced:
        return forced, "base: z project.md"
    if _git(workspace, "rev-parse", "--git-dir") is None:
        return "main", "brak repo gita (założenie)"
    default = _default_branch(workspace)
    dev = _git(workspace, "rev-parse", "--verify", "--quiet", "origin/dev")
    if not dev:
        return default, "brak dev"
    default_sha = _git(workspace, "rev-parse", "--verify", "--quiet", f"origin/{default}")
    if not default_sha:
        return "dev", "dev aktywny"
    if _is_strict_ancestor(workspace, "origin/dev", f"origin/{default}"):
        return default, "dev w tyle"
    return "dev", "dev aktywny"


def _ci_triggers(raw: object) -> bool:
    """Czy workflow odpala się na ``pull_request`` / ``push``."""
    if isinstance(raw, dict):
        keys = raw.keys()
    elif isinstance(raw, (list, tuple)):
        keys = raw
    elif isinstance(raw, str):
        keys = [raw]
    else:
        return False
    return any(str(key) in CI_TRIGGERS for key in keys)


def ci_gates(workspace: Path) -> list[str]:
    """Kroki ``run:`` z workflow na PR/push, bez deploy / publikacji / sekretów, testów i setupu.

    Krok testowy CI to pełny zestaw; lokalną bramką testów jest ``test-fast`` z overlayu
    albo ``DEFAULT_TEST_GATE`` (#647).
    """
    workflows = workspace / ".github" / "workflows"
    if not workflows.is_dir():
        return []
    gates: list[str] = []
    for path in sorted(workflows.glob("*.y*ml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(data, dict):
            continue
        # PyYAML czyta niecytowane ``on:`` jako klucz boolean ``True`` (YAML 1.1).
        if not _ci_triggers(data.get("on", data.get(True))):
            continue
        jobs = data.get("jobs")
        if not isinstance(jobs, dict):
            continue
        for job in jobs.values():
            steps = job.get("steps") if isinstance(job, dict) else None
            for step in steps or []:
                if not isinstance(step, dict):
                    continue
                run = step.get("run")
                if not isinstance(run, str):
                    continue
                command = next((ln.strip() for ln in run.splitlines() if ln.strip()), "")
                if not command or _CI_EXCLUDE.search(command):
                    continue
                name = str(step.get("name", ""))
                if _CI_EXCLUDE.search(name) or _CI_TEST.search(command) or _CI_TEST_NAME.search(name):
                    continue
                if _CI_SETUP.search(command) or _CI_SETUP_NAME.search(name):
                    continue
                if command not in gates:
                    gates.append(command)
    return gates[:_GATE_LIMIT]


def overlay_gates(overlay_text: str) -> list[str]:
    """Komendy z sekcji ``## Komendy`` overlayu — same komendy z backticków, bez ``test-full``."""
    gates: list[str] = []
    entries: list[str] = []
    for entry in overlay_commands(overlay_text, limit=100):
        label = _TEST_ENTRY_LABEL.match(entry)
        if label and label.group(1).lower() == "full":
            continue
        entries.append(entry[label.end() :] if label else entry)
    for entry in entries[:_GATE_LIMIT]:
        gates.extend(_GATE_TICK.findall(entry) or [entry])
    return gates


def _has_test_fast(overlay_text: str) -> bool:
    """Czy ``## Komendy`` ma wpis ``test-fast <tier>`` — bramkę testów z overlayu."""
    for entry in overlay_commands(overlay_text, limit=100):
        match = _TEST_ENTRY_LABEL.match(entry)
        if match and match.group(1).lower() == "fast":
            return True
    return False


def path_rules(overlay_text: str) -> list[tuple[list[str], str]]:
    """Reguły z przestarzałej sekcji ``## Bramki po ścieżkach`` overlayu: ``- `glob`, `glob`: `komenda` ``."""
    rules: list[tuple[list[str], str]] = []
    inside = False
    for line in overlay_text.splitlines():
        if line.startswith("## "):
            inside = bool(_GATES_HEADER.match(line))
            continue
        if not inside:
            continue
        match = _GATE_LINE.match(line)
        if match:
            rules.append((re.findall(r"`([^`]+)`", match.group("globs")), match.group("cmd").strip()))
    return rules


def check_glob(where: str, glob: str) -> None:
    """Odrzuć glob, który nigdy nie pasuje do ścieżki repo (``glob_match`` nie zna ``{}``, ``\\`` ani ``./``).

    Raises:
        ValueError: Glob z backslashem, klamrą albo wiodącym ``./`` lub ``/`` (komunikat z kluczem).
    """
    value = glob.strip()
    if "\\" in value or "{" in value or value.startswith(("./", "/")):
        raise ValueError(f"{where}: glob {glob!r} nigdy nie pasuje — ścieżka od korzenia repo, `/`, bez `{{}}` i `./`")


def profile_gate_rules(profile: dict) -> list[GateRule] | None:
    """Reguły bloku ``gates:`` Profilu (lista ``{paths, run}``, opcjonalnie ``host``).

    Args:
        profile: Wczytany Profil.

    Returns:
        list | None: ``[(globy, komenda, host | None), …]``; ``None`` bez bloku.

    Raises:
        ValueError: Zły typ, pusty glob, brak komendy, nieznany host albo pole (komunikat z nazwą klucza).
    """
    block = profile.get("gates")
    if block is None:
        return None
    if not isinstance(block, list):
        raise ValueError("gates: oczekiwano listy wpisów {paths, run}")
    rules: list[GateRule] = []
    for index, item in enumerate(block):
        where = f"gates[{index}]"
        if not isinstance(item, dict):
            raise ValueError(f"{where}: oczekiwano mapy z polami paths i run")
        for key in item:
            if key not in GATE_FIELDS:
                raise ValueError(f"{where}.{key}: nieznane pole (paths, run, host)")
        paths = item.get("paths")
        paths = [paths] if isinstance(paths, str) else paths
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
            raise ValueError(f"{where}.paths: oczekiwano niepustej listy globów")
        for glob in paths:
            check_glob(f"{where}.paths", glob)
        run = item.get("run")
        if not isinstance(run, str) or not run.strip():
            raise ValueError(f"{where}.run: oczekiwano komendy")
        host = item.get("host")
        if "host" in item and host not in GATE_HOSTS:
            raise ValueError(f"{where}.host: nieznany host {host!r} (local, vps)")
        rules.append(([p.strip() for p in paths], run.strip(), host))
    return rules


def derived_gates(workspace: Path, overlay_text: str) -> list[str]:
    """Bramki do uruchomienia wyprowadzone z ``## Komendy`` overlayu i kroków CI, bez założeń i bez obcinania."""
    gates: list[str] = []
    for gate in (*overlay_gates(overlay_text), *ci_gates(workspace)):
        if gate not in gates:
            gates.append(gate)
    return gates


def gate_rules(
    profile: dict, overlay_text: str, fallback: list[str]
) -> tuple[list[GateRule], str, list[str]]:
    """Jedno źródło bramek po ścieżkach dla ``kit-ai gates`` i nagłówka nocy (#776).

    Kolejność: ``gates:`` z Profilu, przestarzała sekcja overlayu (z ostrzeżeniem), bramki
    wyprowadzone z overlayu i CI dla każdej zmiany (z ostrzeżeniem).

    Args:
        profile: Wczytany Profil.
        overlay_text: Treść ``.ai/project.md``.
        fallback: Bramki wyprowadzone (``derived_gates``) na pusty ``gates:``.

    Returns:
        tuple: ``(reguły, źródło, ostrzeżenia)``; źródło: ``profil``, ``overlay``, ``CI`` albo ``brak``.

    Raises:
        ValueError: Błędny blok ``gates:`` Profilu.
    """
    rules = profile_gate_rules(profile)
    if rules:
        return rules, "profil", []
    legacy = path_rules(overlay_text)
    if legacy:
        return [(globs, command, None) for globs, command in legacy], "overlay", [GATES_MIGRATION]
    return [(["**"], command, None) for command in fallback], "CI" if fallback else "brak", [GATES_FALLBACK]


def _header_gates(workspace: Path, overlay_text: str, profile: dict, host: str) -> tuple[list[str], str]:
    """Bramki nagłówka: ten sam wynik co ``kit-ai gates`` na tym hoście (#776, #726), z etykietą źródła."""
    try:
        rules, source, _ = gate_rules(profile, overlay_text, derived_gates(workspace, overlay_text))
    except ValueError as err:
        return [], f"błąd Profilu ({err})"
    commands: list[str] = []
    for _, command, only_host in rules:
        if only_host in (None, host) and command not in commands:
            commands.append(command)
    if source == "profil":
        return commands, "Profil (`gates:`)"
    if source == "overlay":
        return commands, "overlay (`## Bramki po ścieżkach`, przestarzałe)"
    found = [name for name, items in (("overlay", overlay_gates(overlay_text)), ("CI", ci_gates(workspace))) if items]
    if not found:
        return [], "założenie: brak `gates:`, overlayu i CI — sesja dobiera testy dotkniętych modułów"
    return commands, " + ".join(found) + " (pusty `gates:`)"


def _profile(workspace: Path) -> dict[str, object]:
    """Profil projektu albo pusty słownik (brak / nieczytelny plik)."""
    path = workspace / PROFILE_REL_PATH
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def render_night_ctx(workspace: Path, *, host: str | None = None) -> str:
    """Złóż nagłówek CTX nocy ze znacznikiem generatora."""
    workspace = workspace.resolve()
    host = get_host_profile() if host is None else host
    overlay_path = workspace / ".ai" / "project.md"
    try:
        overlay_text = overlay_path.read_text(encoding="utf-8")
    except OSError:
        overlay_text = ""
    profile = _profile(workspace)
    language = normalize_language(str(profile.get("language", "pl")))
    name = str(profile.get("name") or workspace.name)
    base, base_reason = base_branch(workspace, overlay_text)
    gates, gate_source = _header_gates(workspace, overlay_text, profile, host)
    gate_text = ", ".join(f"`{gate}`" for gate in gates) or "brak"
    return "\n".join(
        [
            f"# Kontekst nocy — {name}",
            "",
            marker(host),
            "",
            f"- BASE: `{base}` — źródło: {base_reason}",
            f"- Host: `{host}` — źródło: `kit-ai host` (`detect_host_profile()`)",
            f"- Bramki szybkie: {gate_text} — źródło: {gate_source}",
            *(
                []
                if _has_test_fast(overlay_text)
                else [f"- Testy ticketu: `{DEFAULT_TEST_GATE}` — źródło: założenie (brak `test-fast` w overlayu)"]
            ),
            f"- Język: `{language}` — źródło: Profil",
            "- Pełny zestaw testów: tylko CI",
            "",
        ]
    )
