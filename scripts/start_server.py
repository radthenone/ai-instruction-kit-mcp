"""Start serwera MCP z klonu kita — bez instalowania czegokolwiek (#853).

Wołany po ścieżce z konfiguracji klienta (``uv run --no-sync … python <klon>/scripts/start_server.py``),
więc działa bez ``guides-mcp.exe`` i go nie blokuje. Brak zależności kończy się komunikatem na
stderr z komendą naprawy, a nie samym ``Connection closed`` w kliencie.
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
# Podmiana, nie dopisanie: `scripts/` na sys.path nie jest serwerowi potrzebne.
sys.path[0] = str(KIT_ROOT / "src")

from guides.kit_env import sync_command


def main() -> int:
    """
    Uruchom serwer albo wyjaśnij, czego brakuje.

    Returns:
        int: ``1``, gdy zależności nie da się zaimportować; inaczej ``0`` po zamknięciu serwera.
    """
    try:
        from guides.server import main as serve
    except ImportError as exc:
        if (exc.name or "").split(".")[0] == "guides":
            raise  # błąd w kodzie kita, a nie brak zależności
        print(
            f"kit-ai-mcp: brak albo zła wersja zależności kita ({exc}).\n"
            "Start serwera niczego nie instaluje. Uruchom w terminalu:\n"
            f"  {sync_command(KIT_ROOT)}\n"
            "i zrestartuj klienta. Poza VPS to samo robi `kit-ai reload`, ale tylko gdy `kit-ai`\n"
            f'pochodzi z tego klonu: uv tool install --force --editable "{KIT_ROOT.as_posix()}"\n'
            "(`kit-ai` z `git+https://…` przepisze konfigurację na zdalne `uvx`).",
            file=sys.stderr,
        )
        return 1
    serve()
    return 0


if __name__ == "__main__":
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
