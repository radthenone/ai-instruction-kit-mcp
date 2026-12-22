"""Odświeżanie części kitowej ``AGENTS.md`` z blokiem ``project:agents`` (#269, #355).

Ten sam model co ``BUGBOT.md`` (``guides.bugbot_md``): część kita z szablonu przy
każdym reloadzie, własna treść projektu w chronionym bloku. Blok ``## Agent skills``
(kontrakt Matta, ``matt_contract``) to treść kita spoza szablonu — nie trafia do bloku
projektu i nie wywołuje migracji.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from guides.brief_rules import get_brief_rules
from guides.bugbot_md import (
    SyncResult,
    extract_rules,
    is_pristine,
    render,
    sync_file,
)

CURRENT = """# AGENTS.md

## Warstwy

- reguła kita (nowa)

## Reguły projektu

<!-- project:agents -->
<!-- Wpisz tu reguły własne projektu — ten blok przechodzi przez `kit-ai reload` bez zmian. -->
<!-- /project:agents -->
"""

# Stara wersja szablonu: bez bloku, ze starymi guardami.
OLD = """# AGENTS.md

## Warstwy

- reguła kita (stara): `gate-push.sh`
"""

AGENT_SKILLS = """## Agent skills

### Issue tracker

GitHub issues (`gh` CLI). See `docs/agents/issue-tracker.md`.
"""


class TestAgentsSync(unittest.TestCase):
    def _sync(self, dest_text: str, history: list[str]) -> tuple[str, SyncResult]:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "AGENTS.md"
            source = Path(tmp) / "template.md"
            dest.write_text(dest_text, encoding="utf-8", newline="\n")
            source.write_text(CURRENT, encoding="utf-8", newline="\n")
            result = sync_file(dest, source, history=history, label="AGENTS.md", block="agents")
            return dest.read_text(encoding="utf-8"), result

    def test_untouched_old_file_is_replaced_with_current_template(self) -> None:
        text, _ = self._sync(OLD, [CURRENT, OLD])

        self.assertEqual(text, CURRENT)

    def test_own_lines_move_into_project_agents_block(self) -> None:
        text, result = self._sync(OLD + "\n## Nasze\n\n- Nasza reguła A\n", [CURRENT, OLD])

        self.assertEqual(result.action, "migrated")
        self.assertEqual(extract_rules(text, "agents"), "\n## Nasze\n\n- Nasza reguła A\n")
        self.assertNotIn("gate-push.sh", text)
        self.assertIn("- reguła kita (nowa)", text)
        self.assertIn("project:agents", result.message)

    def test_block_survives_and_kit_part_is_refreshed(self) -> None:
        rules = "\n- Nasza reguła B\n"
        dest = render(CURRENT, "", rules, block="agents").replace("(nowa)", "(zmieniona ręcznie)")

        text, result = self._sync(dest, [])

        self.assertEqual(result.action, "refreshed")
        self.assertEqual(extract_rules(text, "agents"), rules)
        self.assertIn("- reguła kita (nowa)", text)

    def test_agent_skills_section_stays_outside_block(self) -> None:
        """Blok Matta dopisany po szablonie nie jest „własną linią” projektu."""
        text, result = self._sync(OLD + "\n" + AGENT_SKILLS, [CURRENT, OLD])

        self.assertEqual(text, CURRENT + "\n" + AGENT_SKILLS)
        self.assertEqual(result.moved, [])

    def test_current_file_with_agent_skills_is_unchanged(self) -> None:
        text, result = self._sync(CURRENT + "\n" + AGENT_SKILLS, [])

        self.assertEqual(result.action, "unchanged")
        self.assertEqual(text, CURRENT + "\n" + AGENT_SKILLS)

    def test_edited_kit_lines_without_block_are_uncertain_one_line(self) -> None:
        dest = OLD.replace("(stara)", "(po naszemu)")

        text, result = self._sync(dest, [CURRENT, OLD])

        self.assertEqual(result.action, "uncertain")
        self.assertEqual(text, dest)
        self.assertEqual(len(result.message.splitlines()), 1, result.message)
        self.assertIn("AGENTS.md", result.message)
        self.assertIn("project:agents", result.message)
        self.assertIn('/kit-project-edit "napraw zgłoszenia doctora"', result.message)

    def test_real_template_has_block_and_is_pristine(self) -> None:
        template = (
            Path(__file__).resolve().parents[1] / "templates" / "AGENTS.md"
        ).read_text(encoding="utf-8")

        self.assertIsNotNone(extract_rules(template, "agents"))
        self.assertTrue(is_pristine(render(template, "", block="agents"), template, "agents"))
        paths = {"design-guide": "docs/Mój styl/guide.md"}
        design = render(template, "design", paths=paths, block="agents")
        self.assertIn("`docs/Mój styl/guide.md`", design)
        self.assertTrue(is_pristine(design, template, "agents"))


WITH_BRIEF = """# AGENTS.md

## Brief projektu

<!-- kit:brief -->
_Brief nie jest jeszcze wyrenderowany._
<!-- /kit:brief -->

<!-- kit:brief-rules -->
_Reguły nie są jeszcze wyrenderowane._
<!-- /kit:brief-rules -->

## Reguły projektu

<!-- project:agents -->
<!-- Wpisz tu reguły własne projektu. -->
<!-- /project:agents -->
"""


class TestAgentsBrief(unittest.TestCase):
    """Blok ``kit:brief`` jest generowany z Profilu i odświeżany przy reloadzie (#307)."""

    def test_render_embeds_generated_brief(self) -> None:
        text = render(WITH_BRIEF, "", block="agents", brief="> **Priorytet:** kit")

        self.assertIn("<!-- kit:brief -->\n> **Priorytet:** kit\n<!-- /kit:brief -->", text)

    def test_brief_is_kit_content_not_project_rule(self) -> None:
        """Brief nie trafia do bloku projektu przy migracji ani przy porównaniu."""
        rendered = render(WITH_BRIEF, "", block="agents", brief="> **Priorytet:** kit")

        self.assertEqual(extract_rules(rendered, "agents"), extract_rules(WITH_BRIEF, "agents"))
        self.assertTrue(is_pristine(rendered, WITH_BRIEF, "agents"))

    def test_sync_replaces_stale_brief(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "AGENTS.md"
            source = Path(tmp) / "template.md"
            dest.write_text(
                render(WITH_BRIEF, "", block="agents", brief="stary brief"),
                encoding="utf-8",
                newline="\n",
            )
            source.write_text(WITH_BRIEF, encoding="utf-8", newline="\n")

            result = sync_file(dest, source, block="agents", brief="nowy brief")

            text = dest.read_text(encoding="utf-8")
            self.assertEqual(result.action, "refreshed")
            self.assertIn("nowy brief", text)
            self.assertNotIn("stary brief", text)


class TestAgentsBriefRules(unittest.TestCase):
    """Blok ``kit:brief-rules`` jest renderowany z szablonu w wybranym języku (#355)."""

    def test_render_embeds_brief_rules(self) -> None:
        en_rules = get_brief_rules("en")
        text = render(WITH_BRIEF, "", block="agents", brief_rules=en_rules)

        self.assertIn(f"<!-- kit:brief-rules -->\n{en_rules.strip()}\n<!-- /kit:brief-rules -->", text)

    def test_brief_rules_is_kit_content_not_project_rule(self) -> None:
        """Reguły briefu to treść kita — nie trafiają do bloku projektu i nie psują is_pristine."""
        rendered = render(WITH_BRIEF, "", block="agents", brief_rules=get_brief_rules("en"))

        self.assertEqual(extract_rules(rendered, "agents"), extract_rules(WITH_BRIEF, "agents"))
        self.assertTrue(is_pristine(rendered, WITH_BRIEF, "agents"))

    def test_sync_replaces_stale_brief_rules(self) -> None:
        """Sync odświeża blok kit:brief-rules nowym wariantem językowym."""
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "AGENTS.md"
            source = Path(tmp) / "template.md"
            dest.write_text(
                render(WITH_BRIEF, "", block="agents", brief_rules=get_brief_rules("pl")),
                encoding="utf-8",
                newline="\n",
            )
            source.write_text(WITH_BRIEF, encoding="utf-8", newline="\n")

            en_rules = get_brief_rules("en")
            result = sync_file(dest, source, block="agents", brief_rules=en_rules)

            text = dest.read_text(encoding="utf-8")
            self.assertEqual(result.action, "refreshed")
            self.assertIn(en_rules.strip(), text)
            self.assertNotIn("Zadanie kodowe", text)


class TestRepoDocsIssue698(unittest.TestCase):
    """Dokumenty repo mają działającą komendę testów modułów bez starego skilla (#698)."""

    def test_module_test_command_uses_discover(self) -> None:
        """`AGENTS.md` i `.ai/project.md` używają `discover -p`, nie `unittest tests.<moduł>`."""
        kit_root = Path(__file__).resolve().parents[1]
        for rel in ("AGENTS.md", ".ai/project.md"):
            text = (kit_root / rel).read_text(encoding="utf-8")
            self.assertIn('discover -s tests -p "test_<moduł>.py"', text, rel)
            self.assertNotIn("unittest tests.<moduł>", text, rel)

    def test_stale_typescript_skill_absent(self) -> None:
        """W repo nie ma starego skilla `ai-instruction-kit-mcp` z przykładami TypeScriptu."""
        kit_root = Path(__file__).resolve().parents[1]
        self.assertFalse((kit_root / ".claude" / "skills" / "ai-instruction-kit-mcp").exists())
        self.assertFalse((kit_root / ".agents" / "skills" / "ai-instruction-kit-mcp").exists())

    def test_no_dead_references_to_deleted_skills(self) -> None:
        """Żaden trackowany plik nie odwołuje się do skasowanych skilli (#698 review)."""
        import subprocess

        kit_root = Path(__file__).resolve().parents[1]
        needle = "skills/" + "ai-instruction-kit-" + "mcp"
        tracked = subprocess.run(
            ["git", "ls-files"], cwd=kit_root, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        offenders = []
        for rel in tracked:
            if rel == "tests/test_agents_md.py":
                continue
            path = kit_root / rel
            if path.is_file() and needle in path.read_text(encoding="utf-8", errors="ignore"):
                offenders.append(rel)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
