"""Testy wspólnego parsera frontmattera YAML w ``scripts/frontmatter.py``."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = KIT_ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import frontmatter  # noqa: E402
import install_shared_skills  # noqa: E402
import model_tiers  # noqa: E402
import render_agent_commands  # noqa: E402


class TestFrontmatter(unittest.TestCase):
    """Jedno źródło parsowania frontmattera dla skryptów bootstrapu."""

    def test_scripts_share_same_parser(self) -> None:
        self.assertIs(render_agent_commands.parse_frontmatter, frontmatter.parse_frontmatter)
        self.assertIs(install_shared_skills.parse_frontmatter, frontmatter.parse_frontmatter)

    def test_parses_scalars_and_folded_blocks(self) -> None:
        text = (
            "---\n"
            "name: demo\n"
            "description: >-\n"
            "  pierwsza linia\n"
            "\n"
            "  druga linia\n"
            "model-tier: standard\n"
            "---\n\n\n"
            "Treść dokumentu\n"
        )
        meta, body = frontmatter.parse_frontmatter(text)
        self.assertEqual(
            meta,
            {
                "name": "demo",
                "description": "pierwsza linia druga linia",
                "model-tier": "standard",
            },
        )
        self.assertEqual(body, "Treść dokumentu\n")

    def test_parses_crlf_and_strips_leading_blank_lines(self) -> None:
        text = "---\r\nname: crlf\r\ndescription: >-\r\n  a\r\n  b\r\n---\r\n\r\n\r\nBody\r\n"
        meta, body = frontmatter.parse_frontmatter(text)
        self.assertEqual(meta, {"name": "crlf", "description": "a b"})
        self.assertEqual(body, "Body\r\n")

    def test_find_frontmatter_end_errors(self) -> None:
        with self.assertRaises(ValueError):
            frontmatter.find_frontmatter_end([])
        with self.assertRaises(ValueError):
            frontmatter.find_frontmatter_end(["brak\n", "---\n"])
        with self.assertRaises(ValueError):
            frontmatter.find_frontmatter_end(["---\n", "name: x\n"])

    def test_model_tiers_uses_shared_frontmatter_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            agents = Path(tmp) / "agents"
            agents.mkdir()
            (agents / "alpha.md").write_text(
                "---\nname: alpha\nmodel-tier: heavy\n---\n\nbody\n", encoding="utf-8"
            )
            self.assertEqual(model_tiers.template_tiers(agents), {"alpha": "heavy"})

            profile = (
                "targets:\n"
                "  claude:\n"
                "    standard:\n"
                "      providerInstanceId: claudeAgent\n"
                "      model: claude-sonnet-5-5\n"
                "    heavy:\n"
                "      providerInstanceId: claudeAgent\n"
                "      model: claude-opus-5-5\n"
                "      options: [{ id: effort, value: high }]\n"
                "agents:\n"
                "  heavy: alpha\n"
            )
            model_tiers.apply_models("claude", profile, agents)
            updated = (agents / "alpha.md").read_text(encoding="utf-8")
            self.assertIn("model: claude-opus-5-5\n", updated)
            self.assertIn("effort: high\n", updated)


if __name__ == "__main__":
    unittest.main()
