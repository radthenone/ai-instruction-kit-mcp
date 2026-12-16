"""Instruction-kit — MCP server dostarczający moduły instrukcji do projektów."""

from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

DISTRIBUTION_NAME = "guides-mcp"


def _version_from_pyproject(start: Path) -> str | None:
    """Szukaj w górę drzewa `pyproject.toml` z projektem `guides-mcp`.

    Args:
        start: Katalog startowy przeszukiwania w górę.

    Returns:
        Wersja z `[project] version` albo `None`, gdy plik nie występuje.
    """
    for parent in [start, *start.parents]:
        candidate = parent / "pyproject.toml"
        if not candidate.is_file():
            continue
        try:
            data = tomllib.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        project = data.get("project")
        if (
            isinstance(project, dict)
            and project.get("name") == DISTRIBUTION_NAME
            and isinstance(project.get("version"), str)
        ):
            return project["version"]
    return None


def _resolve_version(start: Path | None = None) -> str:
    """Rozwiąż wersję pakietu: `pyproject.toml` albo metadane dystrybucji.

    Jedyne źródło prawdy to `version` w `pyproject.toml`. W checkoucie źródłowym
    (także przy instalacji edytowalnej) odczytujemy ją bezpośrednio z
    `pyproject.toml`, aby nie polegać na nieaktualnym `.dist-info/METADATA`.
    Po instalacji z koła w `site-packages` nie ma `pyproject.toml`, więc
    wartość pochodzi z `importlib.metadata`.

    Args:
        start: Katalog startowy przeszukiwania; domyślnie katalog tego modułu.

    Returns:
        Wersja pakietu jako string (`0.0.0+unknown`, gdy brak obu źródeł).
    """
    found = _version_from_pyproject(start or Path(__file__).resolve().parent)
    if found is not None:
        return found
    try:
        return metadata.version(DISTRIBUTION_NAME)
    except metadata.PackageNotFoundError:
        return "0.0.0+unknown"


__version__ = _resolve_version()
