#!/usr/bin/env python3
"""
Wspólny lekki parser frontmattera YAML dla skryptów bootstrapu (bez PyYAML).

Obsługuje proste pary ``klucz: wartość`` oraz bloki wieloliniowe (``>``, ``>-``,
``|``, ``|-``) używane przez ``templates/shared/skills/*/SKILL.md`` i agentów.
"""

from __future__ import annotations

from collections.abc import Sequence

_BLOCK_SCALARS = (">", ">-", "|", "|-")


def find_frontmatter_end(lines: Sequence[str]) -> int:
    """
    Znajdź indeks linii zamykającej ``---`` frontmattera YAML.

    Args:
        lines: Linie pliku Markdown (z końcami linii lub bez).

    Returns:
        int: Indeks linii zamykającej ``---``.

    Raises:
        ValueError: Gdy brak otwierającego lub zamykającego ogranicznika ``---``.
    """
    if not lines or lines[0].strip() != "---":
        raise ValueError("brak frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("niedomknięty frontmatter")
    return end


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """
    Rozdziel dokument Markdown z frontmatterem YAML na słownik pól i treść.

    Args:
        text: Pełna treść pliku Markdown zaczynająca się od ``---``.

    Returns:
        tuple[dict[str, str], str]: Para ``(pola, treść)`` bez wiodących pustych linii
            w treści.

    Raises:
        ValueError: Gdy brak frontmattera lub jest niedomknięty.
    """
    lines = text.splitlines(keepends=True)
    end = find_frontmatter_end(lines)

    meta: dict[str, str] = {}
    key: str | None = None
    folded: list[str] = []
    for line in lines[1:end]:
        stripped = line.strip()
        if key is not None and (line.startswith((" ", "\t")) or not stripped):
            if stripped:
                folded.append(stripped)
            continue
        if key is not None:
            meta[key] = " ".join(folded).strip()
            key, folded = None, []
        if ":" not in line:
            continue
        name, _, val = line.partition(":")
        name, val = name.strip(), val.strip()
        if val in _BLOCK_SCALARS:
            key, folded = name, []
        else:
            meta[name] = val
    if key is not None:
        meta[key] = " ".join(folded).strip()

    body = "".join(lines[end + 1 :])
    while body.startswith(("\n", "\r\n")):
        body = body.removeprefix("\r\n").removeprefix("\n")
    return meta, body
