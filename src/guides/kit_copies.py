"""Kit Copy: hash treści zapisywany w Bootstrap Stamp i sprawdzany przez doctora (ADR-0020).

Kit Copy to plik, który bootstrap przepisał w tym przebiegu (mtime nie starszy niż znacznik
startu) na powierzchni ``KIT_SURFACE``. Poza nią zostają pliki scalane lub zakładane tylko
przy braku (:data:`NOT_KIT_COPIES`) oraz pliki objęte ``.gitignore``. Hash liczy się bez treści
Project Blocks (linie między ``<!-- project:… -->`` a ``<!-- /project:… -->`` należą do
projektu) i z końcami linii LF, więc checkout z CRLF daje ten sam hash.

Bootstrap (``scripts/bootstrap-project.sh``) wywołuje ``python -m guides.kit_copies stamp``,
doctor używa :func:`current_hashes` — jedna definicja hasha dla obu.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

# Pliki, które bootstrap przepisuje, ale które nie są Kit Copy: scala je z treścią projektu,
# zakłada tylko wtedy, gdy ich brak (własność projektu), albo to konfigi per maszyna (MCP).
# Konfigi per maszyna są też ignorowane przez git; wpis tutaj działa także poza repo git.
NOT_KIT_COPIES = frozenset(
    {
        ".agents/hooks.json",
        ".agents/mcp_config.json",
        ".ai/project.md",
        ".ai/project.profile.yaml",
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".codex/config.toml",
        ".cursor/mcp.json",
        ".gitattributes",
        ".gitignore",
        ".kilocode/mcp.json",
        ".kiro/settings/mcp.json",
        ".mcp.json",
        ".vscode/mcp.json",
        "CLAUDE.md",
        # Kontrakt Matta: matt_contract zakłada je tylko przy braku, potem są własnością projektu.
        "docs/agents/domain.md",
        "docs/agents/issue-tracker.md",
        "docs/agents/triage-labels.md",
        "opencode.json",
    }
)
STAMP_REL = ".ai/.kit-bootstrap.json"
# Treść bloku projektu wypada z hasha; znaczniki zostają, więc usunięcie bloku też jest zmianą.
_PROJECT_BLOCK = re.compile(r"(<!-- project:[\w-]+ -->)(.*?)(<!-- /project:[\w-]+ -->)", re.DOTALL)
_GIT_TIMEOUT_SECONDS = 30


def copy_hash(data: bytes) -> str:
    """Hash treści Kit Copy bez Project Blocks.

    Args:
        data: Surowa zawartość pliku.

    Returns:
        str: SHA-256 (hex) znormalizowanej treści.
    """
    text = data.decode("utf-8", errors="surrogateescape").replace("\r\n", "\n")
    text = _PROJECT_BLOCK.sub(lambda match: match.group(1) + match.group(3), text)
    return hashlib.sha256(text.encode("utf-8", errors="surrogateescape")).hexdigest()


def expand(target: Path, rels: Iterable[str]) -> list[str]:
    """Pliki objęte wpisami Stampu; katalog (``cp -R`` w bootstrapie) daje wszystkie pliki pod nim.

    Args:
        target: Korzeń repo aplikacji.
        rels: Ścieżki względem ``target``: pliki albo katalogi.

    Returns:
        list[str]: Posortowane, unikalne ścieżki istniejących plików (posix).
    """
    files: set[str] = set()
    for rel in rels:
        path = target / rel
        if path.is_dir():
            files.update(
                child.relative_to(target).as_posix() for child in path.rglob("*") if child.is_file()
            )
        elif path.is_file():
            files.add(Path(rel).as_posix())
    return sorted(files)


def ignored(root: Path, rels: list[str]) -> set[str]:
    """Ścieżki z ``rels`` objęte ``.gitignore`` — po wzorcach, bez indeksu.

    Bez repo git nic nie jest ignorowane: nieznany stan nie wycisza doctora ani bootstrapu.

    Args:
        root: Katalog, z którego git czyta ``.gitignore``.
        rels: Ścieżki względem ``root``.

    Returns:
        set[str]: Ścieżki ignorowane przez git.
    """
    if not rels:
        return set()
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "--no-index", "--stdin", "-z"],
            input="\0".join(rels) + "\0",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if result.returncode not in (0, 1):  # 128: nie ma repo git
        return set()
    return {path for path in result.stdout.split("\0") if path}


def current_hashes(
    target: Path, rels: Iterable[str], *, ignore_root: Path | None = None
) -> dict[str, str]:
    """Hashe bieżącej treści Kit Copy w ``target``; brakujące i ignorowane pliki pomija.

    Args:
        target: Korzeń repo aplikacji, gdzie leżą pliki.
        rels: Wpisy Stampu: pliki albo katalogi względem ``target``.
        ignore_root: Repo, którego ``.gitignore`` obowiązuje; domyślnie ``target``.
            Dry-run bootstrapu liczy w sandboxie, a ignorowanie czyta prawdziwe repo.

    Returns:
        dict[str, str]: ``{ścieżka: hash}`` dla plików na dysku, nieignorowanych przez git.
    """
    files = expand(target, rels)
    skipped = ignored(ignore_root or target, files)
    hashes: dict[str, str] = {}
    for rel in files:
        if rel in skipped:
            continue
        try:
            hashes[rel] = copy_hash((target / rel).read_bytes())
        except OSError:
            continue
    return hashes


def head_hashes(target: Path, rels: Iterable[str]) -> dict[str, str]:
    """Hashe treści Kit Copy z commita ``HEAD`` — liczone tak samo jak bieżące (#822).

    Args:
        target: Korzeń repo aplikacji (może leżeć głębiej niż korzeń repo git).
        rels: Ścieżki plików względem ``target``.

    Returns:
        dict[str, str]: ``{ścieżka: hash}`` dla plików obecnych w ``HEAD``; pusty słownik
            bez gita, bez commita albo przy błędzie gita.
    """
    paths = list(rels)
    if not paths:
        return {}
    try:
        result = subprocess.run(
            ["git", "-C", str(target), "cat-file", "--batch"],
            input="".join(f"HEAD:./{rel}\n" for rel in paths).encode("utf-8"),
            capture_output=True,
            timeout=_GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0:
        return {}
    hashes: dict[str, str] = {}
    out, pos = result.stdout, 0
    for rel in paths:
        end = out.find(b"\n", pos)
        if end < 0:
            break
        header, pos = out[pos:end], end + 1
        # Nagłówek ``<sha> <typ> <rozmiar>``, potem treść i ``\n``; brak obiektu to ``<nazwa> missing``.
        last = header.rsplit(b" ", 1)[-1]
        if not last.isdigit():
            continue
        size = int(last)
        hashes[rel] = copy_hash(out[pos : pos + size])
        pos += size + 1
    return hashes


def written_since(target: Path, mark: Path) -> list[str]:
    """Pliki na powierzchni bootstrapu przepisane od założenia znacznika ``mark``.

    Args:
        target: Korzeń repo aplikacji.
        mark: Pusty plik założony na starcie przebiegu; jego mtime to początek przebiegu.

    Returns:
        list[str]: Posortowane ścieżki (posix) Kit Copy kandydatów, bez plików
            ``NOT_KIT_COPIES``, stampu i samego znacznika.
    """
    from guides.bootstrap import KIT_SURFACE

    since = mark.stat().st_mtime_ns
    skip = {*NOT_KIT_COPIES, STAMP_REL}
    try:
        skip.add(mark.relative_to(target).as_posix())
    except ValueError:
        pass
    written: set[str] = set()
    for entry in KIT_SURFACE:
        base = target / entry
        if base.is_file():
            candidates = [base]
        elif base.is_dir():
            candidates = [
                Path(root, name)
                for root, _, names in os.walk(base)
                for name in names
            ]
        else:
            continue
        for path in candidates:
            if path.is_symlink():
                continue
            try:
                fresh = path.stat().st_mtime_ns >= since
            except OSError:
                continue
            rel = path.relative_to(target).as_posix()
            if fresh and rel not in skip:
                written.add(rel)
    return sorted(written)


def stamp_copies(target: Path, mark: Path, *, ignore_root: Path | None = None) -> dict[str, str]:
    """Stamp przebiegu bootstrapu: hash każdej Kit Copy zapisanej od znacznika ``mark``.

    Args:
        target: Korzeń repo, w którym bootstrap pisał (sandbox przy dry-runie).
        mark: Znacznik startu przebiegu.
        ignore_root: Repo, którego ``.gitignore`` obowiązuje; domyślnie ``target``.

    Returns:
        dict[str, str]: ``{ścieżka: hash}`` posortowany po ścieżce.
    """
    return current_hashes(target, written_since(target, mark), ignore_root=ignore_root)


def main(argv: list[str] | None = None) -> int:
    """Wejście dla bootstrapu: ``stamp TARGET ZNACZNIK`` drukuje JSON ``{ścieżka: hash}``.

    Args:
        argv: Argumenty bez nazwy programu; ``None`` bierze ``sys.argv[1:]``.

    Returns:
        int: Kod wyjścia; 2 przy złym użyciu.
    """
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3 or args[0] != "stamp":
        print("użycie: python -m guides.kit_copies stamp TARGET ZNACZNIK", file=sys.stderr)
        return 2
    ignore_root = os.environ.get("KIT_WORKSPACE") or None
    hashes = stamp_copies(
        Path(args[1]),
        Path(args[2]),
        ignore_root=Path(ignore_root) if ignore_root else None,
    )
    print(json.dumps(hashes, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
