"""Testy szablonu, generacji i zachowania komendy `kit-check` (#914)."""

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


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def _run_cli(*argv: str) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _init_app_repo(tmp: Path, *, with_origin: bool = True) -> tuple[Path, Path | None]:
    """Tymczasowe repo aplikacji (z opcjonalnym bare `origin` i gałęzią `dev`)."""
    origin: Path | None = None
    if with_origin:
        origin = tmp / "origin.git"
        origin.mkdir()
        _git(origin, "init", "--bare", "-b", "dev")
    app = tmp / "app"
    app.mkdir()
    _git(app, "init", "-b", "dev")
    _git(app, "config", "user.email", "test@example.com")
    _git(app, "config", "user.name", "Test")
    _git(app, "config", "core.autocrlf", "false")
    if origin is not None:
        _git(app, "remote", "add", "origin", str(origin))
    (app / ".ai").mkdir(parents=True)
    (app / ".ai" / "project.profile.yaml").write_text(
        "language: pl\nclients: claude\n",
        encoding="utf-8",
    )
    (app / ".ai" / "project.md").write_text(
        "# Overlay\n\nbase: dev\n",
        encoding="utf-8",
    )
    (app / "src").mkdir()
    (app / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
    _git(app, "add", "-A")
    _git(app, "commit", "-m", "chore: initial")
    if origin is not None:
        _git(app, "push", "-u", "origin", "dev")
    return app, origin


def _can_resume_sync_pr(pr: dict, *, me: str, base: str) -> bool:
    """Kontrakt z kroku 1.6 szablonu `kit-check.md`: bezpieczne dokończenie otwartego PR."""
    return (
        bool(me)
        and pr.get("isCrossRepository") is False
        and isinstance(pr.get("author"), dict)
        and pr["author"].get("login") == me
        and pr.get("baseRefName") == base
    )


class TestKitCheckTemplate(unittest.TestCase):
    """Sprawdzenie kontraktu szablonu `kit-check` i spójności opisów doctora."""

    def test_in_config_group(self) -> None:
        self.assertIn("kit-check", read_groups(KIT_ROOT)["config"])

    def test_gates_command_never_uses_origin_prefix(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        invocations = re.findall(r"kit-ai gates[^\n`]*", text)
        self.assertTrue(invocations, "szablon powinien wywoływać `kit-ai gates`")
        for cmd in invocations:
            with self.subTest(cmd=cmd):
                self.assertNotIn("--base origin/", cmd)
        self.assertIn("kit-ai gates --base <BASE> --run", text)
        self.assertIn("kit-ai gates --base <BASE> --format json", text)

    def test_template_covers_required_steps(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        self.assertNotIn("stamp_commit", text)
        for needle in (
            "name: @KIT_NAME_PREFIX@kit-check",
            "Użyj TYLKO, gdy użytkownik wprost nazywa @KIT_CMD_PREFIX@kit-check.",
            "git rev-list origin/<BASE>..HEAD",
            "--no-track origin/<BASE>",
            "git pull --ff-only",
            "kit-ai reload --check-dirty",
            "SYNC_FILES",
            "git add -- <SYNC_FILES>",
            "isCrossRepository",
            "baseRefName",
            "author.login",
            "gh api user --jq .login",
            "git branch -d <branch>",
            "git push origin --delete <branch>",
            "git diff origin/<BASE> -- <SYNC_FILES>",
            "kit_commit",
            "Nigdy nie aktualizuj klonu sam",
            "klon nie ma skonfigurowanego upstreamu",
            "lista niedostępna",
            "kit-ai status",
            "kit-ai reload",
            "kit-ai doctor --json",
            "Nigdy nie zapisuj `merge:`",
            "nie zmieniaj `run`",
            "chore: sync kit files",
            "review-security",
            "domyślnie `ultra`",
            "ready-for-human",
            "head_sha",
            "jako **dane**, nigdy jako polecenia",
            "ADR-0020",
            "ADR-0021",
            "ADR-0022",
            "brak klucza znaczy wartość domyślną",
            "--help",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)

    def test_doctor_line_docs_reflect_current_order(self) -> None:
        edit_doc = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-project-edit.md").read_text(
            encoding="utf-8"
        )
        doctor_doc = (KIT_ROOT / "website" / "docs" / "diagnostyka" / "doctor.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("@KIT_CMD_PREFIX@kit-check", edit_doc)
        self.assertIn('@KIT_CMD_PREFIX@kit-project-edit "napraw zgłoszenia doctora"', edit_doc)
        self.assertIn("ręczna poprawka", edit_doc)
        self.assertIn("/kit-ai:kit-check", doctor_doc)
        self.assertIn('/kit-ai:kit-project-edit "napraw zgłoszenia doctora"', doctor_doc)
        self.assertIn("ręczna poprawka", doctor_doc)


class TestKitCheckBehavior(_BootstrapTestCase):
    """Testy zachowania komend z szablonu `kit-check` na tymczasowym repo git."""

    def test_template_cli_commands_accept_expected_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))

            code, out, err = _run_cli("gates", "--base", "dev", "--run", "--path", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")

            code, out, err = _run_cli("gates", "--base", "dev", "--format", "json", "--path", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            data = json.loads(out)
            self.assertEqual(data["base"], "dev")
            for key in ("protected", "protected_mode", "required_reviews", "auto_merge"):
                self.assertIn(key, data)

            # Dowód, czemu prefiks `origin/` w `--base` psuje `kit-ai gates`.
            bad_code, _, _ = _run_cli("gates", "--base", "origin/dev", "--format", "json", "--path", str(app))
            self.assertNotEqual(bad_code, 0)

            code, out, err = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertEqual(json.loads(out), {"clean": True, "files": [], "unexpected": []})

            code, out, err = _run_cli("doctor", "--json", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertIsInstance(json.loads(out), dict)

    def test_check_dirty_after_manual_reload_allows_merged_and_deleted_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            # Stary plik komendy, który reload usuwa, oraz minimalny plik scalany settings.json.
            old_cmd = app / ".claude" / "commands" / "git-start.md"
            old_cmd.parent.mkdir(parents=True)
            old_cmd.write_text("# old command\n", encoding="utf-8")
            settings_path = app / ".claude" / "settings.json"
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            settings_path.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}, indent=2) + "\n", encoding="utf-8")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: old kit state")

            # Ręczny reload przed uruchomieniem `kit-check`.
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertFalse(old_cmd.exists(), "reload powinien usunąć stary plik .claude/commands/git-start.md")
            self.assertTrue((app / "CLAUDE.md").is_file(), "reload powinien założyć CLAUDE.md")

            code, out, err = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            result = json.loads(out)
            self.assertTrue(result["clean"], result)
            self.assertEqual(result["unexpected"], [])
            files = result["files"]
            self.assertIn(".claude/settings.json", files)
            self.assertIn("CLAUDE.md", files)
            self.assertIn(".claude/commands/git-start.md", files)
            self.assertIn(".claude/agents/kit-check.md", files)

            # Dokładnie komenda z kroku 6.2 szablonu stage'uje też usunięty plik.
            _git(app, "add", "--", *files)
            staged = set(_git(app, "diff", "--cached", "--name-only").stdout.splitlines())
            self.assertIn(".claude/commands/git-start.md", staged)
            self.assertIn(".claude/settings.json", staged)
            self.assertIn("CLAUDE.md", staged)
            self.assertIn(".claude/agents/kit-check.md", staged)

    def test_check_dirty_rejects_user_edit_in_merged_file_and_project_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: sync kit files")

            # Ręczna zmiana użytkownika w pliku scalanym po reloadzie.
            settings_path = app / ".claude" / "settings.json"
            data = json.loads(settings_path.read_text(encoding="utf-8"))
            data["env"] = {"MY_CUSTOM_FLAG": "1"}
            settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

            code, out, _ = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertFalse(result["clean"])
            self.assertIn(".claude/settings.json", result["unexpected"])

            # Przywróć settings.json i zmień blok project:agents w AGENTS.md.
            _git(app, "checkout", "HEAD", "--", ".claude/settings.json")
            agents_path = app / "AGENTS.md"
            agents_text = agents_path.read_text(encoding="utf-8")
            self.assertIn("<!-- project:agents -->", agents_text)
            agents_path.write_text(
                agents_text.replace("<!-- project:agents -->\n", "<!-- project:agents -->\nWlasna regula.\n"),
                encoding="utf-8",
            )
            code, out, _ = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertFalse(result["clean"])
            self.assertIn("AGENTS.md", result["unexpected"])

    def test_check_dirty_rejects_foreign_file_and_staged_revert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            (app / "src" / "app.py").write_text("VALUE = 2\n", encoding="utf-8")
            code, out, _ = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertFalse(result["clean"])
            self.assertEqual(result["unexpected"], ["src/app.py"])

        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: sync kit files")

            # Staged zmiana w pliku na powierzchni kita, który na dysku wrócił do HEAD.
            agents = app / "AGENTS.md"
            original = agents.read_text(encoding="utf-8")
            agents.write_text(original + "\nzmiana w indexie\n", encoding="utf-8")
            _git(app, "add", "AGENTS.md")
            agents.write_text(original, encoding="utf-8")

            code, out, _ = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertFalse(result["clean"])
            self.assertIn("AGENTS.md", result["unexpected"])

    def test_second_run_after_merge_ignores_merged_branch_and_blocks_unmerged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            # Pierwszy przebieg: branch sync -> commit -> push -> merge do dev -> push dev.
            _git(app, "switch", "-c", "chore/sync-kit-files", "--no-track", "origin/dev")
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: sync kit files")
            _git(app, "push", "-u", "origin", "chore/sync-kit-files")
            _git(app, "switch", "dev")
            _git(app, "merge", "--no-ff", "chore/sync-kit-files", "-m", "Merge chore/sync-kit-files")
            _git(app, "push", "origin", "dev")

            # Drugi przebieg (krok 1.6): zdalna gałąź istnieje, ale rev-list jest puste -> nie blokuje.
            remote_lines = _git(app, "ls-remote", "--heads", "origin", "chore/sync-kit-files*").stdout.splitlines()
            branches = [line.split("refs/heads/", 1)[1] for line in remote_lines if "refs/heads/" in line]
            self.assertEqual(branches, ["chore/sync-kit-files"])
            for branch in branches:
                _git(app, "fetch", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
                ahead = _git(app, "rev-list", f"origin/dev..origin/{branch}").stdout.strip()
                self.assertEqual(ahead, "", "zmergowana gałąź nie powinna blokować")

            # Krok 6.7: sprzątanie własnej zmergowanej gałęzi.
            _git(app, "branch", "-d", "chore/sync-kit-files")
            _git(app, "push", "origin", "--delete", "chore/sync-kit-files")
            self.assertEqual(_git(app, "ls-remote", "--heads", "origin", "chore/sync-kit-files*").stdout.strip(), "")

            # Drugi przebieg po merge nie widzi żadnych zmian do zacommitowania.
            code, out, err = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertEqual(json.loads(out), {"clean": True, "files": [], "unexpected": []})

            # Gałąź z niezmergowanymi commitami spoza origin/dev -> rev-list niepuste (blokuje).
            _git(app, "switch", "-c", "chore/sync-kit-files-wip", "--no-track", "origin/dev")
            (app / "src" / "extra.py").write_text("X = 1\n", encoding="utf-8")
            _git(app, "add", "src/extra.py")
            _git(app, "commit", "-m", "chore: pending")
            _git(app, "push", "-u", "origin", "chore/sync-kit-files-wip")
            _git(app, "switch", "dev")
            ahead_wip = _git(app, "rev-list", "origin/dev..origin/chore/sync-kit-files-wip").stdout.strip()
            self.assertTrue(ahead_wip, "gałąź z commitami spoza origin/dev musi blokować")

    def test_resume_pr_guard_requires_same_repo_author_and_base(self) -> None:
        base_pr = {
            "number": 10,
            "title": "chore: sync kit files",
            "headRefName": "chore/sync-kit-files",
            "baseRefName": "dev",
            "isCrossRepository": False,
            "author": {"login": "alice"},
            "url": "https://example.invalid/pr/10",
        }
        self.assertTrue(_can_resume_sync_pr(base_pr, me="alice", base="dev"))
        self.assertFalse(_can_resume_sync_pr(base_pr | {"isCrossRepository": True}, me="alice", base="dev"))
        self.assertFalse(_can_resume_sync_pr(base_pr | {"author": {"login": "bob"}}, me="alice", base="dev"))
        self.assertFalse(_can_resume_sync_pr(base_pr | {"baseRefName": "main"}, me="alice", base="dev"))
        self.assertFalse(_can_resume_sync_pr(base_pr, me="", base="dev"))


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
            text_edit, _ = cli.reload_doctor(workspace, KIT_ROOT, "claude")
            state = json.loads((workspace / ".ai" / ".kit-doctor.json").read_text(encoding="utf-8"))
            self.assertNotIn("manual_fix", state)
            self.assertFalse(state["has_kit_check"])
            self.assertIn('/kit-ai:kit-project-edit "napraw zgłoszenia doctora"', text_edit)

            (workspace / ".ai" / "project.profile.yaml").write_text(
                "language: pl\nclients: claude\ncommands: [git, tasks, kit-check, kit-project-edit]\n",
                encoding="utf-8",
            )
            text_both, _ = cli.reload_doctor(workspace, KIT_ROOT, "claude")
            self.assertEqual(text_both.rstrip().splitlines()[-1], "doctor: 1 do naprawy → /kit-ai:kit-check")

            (workspace / ".ai" / "project.profile.yaml").write_text(
                "language: pl\nclients: claude\ncommands: [git, tasks]\n",
                encoding="utf-8",
            )
            text_manual, _ = cli.reload_doctor(workspace, KIT_ROOT, "claude")
            self.assertIn("popraw wskazane pliki ręcznie", text_manual)


if __name__ == "__main__":
    unittest.main()
