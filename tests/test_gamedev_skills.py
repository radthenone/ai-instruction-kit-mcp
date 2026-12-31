"""Testy skilli domeny ``gamedev``: kopie, licencje, odsyłacze, degradacja OpenCode i instalacja (#868)."""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
KIT_ROOT = TESTS_DIR.parents[0]
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(KIT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(KIT_ROOT / "scripts"))

from install_shared_skills import dropped_files, install_degraded  # noqa: E402
from test_bootstrap import _BootstrapTestCase, _snapshot  # noqa: E402

from guides import cli  # noqa: E402
from guides.command_selection import (  # noqa: E402
    blocked_domain_skills,
    parse_domains,
    read_domain_skills,
    skipped_commands,
)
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


def _run_cli(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


def _skill_files(name: str) -> set[str]:
    base = SKILLS_ROOT / name
    return {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()}


def _set_domains(app: Path, line: str) -> None:
    profile = app / ".ai" / "project.profile.yaml"
    kept = [
        row
        for row in profile.read_text(encoding="utf-8").splitlines()
        if not row.startswith("domains:")
    ]
    if line:
        kept.append(line)
    profile.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


class TestGamedevSkillSources(unittest.TestCase):
    """Kopie, licencje, spis źródeł, odsyłacze i ostrzeżenie OpenCode."""

    def test_manifest_domain_skills_matches_loader(self) -> None:
        raw = read_domain_skills(KIT_ROOT)
        loaded = load_manifest(KIT_ROOT).domain_skills
        self.assertEqual(raw, loaded)
        self.assertEqual(set(raw["gamedev"]), set(GAMEDEV_SKILLS))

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

    def test_no_uninstalled_skill_references_in_skill_md(self) -> None:
        for name in GAMEDEV_SKILLS:
            text = (SKILLS_ROOT / name / "SKILL.md").read_text(encoding="utf-8")
            with self.subTest(skill=name):
                for forbidden in FORBIDDEN_REFS:
                    self.assertNotIn(forbidden, text)
                self.assertIsNone(re.search(r"\.\./", text), f"martwy link ../ w {name}/SKILL.md")

    def test_isometric_ops_states_project_docs_precedence(self) -> None:
        text = (SKILLS_ROOT / "isometric-ops" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("project's `docs/` take precedence", text)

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

    def test_domain_helpers_parse_and_block(self) -> None:
        self.assertEqual(parse_domains("name: x\n"), set())
        self.assertEqual(parse_domains("domains:\nweb: none\n"), set())
        self.assertEqual(parse_domains("domains: gamedev\n"), {"gamedev"})
        self.assertEqual(parse_domains("domains: [gamedev]\n"), {"gamedev"})
        self.assertEqual(
            blocked_domain_skills("name: x\n", KIT_ROOT),
            set(GAMEDEV_SKILLS),
        )
        self.assertEqual(
            blocked_domain_skills("domains: [gamedev]\n", KIT_ROOT),
            set(),
        )
        skipped = skipped_commands(
            ["scripting-blender-scenes", "git-commit"],
            "name: x\nclients: claude\n",
            KIT_ROOT,
        )
        self.assertIn("scripting-blender-scenes", skipped)
        self.assertIn("gamedev", skipped["scripting-blender-scenes"])
        self.assertNotIn("git-commit", skipped)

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
    """Instalacja, .gitignore, stamp i sprzątanie po usunięciu domeny ``gamedev``."""

    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / "app"

    def test_gamedev_domain_installs_all_files_and_removing_domain_prunes_them(self) -> None:
        code, out = _run_cli("install", str(self.app), "--language", "pl", "--clients", "all")
        self.assertEqual(code, 0, out)

        # Pierwszy reload po install aktualizuje linię `Komendy:` w AGENTS.md (istniejące zachowanie).
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        # Bez `gamedev`: żadnego z 4 skilli u klientów ani w .gitignore / stampie.
        gitignore = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp = json.loads((self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8"))
        for name in GAMEDEV_SKILLS:
            self.assertNotIn(name, gitignore)
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())
            self.assertFalse((self.app / ".codex" / "skills" / name).exists())
            self.assertFalse((self.app / ".agents" / "skills" / name).exists())
            self.assertFalse((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").exists())
            self.assertFalse(any(name in path for path in stamp["copies"]))

        # Reload bez `gamedev` nie zmienia żadnego pliku (poza timestampem stampu).
        before_plain = _snapshot(self.app)
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)
        after_plain = _snapshot(self.app)
        for rel in set(before_plain) | set(after_plain):
            if rel == ".ai/.kit-bootstrap.json":
                continue
            self.assertEqual(before_plain.get(rel), after_plain.get(rel), rel)

        # Włączenie `domains: [gamedev]`: komplet plików u Claude, Codex, Antigravity + OpenCode + .gitignore + stamp.
        _set_domains(self.app, "domains: [gamedev]")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore_game = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp_game = json.loads(
            (self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8")
        )
        for name in GAMEDEV_SKILLS:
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
            # Ostrzeżenie OpenCode wymienia pliki spoza scripts/references/assets.
            self.assertIn(f"UWAGA: skill {name} traci", out)
        self.assertIn("examples/sample_model.json", out)
        self.assertIn("modeling.md", out)

        # Własny plik użytkownika pod nazwą skilla domenowego nie znika.
        own_skill = self.app / ".codex" / "skills" / "isometric-ops" / "SKILL.md"
        own_skill.write_text("moje lokalne zmiany\n", encoding="utf-8")

        # Usunięcie `gamedev` i reload sprząta wszystkie kopie kita, własny plik zostawia.
        _set_domains(self.app, "")
        code, out = _run_cli("reload", str(self.app))
        self.assertEqual(code, 0, out)

        gitignore_after = (self.app / ".gitignore").read_text(encoding="utf-8")
        stamp_after = json.loads(
            (self.app / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8")
        )
        self.assertEqual(own_skill.read_text(encoding="utf-8"), "moje lokalne zmiany\n")
        for name in GAMEDEV_SKILLS:
            self.assertNotIn(name, gitignore_after)
            self.assertFalse((self.app / ".claude" / "skills" / name).exists())
            self.assertFalse((self.app / ".agents" / "skills" / name).exists())
            self.assertFalse((self.app / ".opencode" / "commands" / "kit-ai" / f"{name}.md").exists())
            self.assertFalse(any(name in path for path in stamp_after["copies"]))
            if name != "isometric-ops":
                self.assertFalse((self.app / ".codex" / "skills" / name).exists())


if __name__ == "__main__":
    unittest.main()
