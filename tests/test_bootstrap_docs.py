"""Testy integracyjne ``scripts/bootstrap-project.sh`` dla ``BUGBOT.md`` i ``AGENTS.md``."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from test_bootstrap import KIT_ROOT, _BootstrapTestCase

from guides.bootstrap import plan_bootstrap, run_bootstrap
from guides.bugbot_md import extract_brief, extract_brief_rules, extract_rules, is_pristine


class TestInstallBrief(_BootstrapTestCase, unittest.TestCase):
    """Install w pustym repo daje od razu końcowy brief w AGENTS.md (#918)."""

    def test_reload_after_install_with_overlay_changes_nothing(self) -> None:
        """Dry-run reloadu po instalacji z overlayem nie planuje żadnych zmian."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            run_bootstrap(
                target=workspace,
                kit_root=KIT_ROOT,
                clients="claude",
                with_overlay=True,
            )

            plan = plan_bootstrap(
                workspace_root=workspace, kit_root=KIT_ROOT, clients="claude"
            )

            # Stamp niesie czas przebiegu i nie jest śledzony przez git.
            stamp = ".ai/.kit-bootstrap.json"
            self.assertEqual(plan.created, [])
            self.assertEqual([p for p in plan.modified if p != stamp], [])
            self.assertEqual(plan.deleted, [])


    def test_existing_overlay_is_not_overwritten(self) -> None:
        """Instalacja z overlayem zostawia istniejący ``.ai/project.md``."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            overlay = workspace / ".ai" / "project.md"
            overlay.parent.mkdir(parents=True)
            overlay.write_text("# Mój overlay\n", encoding="utf-8", newline="\n")

            run_bootstrap(
                target=workspace,
                kit_root=KIT_ROOT,
                clients="claude",
                with_overlay=True,
            )

            self.assertEqual(overlay.read_text(encoding="utf-8"), "# Mój overlay\n")


class TestBugbotProjectRules(_BootstrapTestCase, unittest.TestCase):
    """BUGBOT.md odświeża się z szablonu, a blok ``project:rules`` zostaje (#240)."""

    def test_block_survives_reload_and_rest_is_refreshed(self) -> None:
        """Blok reguł projektu wraca bajt w bajt, reszta pliku jest z szablonu."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            template = (KIT_ROOT / "templates" / "BUGBOT.md").read_text(
                encoding="utf-8"
            )
            hint = extract_rules(template)
            assert hint is not None
            rules = "\n- Reguła projektu A\n- Reguła projektu B\n"
            path = workspace / "BUGBOT.md"
            text = path.read_text(encoding="utf-8")
            self.assertIn(hint, text)
            # Zmiana poza blokiem też ma zniknąć przy reloadzie.
            text = text.replace(hint, rules).replace(
                "- Preferuj minimalny diff", "- moja zmiana kita"
            )
            path.write_text(text, encoding="utf-8", newline="\n")

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

            text = path.read_text(encoding="utf-8")
            self.assertEqual(extract_rules(text), rules)
            self.assertIn("- Preferuj minimalny diff", text)
            self.assertNotIn("moja zmiana kita", text)

    def test_migration_moves_added_rules_into_block(self) -> None:
        """Stary render + 2 dopisane reguły → bieżący szablon z regułami w bloku."""
        with tempfile.TemporaryDirectory() as tmp:
            kit = self._kit_with_history(Path(tmp) / "kit")
            workspace = Path(tmp) / "app"
            run_bootstrap(target=workspace, kit_root=kit, clients="claude")

            dest = workspace / "BUGBOT.md"
            old = dest.read_text(encoding="utf-8")
            self.assertNotIn("project:rules", old)
            dest.write_text(
                old + "\n- Reguła projektu A\n- Reguła projektu B\n",
                encoding="utf-8",
                newline="\n",
            )

            (kit / "templates" / "BUGBOT.md").write_text(
                (KIT_ROOT / "templates" / "BUGBOT.md").read_text(encoding="utf-8"),
                encoding="utf-8",
                newline="\n",
            )
            self._git(kit, "commit", "-q", "-am", "current template")

            out = run_bootstrap(target=workspace, kit_root=kit, clients="claude")

            text = dest.read_text(encoding="utf-8")
            self.assertEqual(extract_rules(text), "\n- Reguła projektu A\n- Reguła projektu B\n")
            self.assertIn("## Ogólne", text)
            self.assertNotIn("stara reguła kita", text)
            self.assertIn("Reguła projektu A", out)
            self.assertIn("Reguła projektu B", out)
            self.assertIn("  ~ BUGBOT.md: reguły", out)


class TestAgentsProjectBlock(_BootstrapTestCase, unittest.TestCase):
    """AGENTS.md: część kita odświeżana przy reloadzie, blok ``project:agents`` zostaje (#269)."""

    OLD_AGENTS = "# AGENTS.md\n\nHooki: `.claude/hooks/gate-push.sh`.\n"

    def _kit_with_old_agents(self, root: Path) -> Path:
        """Kopia kita: commit ze starym ``templates/AGENTS.md``, potem bieżący szablon."""
        kit = self._kit_with_history(root)
        template = kit / "templates" / "AGENTS.md"
        template.write_text(self.OLD_AGENTS, encoding="utf-8", newline="\n")
        self._git(kit, "commit", "-q", "-am", "old agents")
        return kit

    def _restore_current(self, kit: Path) -> None:
        shutil_copy(KIT_ROOT / "templates" / "AGENTS.md", kit / "templates" / "AGENTS.md")
        self._git(kit, "commit", "-q", "-am", "current agents")

    def test_untouched_old_agents_is_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit = self._kit_with_old_agents(Path(tmp) / "kit")
            workspace = Path(tmp) / "app"
            run_bootstrap(target=workspace, kit_root=kit, clients="claude")
            self.assertEqual((workspace / "AGENTS.md").read_text(encoding="utf-8"), self.OLD_AGENTS)
            self._restore_current(kit)

            run_bootstrap(target=workspace, kit_root=kit, clients="claude")

            text = (workspace / "AGENTS.md").read_text(encoding="utf-8")
            template = (KIT_ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertTrue(is_pristine(text, template, "agents"))
            self.assertNotEqual(extract_brief(text), extract_brief(template))

    def test_own_lines_move_into_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit = self._kit_with_old_agents(Path(tmp) / "kit")
            workspace = Path(tmp) / "app"
            run_bootstrap(target=workspace, kit_root=kit, clients="claude")
            agents = workspace / "AGENTS.md"
            agents.write_text(
                self.OLD_AGENTS + "\n- Nasza reguła projektu\n", encoding="utf-8", newline="\n"
            )
            self._restore_current(kit)

            out = run_bootstrap(target=workspace, kit_root=kit, clients="claude")

            text = agents.read_text(encoding="utf-8")
            self.assertEqual(extract_rules(text, "agents"), "\n- Nasza reguła projektu\n")
            self.assertNotIn("gate-push.sh", text)
            self.assertIn("  ~ AGENTS.md: reguły", out)

    def test_block_survives_reload_and_kit_part_is_refreshed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            agents = workspace / "AGENTS.md"
            text = agents.read_text(encoding="utf-8")
            hint = extract_rules(text, "agents")
            assert hint is not None
            rules = "\n- Nasza reguła A\n"
            agents.write_text(
                text.replace(hint, rules).replace("## Code review", "## Code review (stare)"),
                encoding="utf-8",
                newline="\n",
            )

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

            text = agents.read_text(encoding="utf-8")
            self.assertEqual(extract_rules(text, "agents"), rules)
            self.assertNotIn("(stare)", text)


def shutil_copy(src: Path, dest: Path) -> None:
    """Skopiuj szablon zachowując metadane."""
    import shutil

    shutil.copy2(src, dest)


class TestAgentsBriefBlock(_BootstrapTestCase, unittest.TestCase):
    """Bootstrap renderuje brief z Profilu i overlayu do bloku ``kit:brief`` (#307)."""

    def test_broken_profile_still_installs_agents_md(self) -> None:
        """Błąd renderowania briefu nie zatrzymuje bootstrapu — AGENTS.md z domyślnym blokiem."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            (workspace / ".ai").mkdir(parents=True)
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: broken\nlanguage: pl\nclients: claude\nbackend: [oops\n",
                encoding="utf-8",
            )

            run_bootstrap(
                target=workspace, kit_root=KIT_ROOT, clients="claude", language="pl"
            )

            text = (workspace / "AGENTS.md").read_text(encoding="utf-8")
            template = (KIT_ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(extract_brief(text), extract_brief(template))

    def test_bootstrap_renders_profile_brief_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            (workspace / ".ai").mkdir(parents=True)
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: brief-app\nlanguage: pl\nclients: claude\n"
                "backend: fastapi\nweb: none\nmobile: none\ncodegen: none\n",
                encoding="utf-8",
            )
            (workspace / ".ai" / "project.md").write_text(
                "# Overlay\n\nbase: dev\n\n## Komendy\n\n- test: `make test`\n",
                encoding="utf-8",
            )

            run_bootstrap(
                target=workspace, kit_root=KIT_ROOT, clients="claude", language="pl"
            )

            brief = extract_brief((workspace / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertIsNotNone(brief)
            assert brief is not None
            self.assertIn("`pl`", brief)
            self.assertIn("`dev`", brief)
            self.assertIn("backend=`fastapi`", brief)
            self.assertIn("`none`", brief)
            self.assertIn("make test", brief)
            self.assertIn("project.md", brief)

    def test_reload_refreshes_brief_after_profile_change(self) -> None:
        """Brief nie jest blokiem projektu — reload podmienia go nowymi wartościami."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            (workspace / ".ai").mkdir(parents=True)
            profile = workspace / ".ai" / "project.profile.yaml"
            profile.write_text(
                "name: brief-app\nlanguage: pl\nclients: claude\n"
                "backend: none\nweb: none\nmobile: none\ncodegen: none\n",
                encoding="utf-8",
            )
            run_bootstrap(
                target=workspace, kit_root=KIT_ROOT, clients="claude", language="pl"
            )
            profile.write_text(
                "name: brief-app\nlanguage: pl\nclients: claude\n"
                "backend: fastapi\nweb: none\nmobile: none\ncodegen: none\n",
                encoding="utf-8",
            )

            run_bootstrap(
                target=workspace, kit_root=KIT_ROOT, clients="claude", language="pl"
            )

            brief = extract_brief((workspace / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertIsNotNone(brief)
            assert brief is not None
            self.assertIn("backend=`fastapi`", brief)

    def test_bootstrap_renders_brief_rules_for_language(self) -> None:
        """Bootstrap i reload renderują reguły briefu w AGENTS.md w języku Profilu (#355)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            (workspace / ".ai").mkdir(parents=True)
            profile = workspace / ".ai" / "project.profile.yaml"
            profile.write_text(
                "name: brief-rules-app\nlanguage: en\nclients: claude\n"
                "backend: none\nweb: none\nmobile: none\ncodegen: none\n",
                encoding="utf-8",
            )
            run_bootstrap(
                target=workspace, kit_root=KIT_ROOT, clients="claude", language="en"
            )

            agents_text = (workspace / "AGENTS.md").read_text(encoding="utf-8")
            rules = extract_brief_rules(agents_text)
            self.assertIsNotNone(rules)
            assert rules is not None
            self.assertIn("Task classification and MCP rules", rules)
            self.assertIn("in English", rules)
            self.assertNotIn("Zadanie kodowe", rules)
            self.assertNotIn("po polsku", rules)


class TestAgentsDesignSection(_BootstrapTestCase, unittest.TestCase):
    """Sekcja „Wygląd (UI)” w ``AGENTS.md`` tylko przy ``.ai/design.json`` (#749)."""

    HEADING = "## Wygląd (UI)"

    def test_section_follows_design_json_and_design_guide_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            agents = workspace / "AGENTS.md"
            template = (KIT_ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8")

            def reload() -> str:
                run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
                text = agents.read_text(encoding="utf-8")
                self.assertNotIn("tier:design", text)
                self.assertNotIn("{{path:", text)
                self.assertTrue(is_pristine(text, template, "agents"))
                return text

            self.assertNotIn(self.HEADING, reload())

            design = workspace / ".ai" / "design.json"
            design.write_text("{}\n", encoding="utf-8")
            text = reload()
            self.assertIn(self.HEADING, text)
            self.assertIn("`docs/design/style.md`", text)
            self.assertIn("`docs/design/<N>.md`", text)
            self.assertIn("`needs-human`", text)

            profile = workspace / ".ai" / "project.profile.yaml"
            profile.write_text(
                profile.read_text(encoding="utf-8") + "\npaths:\n  design-guide: docs/ui/guide.md\n",
                encoding="utf-8",
            )
            text = reload()
            self.assertIn("`docs/ui/guide.md`", text)
            self.assertNotIn("docs/design/style.md", text)

            design.unlink()
            self.assertNotIn(self.HEADING, reload())


class TestBugbotTestPolicy(_BootstrapTestCase, unittest.TestCase):
    """Reguła BugBota blokująca nieangielskie nazwy testów w zbootstrapowanym repo (#163)."""

    def test_bugbot_blocks_non_english_test_names(self) -> None:
        """Zbootstrapowany BUGBOT.md ma blokującą regułę na nieangielskie nazwy."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            bugbot = (workspace / "BUGBOT.md").read_text(encoding="utf-8")
            rule = bugbot[bugbot.index("Non-English identifier") - 300:]
            self.assertIn("`test_*`", rule)
            self.assertIn("blocking bug", rule)


if __name__ == "__main__":
    unittest.main()
