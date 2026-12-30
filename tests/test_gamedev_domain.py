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

    def test_empty_domains_key_is_no_domain(self) -> None:
        resolved = _resolve("domains:\n")
        self.assertNotIn(MODULE_ID, resolved.enabled_module_ids)
        self.assertEqual(resolved.unrecognised_decisions, ())

    def test_scalar_domain_works_like_one_item_list(self) -> None:
        resolved = _resolve("domains: gamedev\n")
        self.assertIn(MODULE_ID, resolved.enabled_module_ids)
        self.assertEqual(resolved.unrecognised_decisions, ())

    def test_unknown_domain_is_reported(self) -> None:
        resolved = _resolve("domains: [gamedv]\n")
        self.assertEqual(resolved.unrecognised_decisions, (("domains", "gamedv"),))

    def test_extends_merges_empty_and_scalar_domains(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "base.yaml"
            base.write_text("name: base\ndomains: gamedev\n", encoding="utf-8")
            _write_profile(root, f"extends: {base}\ndomains:\n")
            resolved = resolve_workspace_profile(root, KIT_ROOT)
        self.assertIn(MODULE_ID, resolved.enabled_module_ids)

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
        self.assertIn("Sculta 0.5.1", section)
        self.assertIn(
            "[GPL-3.0-or-later](https://github.com/wrong-nebula/sculta/blob/v0.5.1/LICENSE)",
            section,
        )


class TestGameQuestions(unittest.TestCase):
    def test_begin_refreshes_questions_before_tiers_even_after_card_change(self) -> None:
        template = KIT_ROOT / "templates/shared/agents/kit-project-begin.md"
        text = " ".join(template.read_text(encoding="utf-8").split())
        interview = text.split("## FAZA 2")[1].split("Potem **Tiery**")[0]
        self.assertRegex(interview, r"Po każdej zmianie `domains`.*usunięciu.*`list_questions`")
        card = text.split("## FAZA 3")[1].split("## FAZA 4")[0]
        self.assertRegex(card, r"`game`.*`list_questions`.*Tiery")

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

    def test_configured_game_keeps_yes_and_shows_current_value(self) -> None:
        for body, default, now in (("domains: [gamedev]\n", "yes", "gamedev"), ("", "no", "")):
            out = _call_tool(body, "list_questions")
            section = out.split("`game` —")[1].split("\n## ")[0]
            self.assertIn(f"- Domyślnie: `{default}`", section)
            self.assertIn(f"- Teraz w Profilu: `domains: [{now}]`", section)

    def test_skipped_codegen_still_tells_to_write_none_for_game(self) -> None:
        write = "- `codegen: none`"
        tiers = "backend: none\nweb: none\nmobile: none\ncodegen: orval\n"
        self.assertIn(write, _call_tool(f"{tiers}domains: [gamedev]\n", "list_questions"))
        self.assertNotIn(write, _call_tool(tiers, "list_questions"))
        pair = "backend: fastapi\nweb: react\ncodegen: orval\ndomains: [gamedev]\n"
        self.assertNotIn(write, _call_tool(pair, "list_questions"))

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
