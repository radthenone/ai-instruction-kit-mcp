#!/usr/bin/env python3
"""
Zainstaluj templates/shared/skills/*/SKILL.md do katalogu klienta.

Użycie:
    install_shared_skills.py CLIENT SRC_DIR DEST_DIR [ROOT]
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

Dla skilli z sekcji ``domain_skills`` w ``manifest.yaml`` instalator przed
nadpisaniem sprawdza istniejący cel po Bootstrap Stamp (``ROOT/.ai/.kit-bootstrap.json``)
albo po zgodności z bieżącym renderem kita: obce i dodatkowe pliki zostają bez zmian
z komunikatem o kolizji.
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
STAMP_REL = ".ai/.kit-bootstrap.json"
_GROUP_LINE = re.compile(r"^  ([A-Za-z0-9_-]+): \[([^\]]*)\]\s*(?:#.*)?$")
_PROJECT_BLOCK = re.compile(r"(<!-- project:[\w-]+ -->)(.*?)(<!-- /project:[\w-]+ -->)", re.DOTALL)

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


def dropped_files(skill_dir: Path) -> list[str]:
    """Względne ścieżki (posix) wszystkich plików obok ``SKILL.md`` w katalogu skilla."""
    return sorted(
        path.relative_to(skill_dir).as_posix()
        for path in skill_dir.rglob("*")
        if path.is_file() and path.relative_to(skill_dir).as_posix() != "SKILL.md"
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


def _copy_hash(data: bytes) -> str:
    """Hash treści zgodny z ``guides.kit_copies.copy_hash`` (LF, bez Project Blocks)."""
    text = data.decode("utf-8", errors="surrogateescape").replace("\r\n", "\n")
    text = _PROJECT_BLOCK.sub(lambda match: match.group(1) + match.group(3), text)
    return hashlib.sha256(text.encode("utf-8", errors="surrogateescape")).hexdigest()


def _load_stamp_copies(root: Path | None) -> dict[str, str]:
    """Odczytaj ``copies`` ze stampu w ``root``; brak albo błąd = pusty słownik."""
    if root is None:
        return {}
    try:
        copies = json.loads((root / STAMP_REL).read_text(encoding="utf-8")).get("copies")
    except (OSError, ValueError, AttributeError):
        return {}
    return copies if isinstance(copies, dict) else {}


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


def _rel_to_root(path: Path, root: Path | None) -> str | None:
    if root is None:
        return None
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return None


def _rendered_file_hash(src: Path, client: str) -> str:
    raw = src.read_bytes()
    if src.suffix == ".md":
        text = raw.decode("utf-8")
        resolved = _resolve_for_client(text, client)
        if resolved != text:
            return _copy_hash(resolved.encode("utf-8"))
    return _copy_hash(raw)


def _check_native_collision(
    skill_dir: Path, dest: Path, client: str, root: Path | None, copies: dict[str, str]
) -> str | None:
    """Zwróć opis kolizji z plikiem użytkownika w ``dest`` albo ``None`` gdy wolno nadpisać."""
    if _is_link(dest):
        return "istniejące dowiązanie użytkownika"
    if not dest.exists():
        return None
    if not dest.is_dir():
        return f"istniejący plik {dest.name}"
    for existing in sorted(dest.rglob("*")):
        if _is_link(existing):
            return f"dowiązanie {existing.relative_to(dest).as_posix()}"
        if not existing.is_file():
            continue
        subrel = existing.relative_to(dest).as_posix()
        digest = _copy_hash(existing.read_bytes())
        stamp_rel = _rel_to_root(existing, root)
        if stamp_rel is not None and copies.get(stamp_rel) == digest:
            continue
        src = skill_dir / subrel
        if not src.is_file():
            return f"dodatkowy plik {subrel}"
        if digest != _rendered_file_hash(src, client):
            return f"zmodyfikowany lub obcy plik {subrel}"
    return None


def install_native(
    skill_dir: Path,
    dest_dir: Path,
    client: str = "shared",
    *,
    root: Path | None = None,
    protect_existing: bool = False,
) -> None:
    dest = dest_dir / skill_dir.name
    if protect_existing:
        copies = _load_stamp_copies(root)
        collision = _check_native_collision(skill_dir, dest, client, root, copies)
        if collision is not None:
            print(
                f"UWAGA: pomijam instalację skilla {skill_dir.name} w {dest} — "
                f"kolizja z istniejącymi plikami użytkownika ({collision})",
                file=sys.stderr,
            )
            return
    if _is_link(dest):
        _remove_link(dest)
    elif dest.exists():
        shutil.rmtree(dest)
    # `shutil.copy` (nie domyślne `copy2`) zostawia świeży mtime, więc Bootstrap Stamp
    # (`guides.kit_copies.written_since`) zapisuje skopiowane pliki skilla, a doctor je widzi.
    shutil.copytree(skill_dir, dest, copy_function=shutil.copy)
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
        if _is_link(dest):
            print(
                f"UWAGA: pomijam instalację skilla {skill_dir.name} w {dest} — "
                "kolizja z istniejącym dowiązaniem użytkownika",
                file=sys.stderr,
            )
            return
        copies = _load_stamp_copies(root)
        digest = _copy_hash(dest.read_bytes())
        stamp_rel = _rel_to_root(dest, root)
        if not (
            (stamp_rel is not None and copies.get(stamp_rel) == digest)
            or digest == _copy_hash(out.encode("utf-8"))
        ):
            print(
                f"UWAGA: pomijam instalację skilla {skill_dir.name} w {dest} — "
                "kolizja z istniejącym plikiem użytkownika",
                file=sys.stderr,
            )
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
    if argv[1:2] == ["prune-renamed"] and len(argv) in (4, 5):
        client, dest_dir = argv[2], Path(argv[3])
        if client not in NATIVE_CLIENTS and client not in DEGRADED_CLIENTS:
            print(f"Nieznany klient: {client}", file=sys.stderr)
            return 1
        # Katalog nadrzędny jako dowiązanie/junction poza workspace — nie kasujemy w celu (#566).
        if len(argv) == 5 and not dest_dir.resolve().is_relative_to(Path(argv[4]).resolve()):
            return 0
        for skill_name in RENAMED_SKILLS:
            remove_renamed(skill_name, dest_dir, _renamed_suffix(client))
        return 0
    if len(argv) not in (4, 5) or argv[1] == "prune-renamed":
        print(__doc__, file=sys.stderr)
        return 1
    client, src_dir, dest_dir = argv[1], Path(argv[2]), Path(argv[3])
    root = Path(argv[4]) if len(argv) == 5 else None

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
            install_native(skill_dir, dest_dir, client, root=root, protect_existing=protect)
        else:
            install_degraded(skill_dir, dest_dir, client, root=root, protect_existing=protect)
        remove_renamed(skill_dir.name, dest_dir, _renamed_suffix(client))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
