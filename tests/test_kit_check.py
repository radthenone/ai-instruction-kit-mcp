"""Testy szablonu, generacji i zachowania komendy `kit-check` (#914)."""

from __future__ import annotations

import contextlib
import io
import json
import re
import subprocess
import sys
import tarfile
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


def _make_tar_bytes(entries: list[tuple[str, str, bytes | str]]) -> bytes:
    """Zbuduj archiwum tar w pamięci: (nazwa, typ 'file'|'symlink', zawartość/cel)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:") as tar:
        for name, kind, payload in entries:
            info = tarfile.TarInfo(name=name)
            if kind == "symlink":
                info.type = tarfile.SYMTYPE
                info.linkname = str(payload)
                tar.addfile(info)
            else:
                data = payload if isinstance(payload, bytes) else payload.encode("utf-8")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class TestKitCheckTemplate(unittest.TestCase):
    """Sprawdzenie kontraktu szablonu `kit-check` (wariant b) i opisów doctora."""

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

    def test_template_variant_b_has_no_auto_merge_or_branch_delete(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        for forbidden in (
            "gh pr merge",
            "git push origin --delete",
            "git branch -d",
            "--delete-branch",
            "stamp_commit",
            "albo zostaw PR otwarty bez merge",
            "or leave PR open",
            "zmerguj",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, text)

    def test_template_covers_required_steps(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        for needle in (
            "name: @KIT_NAME_PREFIX@kit-check",
            "Użyj TYLKO, gdy użytkownik wprost nazywa @KIT_CMD_PREFIX@kit-check.",
            "git rev-list origin/<BASE>..HEAD",
            "--no-track origin/<BASE>",
            "git pull --ff-only",
            "kit-ai reload --check-dirty",
            "SYNC_FILES",
            "git add -A -- <SYNC_FILES>",
            "gh api --paginate",
            "STOP z linkiem do PR",
            "git diff --name-status origin/<BASE> -- <SYNC_FILES>",
            "kit_commit",
            "Nigdy nie aktualizuj klonu sam",
            "klon nie ma skonfigurowanego upstreamu",
            "lista niedostępna",
            "kit-ai status",
            "kit-ai reload",
            "kit-ai doctor --json",
            "NOT_PLANNED",
            "--state all",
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
            settings_path.write_text(
                json.dumps({"permissions": {"allow": ["Bash(ls)"]}}, indent=2) + "\n",
                encoding="utf-8",
            )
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
            _git(app, "add", "-A", "--", *files)
            staged = set(_git(app, "diff", "--cached", "--name-only").stdout.splitlines())
            self.assertIn(".claude/commands/git-start.md", staged)
            self.assertIn(".claude/settings.json", staged)
            self.assertIn("CLAUDE.md", staged)
            self.assertIn(".claude/agents/kit-check.md", staged)

    def test_check_dirty_rejects_staged_user_edit_with_clean_worktree(self) -> None:
        """Regresja MM: staged zmiana użytkownika w pliku scalanym nie może zwrócić `clean: true`."""
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            settings_path = app / ".claude" / "settings.json"
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            settings_path.write_text(
                json.dumps({"permissions": {"allow": ["Bash(ls)"]}}, indent=2) + "\n",
                encoding="utf-8",
            )
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: old settings")

            # Użytkownik staguje własną zmianę w .claude/settings.json, potem uruchamia reload (MM).
            staged_data = {"permissions": {"allow": ["Bash(ls)"]}, "env": {"USER_STAGED": "1"}}
            settings_path.write_text(json.dumps(staged_data, indent=2) + "\n", encoding="utf-8")
            _git(app, "add", ".claude/settings.json")
            # Przywróć dysk do HEAD, żeby reload nadpisał go czystym wynikiem bez USER_STAGED.
            _git(app, "show", "HEAD:.claude/settings.json")
            settings_path.write_text(
                json.dumps({"permissions": {"allow": ["Bash(ls)"]}}, indent=2) + "\n",
                encoding="utf-8",
            )
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")

            status = _git(app, "status", "--porcelain", "--", ".claude/settings.json").stdout
            self.assertTrue(status.startswith("MM "), f"oczekiwano MM, otrzymano: {status!r}")

            code, out, _ = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertFalse(result["clean"])
            self.assertIn(".claude/settings.json", result["unexpected"])

    def test_check_dirty_ignores_tracked_stamp_timestamp_only_and_rejects_other_edits(self) -> None:
        """Śledzony `.ai/.kit-bootstrap.json` (`git add -f`): sam `bootstrapped_at` nie jest błędem."""
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            _git(app, "add", "-A")
            _git(app, "add", "-f", ".ai/.kit-bootstrap.json")
            _git(app, "commit", "-m", "chore: track stamp")

            # Ręczna zmiana wyłącznie `bootstrapped_at` (jak po kolejnym reloadzie).
            stamp_path = app / ".ai" / ".kit-bootstrap.json"
            stamp_data = json.loads(stamp_path.read_text(encoding="utf-8"))
            stamp_data["bootstrapped_at"] = "2099-01-01T00:00:00Z"
            stamp_path.write_text(json.dumps(stamp_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

            code, out, err = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertEqual(json.loads(out), {"clean": True, "files": [], "unexpected": []})

            # Zmiana innego pola w śledzonym stampie musi zostać odrzucona.
            stamp_data["language"] = "en"
            stamp_path.write_text(json.dumps(stamp_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

            code, out, _ = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 1)
            result = json.loads(out)
            self.assertFalse(result["clean"])
            self.assertIn(".ai/.kit-bootstrap.json", result["unexpected"])

    def test_safe_extract_tar_fallback_rejects_traversal_and_escaping_symlink(self) -> None:
        """Fallback bez `tarfile.data_filter` (Python 3.11) odrzuca wpisy i symlinki uciekające z temp."""
        cases = (
            ("../escape.txt", "file", b"bad"),
            ("sub/../../escape.txt", "file", b"bad"),
            ("link_abs", "symlink", "/etc/passwd"),
            ("sub/link_rel", "symlink", "../../../etc/passwd"),
        )
        for name, kind, payload in cases:
            with self.subTest(name=name, kind=kind):
                raw = _make_tar_bytes([(name, kind, payload)])
                with tempfile.TemporaryDirectory() as tmp:
                    dest = Path(tmp) / "out"
                    dest.mkdir()
                    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
                        with self.assertRaises(cli.SetupError):
                            cli._safe_extract_tar(tar, dest, use_data_filter=False)

        good_raw = _make_tar_bytes([
            ("a/file.txt", "file", b"ok"),
            ("a/link_ok", "symlink", "file.txt"),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out"
            dest.mkdir()
            with tarfile.open(fileobj=io.BytesIO(good_raw), mode="r:") as tar:
                cli._safe_extract_tar(tar, dest, use_data_filter=False)
            self.assertEqual((dest / "a" / "file.txt").read_bytes(), b"ok")
            self.assertTrue((dest / "a" / "link_ok").is_symlink())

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

    def test_second_run_after_merge_sees_clean_repo(self) -> None:
        """Drugie uruchomienie `reload --check-dirty` po zmergowaniu PR-a zwraca pusty wynik."""
        with tempfile.TemporaryDirectory() as tmp:
            app, _ = _init_app_repo(Path(tmp))
            _git(app, "switch", "-c", "chore/sync-kit-files", "--no-track", "origin/dev")
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: sync kit files")
            _git(app, "push", "-u", "origin", "chore/sync-kit-files")
            _git(app, "switch", "dev")
            _git(app, "merge", "--no-ff", "chore/sync-kit-files", "-m", "Merge chore/sync-kit-files")
            _git(app, "push", "origin", "dev")

            # Stara zmergowana gałąź zdalna nie jest wyżej niż origin/dev.
            _git(app, "fetch", "origin", "+refs/heads/chore/sync-kit-files:refs/remotes/origin/chore/sync-kit-files")
            self.assertEqual(_git(app, "rev-list", "origin/dev..origin/chore/sync-kit-files").stdout.strip(), "")

            code, out, err = _run_cli("reload", "--check-dirty", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertEqual(json.loads(out), {"clean": True, "files": [], "unexpected": []})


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
