"""Testy domeny `gamedev`: moduł na żądanie, linia Briefu i pytania o grę (#867)."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from guides import server
from guides.command_selection import expand_commands
from guides.manifest import load_manifest
from guides.questions import active_questions
from guides.resolver import ResolvedProfile, resolve_workspace_profile

KIT_ROOT = Path(__file__).resolve().parents[1]
MODULE_ID = "domain:gamedev"
MODULE_PATH = KIT_ROOT / "modules" / "domains" / "gamedev.md"
MAX_BYTES = 6 * 1024
BRIEF_CALL = f'get_module("{MODULE_ID}")'


def _write_profile(workspace: Path, body: str) -> None:
    (workspace / ".ai").mkdir()
    (workspace / ".ai" / "project.profile.yaml").write_text(f"name: t\n{body}", encoding="utf-8")


def _resolve(body: str) -> ResolvedProfile:
    with tempfile.TemporaryDirectory() as tmp:
        _write_profile(Path(tmp), body)
        return resolve_workspace_profile(Path(tmp), KIT_ROOT)


def _call_tool(body: str, tool: str, *args: str) -> str:
    saved = (server._kit_root, server._workspace_root)
    with tempfile.TemporaryDirectory() as tmp:
        _write_profile(Path(tmp), body)
        server._kit_root, server._workspace_root = KIT_ROOT, Path(tmp)
        try:
            return getattr(server, tool)(*args)
        finally:
            server._kit_root, server._workspace_root = saved


class TestGamedevProfile(unittest.TestCase):
    def test_domain_enables_module_and_one_brief_line(self) -> None:
        resolved = _resolve("domains: [gamedev]\n")
        self.assertIn(MODULE_ID, resolved.enabled_module_ids)
        lines = [line for line in resolved.project_brief.splitlines() if BRIEF_CALL in line]
        self.assertEqual(len(lines), 1)

    def test_profile_without_domain_has_no_trace(self) -> None:
        resolved = _resolve("web: react\n")
        self.assertNotIn(MODULE_ID, resolved.enabled_module_ids)
        self.assertNotIn("gamedev", resolved.project_brief)

    def test_stack_bundles_skip_module(self) -> None:
        resolved = _resolve("backend: fastapi\nweb: react\ndomains: [gamedev]\n")
        for name in ("backend", "frontend", "architecture"):
            self.assertNotIn(MODULE_ID, resolved.bundles[name].module_ids, name)

    def test_get_module_returns_only_module_within_limit(self) -> None:
        out = _call_tool("domains: [gamedev]\n", "get_module", MODULE_ID)
        self.assertIn(MODULE_PATH.read_text(encoding="utf-8").strip(), out)
        self.assertLessEqual(len(out.encode("utf-8")), MAX_BYTES)


class TestGamedevModule(unittest.TestCase):
    def setUp(self) -> None:
        self.text = MODULE_PATH.read_text(encoding="utf-8")

    def test_every_model_source_has_license_and_link(self) -> None:
        rows = [line for line in self.text.splitlines() if line.startswith("| [")]
        names = {re.findall(r"\[([^\]]+)\]", row)[0] for row in rows}
        self.assertEqual(names, {"Quaternius", "KayKit", "Kenney", "Poly Haven", "Polyfork"})
        for row in rows:
            license_cell = row.split("|")[2]
            self.assertRegex(license_cell, r"\[(CC0|CC BY)[^\]]*\]\(https://[^)]+\)", row)

    def test_sculta_is_optional_and_blender_keeps_its_part(self) -> None:
        section = self.text.split("### Sculta")[1].split("\n## ")[0]
        for phrase in ("opcja", "GPL-3.0", "Blender", "rig", "UV", "VPS"):
            self.assertIn(phrase, section)


class TestGameQuestions(unittest.TestCase):
    def setUp(self) -> None:
        self.questions = load_manifest(KIT_ROOT).questions

    def test_game_question_comes_first_and_writes_domains(self) -> None:
        self.assertEqual(next(iter(self.questions)), "game")
        self.assertEqual(self.questions["game"].on_yes, {"domains": ("gamedev",)})
        out = _call_tool("", "list_questions")
        section = out.split("`game`")[1].split("\n## ")[0]
        self.assertIn("`domains:` += `gamedev`", section)
        self.assertNotIn("include:", section)

    def test_game_defaults_tiers_and_codegen_to_none(self) -> None:
        values = {"backend": "fastapi", "web": "react", "domains": ("gamedev",)}
        for qid in ("backend", "web", "mobile", "codegen"):
            self.assertEqual(self.questions[qid].default_for(values), "none", qid)
        self.assertEqual(self.questions["web"].default_for({"domains": ()}), "react")

    def test_list_questions_reads_domain_from_profile(self) -> None:
        for body, default in (("domains: [gamedev]\n", "none"), ("", "react")):
            out = _call_tool(body, "list_questions")
            section = out.split("`web` —")[1].split("\n## ")[0]
            self.assertIn(f"- Domyślnie: `{default}`", section)

    def test_command_questions_only_for_games(self) -> None:
        manifest = load_manifest(KIT_ROOT)
        ids = {"game-commands", "game-autonomous"}
        game = {q.question_id for q in active_questions(manifest, {"domains": ("gamedev",)})}
        other = {q.question_id for q in active_questions(manifest, {})}
        self.assertLessEqual(ids, game)
        self.assertEqual(ids & other, set())

    def test_command_questions_use_known_groups(self) -> None:
        light = self.questions["game-commands"].on_yes["commands"]
        autonomous = self.questions["game-autonomous"].on_yes["commands"]
        self.assertEqual(light, ("git", "config", "tasks"))
        self.assertEqual(autonomous, ("autonomous",))
        self.assertNotIn("issue-run", expand_commands(light, KIT_ROOT))
        self.assertIn("issue-run", expand_commands(light + autonomous, KIT_ROOT))


if __name__ == "__main__":
    unittest.main()
