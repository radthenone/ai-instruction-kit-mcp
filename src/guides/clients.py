"""
Parsowanie i normalizacja listy klientów AI (`--clients` / GUIDES_CLIENTS).
"""

from __future__ import annotations

import logging
from functools import lru_cache

# Kanoniczne identyfikatory klientów (kolejność stabilna dla `all`).
KNOWN_CLIENTS: tuple[str, ...] = (
    "claude",
    "codex",
    "antigravity",
    "opencode",
)

# Klienci wycofani z kita (#699). Stare Profile i konfiguracje MCP wciąż ich wymieniają,
# więc nazwy są pomijane z ostrzeżeniem zamiast kończyć się błędem.
RETIRED_CLIENTS: frozenset[str] = frozenset(
    {"vscode", "copilot", "github-copilot", "kiro", "kilo", "cursor"}
)

CLIENT_ALIASES: dict[str, str] = {
    "agy": "antigravity",
}

# Zapis pustej listy: pusty string znaczy `all`, więc potrzebuje osobnej wartości.
_NO_CLIENTS = "none"

logger = logging.getLogger(__name__)


@lru_cache(maxsize=None)
def _warn_retired(client: str) -> None:
    """Ostrzeż o wycofanym kliencie — raz na proces (serwer czyta Profil wielokrotnie)."""
    logger.warning(
        "klient `%s` został wycofany z kita i jest pomijany; usuń go z `clients:` w Profilu "
        "i z argumentów serwera MCP",
        client,
    )


def normalize_client_id(raw: str) -> str:
    """
    Znormalizuj pojedynczy identyfikator klienta (lowercase, aliasy).

    Args:
        raw: Surowy token, np. ``Claude``, ``agy``.

    Returns:
        str: Kanoniczne id z ``KNOWN_CLIENTS``.

    Raises:
        ValueError: Gdy id nie jest znane.
    """
    key = raw.strip().lower()
    if not key:
        raise ValueError("pusty identyfikator klienta")
    key = CLIENT_ALIASES.get(key, key)
    if key not in KNOWN_CLIENTS:
        allowed = ", ".join(KNOWN_CLIENTS)
        raise ValueError(f"nieznany klient `{raw}` (dozwolone: {allowed}, all)")
    return key


def active_client_id(raw: str) -> str | None:
    """
    Znormalizuj identyfikator klienta, pomijając klientów wycofanych.

    Args:
        raw: Surowy token, np. ``claude``, ``vscode``.

    Returns:
        str | None: Kanoniczne id albo ``None`` (z ostrzeżeniem) dla klienta wycofanego.

    Raises:
        ValueError: Gdy id nie jest ani znane, ani wycofane.
    """
    key = raw.strip().lower()
    if key in RETIRED_CLIENTS:
        _warn_retired(key)
        return None
    return normalize_client_id(raw)


def parse_clients(value: str | None) -> list[str]:
    """
    Parsuj wartość ``--clients`` / ``GUIDES_CLIENTS``.

    Args:
        value: ``all``, pojedynczy klient, albo lista po przecinku.
            ``None`` / pusty string → ``["all"]`` (semantyka: wszystkie), ``none`` → ``[]``.

    Returns:
        list[str]: Albo ``["all"]``, albo posortowana unikalna lista kanonicznych id
        w kolejności ``KNOWN_CLIENTS``. Klienci wycofani są pomijani, więc lista samych
        wycofanych daje ``[]`` — nigdy ``all``.

    Raises:
        ValueError: Gdy któryś token jest nieprawidłowy.
    """
    if value is None or not str(value).strip():
        return ["all"]
    raw = str(value).strip()
    if raw.lower() == "all":
        return ["all"]
    if raw.lower() == _NO_CLIENTS:
        return []
    seen = {active_client_id(part) for part in raw.split(",")}
    # Stabilna kolejność jak w KNOWN_CLIENTS
    return [c for c in KNOWN_CLIENTS if c in seen]


def profile_clients_arg(raw: object) -> str:
    """``clients:`` z Profilu (string albo lista YAML; brak = ``all``) jako wartość ``--clients``."""
    if isinstance(raw, list):
        raw = ",".join(str(item) for item in raw)
    return format_clients_arg(parse_clients(str(raw) if raw else None))


def expand_clients(clients: list[str]) -> list[str]:
    """
    Rozwiń ``all`` do pełnej listy ``KNOWN_CLIENTS``.

    Args:
        clients: Wynik ``parse_clients``.

    Returns:
        list[str]: Konkretne id klientów do instalacji.
    """
    if clients == ["all"] or "all" in clients:
        return list(KNOWN_CLIENTS)
    return list(clients)


def format_clients_arg(clients: list[str]) -> str:
    """
    Sformatuj listę do zapisu w mcp.json (``all``, ``claude,codex`` albo ``none``).

    Args:
        clients: Wynik ``parse_clients`` (przed expand).

    Returns:
        str: Wartość flagi ``--clients``.
    """
    if clients == ["all"]:
        return "all"
    return ",".join(clients) or _NO_CLIENTS


def parse_codegraph_clients(raw: object) -> set[str]:
    """
    Parsuj wartość ``codegraph_clients:`` z Profilu (#365).

    Args:
        raw: Lista YAML, string po przecinku, "all", pusta lista lub None.

    Returns:
        set[str]: Zbiór kanonicznych id klientów z KNOWN_CLIENTS; pusty przy braku/błędzie.
    """
    if raw is None:
        return set()
    if isinstance(raw, (list, tuple)):
        raw = ",".join(str(item) for item in raw)
    token = str(raw).strip()
    if not token:
        return set()
    try:
        return set(expand_clients(parse_clients(token)))
    except ValueError:
        return set()

