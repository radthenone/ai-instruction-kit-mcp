#!/usr/bin/env python3
"""
Prefiks komend per klient (#525): podstawienie @KIT_CMD_PREFIX@, @KIT_NAME_PREFIX@ i @KIT_SKILL_PREFIX@.

Wartości czyta z sekcji ``command_prefixes`` w manifest.yaml. Czyta jednoliniowe wpisy
bez PyYAML, bo bootstrap działa też na czystym python3. Zgodność z ``load_manifest``
pilnuje tests/test_command_prefix.py.

Użycie:
    command_prefix.py copy MANIFEST TARGET SRC DEST [SRC DEST ...]
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

CMD_PLACEHOLDER = "@KIT_CMD_PREFIX@"
NAME_PLACEHOLDER = "@KIT_NAME_PREFIX@"
SKILL_PLACEHOLDER = "@KIT_SKILL_PREFIX@"
ALLOWED_SIGILS = ("/", "$")
_CLIENT_BLOCK = re.compile(r"<!-- clients: ([\w ,-]+) -->\n(.*?)<!-- /clients -->\n?", re.DOTALL)
# shortcut: czyta tylko wpisy command_prefixes w jednej linii, bez PyYAML (bootstrap działa na czystym python3); przejść na yaml.safe_load, gdy bootstrap zawsze dostaje KIT_PYTHON z PyYAML. Zgodność z load_manifest pilnuje test_reader_returns_same_values_as_load_manifest.
_ENTRY = re.compile(
    r'^  ([A-Za-z0-9_-]+): \{sigil: "([^"]*)", namespace: "([^"]*)", name_prefix: "([^"]*)"\}\s*$'
)


def skill_prefix_for(target: str, sigil: str = "/", namespace: str = "") -> str:
    """
    Wyznacz prefiks wywołania wspólnych skilli (``templates/shared/skills``) dla celu.

    W OpenCode wspólne skille lądują w ``.opencode/commands/kit-ai/`` jako ``/kit-ai/<nazwa>``,
    podczas gdy u pozostałych klientów (w tym Claude Code ``.claude/skills/``) zachowują ``/``.

    Args:
        target: Nazwa celu (klient albo ``shared``).
        sigil: Znak wywołania (``/`` albo ``$``).
        namespace: Przestrzeń nazw komend celu.

    Returns:
        str: Prefiks wywołania wspólnego skilla.
    """
    return f"{sigil}{namespace}" if target == "opencode" else sigil


def filter_client_blocks(text: str, client: str) -> str:
    """
    Odfiltruj bloki ``<!-- clients: a,b -->…<!-- /clients -->`` dla konkretnego klienta.

    Args:
        text: Treść szablonu.
        client: Identyfikator klienta docelowego (np. ``claude``, ``codex``).

    Returns:
        str: Treść bez znaczników ``<!-- clients: … -->``; bloki spoza ``client`` są usunięte.

    Raises:
        ValueError: Gdy blok jest niedomknięty albo zagnieżdżony.
    """
    if "<!-- clients" not in text and "<!-- /clients" not in text:
        return text

    def gate(match: re.Match[str]) -> str:
        names = {name.strip() for name in match.group(1).split(",")}
        return match.group(2) if client in names else ""

    filtered = _CLIENT_BLOCK.sub(gate, text)
    if "<!-- clients" in filtered or "<!-- /clients" in filtered:
        raise ValueError("niedomknięty albo zagnieżdżony blok <!-- clients: … -->")
    return filtered


def resolve(
    text: str,
    *,
    sigil: str = "/",
    namespace: str = "",
    name_prefix: str = "",
    skill_prefix: str | None = None,
) -> str:
    """
    Podstaw placeholdery prefiksu w tekście.

    Args:
        text: Treść szablonu.
        sigil: Znak wywołania (``/`` albo ``$``).
        namespace: Przestrzeń nazw w treści.
        name_prefix: Przestrzeń nazw we frontmatter ``name:``.
        skill_prefix: Prefiks wspólnych skilli (domyślnie ``sigil``).

    Returns:
        str: Treść bez placeholderów prefiksu.
    """
    resolved_skill = sigil if skill_prefix is None else skill_prefix
    return (
        text.replace(CMD_PLACEHOLDER, sigil + namespace)
        .replace(NAME_PLACEHOLDER, name_prefix)
        .replace(SKILL_PLACEHOLDER, resolved_skill)
    )


def read_values(manifest: Path, target: str) -> tuple[str, str, str]:
    """
    Odczytaj sigil, namespace i name_prefix celu z ``command_prefixes``.

    Args:
        manifest: Ścieżka do manifest.yaml.
        target: Nazwa celu (klient albo ``shared``).

    Returns:
        tuple[str, str, str]: (sigil, namespace, name_prefix).

    Raises:
        ValueError: Gdy cel nie ma wpisu albo sigil jest zły.
    """
    in_section = False
    found: tuple[str, str, str] | None = None
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if line.startswith("command_prefixes:"):
            in_section = True
            continue
        if in_section and line and not line.startswith((" ", "#")):
            break
        match = _ENTRY.match(line) if in_section else None
        if match and match.group(1) == target:
            # Ostatni wpis wygrywa, jak w PyYAML (load_manifest).
            found = (match.group(2), match.group(3), match.group(4))
    if found is None:
        raise ValueError(f"Brak command_prefixes dla celu: {target}")
    sigil, namespace, name_prefix = found
    if sigil not in ALLOWED_SIGILS:
        raise ValueError(f"command_prefixes.{target}.sigil: dozwolone / albo $, jest {sigil!r}")
    return sigil, namespace, name_prefix


def copy_template(manifest: Path, target: str, src: Path, dest: Path) -> None:
    """
    Skopiuj szablon do ``dest``, podstawiając prefiks celu i filtrując bloki klienta.

    Pliki bez placeholderów i bez bloków klienta idą bajt w bajt, tak jak ``cp``.

    Args:
        manifest: Ścieżka do manifest.yaml.
        target: Nazwa celu.
        src: Plik szablonu.
        dest: Miejsce docelowe.

    Raises:
        ValueError: Gdy cel nie ma wpisu w manifeście albo blok klienta jest błędny.
    """
    sigil, namespace, name_prefix = read_values(manifest, target)
    raw = src.read_bytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    has_client_blocks = target != "shared" and (b"<!-- clients" in raw or b"<!-- /clients" in raw)
    if (
        CMD_PLACEHOLDER.encode() in raw
        or NAME_PLACEHOLDER.encode() in raw
        or SKILL_PLACEHOLDER.encode() in raw
        or has_client_blocks
    ):
        text = resolve(
            raw.decode("utf-8"),
            sigil=sigil,
            namespace=namespace,
            name_prefix=name_prefix,
            skill_prefix=skill_prefix_for(target, sigil, namespace),
        )
        if has_client_blocks:
            text = filter_client_blocks(text, target)
        dest.write_bytes(text.encode("utf-8"))
    else:
        shutil.copyfile(src, dest)
    shutil.copymode(src, dest)


def main(argv: list[str]) -> int:
    """
    Punkt wejścia CLI.

    Args:
        argv: Argumenty z sys.argv: program, ``copy``, MANIFEST, TARGET i pary SRC DEST.

    Returns:
        int: Kod wyjścia.
    """
    if len(argv) < 6 or len(argv) % 2 or argv[1] != "copy":
        print(__doc__, file=sys.stderr)
        return 1
    try:
        for src, dest in zip(argv[4::2], argv[5::2]):
            copy_template(Path(argv[2]), argv[3], Path(src), Path(dest))
    except ValueError as exc:
        print(f"command_prefix: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
