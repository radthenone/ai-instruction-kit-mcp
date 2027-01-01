#!/usr/bin/env python3
"""
Zainstaluj templates/shared/skills/*/SKILL.md do katalogu klienta.

Użycie:
    install_shared_skills.py CLIENT SRC_DIR DEST_DIR [ROOT] [--skip-log FILE]
    install_shared_skills.py prune-renamed CLIENT DEST_DIR [ROOT]

`prune-renamed` kasuje u odznaczonego klienta kitowe skille spod nazw sprzed zmiany
(`RENAMED_SKILLS`) — lista plików kita do prune zna już tylko nowe nazwy. Z ROOT
(workspace) nic nie kasuje, gdy DEST_DIR po rozwiązaniu dowiązań leży poza ROOT.

Trzy klienty czytają skille natywnie (`<nazwa>/SKILL.md` w katalogu skilli) —
dla nich instalacja to kopia całego katalogu razem z wszystkimi plikami obok
`SKILL.md`. OpenCode dostaje skill zdegradowany do komendy: nadal jest dostępny,
ale trzeba go wywołać ręcznie zamiast liczyć na to, że model sam go załaduje z
`description`.

Zasoby obok SKILL.md przy degradacji przepadają — komenda to jeden plik. Skrypt
mówi o tym głośno, wymieniając każdy pominięty plik, bo skill, który u części
klientów gubi swoje zasoby, jest gorszy niż skill, którego tam po prostu nie ma.

Dla skilli z sekcji ``domain_skills`` w ``manifest.yaml`` obowiązuje trwały znacznik
pochodzenia kita (``DOMAIN_SKILL_MARKER``) w ``SKILL.md`` / komendzie OpenCode:
- istniejący katalog / plik ze znacznikiem: kit aktualizuje swoje pliki, a dodatkowe
  pliki użytkownika zostają i niczego nie blokują;
- istniejący katalog / plik bez znacznika (lub link): kolizja — kit niczego nie
  zapisuje ani nie usuwa, wypisuje komunikat i (przy ``--skip-log``) zapisuje ścieżkę,
  żeby bootstrap zachował jej wpisy w Bootstrap Stamp.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

from command_prefix import filter_client_blocks, read_values, resolve, skill_prefix_for
from frontmatter import parse_frontmatter
from render_agent_commands import RENDERERS

MANIFEST = Path(__file__).resolve().parents[1] / "manifest.yaml"
DOMAIN_SKILL_MARKER = "<!-- instruction-kit:managed domain-skill -->"
STAMP_REL = ".ai/.kit-bootstrap.json"
_PROJECT_BLOCK = re.compile(r"(<!-- project:[\w-]+ -->)(.*?)(<!-- /project:[\w-]+ -->)", re.DOTALL)
_GROUP_LINE = re.compile(r"^  ([A-Za-z0-9_-]+): \[([^\]]*)\]\s*(?:#.*)?$")
_IGNORE_PATTERNS = shutil.ignore_patterns("__pycache__", "*.pyc")

# Tag reparse junctionu (`mklink /J`). Python <3.12 nie ma `os.path.isjunction`,
# więc rozpoznajemy go po tagu z `os.lstat` (nazwa jak w winnt.h).
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003

# Klienci z natywnym katalogiem skilli. Dokąd dokładnie trafiają, decyduje
# bootstrap — tutaj liczy się tylko to, że dostają katalog, a nie jeden plik.
NATIVE_CLIENTS = {"claude", "antigravity", "codex"}

# Klienci, u których skill staje się komendą (renderer o tej samej nazwie
# w render_agent_commands).
DEGRADED_CLIENTS = {"opencode"}

# Skille kita po zmianie nazwy: nowa nazwa → (stara nazwa, początek opisu kitowego
# skilla, wspólny dla wszystkich jego wersji i formatów). Starą kopię kasujemy tylko,
# gdy go zawiera — pod tą samą nazwą może leżeć cudzy skill (np. `retro` z
# mattpocock-skills, #422), także taki, który wspomina o komendzie kita.
RENAMED_SKILLS = {
    "kit-retro": (
        "retro",
        "Klasyfikacja znalezisk z wyniku skanu sesji agentów (`kit-ai retro scan`",
    )
}


def iter_skills(src_dir: Path) -> list[Path]:
    """Katalogi skilli w źródle — po jednym SKILL.md, w kolejności alfabetycznej."""
    return sorted(p.parent for p in src_dir.glob("*/SKILL.md"))


def _is_ignored_file(path: Path) -> bool:
    return "__pycache__" in path.parts or path.suffix == ".pyc"


def dropped_files(skill_dir: Path) -> list[str]:
    """Względne ścieżki (posix) wszystkich plików obok ``SKILL.md`` w katalogu skilla."""
    return sorted(
        path.relative_to(skill_dir).as_posix()
        for path in skill_dir.rglob("*")
        if path.is_file()
        and not _is_ignored_file(path)
        and path.relative_to(skill_dir).as_posix() != "SKILL.md"
    )


def _domain_skill_names(manifest: Path = MANIFEST) -> set[str]:
    """Nazwy skilli z sekcji ``domain_skills`` w ``manifest.yaml`` (bez PyYAML)."""
    if not manifest.is_file():
        return set()
    names: set[str] = set()
    inside = False
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if line.startswith("domain_skills:"):
            inside = True
        elif inside and line and not line.startswith((" ", "#")):
            break
        elif inside and (match := _GROUP_LINE.match(line)):
            for part in match.group(2).split(","):
                item = part.strip().strip("\"'").strip()
                if item:
                    names.add(item)
    return names


def _has_domain_marker(path: Path) -> bool:
    """Czy plik zawiera trwały znacznik pochodzenia kita."""
    if _is_link(path) or not path.is_file():
        return False
    try:
        return DOMAIN_SKILL_MARKER in path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def _record_skipped(skip_log: Path | None, dest: Path, root: Path | None) -> None:
    if skip_log is None:
        return
    try:
        rel = dest.relative_to(root).as_posix() if root is not None else dest.as_posix()
    except ValueError:
        rel = dest.as_posix()
    skip_log.parent.mkdir(parents=True, exist_ok=True)
    with skip_log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{rel}\n")


def _is_junction(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return getattr(st, "st_reparse_tag", 0) == IO_REPARSE_TAG_MOUNT_POINT


def _is_link(path: Path) -> bool:
    """Symlink albo junction — wpis, przez który `rmtree` nie może przejść."""
    return path.is_symlink() or _is_junction(path)


def _remove_link(path: Path) -> None:
    """Usuwa sam link, nigdy jego cel (także wiszący link i junction)."""
    if _is_junction(path) or (os.name == "nt" and path.is_dir()):
        # rmdir na Windows zdejmuje sam punkt reparse; zawartość celu zostaje.
        os.rmdir(path)
    else:
        path.unlink()


def _resolve_for_client(raw: str, client: str) -> str:
    """Podstaw placeholdery prefiksu i odfiltruj bloki klienta dla ``client``."""
    sigil, namespace, name_prefix = "/", "", ""
    if MANIFEST.is_file():
        try:
            sigil, namespace, name_prefix = read_values(MANIFEST, client)
        except ValueError:
            pass
    text = raw
    if "@KIT_" in text:
        text = resolve(
            text,
            sigil=sigil,
            namespace=namespace,
            name_prefix=name_prefix,
            skill_prefix=skill_prefix_for(client, sigil, namespace),
        )
    if client != "shared" and ("<!-- clients" in text or "<!-- /clients" in text):
        text = filter_client_blocks(text, client)
    return text


def _copy_hash(data: bytes) -> str:
    """Hash treści zgodny z ``guides.kit_copies.copy_hash`` (LF, bez Project Blocks)."""
    text = data.decode("utf-8", errors="surrogateescape").replace("\r\n", "\n")
    text = _PROJECT_BLOCK.sub(lambda match: match.group(1) + match.group(3), text)
    return hashlib.sha256(text.encode("utf-8", errors="surrogateescape")).hexdigest()


def _load_stamp_copies(root: Path | None) -> dict[str, str]:
    if root is None:
        return {}
    try:
        copies = json.loads((root / STAMP_REL).read_text(encoding="utf-8")).get("copies")
    except (OSError, ValueError, AttributeError):
        return {}
    return copies if isinstance(copies, dict) else {}


def _rendered_file_hash(src: Path, client: str) -> str:
    raw = src.read_bytes()
    if src.suffix == ".md":
        text = raw.decode("utf-8")
        resolved = _resolve_for_client(text, client)
        if resolved != text:
            return _copy_hash(resolved.encode("utf-8"))
    return _copy_hash(raw)


def _has_link_between(dest: Path, target: Path) -> bool:
    """Czy którykolwiek katalog/plik między ``dest`` a ``target`` (włącznie) jest linkiem/junctionem."""
    current = dest
    for part in target.relative_to(dest).parts:
        current = current / part
        if _is_link(current):
            return True
    return False


def _display_rel(target: Path, root: Path | None) -> str:
    if root is not None:
        try:
            return target.relative_to(root).as_posix()
        except ValueError:
            pass
    return target.as_posix()


def _sync_managed_files(skill_dir: Path, dest: Path, client: str, *, root: Path | None = None) -> None:
    """Nadpisz wyłącznie pliki pochodzące z ``skill_dir``; dodatkowe pliki użytkownika zostają."""
    copies = _load_stamp_copies(root)
    for src in sorted(skill_dir.rglob("*")):
        if not src.is_file() or _is_ignored_file(src):
            continue
        rel = src.relative_to(skill_dir)
        target = dest / rel
        rel_label = _display_rel(target, root)
        if _has_link_between(dest, target):
            print(
                f"UWAGA: pomijam plik {rel_label} — dowiązanie w ścieżce",
                file=sys.stderr,
            )
            continue
        if target.is_file():
            digest = _copy_hash(target.read_bytes())
            rendered_digest = _rendered_file_hash(src, client)
            if copies.get(rel_label) != digest and digest != rendered_digest:
                print(
                    f"UWAGA: nadpisuję zmieniony plik {rel_label}",
                    file=sys.stderr,
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, target)
        if target.suffix == ".md":
            raw = target.read_text(encoding="utf-8")
            resolved = _resolve_for_client(raw, client)
            if resolved != raw:
                target.write_text(resolved, encoding="utf-8", newline="\n")


def install_native(
    skill_dir: Path,
    dest_dir: Path,
    client: str = "shared",
    *,
    root: Path | None = None,
    protect_existing: bool = False,
    skip_log: Path | None = None,
) -> None:
    dest = dest_dir / skill_dir.name
    if protect_existing and (dest.exists() or _is_link(dest)):
        if _is_link(dest) or not dest.is_dir() or not _has_domain_marker(dest / "SKILL.md"):
            reason = (
                "istniejące dowiązanie użytkownika"
                if _is_link(dest)
                else "istniejący katalog/plik bez znacznika kita"
            )
            print(
                f"UWAGA: pomijam instalację skilla {skill_dir.name} w {dest} — kolizja ({reason})",
                file=sys.stderr,
            )
            _record_skipped(skip_log, dest, root)
            return
        # Katalog ze znacznikiem kita: aktualizuj tylko pliki skilla, własne pliki użytkownika zostają.
        _sync_managed_files(skill_dir, dest, client, root=root)
        return
    if _is_link(dest):
        _remove_link(dest)
    elif dest.exists():
        shutil.rmtree(dest)
    # `shutil.copy` (nie domyślne `copy2`) zostawia świeży mtime, więc Bootstrap Stamp
    # (`guides.kit_copies.written_since`) zapisuje skopiowane pliki skilla, a doctor je widzi.
    shutil.copytree(skill_dir, dest, copy_function=shutil.copy, ignore=_IGNORE_PATTERNS)
    for p in dest.rglob("*.md"):
        if p.is_file():
            raw = p.read_text(encoding="utf-8")
            resolved = _resolve_for_client(raw, client)
            if resolved != raw:
                p.write_text(resolved, encoding="utf-8", newline="\n")


def install_degraded(
    skill_dir: Path,
    dest_dir: Path,
    client: str,
    *,
    root: Path | None = None,
    protect_existing: bool = False,
    skip_log: Path | None = None,
) -> None:
    src = skill_dir / "SKILL.md"
    raw = src.read_text(encoding="utf-8")
    text = _resolve_for_client(raw, client)
    meta, body = parse_frontmatter(text)
    # `name` z frontmatter bywa inne niż katalog; komendę nazywa katalog, bo to on
    # jest jedyną nazwą widoczną we wszystkich klientach naraz.
    meta = {**meta, "name": skill_dir.name}
    out = RENDERERS[client](meta, body)
    dest = dest_dir / f"{skill_dir.name}.md"
    if protect_existing and (dest.exists() or _is_link(dest)):
        if _is_link(dest) or not _has_domain_marker(dest):
            reason = (
                "istniejące dowiązanie użytkownika"
                if _is_link(dest)
                else "istniejący plik bez znacznika kita"
            )
            print(
                f"UWAGA: pomijam instalację skilla {skill_dir.name} w {dest} — kolizja ({reason})",
                file=sys.stderr,
            )
            _record_skipped(skip_log, dest, root)
            return
    dropped = dropped_files(skill_dir)
    if dropped:
        print(
            f"UWAGA: skill {skill_dir.name} traci {', '.join(dropped)} — "
            f"{client} instaluje skille jako komendę, czyli jeden plik",
            file=sys.stderr,
        )
    dest.write_text(out, encoding="utf-8", newline="\n")


def remove_renamed(skill_name: str, dest_dir: Path, suffix: str | None) -> None:
    """Kasuje kopię skilla kita spod nazwy sprzed zmiany, cudzy skill zostawia.

    Args:
        skill_name: Obecna nazwa skilla (katalog w źródle).
        dest_dir: Katalog skilli albo komend klienta.
        suffix: Rozszerzenie pliku komendy; ``None`` dla klienta z natywnymi skillami.
    """
    if skill_name not in RENAMED_SKILLS:
        return
    old_name, marker = RENAMED_SKILLS[skill_name]
    old = dest_dir / old_name if suffix is None else dest_dir / f"{old_name}{suffix}"
    # Link to nie kopia kita (kit kopiuje pliki) — nie idziemy przez niego.
    if _is_link(old):
        return
    content = old / "SKILL.md" if suffix is None else old
    try:
        if marker not in content.read_text(encoding="utf-8"):
            return
        # Kit instalował sam SKILL.md — dodatkowe pliki są użytkownika.
        extra = suffix is None and any(p.name != "SKILL.md" for p in old.iterdir())
    except (OSError, UnicodeDecodeError):
        return
    if extra:
        print(
            f"UWAGA: zostawiam {old} — skill kita sprzed zmiany nazwy ma dodatkowe pliki, usuń ręcznie",
            file=sys.stderr,
        )
        return
    try:
        if suffix is None:
            shutil.rmtree(old)
        else:
            old.unlink()
    except OSError as exc:
        # Stara kopia to porządki, nie instalacja — reload ma dojść do końca.
        print(f"UWAGA: nie udało się usunąć {old}: {exc}", file=sys.stderr)


def _renamed_suffix(client: str) -> str | None:
    """Rozszerzenie komendy klienta bez natywnych skilli; ``None`` dla natywnego."""
    return None if client in NATIVE_CLIENTS else ".md"


def main(argv: list[str]) -> int:
    args = list(argv[1:])
    skip_log: Path | None = None
    if "--skip-log" in args:
        idx = args.index("--skip-log")
        if idx + 1 >= len(args):
            print(__doc__, file=sys.stderr)
            return 1
        skip_log = Path(args[idx + 1])
        del args[idx : idx + 2]
    if args[:1] == ["prune-renamed"] and len(args) in (3, 4):
        client, dest_dir = args[1], Path(args[2])
        if client not in NATIVE_CLIENTS and client not in DEGRADED_CLIENTS:
            print(f"Nieznany klient: {client}", file=sys.stderr)
            return 1
        # Katalog nadrzędny jako dowiązanie/junction poza workspace — nie kasujemy w celu (#566).
        if len(args) == 4 and not dest_dir.resolve().is_relative_to(Path(args[3]).resolve()):
            return 0
        for skill_name in RENAMED_SKILLS:
            remove_renamed(skill_name, dest_dir, _renamed_suffix(client))
        return 0
    if len(args) not in (3, 4) or args[:1] == ["prune-renamed"]:
        print(__doc__, file=sys.stderr)
        return 1
    client, src_dir, dest_dir = args[0], Path(args[1]), Path(args[2])
    root = Path(args[3]) if len(args) == 4 else None

    if client not in NATIVE_CLIENTS and client not in DEGRADED_CLIENTS:
        print(f"Nieznany klient: {client}", file=sys.stderr)
        return 1

    skills = iter_skills(src_dir)
    if not skills:
        # Puste źródło to stan poprawny (kit bez skilli) — nie zakładamy katalogu
        # w projekcie użytkownika tylko po to, żeby został pusty.
        return 0

    domain_names = _domain_skill_names()
    dest_dir.mkdir(parents=True, exist_ok=True)
    for skill_dir in skills:
        protect = skill_dir.name in domain_names
        if client in NATIVE_CLIENTS:
            install_native(
                skill_dir, dest_dir, client, root=root, protect_existing=protect, skip_log=skip_log
            )
        else:
            install_degraded(
                skill_dir, dest_dir, client, root=root, protect_existing=protect, skip_log=skip_log
            )
        remove_renamed(skill_dir.name, dest_dir, _renamed_suffix(client))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
