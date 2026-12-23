"""Kit Copy w Bootstrap Stamp i ostrzeżenia doctora o ręcznej edycji (ADR-0020, #613)."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_bootstrap import KIT_ROOT, _BootstrapTestCase

from guides import kit_copies
from guides.bootstrap import plan_bootstrap, run_bootstrap
from guides.doctor import run_doctor

# Pliki, które bootstrap rusza, ale które nie są Kit Copy (oracle niezależny od modułu):
# scalane z treścią projektu, zakładane tylko przy braku albo konfigi per maszyna (MCP).
NOT_KIT_COPIES = frozenset(
    {
        ".agents/hooks.json",
        ".agents/mcp_config.json",
        ".ai/project.md",
        ".ai/project.profile.yaml",
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".codex/config.toml",
        ".gitattributes",
        ".gitignore",
        ".mcp.json",
        "CLAUDE.md",
        "docs/agents/domain.md",
        "docs/agents/issue-tracker.md",
        "docs/agents/triage-labels.md",
        "opencode.json",
    }
)
KIT_DRIFT = "kit-copy-drift"


def _stamp(workspace: Path) -> dict:
    """Stamp po przebiegu bootstrapu."""
    return json.loads((workspace / ".ai" / ".kit-bootstrap.json").read_text(encoding="utf-8"))


def _repo_files(workspace: Path) -> list[str]:
    """Pliki repo względem korzenia, bez katalogu ``.git``."""
    return sorted(
        path.relative_to(workspace).as_posix()
        for path in workspace.rglob("*")
        if path.is_file() and path.relative_to(workspace).parts[0] != ".git"
    )


class TestCopyHash(unittest.TestCase):
    """Hash Kit Copy pomija treść Project Blocks i nie zależy od końców linii."""

    def test_project_block_content_is_left_out(self) -> None:
        """Zmiana treści ``project:rules`` nie zmienia hasha pliku."""
        rules = "reguły kita\n<!-- project:rules -->\nreguła projektu\n<!-- /project:rules -->\n"
        edited = rules.replace("reguła projektu", "inna reguła projektu")
        self.assertEqual(
            kit_copies.copy_hash(rules.encode("utf-8")),
            kit_copies.copy_hash(edited.encode("utf-8")),
        )

    def test_agents_project_block_content_is_left_out(self) -> None:
        """Blok ``project:agents`` w AGENTS.md też wypada z hasha (#613, kryterium 3)."""
        agents = "brief kita\n<!-- project:agents -->\nreguła projektu\n<!-- /project:agents -->\n"
        edited = agents.replace("reguła projektu", "inna reguła projektu")
        self.assertEqual(
            kit_copies.copy_hash(agents.encode("utf-8")),
            kit_copies.copy_hash(edited.encode("utf-8")),
        )

    def test_kit_text_outside_project_blocks_changes_hash(self) -> None:
        """Ręczna zmiana tekstu kita poza blokiem zmienia hash."""
        rules = "reguły kita\n<!-- project:rules -->\n<!-- /project:rules -->\n"
        edited = rules.replace("reguły kita", "ręczna zmiana kita")
        self.assertNotEqual(
            kit_copies.copy_hash(rules.encode("utf-8")),
            kit_copies.copy_hash(edited.encode("utf-8")),
        )

    def test_crlf_checkout_hashes_like_lf(self) -> None:
        """Checkout z CRLF (Windows, autocrlf) daje ten sam hash co LF."""
        text = "linia 1\nlinia 2\n"
        self.assertEqual(
            kit_copies.copy_hash(text.encode("utf-8")),
            kit_copies.copy_hash(text.replace("\n", "\r\n").encode("utf-8")),
        )


class TestCurrentHashes(unittest.TestCase):
    """Hashe bieżących plików: katalogi rozwijane, pliki ignorowane i brakujące pomijane."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_directory_entry_expands_to_its_files(self) -> None:
        """Wpis katalogu (``cp -R`` w bootstrapie) daje hashe wszystkich plików pod nim."""
        self._write(".codex/skills/a/SKILL.md", "a\n")
        self._write(".codex/skills/b/SKILL.md", "b\n")
        hashes = kit_copies.current_hashes(self.root, [".codex/skills"])
        self.assertEqual(
            sorted(hashes), [".codex/skills/a/SKILL.md", ".codex/skills/b/SKILL.md"]
        )

    def test_missing_entries_are_skipped(self) -> None:
        """Plik skasowany od czasu bootstrapu nie ma hasha i nie daje błędu."""
        self.assertEqual(kit_copies.current_hashes(self.root, ["nie-ma.md"]), {})

    def test_gitignored_files_are_skipped(self) -> None:
        """Pliki objęte ``.gitignore`` nie trafiają do hashy (#613, kryterium 4)."""
        try:
            subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        except (FileNotFoundError, OSError):
            self.skipTest("brak gita w środowisku")
        self._write(".gitignore", "lokalne.md\n")
        self._write("lokalne.md", "prywatne\n")
        self._write("wspolne.md", "wspólne\n")
        hashes = kit_copies.current_hashes(self.root, ["lokalne.md", "wspolne.md"])
        self.assertEqual(sorted(hashes), ["wspolne.md"])


class TestBootstrapStamp(_BootstrapTestCase, unittest.TestCase):
    """Bootstrap zapisuje w Stampie ścieżkę i hash każdej Kit Copy (#613, kryteria 1, 4, 5)."""

    def _git_repo(self, workspace: Path) -> None:
        workspace.mkdir()
        self._git(workspace, "init", "-q")
        self._git(workspace, "config", "user.email", "test@test.local")
        self._git(workspace, "config", "user.name", "test")

    def test_stamp_records_path_and_hash_of_every_kit_copy(self) -> None:
        """Każda Kit Copy ma wpis ``{ścieżka: sha256}``; pliki scalane i stamp nie mają."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._git_repo(workspace)

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

            copies = _stamp(workspace)["copies"]
            self.assertIn(".claude/hooks/git-guard.mjs", copies)
            self.assertIn("BUGBOT.md", copies)
            for rel, digest in copies.items():
                with self.subTest(rel=rel):
                    self.assertRegex(digest, r"^[0-9a-f]{64}$")
                    self.assertEqual(kit_copies.current_hashes(workspace, [rel])[rel], digest)
            self.assertNotIn(".claude/settings.json", copies)
            self.assertNotIn(".ai/.kit-bootstrap.json", copies)

    def test_stamp_hash_ignores_edits_inside_project_blocks(self) -> None:
        """Edycja ``project:rules`` w BUGBOT.md nie zmienia hasha zapisanego w Stampie."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._git_repo(workspace)
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

            bugbot = workspace / "BUGBOT.md"
            text = bugbot.read_text(encoding="utf-8")
            self.assertIn("<!-- /project:rules -->", text)
            bugbot.write_text(
                text.replace("<!-- /project:rules -->", "- reguła projektu\n<!-- /project:rules -->"),
                encoding="utf-8",
            )

            self.assertEqual(
                kit_copies.current_hashes(workspace, ["BUGBOT.md"])["BUGBOT.md"],
                _stamp(workspace)["copies"]["BUGBOT.md"],
            )

    def test_stamp_covers_every_non_ignored_file_bootstrap_wrote(self) -> None:
        """Każdy plik zapisany przez bootstrap, który nie jest ignorowany ani własnością projektu, jest Kit Copy."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._git_repo(workspace)
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="all")

            files = _repo_files(workspace)
            # `-z`: w trybie tekstowym Windows zamienia `\n` na CRLF i git dostaje ścieżki z `\r`.
            result = subprocess.run(
                ["git", "check-ignore", "--no-index", "--stdin", "-z"],
                cwd=workspace,
                input="\0".join(files) + "\0",
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            ignored = set(result.stdout.split("\0"))
            expected = set(files) - ignored - NOT_KIT_COPIES

            self.assertEqual(set(_stamp(workspace)["copies"]), expected)

    def test_second_run_keeps_every_copy(self) -> None:
        """Przebieg bez zmian nie gubi Kit Copy: każdy zarządzany plik jest przepisywany."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._git_repo(workspace)
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="all")
            first = _stamp(workspace)["copies"]

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="all")

            self.assertEqual(_stamp(workspace)["copies"], first)

    def test_dry_run_after_bootstrap_plans_no_stamp_change(self) -> None:
        """Sandbox dry-runu liczy te same hashe co prawdziwy przebieg: plan nie zmienia stampu."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._git_repo(workspace)
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

            plan = plan_bootstrap(workspace_root=workspace, kit_root=KIT_ROOT, clients="claude")

            self.assertNotIn(".ai/.kit-bootstrap.json", plan.modified)

    def test_stale_run_marker_is_gitignored(self) -> None:
        """Znacznik po przerwanym przebiegu (SIGKILL omija trap) jest ignorowany przez git."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._git_repo(workspace)
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            (workspace / ".ai" / ".kit-run.AbC123").write_text("", encoding="utf-8")

            self.assertEqual(
                self._git(workspace, "check-ignore", ".ai/.kit-run.AbC123"), ".ai/.kit-run.AbC123"
            )

    def test_kit_repo_records_and_guards_its_own_copies(self) -> None:
        """Repo kita (``kit_root == workspace``) ma Stamp z hashami i ostrzega o ręcznej edycji."""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "kit"
            shutil.copytree(
                KIT_ROOT,
                repo,
                ignore=shutil.ignore_patterns(
                    ".git", ".venv", ".cache", "website", "__pycache__", "*.pyc", ".pytest_cache"
                ),
            )
            run_bootstrap(target=repo, kit_root=repo, clients="claude")

            copies = _stamp(repo)["copies"]
            self.assertIn(".claude/agents/issue-run-ticket.md", copies)

            agent = repo / ".claude" / "agents" / "issue-run-ticket.md"
            agent.write_text(agent.read_text(encoding="utf-8") + "\nręczna zmiana\n", encoding="utf-8")
            with tempfile.TemporaryDirectory() as claude_home:
                report = run_doctor(repo, repo, clients="claude", claude_home=Path(claude_home))
            self.assertEqual(
                [finding.file for finding in report.findings if finding.kind == KIT_DRIFT],
                [".claude/agents/issue-run-ticket.md"],
            )


class TestDoctorKitCopyDrift(_BootstrapTestCase, unittest.TestCase):
    """Doctor ostrzega o ręcznej edycji Kit Copy po nazwie pliku (#613, kryteria 2–4)."""

    def _bootstrapped(self, workspace: Path) -> None:
        workspace.mkdir()
        self._git(workspace, "init", "-q")
        self._git(workspace, "config", "user.email", "test@test.local")
        self._git(workspace, "config", "user.name", "test")
        run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

    def _drift(self, workspace: Path):
        with tempfile.TemporaryDirectory() as claude_home:
            report = run_doctor(workspace, KIT_ROOT, clients="claude", claude_home=Path(claude_home))
        return report, [finding for finding in report.findings if finding.kind == KIT_DRIFT]

    def test_hand_edit_of_kit_copy_warns_with_file_name(self) -> None:
        """Ręczna zmiana Kit Copy daje ostrzeżenie z jej nazwą, poza trybem C."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._bootstrapped(workspace)
            hook = workspace / ".claude" / "hooks" / "git-guard.mjs"
            hook.write_text(hook.read_text(encoding="utf-8") + "\n// ręczna zmiana\n", encoding="utf-8")

            report, drift = self._drift(workspace)

            self.assertEqual([finding.file for finding in drift], [".claude/hooks/git-guard.mjs"])
            self.assertIn(".claude/hooks/git-guard.mjs", report.render())
            self.assertNotIn(drift[0], report.fixable)

    def test_edit_inside_project_block_is_not_drift(self) -> None:
        """Zmiana treści ``project:rules`` w BUGBOT.md nie daje ostrzeżenia (#613, kryterium 3)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._bootstrapped(workspace)
            bugbot = workspace / "BUGBOT.md"
            bugbot.write_text(
                bugbot.read_text(encoding="utf-8").replace(
                    "<!-- /project:rules -->", "- reguła projektu\n<!-- /project:rules -->"
                ),
                encoding="utf-8",
            )

            _, drift = self._drift(workspace)

            self.assertEqual(drift, [])

    def test_gitignored_file_is_not_checked(self) -> None:
        """Plik objęty ``.gitignore`` (konfig MCP) nie jest sprawdzany (#613, kryterium 4)."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            self._bootstrapped(workspace)
            mcp = workspace / ".mcp.json"
            self.assertTrue(mcp.is_file())
            mcp.write_text(mcp.read_text(encoding="utf-8") + "\n", encoding="utf-8")

            _, drift = self._drift(workspace)

            self.assertEqual(drift, [])

    def test_matt_contract_doc_edit_is_not_drift(self) -> None:
        """Plik kontraktu Matta w ``docs/agents`` (zakładany tylko przy braku) nie jest Kit Copy."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            self._git(workspace, "init", "-q")
            (workspace / "skills-lock.json").write_text(
                json.dumps({"skills": {"triage": {"source": "mattpocock/skills"}}}), encoding="utf-8"
            )
            seeds = workspace / ".agents" / "skills" / "setup-matt-pocock-skills"
            seeds.mkdir(parents=True)
            for name in ("issue-tracker-github.md", "triage-labels.md", "domain.md"):
                (seeds / name).write_text(f"# {name}\n\nZiarno kontraktu.\n", encoding="utf-8")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")
            triage = workspace / "docs" / "agents" / "triage-labels.md"
            self.assertTrue(triage.is_file())
            self.assertNotIn("docs/agents/triage-labels.md", _stamp(workspace)["copies"])
            triage.write_text(
                triage.read_text(encoding="utf-8") + "- ready-for-triage\n", encoding="utf-8"
            )

            _, drift = self._drift(workspace)

            self.assertEqual(drift, [])

    def test_repo_without_stamp_has_no_drift(self) -> None:
        """Bez Stampu nie ma stanu do porównania — brak ostrzeżeń, brak błędu."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            (workspace / "BUGBOT.md").write_text("ręczny plik\n", encoding="utf-8")

            _, drift = self._drift(workspace)

            self.assertEqual(drift, [])


if __name__ == "__main__":
    unittest.main()
