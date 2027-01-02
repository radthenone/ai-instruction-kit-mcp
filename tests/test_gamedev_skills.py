"""Testy skilli domeny ``gamedev``: kopie, licencje, znacznik pochodzenia, OpenCode i skrypty (#868)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
KIT_ROOT = TESTS_DIR.parents[0]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(KIT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(KIT_ROOT / "scripts"))

from frontmatter import parse_frontmatter  # noqa: E402
from install_shared_skills import (  # noqa: E402
    DOMAIN_SKILL_MARKER as INSTALL_MARKER,
    dropped_files,
    install_degraded,
    install_native,
)
from test_bootstrap import _BootstrapTestCase, _snapshot  # noqa: E402

from guides import cli  # noqa: E402
from guides.command_selection import (  # noqa: E402
    DOMAIN_SKILL_MARKER as SELECT_MARKER,
    SelectionError,
    blocked_domain_skills,
    effective_domains,
    installed_commands,
    parse_domains,
    prune_deselected,
    read_domain_skills,
    selected_commands,
    skipped_commands,
    unverified_domain_files,
)
from guides.doctor import run_doctor  # noqa: E402
from guides.manifest import load_manifest  # noqa: E402

SKILLS_ROOT = KIT_ROOT / "templates" / "shared" / "skills"
SOURCES_MD = SKILLS_ROOT / "SOURCES.md"

GAMEDEV_SKILLS = {
    "scripting-blender-scenes": {
        "commit": "cc5b5365da2aa162f5bf6586e506ab36255962be",
        "licenses": ("LICENSE",),
    },
    "gd-economy-balance": {
        "commit": "3e6bdee582390939274bb7561177f9bd7c61dc68",
        "licenses": ("LICENSE", "NOTICE.md"),
    },
    "web-game-playtest": {
        "commit": "2edd54a2af7234030770e862b155057df79988be",
        "licenses": ("LICENSE", "NOTICE"),
    },
    "isometric-ops": {
        "commit": "d15079fc3345d228f916de98cd7b9e1be68ce5f9",
        "licenses": ("LICENSE",),
    },
}

# Skille napisane w kicie: bez commita i licencji zewnętrznego repo.
KIT_GAMEDEV_SKILLS = {"gltf-models"}
ALL_GAMEDEV_SKILLS = set(GAMEDEV_SKILLS) | KIT_GAMEDEV_SKILLS

GLTF_TRANSFORM_VERSION = "4.5.1"

FORBIDDEN_REFS = (
    "gd-pacing-progression",
    "gd-ux-audit",
    "gd-playtest",
    "gd-prototype",
    "gd-design-review",
    "system_map.py",
    "PROJECT.md",
    "DECISIONS.md",
    "game-loop",
    "phaser-arcade-physics",
    "genart-ops",
    "threejs-ops",
    "color-ops",
    "frontend-design",
    "playwright-ops",
    "SKILL-RESOURCE-PROTOCOL.md",
)

GAME_COMMANDS_TEN = {
    "git-start",
    "git-check",
    "git-commit",
    "git-end",
    "cleanup",
    "kit-project-begin",
    "kit-project-edit",
    "kit-check",
    "create-task",
    "review-bugbot",
}


def _run_cli(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


def _skill_files(name: str) -> set[str]:
    base = SKILLS_ROOT / name
    return {
        p.relative_to(base).as_posix()
        for p in base.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    }


def _set_profile_line(app: Path, key: str, line: str) -> None:
    profile = app / ".ai" / "project.profile.yaml"
    kept = [
        row
        for row in profile.read_text(encoding="utf-8").splitlines()
        if not row.startswith(f"{key}:")
    ]
    if line:
        kept.append(line)
    profile.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def _set_domains(app: Path, line: str) -> None:
    _set_profile_line(app, "domains", line)


def _load_script(path: Path, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_blender() -> str | None:
    env_path = os.environ.get("BLENDER_PATH")
    if env_path and Path(env_path).is_file():
        return env_path
    return shutil.which("blender")


def _read_png_pixels(path: Path) -> tuple[int, int, int, int, list[list[tuple[int, ...]]]]:
    raw = path.read_bytes()
    pos = 8
    idat = b""
    w = h = bd = ct = 0
    while pos < len(raw):
        ln, typ = struct.unpack(">I4s", raw[pos : pos + 8])
        data = raw[pos + 8 : pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct = struct.unpack(">IIBB", data[:10])
        elif typ == b"IDAT":
            idat += data
    dec = zlib.decompress(idat)
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[ct]
    bpp = ch * (bd // 8)
    stride = w * bpp
    rows: list[bytearray] = []
    i = 0
    for _ in range(h):
        flt = dec[i]
        i += 1
        row = bytearray(dec[i : i + stride])
        i += stride
        if flt == 1:
            for x in range(bpp, stride):
                row[x] = (row[x] + row[x - bpp]) & 255
        elif flt == 2 and rows:
            for x in range(stride):
                row[x] = (row[x] + rows[-1][x]) & 255
        elif flt == 3:
            for x in range(stride):
                a = row[x - bpp] if x >= bpp else 0
                b = rows[-1][x] if rows else 0
                row[x] = (row[x] + ((a + b) >> 1)) & 255
        elif flt == 4:
            for x in range(stride):
                a = row[x - bpp] if x >= bpp else 0
                b = rows[-1][x] if rows else 0
                c = rows[-1][x - bpp] if (rows and x >= bpp) else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[x] = (row[x] + pr) & 255
        rows.append(row)
    pixels: list[list[tuple[int, ...]]] = []
    for y in range(h):
        line: list[tuple[int, ...]] = []
        for x in range(w):
            off = x * bpp
            if bd == 16:
                line.append(
                    tuple(struct.unpack(">H", rows[y][off + k * 2 : off + k * 2 + 2])[0] for k in range(ch))
                )
            else:
                line.append(tuple(rows[y][off : off + ch]))
        pixels.append(line)
    return w, h, bd, ct, pixels


class TestGamedevSkillSources(unittest.TestCase):
    """Kopie, licencje, znacznik pochodzenia, odsyłacze, OpenCode i skrypty."""

    def test_markers_match_and_preserve_frontmatter(self) -> None:
        self.assertEqual(INSTALL_MARKER, SELECT_MARKER)
        for name in ALL_GAMEDEV_SKILLS:
            text = (SKILLS_ROOT / name / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=name):
                self.assertIn(INSTALL_MARKER, text)
                meta, body = parse_frontmatter(text)
                self.assertEqual(meta["name"], name)
                self.assertIn(INSTALL_MARKER, body)

    def test_manifest_domain_skills_matches_loader(self) -> None:
        raw = read_domain_skills(KIT_ROOT)
        loaded = load_manifest(KIT_ROOT).domain_skills
        self.assertEqual(raw, loaded)
        self.assertEqual(set(raw["gamedev"]), ALL_GAMEDEV_SKILLS)

    def test_every_skill_has_licenses_and_sources_entry(self) -> None:
        self.assertTrue(SOURCES_MD.is_file())
        sources_text = SOURCES_MD.read_text(encoding="utf-8")
        for name, meta in GAMEDEV_SKILLS.items():
            with self.subTest(skill=name):
                skill_dir = SKILLS_ROOT / name
                self.assertTrue((skill_dir / "SKILL.md").is_file())
                for lic in meta["licenses"]:
                    self.assertTrue((skill_dir / lic).is_file(), f"brak {name}/{lic}")
                self.assertIn(name, sources_text)
                self.assertIn(meta["commit"], sources_text)
                self.assertIn("compositing_node_group", sources_text)

    def test_gltf_models_states_consent_source_decoder_and_vps_rules(self) -> None:
        text = (SKILLS_ROOT / "gltf-models" / "SKILL.md").read_text(encoding="utf-8")
        sections = dict(re.findall(r"^## ([^\n]+)\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE))
        for heading, phrases in {
            "Instalacja": ("po zgodzie użytkownika", "`vps`", "niczego nie instaluj", "kit-ai cloud run"),
            "Sprawdzanie": ("gltf-transform validate", "blokują oddanie modelu", "Ostrzeżenia wypisz"),
            "Zmniejszanie": ("wczytuje GLB w trakcie gry", "nowego pliku", "źródło zostaje", "--texture-size",
                            "extensionsUsed", "--simplify true", "--simplify false", "siatek kolizji",
                            "puste węzły i punkty zaczepienia", "--prune false", "--instance false",
                            "Nazwy węzłów"),
            "Dekodery": ("dopiero po sprawdzeniu", "--compress false", "Draco", "WebP",
                        "extensionsUsed", "EXT_mesh_gpu_instancing", "--instance true", "--instance false"),
        }.items():
            for phrase in phrases:
                with self.subTest(section=heading, phrase=phrase):
                    self.assertIn(phrase, " ".join(sections[heading].split()))
        install = sections["Instalacja"]
        self.assertLess(install.index("kit-ai host"), install.index("npm install"))
        self.assertLess(install.index("kit-ai host"), install.index("1. "))

    def test_gltf_models_package_matches_sources_entry(self) -> None:
        text = (SKILLS_ROOT / "gltf-models" / "SKILL.md").read_text(encoding="utf-8")
        rows = [
            line
            for line in SOURCES_MD.read_text(encoding="utf-8").splitlines()
            if line.startswith("| `gltf-models` |")
        ]
        self.assertEqual(len(rows), 1)
        for content in (text, rows[0]):
            versions = set(re.findall(r"@gltf-transform/cli@(\d+\.\d+\.\d+)", content))
            self.assertEqual(versions, {GLTF_TRANSFORM_VERSION})
            self.assertIn("MIT", content)
            self.assertIn("Node ≥ 20", content)

    def test_no_uninstalled_skill_references_in_docs_and_presets(self) -> None:
        for name in GAMEDEV_SKILLS:
            text = (SKILLS_ROOT / name / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=name):
                for forbidden in FORBIDDEN_REFS:
                    self.assertNotIn(forbidden, text)
                self.assertIsNone(re.search(r"\.\./", text), f"martwy link ../ w {name}/SKILL.md")
        iso_root = SKILLS_ROOT / "isometric-ops"
        doc_files = [
            *sorted((iso_root / "references").glob("*.md")),
            iso_root / "assets" / "palettes" / "three-tone-presets.json",
        ]
        for path in doc_files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.relative_to(iso_root).as_posix()):
                for forbidden in FORBIDDEN_REFS:
                    self.assertNotIn(forbidden, text)

    def test_isometric_ops_states_project_docs_precedence(self) -> None:
        text = (SKILLS_ROOT / "isometric-ops" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("project's `docs/` take precedence", text)

    def test_blender_path_rule_and_docs(self) -> None:
        sbs_text = (SKILLS_ROOT / "scripting-blender-scenes" / "SKILL.md").read_text(encoding="utf-8")
        iso_text = (SKILLS_ROOT / "isometric-ops" / "SKILL.md").read_text(encoding="utf-8")
        prerender_text = (
            SKILLS_ROOT / "isometric-ops" / "references" / "blender-prerender.md"
        ).read_text(encoding="utf-8")
        routes_text = (
            SKILLS_ROOT / "isometric-ops" / "references" / "task-routes.md"
        ).read_text(encoding="utf-8")
        docs_text = (KIT_ROOT / "website" / "docs" / "konfiguracja" / "profil.md").read_text(
            encoding="utf-8"
        )
        sources_text = SOURCES_MD.read_text(encoding="utf-8")

        # Jedno źródło reguły w scripting-blender-scenes/SKILL.md.
        self.assertIn("## Finding the Blender executable", sbs_text)
        section = sbs_text.split("## Finding the Blender executable", 1)[1].split("\n## ", 1)[0]
        for phrase in (
            "BLENDER_PATH",
            "`blender` in `PATH`",
            "do not search the disk",
            "does not exist",
            "silently falling back",
            'setx BLENDER_PATH "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe"',
            'export BLENDER_PATH="/opt/blender/blender"',
            'export BLENDER_PATH="/Applications/Blender.app/Contents/MacOS/Blender"',
            '"$BLENDER_PATH"',
            "cloud",
            "`vps`",
        ):
            with self.subTest(source="scripting-blender-scenes", phrase=phrase):
                self.assertIn(phrase, section)
        self.assertLess(section.index("BLENDER_PATH"), section.index("`blender` in `PATH`"))

        # isometric-ops/SKILL.md i referencje wskazują tę samą kolejność i sekcję.
        for label, content in (
            ("isometric-ops/SKILL.md", iso_text),
            ("isometric-ops/references/blender-prerender.md", prerender_text),
            ("isometric-ops/references/task-routes.md", routes_text),
        ):
            normalized = " ".join(content.split())
            with self.subTest(source=label):
                self.assertIn("BLENDER_PATH", normalized)
                self.assertIn("scripting-blender-scenes", normalized)
                self.assertIn("Finding the Blender executable", normalized)

        # Dokumentacja domeny gamedev opisuje BLENDER_PATH (Windows, Linux/macOS, chmura, VPS).
        game_doc = docs_text.split("## Gra", 1)[1].split("\n## ", 1)[0]
        for phrase in (
            "BLENDER_PATH",
            'setx BLENDER_PATH "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe"',
            'export BLENDER_PATH="/opt/blender/blender"',
            'export BLENDER_PATH="/Applications/Blender.app/Contents/MacOS/Blender"',
            "nieistniejący plik",
            "przeszukiwania dysku",
            "chmur",
            "`vps`",
        ):
            with self.subTest(source="website/docs/konfiguracja/profil.md", phrase=phrase):
                self.assertIn(phrase, game_doc)

        # SOURCES.md odnotowuje zmiany w obu skillach upstreamu.
        for name in ("scripting-blender-scenes", "isometric-ops"):
            row = next(line for line in sources_text.splitlines() if line.startswith(f"| `{name}` |"))
            with self.subTest(source="SOURCES.md", skill=name):
                self.assertIn("BLENDER_PATH", row)

    def test_apache_modified_file_has_notice_comment(self) -> None:
        text = (SKILLS_ROOT / "web-game-playtest" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("Modified by ai-instruction-kit-mcp", text)

    def test_opencode_warning_lists_every_dropped_file(self) -> None:
        for name in GAMEDEV_SKILLS:
            skill_dir = SKILLS_ROOT / name
            expected = dropped_files(skill_dir)
            self.assertGreater(len(expected), 0, name)
            with self.subTest(skill=name), tempfile.TemporaryDirectory() as tmp:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    install_degraded(skill_dir, Path(tmp), "opencode")
                msg = err.getvalue()
                for rel in expected:
                    self.assertIn(rel, msg, f"brak {rel} w ostrzeżeniu OpenCode dla {name}")
                self.assertTrue((Path(tmp) / f"{name}.md").is_file())

    def test_domain_helpers_parse_validate_empty_and_extends(self) -> None:
        self.assertEqual(parse_domains("name: x\n"), set())
        self.assertEqual(parse_domains("domains:\nweb: none\n"), set())
        self.assertEqual(parse_domains("domains: []\n"), set())
        self.assertEqual(parse_domains("domains: gamedev\n"), {"gamedev"})
        self.assertEqual(parse_domains("domains: [gamedev]\n"), {"gamedev"})
        for bad in ("domains: [gamedev\nweb: none\n", "domains:\n  gamedev: true\n", "domains: all\n"):
            with self.subTest(bad=bad), self.assertRaises(SelectionError):
                parse_domains(bad)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.yaml"
            base.write_text("name: base\ndomains: [gamedev]\n", encoding="utf-8")
            child = Path(tmp) / "child.yaml"
            child_text = f"name: child\nextends: {base}\n"
            child.write_text(child_text, encoding="utf-8")
            self.assertEqual(effective_domains(child_text, KIT_ROOT, profile_path=child), {"gamedev"})
            self.assertEqual(blocked_domain_skills(child_text, KIT_ROOT, profile_path=child), set())

            # Brakujący plik w `extends:` jest błędem.
            missing = Path(tmp) / "missing.yaml"
            with self.assertRaisesRegex(SelectionError, "extends:"):
                effective_domains(f"name: c\nextends: {missing}\n", KIT_ROOT, profile_path=child)

            # Doctor też zgłasza błąd brakującego `extends:`.
            ws = Path(tmp) / "ws"
            (ws / ".ai").mkdir(parents=True)
            (ws / ".ai/project.profile.yaml").write_text(
                f"name: t\nextends: {missing}\n", encoding="utf-8"
            )
            kinds = {f.kind for f in run_doctor(ws, KIT_ROOT, clients="claude").findings}
            self.assertIn("invalid-commands-config", kinds)

        self.assertEqual(blocked_domain_skills("name: x\n", KIT_ROOT), ALL_GAMEDEV_SKILLS)
        self.assertEqual(blocked_domain_skills("domains: []\n", KIT_ROOT), ALL_GAMEDEV_SKILLS)
        self.assertEqual(blocked_domain_skills("domains: [gamedev]\n", KIT_ROOT), set())

        game_profile = "name: game\nclients: claude\ndomains: [gamedev]\ncommands: [git, config, tasks]\n"
        expected = GAME_COMMANDS_TEN | ALL_GAMEDEV_SKILLS
        self.assertEqual(selected_commands(game_profile, KIT_ROOT), expected)
        self.assertEqual(installed_commands(game_profile, KIT_ROOT), expected)

        skipped = skipped_commands(
            ["scripting-blender-scenes", "git-commit"],
            "name: x\nclients: claude\n",
            KIT_ROOT,
        )
        self.assertIn("scripting-blender-scenes", skipped)
        self.assertIn("gamedev", skipped["scripting-blender-scenes"])
        self.assertNotIn("git-commit", skipped)

    def test_unverified_domain_files_uses_marker_and_render(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            ref = Path(tmp) / "ref"
            # Bez znacznika -> zostaje nawet gdy treść zgodna z renderem.
            unmarked = app / ".claude/skills/isometric-ops/SKILL.md"
            unmarked.parent.mkdir(parents=True)
            unmarked.write_text("obcy\n", encoding="utf-8")
            ref_file = ref / ".claude/skills/isometric-ops/SKILL.md"
            ref_file.parent.mkdir(parents=True)
            ref_file.write_text("obcy\n", encoding="utf-8")
            self.assertEqual(
                unverified_domain_files(
                    KIT_ROOT, app, [".claude/skills/isometric-ops/SKILL.md"], reference=ref
                ),
                [".claude/skills/isometric-ops/SKILL.md"],
            )
            # Ze znacznikiem i zgodny z renderem -> wolno usunąć.
            marked_text = f"tresc\n\n{INSTALL_MARKER}\n"
            unmarked.write_text(marked_text, encoding="utf-8")
            ref_file.write_text(marked_text, encoding="utf-8")
            self.assertEqual(
                unverified_domain_files(
                    KIT_ROOT, app, [".claude/skills/isometric-ops/SKILL.md"], reference=ref
                ),
                [],
            )

    def test_install_marker_rule_updates_keeps_extra_and_blocks_unmarked(self) -> None:
        skill_dir = SKILLS_ROOT / "isometric-ops"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Istniejący katalog BEZ znacznika -> kolizja, nic nie zapisuje, wpisuje do skip_log.
            skip_log = root / "skipped.txt"
            native_dest = root / ".claude/skills"
            foreign = native_dest / "isometric-ops/custom-note.md"
            foreign.parent.mkdir(parents=True)
            foreign.write_text("moje notatki\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                install_native(
                    skill_dir, native_dest, "claude", root=root, protect_existing=True, skip_log=skip_log
                )
            self.assertEqual(foreign.read_text(encoding="utf-8"), "moje notatki\n")
            self.assertFalse((native_dest / "isometric-ops/SKILL.md").exists())
            self.assertIn("kolizja", err.getvalue())
            self.assertIn(".claude/skills/isometric-ops", skip_log.read_text(encoding="utf-8"))

            # 2. Istniejący katalog ZE znacznikiem -> aktualizuje swoje pliki, dodatkowe zostają,
            # a nadpisanie zmienionego pliku wypisuje ostrzeżenie.
            (native_dest / "isometric-ops/SKILL.md").write_text(
                f"stary\n\n{INSTALL_MARKER}\n", encoding="utf-8"
            )
            err_ow = io.StringIO()
            with contextlib.redirect_stderr(err_ow):
                install_native(skill_dir, native_dest, "claude", root=root, protect_existing=True)
            self.assertEqual(foreign.read_text(encoding="utf-8"), "moje notatki\n")
            self.assertIn("UWAGA: nadpisuję zmieniony plik .claude/skills/isometric-ops/SKILL.md", err_ow.getvalue())
            self.assertIn(
                "Isometric Operations",
                (native_dest / "isometric-ops/SKILL.md").read_text(encoding="utf-8"),
            )

            # 2b. Dowiązanie / junction na podkatalogu `references/` -> pomija zapis i nie psuje celu.
            outside = root / "outside_refs"
            outside.mkdir()
            sentinel = outside / "projection-math.md"
            sentinel.write_text("spoza repo\n", encoding="utf-8")
            refs_link = native_dest / "isometric-ops/references"
            shutil.rmtree(refs_link)
            if sys.platform == "win32":
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(refs_link), str(outside)],
                    check=True,
                    capture_output=True,
                )
            else:
                refs_link.symlink_to(outside, target_is_directory=True)
            err_lnk = io.StringIO()
            with contextlib.redirect_stderr(err_lnk):
                install_native(skill_dir, native_dest, "claude", root=root, protect_existing=True)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "spoza repo\n")
            self.assertIn("dowiązanie w ścieżce", err_lnk.getvalue())

            # 3. Komenda OpenCode BEZ znacznika -> kolizja, nie nadpisuje.
            oc_dest = root / ".opencode/commands/kit-ai"
            oc_file = oc_dest / "isometric-ops.md"
            oc_dest.mkdir(parents=True)
            oc_file.write_text("moja komenda opencode\n", encoding="utf-8")
            err_oc = io.StringIO()
            with contextlib.redirect_stderr(err_oc):
                install_degraded(
                    skill_dir, oc_dest, "opencode", root=root, protect_existing=True, skip_log=skip_log
                )
            self.assertEqual(oc_file.read_text(encoding="utf-8"), "moja komenda opencode\n")
            self.assertIn("kolizja", err_oc.getvalue())

            # 4. Komenda OpenCode ZE znacznikiem -> aktualizuje normalnie.
            oc_file.write_text(f"stara\n\n{INSTALL_MARKER}\n", encoding="utf-8")
            install_degraded(skill_dir, oc_dest, "opencode", root=root, protect_existing=True)
            self.assertIn("Isometric Operations", oc_file.read_text(encoding="utf-8"))

    def test_copytree_ignores_pycache_and_pyc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src" / "demo"
            (src / "__pycache__").mkdir(parents=True)
            (src / "SKILL.md").write_text("---\nname: demo\ndescription: x\n---\n\nbody\n", encoding="utf-8")
            (src / "__pycache__" / "a.cpython-312.pyc").write_bytes(b"pyc")
            (src / "loose.pyc").write_bytes(b"pyc")
            dest = Path(tmp) / "dest"
            dest.mkdir()
            install_native(src, dest, "claude")
            copied = [p.relative_to(dest / "demo").as_posix() for p in (dest / "demo").rglob("*") if p.is_file()]
            self.assertEqual(copied, ["SKILL.md"])

    def test_prune_marked_removes_unmodified_and_keeps_unmarked_or_modified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "app"
            ref = Path(tmp) / "ref"
            rel_ok = ".claude/skills/isometric-ops/SKILL.md"
            rel_extra = ".claude/skills/isometric-ops/user-notes.md"
            marked = f"tresc kita\n\n{INSTALL_MARKER}\n"
            for base in (root, ref):
                p = base / rel_ok
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(marked, encoding="utf-8")
            (root / rel_extra).write_text("notatki użytkownika\n", encoding="utf-8")
            # Bez stampu, ale ZE znacznikiem: niezmieniony SKILL.md znika, plik użytkownika zostaje.
            report = prune_deselected(
                root, ref, ["isometric-ops"],
                domain_names=["isometric-ops"],
                domain_reasons={"isometric-ops": "brak domeny `gamedev` w Profilu"},
            )
            self.assertFalse((root / rel_ok).exists())
            self.assertTrue((root / rel_extra).is_file())
            self.assertTrue(any("treść inna niż kopia kita" in line for line in report))

            # Bez znacznika w katalogu: nic nie znika.
            unmarked_dir = root / ".codex/skills/gd-economy-balance"
            unmarked_dir.mkdir(parents=True)
            unmarked_skill = unmarked_dir / "SKILL.md"
            unmarked_skill.write_text("obcy skill\n", encoding="utf-8")
            report_unmarked = prune_deselected(
                root, ref, ["gd-economy-balance"],
                domain_names=["gd-economy-balance"],
                domain_reasons={"gd-economy-balance": "brak domeny `gamedev` w Profilu"},
            )
            self.assertTrue(unmarked_skill.is_file())
            self.assertTrue(any("brak znacznika" in line for line in report_unmarked))

    def test_sheet_pack_preserves_semitransparent_rgba_and_dotted_out_name(self) -> None:
        sheet_pack = (SKILLS_ROOT / "isometric-ops" / "scripts" / "sheet-pack.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('sheet.paste(crop, (f["x"], f["y"]))', sheet_pack)
        self.assertNotIn('sheet.paste(crop, (f["x"], f["y"]), crop)', sheet_pack)
        self.assertIn('out_base.with_name(out_base.name + ".png")', sheet_pack)
        self.assertIn('out_base.with_name(out_base.name + ".json")', sheet_pack)
        self.assertIn('sheet_path.with_name(sheet_path.name + ".tmp")', sheet_pack)
        self.assertIn('atlas_path.with_name(atlas_path.name + ".tmp")', sheet_pack)

    def test_blender_iso_rig_strict_mock_and_missing_passes(self) -> None:
        rig = _load_script(
            SKILLS_ROOT / "isometric-ops" / "assets" / "blender-iso-rig.py",
            "blender_iso_rig_test",
        )
        allowed_nodes = {
            "CompositorNodeRLayers",
            "CompositorNodeOutputFile",
            "CompositorNodeNormalize",
            "ShaderNodeMix",
            "ShaderNodeVectorMath",
            "ShaderNodeMath",
            "CompositorNodeCombineColor",
            "NodeGroupOutput",
        }

        class _Socket:
            def __init__(self, name: str) -> None:
                self.name = name
                self.default_value = None

        class _OutputItems:
            def __init__(self) -> None:
                self._items: list[types.SimpleNamespace] = []

            def new(self, socket_type: str, name: str):
                item = types.SimpleNamespace(socket_type=socket_type, name=name, save_as_render=True)
                self._items.append(item)
                return item

            def __len__(self) -> int:
                return len(self._items)

            def __getitem__(self, idx: int):
                return self._items[idx]

        class _Format:
            def __init__(self) -> None:
                self.media_type = "MULTI_LAYER_IMAGE"
                self._file_format = "OPEN_EXR_MULTILAYER"
                self.color_mode = ""
                self.color_depth = ""
                self.color_management = "FOLLOW_SCENE"
                self.view_settings = types.SimpleNamespace(view_transform="AgX")

            @property
            def file_format(self) -> str:
                return self._file_format

            @file_format.setter
            def file_format(self, value: str) -> None:
                if value == "PNG" and self.media_type != "IMAGE":
                    raise ValueError("PNG requires media_type = 'IMAGE'")
                self._file_format = value

        class _Node:
            def __init__(self, bl_idname: str) -> None:
                self.bl_idname = bl_idname
                self.name = bl_idname
                self.label = ""
                self.outputs = {
                    "Image": _Socket("Image"),
                    "Depth": _Socket("Depth"),
                    "Normal": _Socket("Normal"),
                    "Value": _Socket("Value"),
                    0: _Socket("0"),
                    1: _Socket("1"),
                    2: _Socket("2"),
                }
                self.inputs = [_Socket(str(i)) for i in range(8)]
                self.format = _Format()
                self.file_output_items = _OutputItems()
                self.directory = ""
                self.file_name = "blend_default_"

        class _Nodes(list):
            def get(self, name: str):
                return next((n for n in self if n.name == name), None)

            def new(self, bl_idname: str):
                if bl_idname not in allowed_nodes:
                    raise RuntimeError(f"Node type {bl_idname} undefined in Blender 5.x")
                node = _Node(bl_idname)
                self.append(node)
                return node

        class _Links(list):
            def new(self, src, dst) -> None:
                self.append((src, dst))

        created_groups: list[types.SimpleNamespace] = []

        def _new_group(name: str, type: str):
            grp = types.SimpleNamespace(
                name=name,
                type=type,
                nodes=_Nodes(),
                links=_Links(),
                interface=types.SimpleNamespace(new_socket=lambda **kw: None),
            )
            created_groups.append(grp)
            return grp

        fake_mat = types.SimpleNamespace(col=((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)))
        fake_cam = types.SimpleNamespace(
            data=types.SimpleNamespace(ortho_scale=4.0),
            matrix_world=types.SimpleNamespace(to_3x3=lambda: fake_mat),
        )
        scene = types.SimpleNamespace(
            compositing_node_group=None,
            camera=fake_cam,
            view_layers=[types.SimpleNamespace(use_pass_z=False, use_pass_normal=False)],
            frame_current=1,
            render=types.SimpleNamespace(filepath=""),
        )
        fake_bpy = types.SimpleNamespace(
            app=types.SimpleNamespace(version=(5, 3, 1), background=True),
            context=types.SimpleNamespace(
                scene=scene, view_layer=types.SimpleNamespace(update=lambda: None)
            ),
            data=types.SimpleNamespace(
                node_groups=types.SimpleNamespace(new=_new_group),
                objects={"RenderPlatform": types.SimpleNamespace(rotation_euler=(0.0, 0.0, 0.0))},
            ),
            ops=types.SimpleNamespace(render=types.SimpleNamespace(render=lambda write_still=True: None)),
        )
        with tempfile.TemporaryDirectory() as tmp:
            depth_out, normal_out = rig.enable_controlnet_passes(fake_bpy, tmp, cam=fake_cam)
            self.assertIsNotNone(depth_out)
            self.assertIsNotNone(normal_out)
            assert depth_out is not None and normal_out is not None
            self.assertEqual(depth_out.format.media_type, "IMAGE")
            self.assertEqual(normal_out.format.media_type, "IMAGE")
            self.assertEqual(normal_out.file_name, "")
            self.assertFalse(normal_out.file_output_items[0].save_as_render)
            self.assertEqual(len(created_groups), 1)
            self.assertIs(scene.compositing_node_group, created_groups[0])

            with (
                mock.patch.dict(sys.modules, {"bpy": fake_bpy, "mathutils": types.ModuleType("mathutils")}),
                mock.patch.object(rig, "build_rig", return_value=(fake_cam, None)),
                mock.patch.object(rig, "configure_render", return_value=None),
                mock.patch.object(sys, "argv", ["blender-iso-rig.py", "--", "--out", tmp, "--passes", "--json"]),
            ):
                out = io.StringIO()
                err = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
                    rig.main()
                self.assertEqual(caught.exception.code, rig.EXIT_NOTHING)
                self.assertIn("MISSING_PASSES", out.getvalue())

    def test_blender_iso_rig_real_blender_passes(self) -> None:
        blender = _find_blender()
        if not blender:
            self.skipTest("brak BLENDER_PATH ani blender w PATH")
        rig_path = SKILLS_ROOT / "isometric-ops" / "assets" / "blender-iso-rig.py"
        with tempfile.TemporaryDirectory() as tmp:
            res = subprocess.run(
                [
                    blender,
                    "-b",
                    "--factory-startup",
                    "--python-exit-code",
                    "1",
                    "-P",
                    str(rig_path),
                    "--",
                    "--projection",
                    "dimetric21",
                    "--directions",
                    "1",
                    "--resolution",
                    "64",
                    "--passes",
                    "--out",
                    tmp,
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            start = res.stdout.find("{")
            self.assertGreaterEqual(start, 0, res.stdout)
            payload = json.loads(res.stdout[start:])
            depth_file = Path(payload["meta"]["passes"]["depth"][0])
            normal_file = Path(payload["meta"]["passes"]["normal"][0])
            self.assertTrue(depth_file.is_file())
            self.assertTrue(normal_file.is_file())
            _, _, bd, _, pixels = _read_png_pixels(normal_file)
            scale = 257 if bd == 16 else 1
            corner = tuple(round(v / scale) for v in pixels[0][0])
            top = tuple(round(v / scale) for v in pixels[16][32])
            self.assertEqual(corner, (128, 128, 128))
            self.assertAlmostEqual(top[0], 128, delta=3)
            self.assertAlmostEqual(top[1], 238, delta=3)
            self.assertAlmostEqual(top[2], 191, delta=3)

    def test_bundled_offline_scripts_run(self) -> None:
        sim = SKILLS_ROOT / "gd-economy-balance" / "scripts" / "economy_sim.py"
        sample = SKILLS_ROOT / "gd-economy-balance" / "examples" / "sample_model.json"
        res = subprocess.run(
            [sys.executable, "-I", str(sim), "sim", str(sample), "--runs", "50", "--json"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertIn("stages", data)

        iso_check = SKILLS_ROOT / "isometric-ops" / "scripts" / "check-iso-facts.py"
        res_iso = subprocess.run(
            [sys.executable, str(iso_check), "--offline"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(res_iso.returncode, 0, res_iso.stdout + res_iso.stderr)


class TestGamedevSkillsBootstrap(_BootstrapTestCase, unittest.TestCase):
    """Instalacja, profil z commands:, znacznik pochodzenia, extends, domains [] i remove."""

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / "app"

    def test_gamedev_domain_installs_all_files_and_removing_domain_prunes_them(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "all")
        self.assertEqual(code, 0, out)

        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp = json.loads((self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8"))
        for name in ALL_GAMEDEV_SKILLS:
            self.assertNotIn(name, gitignore)
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())
            self.assertFalse((self.app / ".codex" / "skills" / name).exists())
            self.assertFalse((self.app / ".agents" / "skills" / name).exists())
            self.assertFalse((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").exists())
            self.assertFalse(any(name in path for path in stamp["copies"]))

        before_plain = _snapshot(self.app)
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        after_plain = _snapshot(self.app)
        for rel in set(before_plain) | set(after_plain):
            if rel == ".ai/.kit-bootstrap.json":
                continue
            self.assertEqual(before_plain.get(rel), after_plain.get(rel), rel)

        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore_game = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp_game = json.loads(
            (self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8")
        )
        for name in ALL_GAMEDEV_SKILLS:
            expected_files = _skill_files(name)
            for rel_dir in (".claude/skills", ".codex/skills", ".agents/skills"):
                dest = self.app / rel_dir / name
                actual_files = {
                    p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()
                }
                with self.subTest(skill=name, dest=rel_dir):
                    self.assertEqual(actual_files, expected_files)
            self.assertTrue((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").is_file())
            self.assertIn(f"!.claude/skills/{name}/", gitignore_game)
            self.assertIn(f"!.agents/skills/{name}/", gitignore_game)
            self.assertIn(f".claude/skills/{name}/SKILL.md", stamp_game["copies"])
            self.assertIn(f".codex/skills/{name}/SKILL.md", stamp_game["copies"])
            if dropped_files(SKILLS_ROOT / name):
                self.assertIn(f"UWAGA: skill {name} traci", out)
        self.assertIn("examples/sample_model.json", out)
        self.assertIn("modeling.md", out)

        # Własny plik użytkownika w katalogu ze znacznikiem zostaje, a niezmienione pliki kita znikają.
        own_extra = self.app / ".codex" / "skills" / "isometric-ops" / "custom.md"
        own_extra.write_text("moje lokalne zmiany\n", encoding="utf-8")

        _set_domains(self.app, "")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore_after = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp_after = json.loads(
            (self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8")
        )
        self.assertEqual(own_extra.read_text(encoding="utf-8"), "moje lokalne zmiany\n")
        self.assertIn("brak domeny `gamedev` w Profilu", out)
        for name in ALL_GAMEDEV_SKILLS:
            self.assertNotIn(name, gitignore_after)
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())
            self.assertFalse((self.app / ".agents" / "skills" / name).exists())
            self.assertFalse((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").exists())
            self.assertFalse(any(name in path for path in stamp_after["copies"]))
            if name != "isometric-ops":
                self.assertFalse((self.app / ".codex" / "skills" / name).exists())

    def test_recommended_game_profile_with_commands_gets_all_gamedev_skills(self) -> None:
        code, out = _run_cli(
            "install", str(self.app), "--language", "pl", "--clients", "claude,codex,antigravity",
            "--commands", "git,config,tasks",
        )
        self.assertEqual(code, 0, out)
        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        for name in ALL_GAMEDEV_SKILLS:
            with self.subTest(skill=name):
                for rel_dir in (".claude/skills", ".codex/skills", ".agents/skills"):
                    self.assertTrue((self.app / rel_dir / name / "SKILL.md").is_file())
                self.assertIn(f"!.claude/skills/{name}/", (self.app / ".gitignore").read_text(encoding="utf-8"))
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        for name in ALL_GAMEDEV_SKILLS:
            self.assertTrue((self.app / ".claude" / "skills" / name / "SKILL.md").is_file())

    def test_collision_preserves_user_dirs_legacy_opencode_and_stamp_entries(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "claude,codex,opencode")
        self.assertEqual(code, 0, out)

        # Użytkownik ma własny katalog bez znacznika + starą komendę OpenCode + katalog w .codex/agents.
        custom = self.app / ".codex" / "skills" / "gd-economy-balance" / "SKILL.md"
        custom.parent.mkdir(parents=True, exist_ok=True)
        custom.write_text("mój własny skill z upstreamu\n", encoding="utf-8")
        legacy_oc = self.app / ".opencode" / "command" / "isometric-ops.md"
        legacy_oc.parent.mkdir(parents=True, exist_ok=True)
        legacy_oc.write_text("moja stara komenda\n", encoding="utf-8")
        codex_agents_dir = self.app / ".codex" / "agents" / "isometric-ops" / "keep.md"
        codex_agents_dir.parent.mkdir(parents=True, exist_ok=True)
        codex_agents_dir.write_text("katalog użytkownika\n", encoding="utf-8")

        # Symulujemy istniejący wpis w stampie dla pominiętego skilla — nie może zginąć.
        stamp_path = self.app / ".ai" / ".kit-bootstrap.json"
        stamp_data = json.loads(stamp_path.read_text(encoding="utf-8"))
        stamp_data["copies"][".codex/skills/gd-economy-balance/SKILL.md"] = "zachowaj-mnie"
        stamp_path.write_text(json.dumps(stamp_data), encoding="utf-8")

        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        self.assertTrue(legacy_oc.is_file())
        self.assertEqual(custom.read_text(encoding="utf-8"), "mój własny skill z upstreamu\n")
        self.assertIn("kolizja", out)
        stamp_after = json.loads(stamp_path.read_text(encoding="utf-8"))
        self.assertEqual(
            stamp_after["copies"].get(".codex/skills/gd-economy-balance/SKILL.md"),
            "zachowaj-mnie",
        )

        # `kit-ai remove` też nie usuwa żadnego z tych plików/katalogów użytkownika.
        _set_domains(self.app, "domains: []")
        code, out = _run_cli("remove", str(self.app))
        self.assertEqual(code, 0, out)
        self.assertTrue(custom.is_file())
        self.assertTrue(legacy_oc.is_file())
        self.assertTrue(codex_agents_dir.is_file())

    def test_empty_domains_means_none_and_missing_extends_stops_reload(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "claude")
        self.assertEqual(code, 0, out)
        _set_domains(self.app, "domains: []")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        for name in ALL_GAMEDEV_SKILLS:
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())

        _set_domains(self.app, "domains: all")
        before = _snapshot(self.app)
        code, out = _run_cli("reload", str(self.app))
        self.assertNotEqual(code, 0, out)
        self.assertIn("domains:", out)
        self.assertEqual(_snapshot(self.app), before)

        _set_domains(self.app, "")
        missing = self.app / ".ai" / "nie-ma.yaml"
        _set_profile_line(self.app, "extends", f"extends: {missing}")
        before_ext = _snapshot(self.app)
        code, out = _run_cli("reload", str(self.app))
        self.assertNotEqual(code, 0, out)
        self.assertIn("extends:", out)
        self.assertEqual(_snapshot(self.app), before_ext)

    def test_extends_inherited_gamedev_installs_skills(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "claude")
        self.assertEqual(code, 0, out)
        base = self.app / ".ai" / "base.yaml"
        base.write_text("name: base\ndomains: [gamedev]\n", encoding="utf-8")
        _set_profile_line(self.app, "extends", f"extends: {base}")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        for name in ALL_GAMEDEV_SKILLS:
            self.assertTrue((self.app / ".claude" / "skills" / name / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
