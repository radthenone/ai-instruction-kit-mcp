#!/usr/bin/env python3
"""
Przygotuj frontmatter kopii agenta Claude Code (`.claude/agents/*.md`).

Użycie:
    quote_agent_description.py FILE [FILE ...]

1. Cytuje ``description:`` skalarem JSON, bo " #" albo ": " YAML czyta jako
   komentarz albo błąd (#547).
2. Dla agentów z ``readonly: true`` dopisuje ``disallowedTools: Write, Edit, MultiEdit, NotebookEdit``,
   żeby blokada edycji działała na poziomie narzędzi subagenta w Claude Code.
3. Usuwa ``disable-model-invocation:``, bo to właściwość skilli (SKILL.md), nie subagentów.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

READONLY_DISALLOWED_TOOLS = "Write, Edit, MultiEdit, NotebookEdit"


def quote_description(text: str) -> str:
    """
    Zapisz wartość ``description:`` we frontmatterze jako skalar JSON.

    Wartość już zacytowana zostaje bez zmian.

    Args:
        text: Treść pliku agenta z frontmatterem między liniami ``---``.

    Returns:
        str: Ta sama treść z zacytowanym ``description:``; reszta bez zmian.
    """
    lines = text.splitlines(keepends=True)
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    for i in range(1, end):
        if lines[i].startswith("description:"):
            value = lines[i].partition(":")[2].strip()
            if value[:1] not in ('"', "'"):
                lines[i] = f"description: {json.dumps(value, ensure_ascii=False)}\n"
    return "".join(lines)


def normalize_claude_agent(text: str) -> str:
    """
    Znormalizuj frontmatter kopii subagenta dla Claude Code (`.claude/agents/*.md`).

    Cytuje ``description:``, dopisuje ``disallowedTools`` przy ``readonly: true``
    oraz usuwa ``disable-model-invocation:`` (pole właściwe tylko dla skilli).

    Args:
        text: Treść pliku agenta z frontmatterem między liniami ``---``.

    Returns:
        str: Treść przygotowana dla ``.claude/agents/``.
    """
    quoted = quote_description(text)
    lines = quoted.splitlines(keepends=True)
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    has_disallowed = any(line.startswith("disallowedTools:") for line in lines[1:end])
    out: list[str] = []
    for i, line in enumerate(lines):
        if 0 < i < end and line.startswith("disable-model-invocation:"):
            continue
        out.append(line)
        if 0 < i < end and not has_disallowed and line.strip() == "readonly: true":
            out.append(f"disallowedTools: {READONLY_DISALLOWED_TOOLS}\n")
    return "".join(out)


def normalize_skill(text: str) -> str:
    """
    Znormalizuj frontmatter skilla Codexa albo Antigravity (``<nazwa>/SKILL.md``).

    Cytuje ``description:`` i usuwa ``readonly:``, bo to pole subagentów, nie skilli (#696).

    Args:
        text: Treść skilla z frontmatterem między liniami ``---``.

    Returns:
        str: Treść przygotowana dla ``.codex/skills/`` i ``.agents/skills/``.
    """
    lines = quote_description(text).splitlines(keepends=True)
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    return "".join(line for i, line in enumerate(lines) if not (0 < i < end and line.startswith("readonly:")))


def main(argv: list[str]) -> int:
    """
    Punkt wejścia CLI: normalizuje frontmatter agentów Claude Code w plikach na miejscu.

    Args:
        argv: Argumenty z sys.argv: program i pliki.

    Returns:
        int: Kod wyjścia.
    """
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 1
    for path in map(Path, argv[1:]):
        path.write_text(normalize_claude_agent(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
