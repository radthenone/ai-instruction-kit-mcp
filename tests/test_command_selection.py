"""Testy wyboru komend i skilli z ``commands:`` Profilu (#866)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from guides.command_selection import (
    ISSUE_RUN_REVIEWERS,
    SelectionError,
    expand_commands,
    filter_references,
    installed_commands,
    known_commands,
    parse_commands,
    prune_deselected,
    read_groups,
    selected_commands,
    skipped_commands,
    validate_argument,
)
from guides.issue_run import DEFAULT_SIZES
from guides.kit_copies import STAMP_REL, copy_hash
from guides.manifest import load_manifest

KIT_ROOT = Path(__file__).resolve().parents[1]
TEN = {
    "git-start", "git-check", "git-commit", "git-end", "cleanup",
    "kit-project-begin", "kit-project-edit", "kit-check", "create-task", "review-bugbot",
}


class TestParse(unittest.TestCase):
    """Odczyt klucza ``commands:`` bez PyYAML."""

    def test_missing_empty_and_all_mean_everything(self) -> None:
        for text in ("name: x\n", "commands:\nbackend: none\n", "commands: all\n", "# commands: git\n", "commands: [all]\n"):
            with self.subTest(text=text):
                self.assertIsNone(parse_commands(text))

    def test_supported_list_forms(self) -> None:
        for text in (
            "commands: git, config\n",
            "commands: [git, \"config\"]  # uwaga\n",
            "commands: [\n  git,\n  config,\n]\nweb: none\n",
            "commands:\n  - git  # grupa\n\n  - config\nweb: none\n",
            "commands:\n- git\n- config\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_commands(text), ["git", "config"])

    def test_malformed_values_are_errors(self) -> None:
        for text in ("commands: []\n", "commands: [git\nweb: none\n", "commands:\n  git: true\n"):
            with self.subTest(text=text), self.assertRaises(SelectionError):
                parse_commands(text)


class TestExpand(unittest.TestCase):
    """Grupy z manifestu, nieznane nazwy i zależności."""

    def test_groups_match_manifest_loader_and_existing_commands(self) -> None:
        groups = read_groups(KIT_ROOT)
        self.assertEqual(groups, load_manifest(KIT_ROOT).command_groups)
        known = known_commands(KIT_ROOT)
        self.assertFalse(set(groups) & known)
        for name, members in groups.items():
            self.assertLessEqual(set(members), known, name)

    def test_groups_expand_to_ten_commands(self) -> None:
        self.assertEqual(selected_commands("commands: git,config,tasks\n", KIT_ROOT), TEN)

    def test_unknown_name_gets_a_hint(self) -> None:
        with self.assertRaisesRegex(SelectionError, r"git-strat.*git-start.*Grupy: git, config, tasks, autonomous"):
            expand_commands(["git-strat"], KIT_ROOT)

    def test_incomplete_issue_run_names_missing_commands(self) -> None:
        with self.assertRaisesRegex(SelectionError, "issue-run.*issue-run-ticket, review-bugbot, review-edge"):
            expand_commands(["issue-run"], KIT_ROOT)
        with self.assertRaisesRegex(SelectionError, "wymaga też: review-bugbot"):
            expand_commands(["autonomous"], KIT_ROOT)
        with self.assertRaisesRegex(SelectionError, "night-run.*issue-run"):
            expand_commands(["night-run"], KIT_ROOT)
        self.assertIn("issue-run", expand_commands(["autonomous", "tasks"], KIT_ROOT))

    def test_dependent_commands_name_missing_ones(self) -> None:
        run = ["issue-run", "issue-run-ticket", *ISSUE_RUN_REVIEWERS]
        for name, needed in {
            "create-prompt": run, "wave-run": run, "night-run": run, "design-audit": ["design-files"],
        }.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(SelectionError, needed[0]):
                    expand_commands([name, *needed[1:]], KIT_ROOT)
                self.assertEqual(expand_commands([name, *needed], KIT_ROOT), {name, *needed})

    def test_skipped_commands_have_a_reason(self) -> None:
        names = "review-backend, review-ui, design-files, headless, goal, git-end"
        profile = f"commands: [{names}]\nbackend: none\nweb: none\nmobile: none\nclients: codex\n"
        skipped = skipped_commands(names.split(", "), profile, KIT_ROOT)
        self.assertEqual(set(skipped), {"review-backend", "review-ui", "design-files", "headless", "goal"})
        self.assertIn("backend:", skipped["review-backend"])
        self.assertIn("opencode", skipped["goal"])
        self.assertEqual(installed_commands(profile, KIT_ROOT), {"git-end"})
        full = profile.replace("backend: none", "backend: django").replace("web: none", "web: react")
        self.assertEqual(skipped_commands(names.split(", "), full, KIT_ROOT, "all"), {})

    def test_reviewers_follow_default_sizes(self) -> None:
        used = {name for size in DEFAULT_SIZES.values() for name in size["reviews"]}
        self.assertEqual(set(ISSUE_RUN_REVIEWERS), used & known_commands(KIT_ROOT))

    def test_argument_is_normalised(self) -> None:
        self.assertEqual(validate_argument(" git, config,git ", KIT_ROOT), "git,config")
        self.assertEqual(validate_argument("all", KIT_ROOT), "all")
        for value in ("", ",", "nope"):
            with self.subTest(value=value), self.assertRaises(SelectionError):
                validate_argument(value, KIT_ROOT)


class TestReferences(unittest.TestCase):
    """``AGENTS.md`` bez odsyłaczy do niezainstalowanych komend."""

    template = (KIT_ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8")

    def _filter(self, *names: str) -> str:
        return filter_references(self.template, expand_commands(names, KIT_ROOT), known_commands(KIT_ROOT))

    def test_no_selection_and_full_selection_keep_template(self) -> None:
        known = known_commands(KIT_ROOT)
        self.assertEqual(filter_references(self.template, None, known), self.template)
        self.assertEqual(filter_references(self.template, known, known), self.template)

    def test_no_reference_to_deselected_command(self) -> None:
        known = known_commands(KIT_ROOT)
        for names in (("git", "config", "tasks"), ("config",), ("review-security",), ("git-commit",), ("kit-retro",)):
            text = self._filter(*names)
            missing = known - expand_commands(names, KIT_ROOT) - {"goal", "loop"}
            for name in sorted(missing):
                with self.subTest(names=names, name=name):
                    self.assertNotRegex(text, rf"(?<![\w/.-]){name}(?![\w.-])")
            self.assertNotIn("\0", text)

    def test_selected_commands_stay(self) -> None:
        text = self._filter("git", "config", "tasks")
        self.assertIn("| `git-*` | `git-start`, `git-check`, `git-commit`, `git-end` | kit |", text)
        self.assertIn("| `review-*` | `review-bugbot` | kit |", text)
        self.assertIn("→ [git-check] → git-commit → review-bugbot (+ min. stack) → git-end", text)
        self.assertIn("## Slash commands", text)


class TestPrune(unittest.TestCase):
    """Odznaczone pliki kita znikają, pliki użytkownika zostają."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / "app"
        self.reference = Path(tmp.name) / "render"
        self.target.mkdir()
        self.reference.mkdir()

    def _write(self, root: Path, rel: str, text: str) -> Path:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_stamped_and_rendered_copies_go_and_own_skill_stays(self) -> None:
        stamped = self._write(self.target, ".codex/skills/teacher-agent/SKILL.md", "stara wersja kita")
        rendered = self._write(self.target, ".claude/agents/teacher-agent.md", "kit")
        self._write(self.reference, ".claude/agents/teacher-agent.md", "kit")
        own = self._write(self.target, ".agents/skills/teacher-agent/SKILL.md", "mój skill")
        copies = {".codex/skills/teacher-agent/SKILL.md": copy_hash(stamped.read_bytes())}
        self._write(self.target, STAMP_REL, json.dumps({"copies": copies}))

        report = prune_deselected(self.target, self.reference, ["teacher-agent"])

        self.assertFalse(stamped.parent.exists())
        self.assertFalse(rendered.exists())
        self.assertTrue(own.is_file())
        self.assertTrue(any("zostaje" in line and ".agents/skills" in line for line in report))

    def test_symlinked_skill_is_untouched(self) -> None:
        outside = self._write(self.reference, "own/SKILL.md", "kit")
        self._write(self.reference, ".codex/skills/loop/SKILL.md", "kit")
        (self.target / ".codex/skills").mkdir(parents=True)
        (self.target / ".codex/skills/loop").symlink_to(outside.parent, target_is_directory=True)
        self.assertEqual(prune_deselected(self.target, self.reference, ["loop"]), [])
        self.assertTrue(outside.is_file())

    def test_surface_linked_to_other_client_is_pruned_once(self) -> None:
        """`.codex/skills` → `../.agents/skills`: jeden plik pod dwiema ścieżkami."""
        shared = self._write(self.target, ".agents/skills/loop/SKILL.md", "render antigravity")
        own = self._write(self.target, ".agents/skills/goal/SKILL.md", "moje")
        link = self.target / ".codex/skills"
        link.parent.mkdir()
        link.symlink_to("../.agents/skills", target_is_directory=True)
        # Wspólny plik ma treść ostatniego klienta, więc render pierwszego się różni.
        self._write(self.reference, ".codex/skills/loop/SKILL.md", "render codex")
        self._write(self.reference, ".agents/skills/loop/SKILL.md", "render antigravity")

        report = prune_deselected(self.target, self.reference, ["goal", "loop"])

        self.assertFalse(shared.parent.exists())
        self.assertTrue(own.is_file())
        self.assertTrue(link.is_symlink())
        self.assertEqual(len(report), 2, report)

    def test_cleanup_stops_at_linked_parent(self) -> None:
        self._write(self.target, ".agents/skills/loop/SKILL.md", "kit")
        self._write(self.reference, ".agents/skills/loop/SKILL.md", "kit")
        link = self.target / ".codex/skills"
        link.parent.mkdir()
        link.symlink_to("../.agents/skills", target_is_directory=True)

        self.assertEqual(len(prune_deselected(self.target, self.reference, ["loop"])), 1)

        self.assertTrue(link.is_dir())
        self.assertEqual(list(link.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
