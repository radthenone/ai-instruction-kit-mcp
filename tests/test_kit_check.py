"""Testy szablonu i generacji komendy `kit-check` (#914)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
from test_bootstrap import KIT_ROOT, _BootstrapTestCase
from test_command_prefix import _run_bootstrap

from guides import cli
from guides.command_selection import read_groups

EXPECTED_PATHS = (
    ".claude/agents/kit-check.md",
    ".claude/skills/kit-ai/skills/kit-check/SKILL.md",
    ".codex/skills/kit-check/SKILL.md",
    ".agents/skills/kit-check/SKILL.md",
    ".opencode/commands/kit-ai/kit-check.md",
)


class TestKitCheckTemplate(unittest.TestCase):
    """Sprawdzenie kontraktu szablonu `kit-check` i wpisu w manifeście."""

    def test_in_config_group(self) -> None:
        self.assertIn("kit-check", read_groups(KIT_ROOT)["config"])

    def test_template_covers_required_steps(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        for needle in (
            "name: @KIT_NAME_PREFIX@kit-check",
            "git pull --ff-only",
            "Nigdy nie aktualizuj klonu sam",
            "kit-ai status",
            "kit-ai reload",
            "kit-ai doctor --json",
            "chore: sync kit files",
            "review-security",
            "ready-for-human",
            "ADR-0020",
            "ADR-0021",
            "ADR-0022",
            "brak klucza znaczy wartość domyślną",
            "--help",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)


class TestKitCheckGeneration(_BootstrapTestCase):
    """Generacja komendy `kit-check` u wszystkich klientów oraz stan doctora."""

    def test_generated_for_all_clients_without_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            config_home = Path(tmp) / "config"
            result = _run_bootstrap(KIT_ROOT, workspace, config_home)
            self.assertEqual(result.returncode, 0, result.stderr)

            for rel in EXPECTED_PATHS:
                with self.subTest(path=rel):
                    path = workspace / rel
                    self.assertTrue(path.is_file(), f"brak pliku {rel}")
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("@KIT_CMD_PREFIX@", text)
                    self.assertNotIn("@KIT_NAME_PREFIX@", text)

    def test_reload_doctor_marks_kit_check_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            (workspace / ".ai").mkdir(parents=True)
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "language: pl\nclients: claude\ncommands: [git, tasks, kit-check]\n",
                encoding="utf-8",
            )
            (workspace / "BUGBOT.md").write_text(
                "<!-- project:rules -->\n`src/missing/`\n<!-- /project:rules -->\n",
                encoding="utf-8",
            )
            cli.reload_doctor(workspace, KIT_ROOT, "claude")
            state = json.loads((workspace / ".ai" / ".kit-doctor.json").read_text(encoding="utf-8"))
            self.assertTrue(state["manual_fix"])
            self.assertTrue(state["has_kit_check"])

            (workspace / ".ai" / "project.profile.yaml").write_text(
                "language: pl\nclients: claude\ncommands: [git, tasks, kit-project-edit]\n",
                encoding="utf-8",
            )
            cli.reload_doctor(workspace, KIT_ROOT, "claude")
            state = json.loads((workspace / ".ai" / ".kit-doctor.json").read_text(encoding="utf-8"))
            self.assertNotIn("manual_fix", state)
            self.assertFalse(state["has_kit_check"])


if __name__ == "__main__":
    unittest.main()
