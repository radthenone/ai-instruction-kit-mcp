"""Testy check_kit_updates — tani status driftu kita vs stamp bootstrapu."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from guides.kit_status import check_kit_updates


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def _init_kit_repo(kit_root: Path) -> None:
    kit_root.mkdir(parents=True, exist_ok=True)
    _git(kit_root, "init", "-q")
    _git(kit_root, "config", "user.email", "test@test.local")
    _git(kit_root, "config", "user.name", "test")
    agents_dir = kit_root / "templates" / "shared" / "agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "git-start.md").write_text("v1\n", encoding="utf-8")
    (kit_root / "templates" / "AGENTS.md").write_text("agents v1\n", encoding="utf-8")
    (kit_root / "templates" / "project.md").write_text("project v1\n", encoding="utf-8")
    (kit_root / "unrelated.md").write_text("noise\n", encoding="utf-8")
    _git(kit_root, "add", "-A")
    _git(kit_root, "commit", "-q", "-m", "initial")


def _head(kit_root: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(kit_root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _write_stamp(workspace: Path, kit_commit: str, kit_from: str = "local") -> None:
    ai_dir = workspace / ".ai"
    ai_dir.mkdir(parents=True, exist_ok=True)
    (ai_dir / ".kit-bootstrap.json").write_text(
        json.dumps(
            {
                "kit_commit": kit_commit,
                "kit_from": kit_from,
                "bootstrapped_at": "2026-01-01T00:00:00Z",
                "preset": "_base",
                "language": "pl",
                "codegen": "orval",
                "clients": "all",
            }
        ),
        encoding="utf-8",
    )


class TestKitStatus(unittest.TestCase):
    def test_no_stamp_reports_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            workspace.mkdir()
            _init_kit_repo(kit_root)
            out = check_kit_updates(kit_root, workspace)
            self.assertIn("brak stampu", out)

    def test_empty_kit_commit_reports_no_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit="", kit_from="git+https://example.com/kit.git")
            out = check_kit_updates(kit_root, workspace)
            self.assertIn("brak historii git", out)

    def test_up_to_date(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))
            out = check_kit_updates(kit_root, workspace)
            self.assertIn("aktualny", out)

    def test_changed_tracked_file_lists_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            (kit_root / "templates" / "shared" / "agents" / "git-start.md").write_text(
                "v2\n", encoding="utf-8"
            )
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "update git-start")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("ZMIENIŁ SIĘ", out)
            self.assertIn("templates/shared/agents/git-start.md", out)
            # Komendy Claude są pluginem, a komunikat o nadpisaniu ostrzega też o usuwaniu z .claude/commands/.
            self.assertIn(".claude/skills/kit-ai/", out)
            self.assertIn(".claude/commands/", out)

    def test_changed_untracked_file_no_rebootstrap_needed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            (kit_root / "unrelated.md").write_text("more noise\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "unrelated change")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("ZMIENIŁ SIĘ", out)
            self.assertIn("re-bootstrap niepotrzebny", out)
            self.assertNotIn("unrelated.md", out)

    def test_agents_md_is_reported_as_overwritten(self) -> None:
        """Od #269 reload renderuje AGENTS.md z szablonu (zachowując blok projektu)."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            (kit_root / "templates" / "AGENTS.md").write_text("agents v2\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "update AGENTS template")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("templates/AGENTS.md", out)
            self.assertIn("Re-bootstrap wciągnie sam", out)
            self.assertNotIn("NIE nadpisze", out)

    def test_manual_file_is_not_promised_as_overwritten(self) -> None:
        """project.md bootstrap kopiuje tylko gdy brak — status nie może obiecać nadpisania."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            (kit_root / "templates" / "project.md").write_text("project v2\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "update project template")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("templates/project.md", out)
            self.assertIn("NIE nadpisze", out)
            self.assertNotIn("Re-bootstrap wciągnie sam", out)

    def test_overwritten_and_manual_reported_separately(self) -> None:
        """Zmiana w obu kategoriach naraz — każda ląduje pod swoim nagłówkiem."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            (kit_root / "templates" / "shared" / "agents" / "git-start.md").write_text(
                "v2\n", encoding="utf-8"
            )
            (kit_root / "templates" / "AGENTS.md").write_text("agents v2\n", encoding="utf-8")
            (kit_root / "templates" / "project.md").write_text("project v2\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "update both")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("Re-bootstrap wciągnie sam", out)
            self.assertIn("NIE nadpisze", out)
            overwritten_at = out.index("Re-bootstrap wciągnie sam")
            manual_at = out.index("NIE nadpisze")
            self.assertLess(overwritten_at, manual_at)
            # git-start i AGENTS.md są nadpisywane, project.md nie — każdy pod swoją sekcją.
            self.assertLess(out.index("git-start.md"), manual_at)
            self.assertLess(out.index("templates/AGENTS.md"), manual_at)
            self.assertGreater(out.index("templates/project.md"), manual_at)

    def test_guard_change_is_reported(self) -> None:
        """Hooki bezpieczeństwa też są kopiowane — ich zmiana musi być widoczna."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            guards = kit_root / "templates" / "shared" / "guards"
            guards.mkdir(parents=True)
            (guards / "git-guard.mjs").write_text("#!/usr/bin/env node\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "add guard")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("templates/shared/guards/git-guard.mjs", out)
            self.assertIn("Re-bootstrap wciągnie sam", out)

    def test_client_hooks_json_change_is_reported(self) -> None:
        """hooks.json Codexa i Antigravity bootstrap nadpisuje — zmiana wymusza reload."""
        for rel in (
            "templates/codex/hooks.json",
            "templates/antigravity/hooks.json",
        ):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                kit_root = Path(tmp) / "kit"
                workspace = Path(tmp) / "workspace"
                _init_kit_repo(kit_root)
                _write_stamp(workspace, kit_commit=_head(kit_root))

                target = kit_root / rel
                target.parent.mkdir(parents=True)
                target.write_text("{}\n", encoding="utf-8")
                _git(kit_root, "add", "-A")
                _git(kit_root, "commit", "-q", "-m", "add hooks.json")

                out = check_kit_updates(kit_root, workspace)
                self.assertIn(f"- `{rel}`", out)
                self.assertIn("Re-bootstrap wciągnie sam", out)

    def test_net_zero_change_shows_no_tracked_diff(self) -> None:
        """Commit + revert netto się znoszą — diff --name-only nic nie pokaże."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            _init_kit_repo(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))

            target = kit_root / "templates" / "shared" / "agents" / "git-start.md"
            target.write_text("v2\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "temp change")
            target.write_text("v1\n", encoding="utf-8")
            _git(kit_root, "add", "-A")
            _git(kit_root, "commit", "-q", "-m", "revert temp change")

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("re-bootstrap niepotrzebny", out)

    def _init_domain_skill_kit(self, kit_root: Path) -> None:
        _init_kit_repo(kit_root)
        (kit_root / "manifest.yaml").write_text(
            "domain_skills:\n  gamedev: [gd-economy-balance]\n",
            encoding="utf-8",
        )
        _git(kit_root, "add", "-A")
        _git(kit_root, "commit", "-q", "-m", "add domain_skills manifest")

    def _commit_skill_changes(self, kit_root: Path, *rels: str) -> None:
        for rel in rels:
            path = kit_root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("v1\n", encoding="utf-8")
        _git(kit_root, "add", "-A")
        _git(kit_root, "commit", "-q", "-m", "update skills")

    def test_domain_skills_hidden_when_domain_not_in_profile(self) -> None:
        """Profil bez `gamedev` pomija pliki skilli gamedev, ale zachowuje inne skille."""
        for profile_text in ("name: app\n", "name: app\ndomains: []\n"):
            with self.subTest(profile=profile_text.strip()), tempfile.TemporaryDirectory() as tmp:
                kit_root = Path(tmp) / "kit"
                workspace = Path(tmp) / "workspace"
                self._init_domain_skill_kit(kit_root)
                _write_stamp(workspace, kit_commit=_head(kit_root))
                (workspace / ".ai" / "project.profile.yaml").write_text(
                    profile_text, encoding="utf-8"
                )
                self._commit_skill_changes(
                    kit_root,
                    "templates/shared/skills/gd-economy-balance/SKILL.md",
                    "templates/shared/skills/gd-economy-balance/references/extra.md",
                    "templates/shared/skills/kit-retro/SKILL.md",
                    "templates/shared/skills/SOURCES.md",
                )

                out = check_kit_updates(kit_root, workspace)
                self.assertNotIn("gd-economy-balance", out)
                self.assertIn("templates/shared/skills/kit-retro/SKILL.md", out)
                self.assertIn("templates/shared/skills/SOURCES.md", out)

    def test_only_disabled_domain_skill_changes_report_no_rebootstrap_needed(self) -> None:
        """Jeśli zmieniły się tylko skille wyłączonej domeny, status mówi: niepotrzebny."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            self._init_domain_skill_kit(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: app\ndomains: []\n", encoding="utf-8"
            )
            self._commit_skill_changes(
                kit_root, "templates/shared/skills/gd-economy-balance/SKILL.md"
            )

            out = check_kit_updates(kit_root, workspace)
            self.assertNotIn("gd-economy-balance", out)
            self.assertIn("re-bootstrap niepotrzebny", out)

    def test_domain_skills_listed_when_domain_in_profile(self) -> None:
        """Profil z `gamedev` normalnie wypisuje zmienione pliki skilli gamedev."""
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            workspace = Path(tmp) / "workspace"
            self._init_domain_skill_kit(kit_root)
            _write_stamp(workspace, kit_commit=_head(kit_root))
            (workspace / ".ai" / "project.profile.yaml").write_text(
                "name: game\ndomains: [gamedev]\n", encoding="utf-8"
            )
            self._commit_skill_changes(
                kit_root,
                "templates/shared/skills/gd-economy-balance/SKILL.md",
                "templates/shared/skills/gd-economy-balance/references/extra.md",
            )

            out = check_kit_updates(kit_root, workspace)
            self.assertIn("Re-bootstrap wciągnie sam", out)
            self.assertIn("templates/shared/skills/gd-economy-balance/SKILL.md", out)
            self.assertIn("templates/shared/skills/gd-economy-balance/references/extra.md", out)

    def test_domain_skills_not_filtered_without_profile_or_with_invalid_profile(self) -> None:
        """Brak Profilu albo błędny `domains:` nie ukrywa zmian i nie wywala statusu."""
        for profile_text in (None, "domains: all\n"):
            with self.subTest(profile=profile_text), tempfile.TemporaryDirectory() as tmp:
                kit_root = Path(tmp) / "kit"
                workspace = Path(tmp) / "workspace"
                self._init_domain_skill_kit(kit_root)
                _write_stamp(workspace, kit_commit=_head(kit_root))
                if profile_text is not None:
                    (workspace / ".ai" / "project.profile.yaml").write_text(
                        profile_text, encoding="utf-8"
                    )
                self._commit_skill_changes(
                    kit_root, "templates/shared/skills/gd-economy-balance/SKILL.md"
                )

                out = check_kit_updates(kit_root, workspace)
                self.assertIn("templates/shared/skills/gd-economy-balance/SKILL.md", out)



class TestWheelStatus(unittest.TestCase):
    """Kit z koła (bez `.git`): commit z `direct_url.json`, bez historii plików (#121)."""

    def _status(self, installed: str | None, stamp_commit: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "_data"
            kit_root.mkdir()
            workspace = Path(tmp) / "workspace"
            _write_stamp(workspace, kit_commit=stamp_commit)
            with mock.patch("guides.kit_status.installed_kit_commit", return_value=installed):
                return check_kit_updates(kit_root, workspace)

    def test_same_commit_is_up_to_date(self) -> None:
        self.assertIn("aktualny", self._status("a" * 40, "a" * 40))

    def test_other_commit_asks_for_reload(self) -> None:
        out = self._status("b" * 40, "a" * 40)
        self.assertIn("ZMIENIŁ SIĘ", out)
        self.assertIn("kit-ai reload", out)

    def test_local_wheel_without_commit_is_unknown_not_up_to_date(self) -> None:
        out = self._status(None, "a" * 40)
        self.assertIn("nieznany commit", out)
        self.assertNotIn("aktualny", out)


class TestKitStatusGit(unittest.TestCase):
    def test_git_subprocess_uses_utf8_and_replace(self) -> None:
        from guides.kit_status import _git

        with mock.patch("subprocess.run") as fake_run:
            fake_run.return_value = subprocess.CompletedProcess([], 0, "abc\n", "")
            res = _git(Path("/fake/kit"), "rev-parse", "HEAD")

        fake_run.assert_called_once()
        kwargs = fake_run.call_args.kwargs
        self.assertEqual(kwargs.get("encoding"), "utf-8")
        self.assertEqual(kwargs.get("errors"), "replace")
        self.assertEqual(res, "abc")


if __name__ == "__main__":
    unittest.main()
