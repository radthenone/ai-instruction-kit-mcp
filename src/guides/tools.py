"""Deklaracja i wykrywanie silników oraz narzędzi do gier w Profilu (#898).

Jedno źródło nazw (``KNOWN_TOOLS``) dla klucza ``tools:`` w ``.ai/project.profile.yaml``,
``kit-ai reload``, ``doctor``, ``resolver`` i ``issue-run`` (docelowo współdzielone z katalogiem
dostawców ``game:`` z #920). Ścieżki lokalne programów pochodzą wyłącznie ze zmiennych
środowiskowych (``BLENDER_PATH``, ``GODOT_PATH``, ``UNITY_PATH``) albo ``PATH`` — nigdy z Profilu.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TOOL_MODES: tuple[str, ...] = ("ask", "local", "cloud")


@dataclass(frozen=True)
class ToolSpec:
    """Stała definicja narzędzia obsługiwanego w ``tools:``."""

    id: str
    env_var: str
    executables: tuple[str, ...]
    version_args: tuple[str, ...]
    pattern: re.Pattern[str]


TOOL_SPECS: dict[str, ToolSpec] = {
    "blender": ToolSpec(
        id="blender",
        env_var="BLENDER_PATH",
        executables=("blender",),
        version_args=("--version",),
        pattern=re.compile(r"\bblender(?:a|em|owi|ze)?\b", re.IGNORECASE),
    ),
    "godot": ToolSpec(
        id="godot",
        env_var="GODOT_PATH",
        executables=("godot", "godot4"),
        version_args=("--version",),
        pattern=re.compile(r"\bgodoci(?:e|owi)?\b|\bgodot(?:a|em|owi)?\b", re.IGNORECASE),
    ),
    "unity": ToolSpec(
        id="unity",
        env_var="UNITY_PATH",
        executables=("unity",),
        version_args=("-version",),
        pattern=re.compile(r"\bunity\b", re.IGNORECASE),
    ),
}

# Wspólne źródło id narzędzi dla `tools:` i katalogu z #920.
KNOWN_TOOLS: tuple[str, ...] = tuple(TOOL_SPECS)

VERSION_TIMEOUT_S = 10


@dataclass(frozen=True)
class ParsedTools:
    """Wynik parsowania efektywnych narzędzi z sekcji ``tools:`` i ``game:`` Profilu."""

    tools: dict[str, str]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ToolProbe:
    """Wynik sprawdzenia lokalnej instalacji narzędzia."""

    id: str
    status: str  # "ok" | "missing_env" | "missing" | "version_error"
    path: str | None
    env_var: str
    version: str | None = None
    warning: str | None = None


def _game_default_tools(profile_data: Mapping[str, Any]) -> list[str]:
    """Zbierz znane narzędzia wybrane w ``game.engine`` i ``game.editors`` (domyślnie ``ask``)."""
    game = profile_data.get("game")
    if not isinstance(game, Mapping):
        return []
    found: list[str] = []
    engine = game.get("engine")
    if isinstance(engine, str) and engine in TOOL_SPECS:
        found.append(engine)
    editors = game.get("editors")
    if isinstance(editors, Sequence) and not isinstance(editors, (str, bytes)):
        for item in editors:
            if isinstance(item, str) and item in TOOL_SPECS and item not in found:
                found.append(item)
    return found


def parse_tools(profile_data: Mapping[str, Any] | None) -> ParsedTools:
    """Sparsuj i zwaliduj ``tools:`` oraz domyślne wpisy z ``game.engine`` / ``game.editors``.

    Silnik lub edytor wybrany w ``game:`` bez wpisu w ``tools:`` działa jak ``ask``.
    Nieznana nazwa narzędzia albo nieznana wartość ``run:`` zwraca ostrzeżenie; przy
    błędnym ``run:`` narzędzie dostaje bezpieczny tryb ``ask``.

    Args:
        profile_data: Sparsowana mapa Profilu YAML (albo ``None``).

    Returns:
        ParsedTools: Mapa ``{id: ask|local|cloud}`` i lista ostrzeżeń.
    """
    if not isinstance(profile_data, Mapping):
        return ParsedTools(tools={})

    tools: dict[str, str] = {tool_id: "ask" for tool_id in _game_default_tools(profile_data)}
    warnings: list[str] = []

    raw_tools = profile_data.get("tools")
    if raw_tools is None:
        return ParsedTools(tools=tools)
    if not isinstance(raw_tools, Mapping):
        warnings.append("tools: oczekiwano mapy narzędzi (np. blender: {run: ask})")
        return ParsedTools(tools=tools, warnings=tuple(warnings))

    known_label = ", ".join(KNOWN_TOOLS)
    modes_label = ", ".join(TOOL_MODES)
    for name, cfg in raw_tools.items():
        if not isinstance(name, str) or name not in TOOL_SPECS:
            warnings.append(f"tools.{name}: nieznane narzędzie (znane: {known_label})")
            continue
        if cfg is None:
            tools[name] = "ask"
            continue
        if not isinstance(cfg, Mapping):
            warnings.append(f"tools.{name}: oczekiwano mapy z kluczem run ({'|'.join(TOOL_MODES)})")
            continue
        run_value = cfg.get("run")
        if run_value is None:
            tools[name] = "ask"
            continue
        if not isinstance(run_value, str) or run_value not in TOOL_MODES:
            warnings.append(
                f"tools.{name}.run: nieznana wartość {run_value!r} (dozwolone: {modes_label})"
            )
            tools[name] = "ask"
            continue
        tools[name] = run_value

    return ParsedTools(tools=tools, warnings=tuple(warnings))


def _first_line(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return None


def resolve_tool_executable(
    tool_id: str,
    *,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., Any] = subprocess.run,
) -> ToolProbe:
    """Znajdź program narzędzia i odczytaj jego wersję bez instalowania.

    Kolejność jak w #896: najpierw zmienna środowiskowa ``<TOOL>_PATH`` (gdy ustawiona i
    nieistniejąca, NIE wraca po cichu do ``PATH``), potem nazwy programu z ``PATH``.

    Args:
        tool_id: Identyfikator z :data:`KNOWN_TOOLS`.
        env: Mapa zmiennych środowiskowych (domyślnie ``os.environ``).
        which: Funkcja szukająca programu w ``PATH``.
        run: Wywołanie procesu (atrapa w testach).

    Returns:
        ToolProbe: Status, ścieżka, nazwa zmiennej, wersja albo ostrzeżenie.

    Raises:
        ValueError: Nieznane ``tool_id``.
    """
    spec = TOOL_SPECS.get(tool_id)
    if spec is None:
        raise ValueError(f"nieznane narzędzie {tool_id!r} (znane: {', '.join(KNOWN_TOOLS)})")
    environ = os.environ if env is None else env
    raw_env = environ.get(spec.env_var, "").strip()
    executable: str | None = None
    if raw_env:
        if not Path(raw_env).is_file():
            return ToolProbe(
                id=tool_id,
                status="missing_env",
                path=raw_env,
                env_var=spec.env_var,
                warning=(
                    f"tools.{tool_id}: {spec.env_var}={raw_env!r} nie istnieje "
                    "(nie używam innej wersji z PATH)"
                ),
            )
        executable = os.path.abspath(raw_env)
    else:
        for candidate in spec.executables:
            found = which(candidate)
            if found:
                executable = found
                break
        if executable is None:
            return ToolProbe(
                id=tool_id,
                status="missing",
                path=None,
                env_var=spec.env_var,
                warning=(
                    f"tools.{tool_id}: nie znaleziono programu "
                    f"(ustaw {spec.env_var} albo dodaj {spec.executables[0]} do PATH)"
                ),
            )

    try:
        completed = run(
            [executable, *spec.version_args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=VERSION_TIMEOUT_S,
            stdin=subprocess.DEVNULL,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ToolProbe(
            id=tool_id,
            status="version_error",
            path=executable,
            env_var=spec.env_var,
            warning=f"tools.{tool_id}: przekroczono limit czasu podczas sprawdzania wersji ({executable})",
        )
    except OSError as exc:
        return ToolProbe(
            id=tool_id,
            status="version_error",
            path=executable,
            env_var=spec.env_var,
            warning=f"tools.{tool_id}: nie udało się uruchomić {executable}: {exc}",
        )

    output = _first_line(completed.stdout or "") or _first_line(completed.stderr or "")
    if completed.returncode != 0:
        detail = f": {output}" if output else f" (kod {completed.returncode})"
        return ToolProbe(
            id=tool_id,
            status="version_error",
            path=executable,
            env_var=spec.env_var,
            warning=f"tools.{tool_id}: błąd sprawdzania wersji {executable}{detail}",
        )
    if not output:
        return ToolProbe(
            id=tool_id,
            status="version_error",
            path=executable,
            env_var=spec.env_var,
            warning=f"tools.{tool_id}: program {executable} nie wypisał wersji",
        )
    return ToolProbe(
        id=tool_id,
        status="ok",
        path=executable,
        env_var=spec.env_var,
        version=output,
    )


def check_tools_report(
    profile_data: Mapping[str, Any] | None,
    *,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., Any] = subprocess.run,
) -> list[str]:
    """Zbuduj linie raportu ``tools:`` dla ``kit-ai reload`` (bez instalowania i wyjątków).

    Args:
        profile_data: Sparsowana mapa Profilu YAML (albo ``None``).
        env: Mapa zmiennych środowiskowych (testy).
        which: Funkcja szukająca programu w ``PATH`` (testy).
        run: Wywołanie procesu (testy).

    Returns:
        list[str]: Linie do wypisania; pusta lista, gdy brak narzędzi i ostrzeżeń.
    """
    parsed = parse_tools(profile_data)
    lines = [f"tools: OSTRZEŻENIE {warning}" for warning in parsed.warnings]
    for tool_id, mode in parsed.tools.items():
        probe = resolve_tool_executable(tool_id, env=env, which=which, run=run)
        if probe.status == "ok" and probe.version:
            lines.append(f"tools: {tool_id} ({mode}): {probe.version} [{probe.path}]")
        else:
            lines.append(f"tools: OSTRZEŻENIE {probe.warning}")
    return lines


_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_OUT_OF_SCOPE_RE = re.compile(r"^(?:poza zakresem|out of scope)\b", re.IGNORECASE)


def _heading_title(raw: str) -> str:
    """Usuń opcjonalne końcowe znaki ``#`` z nagłówka ATX bez backtrackingu."""
    stripped = raw.rstrip(" \t")
    if stripped.endswith("#"):
        without_hashes = stripped.rstrip("#")
        if not without_hashes or without_hashes[-1] in (" ", "\t"):
            stripped = without_hashes.rstrip(" \t")
    return stripped


def _strip_out_of_scope(body: str) -> str:
    """Usuń sekcje markdown ``Poza zakresem`` / ``Out of scope`` (pomijając bloki kodu)."""
    kept: list[str] = []
    skip_level = 0
    fence_char = ""
    fence_len = 0
    for line in body.splitlines():
        if fence_char:
            if not skip_level:
                kept.append(line)
            fence_match = _FENCE_RE.match(line)
            if fence_match and fence_match[1][0] == fence_char and len(fence_match[1]) >= fence_len:
                if line[fence_match.end() :].strip(" \t") == "":
                    fence_char = ""
                    fence_len = 0
            continue
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match[1]
            # Backticki w jednej linii (np. ```` ```foo``` ````) nie otwierają bloku w CommonMark.
            if marker[0] != "`" or "`" not in line[fence_match.end() :]:
                fence_char = marker[0]
                fence_len = len(marker)
            if not skip_level:
                kept.append(line)
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading[1])
            if skip_level and level <= skip_level:
                skip_level = 0
            if _OUT_OF_SCOPE_RE.match(_heading_title(heading[2])):
                skip_level = level
                continue
        if not skip_level:
            kept.append(line)
    return "\n".join(kept)


def detect_issue_tools(
    title: str,
    body: str,
    labels: Sequence[str] = (),
) -> list[str]:
    """Wykryj znane narzędzia z :data:`KNOWN_TOOLS` wymagane przez issue.

    Sprawdza etykiety (``<id>`` albo ``tool:<id>``) oraz dopasowania całych słów w tytule
    i treści z pominięciem sekcji ``Poza zakresem`` (z podstawową polską odmianą dla
    ``blender`` i ``godot``).

    Args:
        title: Tytuł issue.
        body: Treść issue.
        labels: Etykiety issue.

    Returns:
        list[str]: Lista unikalnych id w kolejności :data:`KNOWN_TOOLS`.
    """
    matched: set[str] = set()
    for label in labels:
        lower = label.strip().lower()
        normalized = lower.removeprefix("tool:")
        if normalized in TOOL_SPECS:
            matched.add(normalized)
    text = f"{title}\n{_strip_out_of_scope(body)}"
    for tool_id, spec in TOOL_SPECS.items():
        if spec.pattern.search(text):
            matched.add(tool_id)
    return [tool_id for tool_id in KNOWN_TOOLS if tool_id in matched]
