"""Testy E2E wyboru komend i skilli (`commands:` w Profilu, #866) u czterech klientów."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
from pathlib import Path

from test_bootstrap import _MACHINE_FILES, _BootstrapTestCase, _snapshot

from guides import cli
from guides.command_selection import known_commands

KIT_ROOT = Path(__file__).resolve().parents[1]
CLIENTS = "claude,codex,antigravity,opencode"
NINE = {
    "git-start",
    "git-check",
    "git-commit",
    "git-end",
    "cleanup",
    "kit-project-begin",
    "kit-project-edit",
    "create-task",
    "review-bugbot",
}
# Katalogi, w których klient ma po jednym wpisie na komendę albo skill.
SURFACES = {
    "claude": (".claude/agents", ".claude/skills"),
    "codex": (".codex/skills",),
    "antigravity": (".agents",),
    "opencode": (".opencode/commands/kit-ai", ".opencode/agents"),
}


def _run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = cli.main(list(argv))
    return code, out.getvalue()


def _install(app: Path, commands: str | None = None, clients: str = CLIENTS) -> tuple[int, str]:
    extra = ["--commands", commands] if commands is not None else []
    return _run("install", str(app), "--language", "pl", "--clients", clients, *extra)


def _set_commands(app: Path, line: str) -> None:
    """Podmień (albo usuń) klucz `commands:` w Profilu."""
    profile = app / ".ai" / "project.profile.yaml"
    kept = [
        row
        for row in profile.read_text(encoding="utf-8").splitlines()
        if not row.startswith("commands:")
    ]
    index = next(i for i, row in enumerate(kept) if row.startswith("clients:"))
    if line:
        kept.insert(index + 1, line)
    profile.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


def _installed(app: Path) -> dict[str, set[str]]:
    """Nazwy komend i skilli kita zapisane u każdego klienta."""
    known = set(known_commands(KIT_ROOT))
    result: dict[str, set[str]] = {}
    for client, roots in SURFACES.items():
        names: set[str] = set()
        for root in roots:
            for path in (app / root).rglob("*"):
                if path.is_file():
                    names |= {path.stem, path.parent.name} & known
        result[client] = names
    return result


class TestCommandSelection(_BootstrapTestCase):
    def setUp(self) -> None:
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / "app"

    def test_groups_install_exactly_the_named_commands_everywhere(self) -> None:
        code, out = _install(self.app, "git,config,tasks")

        self.assertEqual(code, 0, out)
        for client, names in _installed(self.app).items():
            with self.subTest(client=client):
                self.assertEqual(names, NINE)
        stamp = json.loads((self.app / ".ai/.kit-bootstrap.json").read_text(encoding="utf-8"))
        text = json.dumps(stamp)
        for path in ("AGENTS.md", ".gitignore"):
            text += (self.app / path).read_text(encoding="utf-8")
        for absent in ("issue-run-ticket", "teacher-", "design-link", "kit-retro", "skill-auth"):
            with self.subTest(absent=absent):
                self.assertNotIn(absent, text)
        _, doctor = _run("doctor", str(self.app))
        for absent in ("teacher-", "issue-run", "headless", "nieznan"):
            self.assertNotIn(absent, doctor)

    def test_single_names_include_skills(self) -> None:
        code, out = _install(self.app, "git-commit,kit-retro")

        self.assertEqual(code, 0, out)
        for client, names in _installed(self.app).items():
            with self.subTest(client=client):
                self.assertEqual(names, {"git-commit", "kit-retro"})

    def test_narrowing_prunes_kit_files_and_keeps_user_files(self) -> None:
        code, out = _install(self.app)
        self.assertEqual(code, 0, out)
        own = [
            self.app / ".claude/skills/moj-skill/SKILL.md",
            self.app / ".claude/agents/moj-agent.md",
            self.app / ".codex/skills/moj-skill/SKILL.md",
            self.app / ".opencode/commands/moja.md",
        ]
        for path in own:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("moje\n", encoding="utf-8")
        edited = self.app / ".claude/agents/teacher-agent.md"
        edited.write_text("moja wersja\n", encoding="utf-8")
        _set_commands(self.app, "commands: [git, config, tasks]")

        before = _snapshot(self.app)
        code, dry = _run("reload", str(self.app), "--dry-run")
        self.assertEqual(code, 0, dry)
        self.assertEqual(_snapshot(self.app), before)
        code, out = _run("reload", str(self.app))
        self.assertEqual(code, 0, out)
        after = _snapshot(self.app)

        for path in own:
            self.assertEqual(path.read_text(encoding="utf-8"), "moje\n")
        self.assertEqual(edited.read_text(encoding="utf-8"), "moja wersja\n")
        edited.unlink()
        for client, names in _installed(self.app).items():
            with self.subTest(client=client):
                self.assertEqual(names, NINE)
        removed = set(before) - set(after)
        self.assertGreater(len(removed), 20)
        for path in removed:
            with self.subTest(removed=path):
                self.assertIn(path, dry)

        # Powrót do pełnego zestawu przywraca odznaczone pliki.
        _set_commands(self.app, "")
        code, out = _run("reload", str(self.app))
        self.assertEqual(code, 0, out)
        self.assertLessEqual(removed, set(_snapshot(self.app)))

    def test_bad_selection_fails_before_writing(self) -> None:
        cases = {"git-strat": "git-start", "issue-run": "issue-run-ticket"}
        for commands, hint in cases.items():
            with self.subTest(install=commands):
                code, out = _install(self.app, commands)
                self.assertNotEqual(code, 0)
                self.assertIn(hint, out)
                self.assertFalse(self.app.exists())
        code, out = _install(self.app, "git", clients="claude")
        self.assertEqual(code, 0, out)
        for commands, hint in cases.items():
            _set_commands(self.app, f"commands: [{commands}]")
            before = _snapshot(self.app)
            for flags in ((), ("--dry-run",)):
                with self.subTest(reload=commands, flags=flags):
                    code, out = _run("reload", str(self.app), *flags)
                    self.assertNotEqual(code, 0, out)
                    self.assertIn(hint, out)
                    self.assertEqual(_snapshot(self.app), before)

    def test_doctor_reports_invalid_selection(self) -> None:
        code, out = _install(self.app, "git", clients="claude")
        self.assertEqual(code, 0, out)
        _set_commands(self.app, "commands: [git-strat]")
        _, out = _run("doctor", str(self.app))
        self.assertIn("git-strat", out)

    def test_missing_key_equals_all(self) -> None:
        code, out = _install(self.app, clients="claude")
        self.assertEqual(code, 0, out)
        snapshots = []
        for line in ("", "commands: all"):
            _set_commands(self.app, line)
            code, out = _run("reload", str(self.app))
            self.assertEqual(code, 0, out)
            files = _snapshot(self.app)
            # Stan per uruchomienie (czas, skrót Profilu) i sam Profil różnią się z definicji.
            for path in (*_MACHINE_FILES, ".ai/project.profile.yaml"):
                files.pop(path, None)
            snapshots.append(files)
        self.assertEqual(*snapshots)
