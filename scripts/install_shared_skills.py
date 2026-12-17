#!/usr/bin/env python3
"""
Zainstaluj templates/shared/skills/*/SKILL.md do katalogu klienta.

Użycie:
    install_shared_skills.py CLIENT SRC_DIR DEST_DIR
    install_shared_skills.py prune-renamed CLIENT DEST_DIR [ROOT]

`prune-renamed` kasuje u odznaczonego klienta kitowe skille spod nazw sprzed zmiany
(`RENAMED_SKILLS`) — lista plików kita do prune zna już tylko nowe nazwy. Z ROOT
(workspace) nic nie kasuje, gdy DEST_DIR po rozwiązaniu dowiązań leży poza ROOT.

Cztery klienty czytają skille natywnie (`<nazwa>/SKILL.md` w katalogu skilli) —
dla nich instalacja to kopia całego katalogu razem z `scripts/`, `references/`
i `assets/`. Reszta nie ma formatu skilla, więc skill degraduje się do komendy
`/nazwa` w formacie danego klienta: nadal jest dostępny, ale trzeba go wywołać
ręcznie zamiast liczyć na to, że model sam go załaduje z `description`.

Zasoby obok SKILL.md przy degradacji przepadają — komenda to jeden plik. Skrypt
mówi o tym głośno, bo skill, który w połowie klientów gubi swoje `scripts/`,
jest gorszy niż skill, którego tam po prostu nie ma.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from command_prefix import filter_client_blocks, read_values, resolve, skill_prefix_for
from render_agent_commands import DEST_SUFFIX, RENDERERS

MANIFEST = Path(__file__).resolve().parents[1] / "manifest.yaml"

# Tag reparse junctionu (`mklink /J`). Python <3.12 nie ma `os.path.isjunction`,
# więc rozpoznajemy go po tagu z `os.lstat` (nazwa jak w winnt.h).
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003

# Klienci z natywnym katalogiem skilli. Dokąd dokładnie trafiają, decyduje
# bootstrap — tutaj liczy się tylko to, że dostają katalog, a nie jeden plik.
NATIVE_CLIENTS = {"claude", "cursor", "antigravity", "codex"}

# Klient bez natywnych skilli → format renderera z render_agent_commands.
# `kiro` czyta surowe pliki agentów, więc nie ma dla niego renderera — kopiujemy
# SKILL.md bez zmian, tak samo jak robi to copy_shared_agents().
DEGRADED_CLIENTS = {
    "vscode": "vscode",
    "kilo": "kilo",
    "opencode": "opencode",
    "kiro": None,
}

# Katalogi, które skill może mieć obok SKILL.md (kolejność jak w dokumentacji).
BUNDLED_DIRS = ("scripts", "references", "assets")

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


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Frontmatter skilla → (pola, treść).

    Własny parser zamiast tego z render_agent_commands, bo skille używają
    składanych bloków YAML (`description: >-` i wcięte linie pod spodem) —
    parser liniowy `key: value` zwróciłby dla nich dosłowne ">-".
    """
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("brak frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("niedomknięty frontmatter")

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
        if val in (">", ">-", "|", "|-"):
            key, folded = name, []
        else:
            meta[name] = val
    if key is not None:
        meta[key] = " ".join(folded).strip()

    body = "".join(lines[end + 1 :])
    while body.startswith("\n"):
        body = body[1:]
    return meta, body


def iter_skills(src_dir: Path) -> list[Path]:
    """Katalogi skilli w źródle — po jednym SKILL.md, w kolejności alfabetycznej."""
    return sorted(p.parent for p in src_dir.glob("*/SKILL.md"))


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


def install_native(skill_dir: Path, dest_dir: Path, client: str = "shared") -> None:
    dest = dest_dir / skill_dir.name
    if _is_link(dest):
        _remove_link(dest)
    elif dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(skill_dir, dest)
    for p in dest.rglob("*.md"):
        if p.is_file():
            raw = p.read_text(encoding="utf-8")
            resolved = _resolve_for_client(raw, client)
            if resolved != raw:
                p.write_text(resolved, encoding="utf-8", newline="\n")


def install_degraded(skill_dir: Path, dest_dir: Path, fmt: str | None, client: str = "shared") -> None:
    src = skill_dir / "SKILL.md"
    raw = src.read_text(encoding="utf-8")
    target = client if client != "shared" else (fmt or "shared")
    text = _resolve_for_client(raw, target)
    dropped = [name for name in BUNDLED_DIRS if (skill_dir / name).is_dir()]
    if dropped:
        print(
            f"UWAGA: skill {skill_dir.name} traci {', '.join(dropped)} — "
            f"{fmt or 'kiro'} instaluje skille jako komendę, czyli jeden plik",
            file=sys.stderr,
        )

    if fmt is None:
        # kiro: surowa kopia, nazwa pliku od skilla (SKILL.md wszędzie ta sama).
        (dest_dir / f"{skill_dir.name}.md").write_text(text, encoding="utf-8", newline="\n")
        return

    meta, body = parse_frontmatter(text)
    # `name` z frontmatter bywa inne niż katalog; komendę nazywa katalog, bo to on
    # jest jedyną nazwą widoczną we wszystkich klientach naraz.
    meta = {**meta, "name": skill_dir.name}
    out = RENDERERS[fmt](meta, body)
    suffix = DEST_SUFFIX.get(fmt, ".md")
    (dest_dir / f"{skill_dir.name}{suffix}").write_text(out, encoding="utf-8", newline="\n")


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
    if client in NATIVE_CLIENTS:
        return None
    fmt = DEGRADED_CLIENTS[client]
    return DEST_SUFFIX.get(fmt, ".md") if fmt else ".md"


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
    if len(argv) != 4 or argv[1] == "prune-renamed":
        print(__doc__, file=sys.stderr)
        return 1
    client, src_dir, dest_dir = argv[1], Path(argv[2]), Path(argv[3])

    if client not in NATIVE_CLIENTS and client not in DEGRADED_CLIENTS:
        print(f"Nieznany klient: {client}", file=sys.stderr)
        return 1

    skills = iter_skills(src_dir)
    if not skills:
        # Puste źródło to stan poprawny (kit bez skilli) — nie zakładamy katalogu
        # w projekcie użytkownika tylko po to, żeby został pusty.
        return 0

    dest_dir.mkdir(parents=True, exist_ok=True)
    for skill_dir in skills:
        if client in NATIVE_CLIENTS:
            install_native(skill_dir, dest_dir, client)
        else:
            install_degraded(skill_dir, dest_dir, DEGRADED_CLIENTS[client], client)
        remove_renamed(skill_dir.name, dest_dir, _renamed_suffix(client))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
