"""Karta `create-prompt` (#845): sześć kroków, `--dry-run`, rejestracja w briefie, tierach i dokumentacji."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

from guides.brief_rules import get_brief_rules, get_hook_rules

KIT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT_ROOT / "scripts"))

from model_tiers import parse_profile, template_tiers  # noqa: E402

CARD = KIT_ROOT / "templates" / "shared" / "agents" / "create-prompt.md"
DOCS = KIT_ROOT / "website" / "docs"
STEPS = ("Czytanie", "Ocena", "Grillowanie", "Karta", "Zapis", "Wykonanie")


def _section(text: str, heading: str) -> str:
    """Treść sekcji `## <heading…>` do następnego nagłówka tego samego poziomu."""
    match = re.search(
        rf"^## {re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL
    )
    if match is None:
        raise AssertionError(f"brak sekcji `## {heading}`")
    return match.group(1)


class TestCreatePromptCard(unittest.TestCase):
    def setUp(self) -> None:
        self.text = CARD.read_text(encoding="utf-8")

    def test_card_has_six_steps_in_order(self) -> None:
        steps = re.findall(r"^## Krok (\d) — (\w+)", self.text, re.MULTILINE)
        self.assertEqual(steps, [(str(i), name) for i, name in enumerate(STEPS, 1)])

    def test_help_lists_exactly_the_supported_flags(self) -> None:
        # Blok pomocy ma własne nagłówki `##`, więc wycinamy płot, nie sekcję.
        help_block = self.text.split("```markdown\n", 1)[1].split("```", 1)[0]
        self.assertIn("— pomoc", help_block)
        flags = set(re.findall(r"--[a-z][a-z-]+", help_block))
        self.assertEqual(flags, {"--dry-run", "--help"})

    def test_dry_run_forbids_writes_and_execution(self) -> None:
        section = _section(self.text, "`--dry-run`")
        self.assertIn("zero zapisów", section)
        self.assertIn("zero wykonania", section)
        self.assertIn("kroku 4", section)

    def test_docs_are_merged_before_issues_and_execution(self) -> None:
        section = _section(self.text, "Krok 5")
        self.assertLess(section.index("gh pr merge"), section.index("gh issue create"))
        for needle in (
            "## Kryteria akceptacji",
            "ready-for-agent",
            "size:",
            "docs/roadmap.md",
            "docs/prompts/",
        ):
            self.assertIn(needle, section)

    def test_execution_uses_issue_run_with_fallback_outside_t3(self) -> None:
        section = _section(self.text, "Krok 6")
        for needle in (
            "T3CODE_THREAD_ID",
            "t3_thread_launch",
            "@KIT_CMD_PREFIX@issue-run #",
            "Poza T3",
        ):
            self.assertIn(needle, section)


class TestCreatePromptRegistration(unittest.TestCase):
    def test_brief_and_hook_list_command(self) -> None:
        for lang in ("pl", "en"):
            with self.subTest(lang=lang):
                self.assertIn("create-prompt", get_brief_rules(lang))
                self.assertIn("create-prompt", get_hook_rules(lang))

    def test_command_docs_describe_it(self) -> None:
        self.assertIn(
            "| `create-prompt` |", (DOCS / "komendy" / "przeglad.md").read_text(encoding="utf-8")
        )
        page = (DOCS / "komendy" / "zadania-i-konfiguracja.md").read_text(encoding="utf-8")
        self.assertIn("--dry-run", _section(page, "`create-prompt`"))

    def test_copy_exists_for_each_profile_client(self) -> None:
        """Treść kopii pilnuje `test_generated_artifacts`; tu tylko komplet klientów z Profilu."""
        for rel in (
            ".claude/agents/create-prompt.md",
            ".claude/skills/kit-ai/skills/create-prompt/SKILL.md",
            ".codex/skills/create-prompt/SKILL.md",
            ".agents/skills/create-prompt/SKILL.md",
            ".opencode/commands/kit-ai/create-prompt.md",
        ):
            with self.subTest(file=rel):
                self.assertTrue((KIT_ROOT / rel).is_file())

    def test_heavy_tier_in_template_and_repo_profile(self) -> None:
        self.assertEqual(template_tiers(CARD.parent)["create-prompt"], "heavy")
        profile = (KIT_ROOT / ".ai" / "project.profile.yaml").read_text(encoding="utf-8")
        self.assertIn("create-prompt", (parse_profile(profile)[1] or {})["heavy"])


if __name__ == "__main__":
    unittest.main()
