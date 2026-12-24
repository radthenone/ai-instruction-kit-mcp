"""Środowisko lokalnego klonu kita: komenda startu serwera MCP i instalacja zależności (#853).

Start serwera niczego nie instaluje. ``uv run`` bez ``--no-sync`` przeinstalowuje pakiet kita,
gdy uzna go za nieaktualny, a na Windows pada wtedy na ``guides-mcp.exe`` trzymanym przez inną
sesję (os error 32). Zależności dogrywa wyłącznie ``kit-ai install`` / ``kit-ai reload``.

Tylko stdlib: moduł importuje też ``scripts/start_server.py``, zanim wiadomo, czy zależności są.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from guides.host_profile import is_vps_host

LAUNCHER = "scripts/start_server.py"

# `--no-install-project`: pakiet kita (i jego .exe) zostaje nietknięty, serwer czyta `src/`.
# `--inexact`: nie usuwa grupy dev. `--frozen`: różne wersje uv nie przepisują uv.lock.
SYNC_FLAGS = ("--frozen", "--no-dev", "--inexact", "--no-install-project")

_SYNC_TIMEOUT_SECONDS = 600


def server_args(kit_root: str) -> list[str]:
    """
    Argumenty ``uv`` uruchamiające serwer z klonu, bez flag samego serwera.

    Args:
        kit_root: Ścieżka klonu kita.

    Returns:
        list[str]: Argumenty po ``uv``, ze ścieżkami z ``/``.
    """
    root = kit_root.replace("\\", "/").rstrip("/")
    return [
        "run", "--no-sync", "--no-python-downloads", "--project", root,
        "python", f"{root}/{LAUNCHER}",
    ]


def sync_command(kit_root: Path) -> str:
    """Komenda instalująca zależności klonu — do wklejenia w bash i PowerShell."""
    return f'uv sync --project "{kit_root.as_posix()}" {" ".join(SYNC_FLAGS)}'


def sync_dependencies(kit_root: Path) -> str:
    """
    Zainstaluj zależności klonu kita, nie ruszając samego pakietu.

    Na VPS i przy ``UV_NO_SYNC`` nic nie instaluje. Błąd nie przerywa reloadu: konfiguracja
    klientów jest już zapisana, a wynik mówi, co uruchomić ręcznie.

    Args:
        kit_root: Klon kita.

    Returns:
        str: Komunikat dla użytkownika; pusty, gdy zależności są gotowe.
    """
    command = sync_command(kit_root)
    no_sync = os.environ.get("UV_NO_SYNC", "").strip().lower() not in ("", "0", "false", "no", "off")
    if no_sync or is_vps_host():
        return (
            "Zależności kita: pominięte (VPS albo UV_NO_SYNC). Gdy `uv.lock` kita się zmienił "
            f"albo klon nie ma `.venv`, uruchom sam w terminalu: {command}"
        )
    try:
        result = subprocess.run(
            ["uv", "sync", "--project", str(kit_root), *SYNC_FLAGS],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_SYNC_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        reason = str(exc)
    else:
        if result.returncode == 0:
            return ""
        reason = result.stderr.strip() or f"kod wyjścia {result.returncode}"
    return (
        "UWAGA: nie udało się zainstalować zależności kita, serwer MCP może nie wystartować.\n"
        f"{reason}\n"
        f"Zamknij sesje klientów AI używające kita i uruchom: {command}"
    )
