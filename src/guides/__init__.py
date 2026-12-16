"""Instruction-kit — MCP server dostarczający moduły instrukcji do projektów."""

from __future__ import annotations

import importlib.metadata
import logging
import sys
import tomllib
from pathlib import Path

__version__ = "0.1.0"


def get_version() -> str:
    """
    Zwróć wersję pakietu ``guides-mcp`` z metadanych instalacji albo ``pyproject.toml``.

    Returns:
        str: Numer wersji pakietu.
    """
    try:
        return importlib.metadata.version("guides-mcp")
    except importlib.metadata.PackageNotFoundError:
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        if pyproject.is_file():
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            ver = data.get("project", {}).get("version")
            if isinstance(ver, str) and ver:
                return ver
        return __version__


class _StderrHandler(logging.StreamHandler):
    """Handler logujący zawsze na bieżący ``sys.stderr`` (działa też z ``redirect_stderr``)."""

    def __init__(self) -> None:
        super().__init__()

    @property
    def stream(self):
        return sys.stderr

    @stream.setter
    def stream(self, _value) -> None:
        pass


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """
    Skonfiguruj logger ``guides`` na ``stderr`` (``stdout`` zostaje czysty dla MCP stdio).

    Wielokrotne wywołanie nie dubluje handlerów.

    Args:
        level: Poziom logowania (domyślnie ``logging.INFO``).

    Returns:
        logging.Logger: Główny logger pakietu ``guides``.
    """
    log = logging.getLogger("guides")
    log.setLevel(level)
    log.propagate = False
    if not any(isinstance(h, _StderrHandler) for h in log.handlers):
        handler = _StderrHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        log.addHandler(handler)
    return log
