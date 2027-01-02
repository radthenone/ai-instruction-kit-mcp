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


def _init_app_repo(tmp: Path) -> Path:
    """Tymczasowe repo aplikacji z bare `origin` i gałęzią `dev`."""
    origin = tmp / "origin.git"
    origin.mkdir()
    _git(origin, "init", "--bare", "-b", "dev")
    app = tmp / "app"
    app.mkdir()
    _git(app, "init", "-b", "dev")
    _git(app, "config", "user.email", "test@example.com")
    _git(app, "config", "user.name", "Test")
    _git(app, "config", "core.autocrlf", "false")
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
    _git(app, "push", "-u", "origin", "dev")
    return app


class TestKitCheckTemplate(unittest.TestCase):
    """Sprawdzenie kontraktu szablonu `kit-check` (czysty worktree, otwarty PR) i opisów doctora."""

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

    def test_template_has_no_auto_merge_or_manual_reload_exception(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        for forbidden in (
            "--check-dirty",
            ".head.repo.fork == false",
            "gh pr merge",
            "git push origin --delete",
            "git branch -d",
            "--delete-branch",
            "stamp_commit",
            "albo zostaw PR otwarty bez merge",
            "or leave PR open",
            "zmerguj",
            "wyłącznie `paths`/`host`",
            "merge-base --is-ancestor",
            "git -C <klon> rev-parse HEAD",
            "starszy niż BASE (STOP)",
            "nie uruchamiaj `reload` i nie cofaj plików kita",
            "dowód**, że lokalny klon kita jest starszy",
        ):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, text)

    def test_template_covers_required_steps(self) -> None:
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        for needle in (
            "name: @KIT_NAME_PREFIX@kit-check",
            "Użyj TYLKO, gdy użytkownik wprost nazywa @KIT_CMD_PREFIX@kit-check.",
            "git symbolic-ref --short refs/remotes/origin/HEAD",
            "git rev-list origin/<BASE>..HEAD",
            "--no-track origin/<BASE>",
            "git pull --ff-only",
            "git status --porcelain=v1 -uall",
            "status.showUntrackedFiles=no",
            "osobnym branchu, przejdź przez PR i merge",
            "SYNC_FILES",
            "git add -A -- <SYNC_FILES>",
            "gh api --paginate",
            ".head.repo != null and .head.repo.full_name == .base.repo.full_name",
            "STOP z linkiem do PR",
            "git switch -c <nowy-branch>",
            "git branch -f <BASE> origin/<BASE>",
            "wygląda na starszą",
            "nie da się jej potwierdzić",
            "ostrzeżenie: wygląda na starszą",
            "ostrzeżenie: brak potwierdzenia wersji",
            "nie zatrzymuj przebiegu",
            "podpowiedź o commicie z wyjścia `kit-ai reload` pomijasz",
            "Nigdy nie aktualizuj klonu sam",
            "klon nie ma skonfigurowanego upstreamu",
            "lista niedostępna",
            "kit-ai status",
            "kit-ai reload",
            "kit-ai doctor --json",
            "NOT_PLANNED",
            "--state all",
            "Nigdy nie zapisuj `merge:` ani nie zmieniaj `gates:`",
            "dowolne zmiany `gates:`",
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

    def test_downgrade_section_is_warning_only_without_stop(self) -> None:
        """Sekcja wersji kita i linia raportu nie zawierają STOP przy downgrade."""
        text = (KIT_ROOT / "templates" / "shared" / "agents" / "kit-check.md").read_text(encoding="utf-8")
        version_match = re.search(r"### 2\. Wersja kita\n(.*?)\n### 3\.", text, re.S)
        if version_match is None:
            self.fail("brak sekcji `### 2. Wersja kita`")
        version_section = version_match.group(1)
        self.assertNotIn("STOP", version_section)
        self.assertNotIn("merge-base", version_section)
        self.assertIn("nie zatrzymuj przebiegu", version_section)
        self.assertIn("ostrzeżenie w raporcie i w body PR", version_section)
        self.assertIn("Klon jest za `origin` (albo rozbieżny) → zapisz ostrzeżenie w raporcie i w body PR", version_section)

        report_match = re.search(r"^- Wersja kita: .*$", text, re.M)
        if report_match is None:
            self.fail("brak linii `- Wersja kita:` w raporcie")
        report_line = report_match.group(0)
        self.assertNotIn("STOP", report_line)
        self.assertNotIn("starszy niż BASE", report_line)
        self.assertIn("wygląda na starszą", report_line)
        self.assertIn("brak potwierdzenia wersji", report_line)

    def test_docs_mention_stop_for_local_commits_on_base(self) -> None:
        """Dokumentacja `zadania-i-konfiguracja.md` i `aktualizacja.md` opisują STOP przy lokalnych commitach na bazie."""
        doc = (KIT_ROOT / "website" / "docs" / "komendy" / "zadania-i-konfiguracja.md").read_text(
            encoding="utf-8"
        )
        section_match = re.search(r"## `kit-check`\n(.*)", doc, re.S)
        if section_match is None:
            self.fail("brak sekcji `kit-check` w dokumentacji")
        section = section_match.group(1)
        self.assertIn("lokalnych commitów na gałęzi bazowej", section)
        self.assertIn("zatrzymuje się", section)
        self.assertIn("git switch -c <nowy-branch>", section)
        self.assertIn("git branch -f <BASE> origin/<BASE>", section)
        self.assertIn("git pull --ff-only", section)

        update_doc = (KIT_ROOT / "website" / "docs" / "start" / "aktualizacja.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("przy brudnym drzewie wypisuje listę plików", update_doc)
        self.assertIn("git switch -c <nowy-branch>", update_doc)
        self.assertIn("git branch -f <BASE> origin/<BASE>", update_doc)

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

    def test_check_dirty_flag_removed_from_cli(self) -> None:
        self.assertFalse(hasattr(cli, "check_dirty_reload"))
        with self.assertRaises(SystemExit) as ctx:
            _run_cli("reload", "--check-dirty", ".")
        self.assertEqual(ctx.exception.code, 2)

    def test_template_cli_commands_accept_expected_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app = _init_app_repo(Path(tmp))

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

            code, out, err = _run_cli("doctor", "--json", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertIsInstance(json.loads(out), dict)

    def test_clean_reload_then_git_add_and_second_run_empty(self) -> None:
        """Start z czystego worktree -> `reload` -> `git add -A -- <SYNC_FILES>` -> drugi przebieg pusty."""
        with tempfile.TemporaryDirectory() as tmp:
            app = _init_app_repo(Path(tmp))
            old_cmd = app / ".claude" / "commands" / "git-start.md"
            old_cmd.parent.mkdir(parents=True)
            old_cmd.write_text("# old command\n", encoding="utf-8")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: old kit state")
            _git(app, "push", "origin", "dev")

            self.assertEqual(_git(app, "status", "--porcelain").stdout, "")

            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertFalse(old_cmd.exists())

            porcelain = _git(app, "-c", "core.quotePath=false", "status", "--porcelain=v1", "-z", "-uall").stdout
            tokens = porcelain.split("\0")
            sync_files = [entry[3:] for entry in tokens if len(entry) >= 4]
            self.assertIn(".claude/commands/git-start.md", sync_files)
            self.assertIn(".claude/agents/kit-check.md", sync_files)

            _git(app, "add", "-A", "--", *sync_files)
            _git(app, "commit", "-m", "chore: sync kit files")
            _git(app, "push", "origin", "dev")

            # Drugie uruchomienie `reload` na czystym drzewie nie zmienia żadnego pliku.
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertEqual(_git(app, "status", "--porcelain=v1", "-uall").stdout, "")

    def test_start_blocks_local_commit_on_base_after_reload(self) -> None:
        """Commit bezpośrednio na lokalnym `<BASE>` zatrzymuje krok 1.3 (`rev-list` niepuste)."""
        with tempfile.TemporaryDirectory() as tmp:
            app = _init_app_repo(Path(tmp))
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            _git(app, "add", "-A")
            _git(app, "commit", "-m", "chore: sync kit files")
            ahead = _git(app, "rev-list", "origin/dev..HEAD").stdout.strip()
            self.assertTrue(ahead, "lokalny commit na bazie musi dać niepuste origin/dev..HEAD")

    def test_start_status_uall_catches_untracked_when_show_untracked_is_no(self) -> None:
        """`-uall` nadpisuje `status.showUntrackedFiles=no` i wykrywa nieśledzony plik użytkownika."""
        with tempfile.TemporaryDirectory() as tmp:
            app = _init_app_repo(Path(tmp))
            _git(app, "config", "status.showUntrackedFiles", "no")
            (app / "notes.tmp").write_text("user work\n", encoding="utf-8")
            self.assertEqual(_git(app, "status", "--porcelain").stdout.strip(), "")
            detailed = _git(app, "status", "--porcelain=v1", "-uall").stdout
            self.assertIn("?? notes.tmp", detailed)

    def test_second_reload_on_dirty_tree_keeps_clean_tree_condition_in_doctor_line(self) -> None:
        """Po drugim `reload` na brudnym drzewie (`_commit_hint` pusty) linia doctora ma warunek czystego drzewa."""
        with tempfile.TemporaryDirectory() as tmp:
            app = _init_app_repo(Path(tmp))
            (app / "BUGBOT.md").write_text(
                "<!-- project:rules -->\n`src/missing/`\n<!-- /project:rules -->\n",
                encoding="utf-8",
            )
            _run_cli("reload", str(app))
            code, out, err = _run_cli("reload", str(app))
            self.assertEqual(code, 0, f"{out}\n{err}")
            self.assertNotIn("Reload zmienił pliki kita:", out)
            last_line = out.rstrip().splitlines()[-1]
            self.assertIn("doctor: 1 do naprawy → /kit-ai:kit-check", last_line)
            self.assertIn("czystym drzewie bez lokalnych commitów na bazie", last_line)
            self.assertIn("osobny branch → PR → merge", last_line)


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
            self.assertTrue(
                text_both.rstrip().splitlines()[-1].startswith(
                    "doctor: 1 do naprawy → /kit-ai:kit-check (tylko na czystym drzewie"
                )
            )

            (workspace / ".ai" / "project.profile.yaml").write_text(
                "language: pl\nclients: claude\ncommands: [git, tasks]\n",
                encoding="utf-8",
            )
            text_manual, _ = cli.reload_doctor(workspace, KIT_ROOT, "claude")
            self.assertIn("popraw wskazane pliki ręcznie", text_manual)


if __name__ == "__main__":
    unittest.main()
