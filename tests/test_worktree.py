"""Testy konfiguracji worktree, generatora .ai/worktree.json i CLI .ai/worktree.mjs (#299)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from guides.doctor import run_doctor
from guides.manifest import load_manifest
from guides.questions import render_catalog
from guides.worktree import (
    DEFAULT_VENV,
    KNOWN_WORKTREE_KEYS,
    VALID_VENV_VALUES,
    parse_worktree_section,
    render_worktree_config,
    resolve_worktree_config,
)

KIT_ROOT = Path(__file__).resolve().parents[1]


def setUpModule() -> None:
    """Doctor czyta pluginy z pustego CLAUDE_HOME, nie z prawdziwego ~/.claude (#316)."""
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    # Prawdziwy codegraph z PATH nie indeksuje repo testowych; TestWorktreeCodegraph zdejmuje flagę (#784).
    patcher = mock.patch.dict(os.environ, {"CLAUDE_HOME": tmp.name, "KIT_WORKTREE_CODEGRAPH": "0"})
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


class TestWorktreeConfig(unittest.TestCase):
    def test_profile_template_and_catalog_align_with_known_worktree_keys(self) -> None:
        """Szablon Profilu i katalog pytań honorują KNOWN_WORKTREE_KEYS i ADR-0014 (#368)."""
        template_text = (KIT_ROOT / "templates" / "project.profile.yaml").read_text(encoding="utf-8")
        self.assertIn("# worktree:", template_text)
        for key in KNOWN_WORKTREE_KEYS:
            self.assertIn(f"#   {key}:", template_text)

        lines = template_text.splitlines()
        wt_start = next(i for i, line in enumerate(lines) if line.strip() == "# worktree:")
        wt_block_lines = []
        for line in lines[wt_start:]:
            if not line.startswith("#"):
                break
            uncommented = line[2:] if line.startswith("# ") else line[1:]
            if uncommented.startswith("  ") or uncommented.startswith("worktree:"):
                wt_block_lines.append(uncommented)
            elif wt_block_lines and not uncommented.strip():
                continue
            elif wt_block_lines:
                break
        uncommented_yaml = "\n".join(wt_block_lines)
        parsed = parse_worktree_section(uncommented_yaml)
        self.assertEqual(parsed["warnings"], [])
        self.assertIsNotNone(parsed["copy"])
        self.assertIsInstance(parsed["link"], list)
        self.assertIsInstance(parsed["setup"], list)
        self.assertIn(parsed["venv"], VALID_VENV_VALUES)

        manifest = load_manifest(KIT_ROOT)
        catalog = render_catalog(manifest, {"backend": "none", "web": "none", "mobile": "none"})
        self.assertIn("## Sekcja `worktree:`", catalog)
        self.assertIn("Nie pytaj o nią w wywiadzie", catalog)
        self.assertIn("na życzenie", catalog)
        for key in KNOWN_WORKTREE_KEYS:
            self.assertIn(f"`{key}`", catalog)

    def test_parse_valid_worktree_section(self) -> None:
        yaml_text = """\
name: test
worktree:
  copy:
    - .env
    - opencode.json
  link:
    - frontend/node_modules
  setup:
    - echo hello
  venv: overlay
"""
        parsed = parse_worktree_section(yaml_text)
        self.assertEqual(parsed["copy"], [".env", "opencode.json"])
        self.assertEqual(parsed["link"], ["frontend/node_modules"])
        self.assertEqual(parsed["setup"], ["echo hello"])
        self.assertEqual(parsed["venv"], "overlay")
        self.assertEqual(parsed["warnings"], [])

    def test_parse_worktree_warnings(self) -> None:
        yaml_text = """\
worktree:
  unknown_key: 123
  copy:
    - valid/path
    - ../invalid/path
  link: not-a-list
  setup:
    - 456
  venv: invalid_choice
"""
        parsed = parse_worktree_section(yaml_text)
        warnings = parsed["warnings"]
        self.assertTrue(any("nieznany klucz `worktree.unknown_key`" in w for w in warnings))
        self.assertTrue(any(".." in w for w in warnings))
        self.assertTrue(any("zły typ `worktree.link" in w for w in warnings))
        self.assertTrue(any("zły typ elementu w `worktree.setup`" in w for w in warnings))
        self.assertTrue(any("zły typ/wartość `worktree.venv" in w for w in warnings))

    def test_resolve_default_copy_list(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".env").write_text("FOO=bar", encoding="utf-8")
            (workspace / "opencode.json").write_text("{}", encoding="utf-8")

            resolved = resolve_worktree_config({}, workspace_root=workspace)
            self.assertEqual(resolved["venv"], DEFAULT_VENV)
            self.assertEqual(resolved["link"], [])
            self.assertEqual(resolved["setup"], [])
            self.assertIn(".env", resolved["copy"])
            self.assertIn("opencode.json", resolved["copy"])
            self.assertIn(".mcp.json", resolved["copy"])

    def test_doctor_validates_merge_and_gates_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            profile = workspace / ".ai" / "project.profile.yaml"
            profile.write_text("name: test\nmerge:\n  protected_mode: auto\n", encoding="utf-8")
            (workspace / ".ai" / "project.md").write_text(
                "# Overlay\n\n## Bramki po ścieżkach\n\n- `src/**`: `make lint`\n", encoding="utf-8"
            )
            report = run_doctor(workspace, KIT_ROOT, clients="claude")
            found = {w.kind: w.message for w in report.warnings}
            self.assertIn("merge.protected_mode", found["invalid-gates-config"])
            self.assertIn("gates:", found["deprecated-overlay-gates"])

            profile.write_text('name: test\ngates:\n  - paths: ["src/**"]\n    run: make lint\n', encoding="utf-8")
            (workspace / ".ai" / "project.md").write_text("# Overlay\n", encoding="utf-8")
            kinds = [w.kind for w in run_doctor(workspace, KIT_ROOT, clients="claude").warnings]
            self.assertNotIn("invalid-gates-config", kinds)
            self.assertNotIn("deprecated-overlay-gates", kinds)

    def test_doctor_validates_worktree_and_drift(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".ai").mkdir()
            profile = workspace / ".ai" / "project.profile.yaml"
            profile.write_text(
                "name: test\nworktree:\n  copy:\n    - ../outside\n",
                encoding="utf-8",
            )
            report = run_doctor(workspace, KIT_ROOT, clients="claude")
            kinds = [w.kind for w in report.warnings]
            self.assertIn("invalid-worktree-config", kinds)

            # Fix profile
            profile.write_text("name: test\nworktree:\n  copy:\n    - .env\n", encoding="utf-8")
            # Missing .ai/worktree.json -> drift warning
            report2 = run_doctor(workspace, KIT_ROOT, clients="claude")
            kinds2 = [w.kind for w in report2.warnings]
            self.assertIn("stale-worktree-config", kinds2)

            # Render .ai/worktree.json
            render_worktree_config(workspace, profile)
            report3 = run_doctor(workspace, KIT_ROOT, clients="claude")
            kinds3 = [w.kind for w in report3.warnings]
            self.assertNotIn("stale-worktree-config", kinds3)
            self.assertNotIn("invalid-worktree-config", kinds3)


if __name__ == "__main__":
    unittest.main()

WRAPPER = KIT_ROOT / "templates/shared/worktree/worktree.mjs"
NODE = shutil.which("node") or "node"


def _init_git_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True, capture_output=True)
    (path / "README.md").write_text("# Test Repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "initial commit"], cwd=path, check=True, capture_output=True)


class TestWorktreeCLI(unittest.TestCase):
    def test_cli_add_plain_and_remove(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            wt_dir = repo / ".worktrees" / "plain-wt"
            # add --plain
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "--detach", "HEAD", "--plain"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, f"stdout: {res.stdout}, stderr: {res.stderr}")
            self.assertIn("[worktree] path: " + str(wt_dir), res.stdout)
            self.assertIn("[worktree] branch: detached HEAD", res.stdout)
            self.assertTrue(wt_dir.is_dir())

            # Make dirty
            (wt_dir / "dirty.txt").write_text("dirty", encoding="utf-8")
            # remove without --force should fail
            res_fail = subprocess.run(
                [NODE, str(WRAPPER), "remove", str(wt_dir)],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res_fail.returncode, 2)
            self.assertTrue(wt_dir.exists())

            # remove with --force should succeed
            res_force = subprocess.run(
                [NODE, str(WRAPPER), "remove", str(wt_dir), "--force"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res_force.returncode, 0)
            self.assertFalse(wt_dir.exists())

    def test_cli_copy_and_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            # Create project files and .ai/worktree.json
            (repo / ".env").write_text("SECRET=123\n", encoding="utf-8")
            (repo / "node_modules").mkdir()
            (repo / "node_modules" / "some-pkg.txt").write_text("pkg", encoding="utf-8")

            (repo / ".ai").mkdir()
            (repo / ".ai" / "worktree.json").write_text(
                json.dumps({
                    "copy": [".env"],
                    "link": ["node_modules"],
                    "setup": [],
                    "venv": "none"
                }),
                encoding="utf-8"
            )

            wt_dir = repo / ".worktrees" / "feature-wt"
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "feature-branch"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, f"stdout: {res.stdout}, stderr: {res.stderr}")
            self.assertIn("[worktree] copied: .env", res.stdout)
            self.assertTrue((wt_dir / ".env").is_file())
            self.assertEqual((wt_dir / ".env").read_text(encoding="utf-8"), "SECRET=123\n")
            link = wt_dir / "node_modules"
            if sys.platform == "win32":
                # Junction nie powstaje: git kasowałby przez niego pliki głównego checkoutu (#817).
                self.assertFalse(os.path.lexists(link))
                self.assertIn("pominięto link do katalogu na Windows", res.stdout)
                self.assertNotIn("link do node_modules", res.stdout)
            else:
                self.assertTrue(link.is_symlink())
                self.assertIn("[worktree] linked: node_modules", res.stdout)
                self.assertIn("link do node_modules", res.stdout)

    def test_cli_setup_guard_denial(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            # Install server-guard in .claude/hooks
            hooks_dir = repo / ".claude" / "hooks"
            hooks_dir.mkdir(parents=True)
            shutil.copy(KIT_ROOT / "templates/shared/guards/server-guard.mjs", hooks_dir / "server-guard.mjs")
            shutil.copy(KIT_ROOT / "templates/shared/guards/host-profile.mjs", hooks_dir / "host-profile.mjs")

            (repo / ".ai").mkdir()
            (repo / ".ai" / "worktree.json").write_text(
                json.dumps({
                    "copy": [],
                    "link": [],
                    "setup": ["uv sync"],
                    "venv": "none"
                }),
                encoding="utf-8"
            )

            wt_dir = repo / ".worktrees" / "setup-wt"
            env = dict(os.environ, KIT_HOST_PROFILE="vps")
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "setup-branch"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, f"stdout: {res.stdout}, stderr: {res.stderr}")
            self.assertIn("setup skipped: uv sync", res.stdout)

    def test_cli_setup_failure_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            (repo / ".ai").mkdir()
            (repo / ".ai" / "worktree.json").write_text(
                json.dumps({
                    "copy": [],
                    "link": [],
                    "setup": ["false"],
                    "venv": "none"
                }),
                encoding="utf-8"
            )

            wt_dir = repo / ".worktrees" / "fail-wt"
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "fail-branch"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 1)
            self.assertTrue(wt_dir.exists())
            self.assertIn("setup failed: false", res.stdout)

    def test_cli_lockfile_drift_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            (repo / "uv.lock").write_text("lock-v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "uv.lock"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "add lock"], cwd=repo, check=True, capture_output=True)

            wt_dir = repo / ".worktrees" / "lock-wt"
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "lock-branch", "--plain"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0)

            # Change lockfile in worktree
            (wt_dir / "uv.lock").write_text("lock-v2-different\n", encoding="utf-8")

            res_sync = subprocess.run(
                [NODE, str(WRAPPER), "sync", str(wt_dir)],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res_sync.returncode, 0)
            self.assertIn("deps differ from main checkout — VPS tests unreliable, verify in CI", res_sync.stdout)

    def test_cli_prune_merged_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            wt_dir = repo / ".worktrees" / "merged-wt"
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "merged-branch", "--plain"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0)
            self.assertTrue(wt_dir.exists())

            # Commit in worktree and merge to main
            (wt_dir / "file.txt").write_text("content\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.txt"], cwd=wt_dir, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "wt commit"], cwd=wt_dir, check=True, capture_output=True)

            subprocess.run(["git", "merge", "merged-branch"], cwd=repo, check=True, capture_output=True)

            # Run prune
            res_prune = subprocess.run(
                [NODE, str(WRAPPER), "prune"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res_prune.returncode, 0)
            self.assertIn("[worktree] pruned", res_prune.stdout)
            self.assertFalse(wt_dir.exists())

    def test_cli_venv_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            # Create dummy package src/mypkg/__init__.py and commit it
            pkg_dir = repo / "src" / "mypkg"
            pkg_dir.mkdir(parents=True)
            (pkg_dir / "__init__.py").write_text("# mypkg\n", encoding="utf-8")
            subprocess.run(["git", "add", "src"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "add pkg"], cwd=repo, check=True, capture_output=True)

            # Create main .venv
            res_venv = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(repo / ".venv")], capture_output=True)
            if res_venv.returncode != 0:
                self.skipTest("Cannot create test venv")

            # Find site-packages
            sp = None
            for pth in (repo / ".venv").rglob("site-packages"):
                if pth.is_dir():
                    sp = pth
                    break
            if not sp:
                self.skipTest("No site-packages in test venv")

            # Add editable .pth pointing to repo/src
            (sp / "mypkg.pth").write_text(str(repo / "src") + "\n", encoding="utf-8")
            # Układ jak w pywin32: .pth ze ścieżką względną i importem bootstrapu (#817).
            (sp / "extra").mkdir()
            (sp / "extra" / "nestedmod.py").write_text("", encoding="utf-8")
            (sp / "boot_mod.py").write_text("import builtins\nbuiltins.BOOTED = True\n", encoding="utf-8")
            (sp / "nested.pth").write_text("extra\nimport boot_mod\n", encoding="utf-8")

            (repo / ".ai").mkdir()
            (repo / ".ai" / "worktree.json").write_text(
                json.dumps({
                    "copy": [],
                    "link": [],
                    "setup": [],
                    "venv": "auto"
                }),
                encoding="utf-8"
            )

            wt_dir = repo / ".worktrees" / "venv-wt"
            res = subprocess.run(
                [NODE, str(WRAPPER), "add", str(wt_dir), "venv-branch"],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, f"stdout: {res.stdout}, stderr: {res.stderr}")
            self.assertIn("[worktree] venv: overlay", res.stdout)
            self.assertTrue((wt_dir / ".venv").is_dir())

            # Find overlay python interpreter
            wt_py = wt_dir / ".venv" / "bin" / "python"
            if not wt_py.exists():
                wt_py = wt_dir / ".venv" / "Scripts" / "python.exe"
            self.assertTrue(wt_py.exists())

            # Test import mypkg
            check_res = subprocess.run(
                [str(wt_py), "-c", "import builtins, mypkg, nestedmod; assert builtins.BOOTED; print(mypkg.__file__)"],
                cwd=wt_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(check_res.returncode, 0, f"stdout: {check_res.stdout}, stderr: {check_res.stderr}")

            self.assertTrue(check_res.stdout.strip().startswith(str(wt_dir / "src")))

            # Also check uv run --no-sync if uv available
            uv_bin = shutil.which("uv")
            if uv_bin:
                uv_res = subprocess.run(
                    [uv_bin, "run", "--no-sync", "python", "-c", "import mypkg; print(mypkg.__file__)"],
                    cwd=wt_dir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                if uv_res.returncode == 0:
                    self.assertTrue(uv_res.stdout.strip().startswith(str(wt_dir / "src")))

    def test_bootstrap_installs_worktree(self) -> None:
        from guides.bootstrap import run_bootstrap
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()

            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude")

            self.assertTrue((workspace / ".ai" / "worktree.mjs").is_file())
            self.assertTrue((workspace / ".ai" / "worktree.json").is_file())
            data = json.loads((workspace / ".ai" / "worktree.json").read_text(encoding="utf-8"))
            self.assertEqual(data["venv"], "auto")


def _run_wt(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([NODE, str(WRAPPER), *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")


def _write_config(repo: Path, cfg: dict) -> None:
    (repo / ".ai").mkdir(exist_ok=True)
    (repo / ".ai" / "worktree.json").write_text(json.dumps(cfg), encoding="utf-8")


class TestWorktreeSafety(unittest.TestCase):
    def test_copy_does_not_overwrite_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / ".env").write_text("MAIN=1\n", encoding="utf-8")
            _write_config(repo, {"copy": [".env"], "link": [], "setup": [], "venv": "none"})
            wt = repo / ".worktrees" / "keep-wt"
            res = _run_wt(repo, "add", str(wt), "--detach", "HEAD")
            self.assertEqual(res.returncode, 0, res.stderr)
            wt_env = wt / ".env"
            self.assertEqual(wt_env.read_text(encoding="utf-8"), "MAIN=1\n")
            # sync nie nadpisuje istniejącego pliku w worktree
            wt_env.write_text("WT=2\n", encoding="utf-8")
            res_sync = _run_wt(repo, "sync", str(wt))
            self.assertEqual(res_sync.returncode, 0, res_sync.stderr)
            self.assertEqual(wt_env.read_text(encoding="utf-8"), "WT=2\n")

    def test_link_with_existing_destination_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / "node_modules").mkdir()
            _write_config(repo, {"copy": [], "link": ["node_modules"], "setup": [], "venv": "none"})
            wt = repo / ".worktrees" / "link-wt"
            res = _run_wt(repo, "add", str(wt), "--detach", "HEAD", "--plain")
            self.assertEqual(res.returncode, 0, res.stderr)
            # Cel już istnieje w worktree (lokalny katalog) — link go nie zastępuje
            (wt / "node_modules").mkdir()
            res_sync = _run_wt(repo, "sync", str(wt))
            self.assertEqual(res_sync.returncode, 0, res_sync.stderr)
            self.assertTrue((wt / "node_modules").is_dir())
            self.assertFalse((wt / "node_modules").is_symlink())

    def test_link_to_tracked_directory_is_skipped_and_removal_keeps_main_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            tracked = repo / ".agents" / "skills" / "a.md"
            tracked.parent.mkdir(parents=True)
            tracked.write_text("skill\n", encoding="utf-8")
            _git(repo, "add", ".agents")
            _git(repo, "commit", "-m", "skills")
            _write_config(repo, {"copy": [], "link": [".agents/skills/"], "setup": [], "venv": "none"})
            wt = repo / ".worktrees" / "tracked-wt"
            # Commit bez katalogu: cel nie istnieje w worktree, więc decyduje samo śledzenie w głównym checkoucie.
            res = _run_wt(repo, "add", str(wt), "--detach", "HEAD~1")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("pominięto link do plików śledzonych przez git", res.stdout)
            self.assertFalse(os.path.lexists(wt / ".agents" / "skills"))
            _git(repo, "worktree", "remove", "--force", str(wt))
            self.assertEqual(tracked.read_text(encoding="utf-8"), "skill\n")

    @unittest.skipUnless(sys.platform == "win32", "junction istnieje tylko na Windows")
    def test_remove_and_prune_keep_main_files_behind_junctions(self) -> None:
        for command in ("remove", "prune"):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp) / "repo"
                repo.mkdir()
                _init_git_repo(repo)
                (repo / ".gitignore").write_text("node_modules\n.worktrees\n.ai\n", encoding="utf-8")
                files = [repo / "skills" / "a.md", repo / "node_modules" / "b.js"]
                for file in files:
                    file.parent.mkdir()
                    file.write_text("keep\n", encoding="utf-8")
                _git(repo, "add", ".")
                _git(repo, "commit", "-m", "files")
                _write_config(repo, {"copy": [], "link": ["node_modules"], "setup": [], "venv": "none"})
                wt = repo / ".worktrees" / "junction-wt"
                res = _run_wt(repo, "add", str(wt), "feat")
                self.assertEqual(res.returncode, 0, res.stderr)
                # Stan po starej wersji kita (przed #817): junction z worktree.link.
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(wt / "node_modules"), str(repo / "node_modules")],
                    check=True,
                    capture_output=True,
                )
                _git(wt, "commit", "--allow-empty", "-m", "feat")
                _git(repo, "merge", "--ff-only", "feat")
                # Stan po starej wersji kita: śledzony katalog jest junction do głównego checkoutu.
                shutil.rmtree(wt / "skills")
                subprocess.run(["cmd", "/c", "mklink", "/J", str(wt / "skills"), str(repo / "skills")], check=True, capture_output=True)
                res = _run_wt(repo, command, *([str(wt)] if command == "remove" else []))
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertFalse(wt.exists(), res.stdout)
                for file in files:
                    self.assertTrue(file.is_file(), file)

    def test_paths_outside_repo_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            (Path(tmp) / "x").write_text("outside\n", encoding="utf-8")
            _write_config(repo, {"copy": ["../x"], "link": ["../x"], "setup": [], "venv": "none"})
            wt = repo / ".worktrees" / "escape-wt"
            res = _run_wt(repo, "add", str(wt), "--detach", "HEAD")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("pominięto copy poza repo: ../x", res.stdout)
            self.assertIn("pominięto link poza repo: ../x", res.stdout)
            self.assertFalse((repo / ".worktrees" / "x").exists())

    def test_copy_does_not_write_through_symlinked_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            (repo / ".agents" / "hooks").mkdir(parents=True)
            (repo / ".agents" / "hooks" / "guard.mjs").write_text("// guard\n", encoding="utf-8")
            (repo / ".agents" / "hooks.json").write_text("{}\n", encoding="utf-8")
            (repo / ".agents" / "skills").mkdir()
            _write_config(
                repo,
                {"copy": [".agents/hooks.json", ".agents/hooks"], "link": [".agents/skills"], "setup": [], "venv": "none"},
            )
            wt = repo / ".worktrees" / "symlink-wt"
            res = _run_wt(repo, "add", str(wt), "--detach", "HEAD", "--plain")
            self.assertEqual(res.returncode, 0, res.stderr)
            # Worktree z `.agents` wskazującym poza worktree; zewnętrzny katalog hooks już istnieje
            external = Path(tmp) / "external"
            (external / "hooks").mkdir(parents=True)
            (external / "hooks" / "keep.txt").write_text("keep\n", encoding="utf-8")
            try:
                os.symlink(external, wt / ".agents", target_is_directory=True)
            except OSError:
                self.skipTest("brak uprawnień do tworzenia dowiązań symbolicznych")
            res_sync = _run_wt(repo, "sync", str(wt))
            self.assertEqual(res_sync.returncode, 0, res_sync.stderr)
            self.assertFalse((external / "hooks" / "guard.mjs").exists())
            self.assertFalse((external / "hooks.json").exists())
            self.assertFalse(os.path.lexists(external / "skills"))
            self.assertIn("pominięto copy przez dowiązanie w ścieżce: .agents/hooks", res_sync.stdout)
            self.assertIn("pominięto link przez dowiązanie w ścieżce: .agents/skills", res_sync.stdout)

    def test_remove_refuses_main_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            # .venv ignorowany, żeby główne drzewo było czyste (test ma dotykać gałęzi "główny checkout")
            (repo / ".gitignore").write_text(".venv/\n", encoding="utf-8")
            subprocess.run(["git", "add", ".gitignore"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "ignore venv"], cwd=repo, check=True, capture_output=True)
            venv = repo / ".venv"
            (venv / "bin").mkdir(parents=True)
            (venv / "bin" / "marker").write_text("keep\n", encoding="utf-8")
            res = _run_wt(repo, "remove", ".")
            self.assertEqual(res.returncode, 2)
            self.assertTrue((venv / "bin" / "marker").is_file())
            self.assertTrue((repo / ".git").exists())

    def test_sync_refuses_main_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            res = _run_wt(repo, "sync", ".")
            self.assertEqual(res.returncode, 2)

    def test_prune_keeps_dirty_foreign_and_uncommitted_branches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)

            def make_merged(wt: Path, branch: str) -> None:
                res = _run_wt(repo, "add", str(wt), branch, "--plain")
                self.assertEqual(res.returncode, 0, res.stderr)
                (wt / f"{branch}.txt").write_text("c\n", encoding="utf-8")
                subprocess.run(["git", "add", "."], cwd=wt, check=True, capture_output=True)
                subprocess.run(["git", "commit", "-m", branch], cwd=wt, check=True, capture_output=True)
                subprocess.run(["git", "merge", "--ff-only", branch], cwd=repo, check=True, capture_output=True)

            dirty = repo / ".worktrees" / "dirty-wt"
            make_merged(dirty, "dirty-branch")
            (dirty / "scratch.txt").write_text("uncommitted\n", encoding="utf-8")

            foreign = Path(tmp) / "foreign-wt"
            make_merged(foreign, "foreign-branch")

            empty = repo / ".worktrees" / "empty-wt"
            res = _run_wt(repo, "add", str(empty), "empty-branch", "--plain")
            self.assertEqual(res.returncode, 0, res.stderr)

            res_prune = _run_wt(repo, "prune")
            self.assertEqual(res_prune.returncode, 0, res_prune.stderr)
            self.assertTrue(dirty.exists())
            self.assertTrue(foreign.exists())
            self.assertTrue(empty.exists())
            self.assertIn("niezacommitowane zmiany", res_prune.stdout)
            self.assertIn("nie jest worktree kita", res_prune.stdout)
            self.assertIn("bez własnych commitów", res_prune.stdout)

    def test_add_remote_only_branch_uses_dwim(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            bare = Path(tmp) / "origin.git"
            subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True, capture_output=True)
            subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "push", "-q", "origin", "HEAD:refs/heads/remote-only"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "fetch", "-q", "origin"], cwd=repo, check=True, capture_output=True)
            wt = repo / ".worktrees" / "remote-only"
            res = _run_wt(repo, "add", str(wt), "remote-only", "--plain")
            self.assertEqual(res.returncode, 0, res.stderr)
            branch = subprocess.run(["git", "branch", "--show-current"], cwd=wt, capture_output=True, text=True, encoding="utf-8").stdout.strip()
            self.assertEqual(branch, "remote-only")


def _git(repo: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True,
        env={**os.environ, **env},
    )


class TestPostCheckoutHook(unittest.TestCase):
    """Hook `post-checkout` kita: sync plików do każdego nowego worktree (#439)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _init_git_repo(self.repo)

    def _bootstrap(self) -> None:
        from guides.bootstrap import run_bootstrap

        run_bootstrap(target=self.repo, kit_root=KIT_ROOT, clients="claude")

    def _hook(self) -> Path:
        from guides.worktree import post_checkout_hook_path

        path = post_checkout_hook_path(self.repo)
        if path is None:
            raise AssertionError("repo testowe nie ma katalogu hooków")
        return path

    @unittest.skipUnless(shutil.which("node"), "brak node")
    def test_worktree_add_copies_files(self) -> None:
        self._bootstrap()
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-m", "kit")
        (self.repo / ".env").write_text("SECRET=1\n", encoding="utf-8")

        _git(self.repo, "worktree", "add", "-b", "feat-a", str(self.root / "wt-a"))

        self.assertEqual((self.root / "wt-a" / ".env").read_text(encoding="utf-8"), "SECRET=1\n")

    @unittest.skipUnless(shutil.which("node"), "brak node")
    def test_worktree_add_from_commit_without_kit_copies_files(self) -> None:
        old = _git(self.repo, "rev-parse", "HEAD").stdout.strip()
        self._bootstrap()
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-m", "kit")
        (self.repo / ".env").write_text("SECRET=2\n", encoding="utf-8")

        _git(self.repo, "worktree", "add", "-b", "old", str(self.root / "wt-old"), old)

        wt = self.root / "wt-old"
        self.assertFalse((wt / ".ai" / "worktree.mjs").exists())
        self.assertEqual((wt / ".env").read_text(encoding="utf-8"), "SECRET=2\n")

    @unittest.skipUnless(shutil.which("node"), "brak node")
    def test_checkout_inside_worktree_does_not_sync_again(self) -> None:
        self._bootstrap()
        (self.repo / ".env").write_text("SECRET=3\n", encoding="utf-8")
        _git(self.repo, "branch", "other")
        wt = self.root / "wt-c"
        _git(self.repo, "worktree", "add", "-b", "feat-c", str(wt))
        (wt / ".env").unlink()

        _git(wt, "checkout", "other")

        self.assertFalse((wt / ".env").exists())

    @unittest.skipUnless(shutil.which("node"), "brak node")
    def test_worktree_mjs_add_plain_skips_hook(self) -> None:
        self._bootstrap()
        (self.repo / ".env").write_text("SECRET=4\n", encoding="utf-8")

        res = _run_wt(self.repo, "add", str(self.root / "wt-p"), "feat-p", "--plain")

        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse((self.root / "wt-p" / ".env").exists())

    def test_foreign_hook_survives_and_block_is_not_duplicated(self) -> None:
        hook = self._hook()
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/usr/bin/env bash\necho foreign\nexec true\n", encoding="utf-8")

        self._bootstrap()
        self._bootstrap()

        from guides.worktree import HOOK_BEGIN

        text = hook.read_text(encoding="utf-8")
        self.assertEqual(text.count(HOOK_BEGIN), 1)
        self.assertTrue(text.startswith("#!/usr/bin/env bash\n" + HOOK_BEGIN))
        self.assertIn("echo foreign\nexec true\n", text)
        self.assertNotIn("\r", text)
        self.assertTrue(os.access(hook, os.X_OK))

    def test_hook_goes_to_core_hooks_path(self) -> None:
        _git(self.repo, "config", "core.hooksPath", ".githooks")

        self._bootstrap()

        self.assertTrue((self.repo / ".githooks" / "post-checkout").is_file())
        self.assertFalse((self.repo / ".git" / "hooks" / "post-checkout").exists())

    def test_doctor_reports_missing_hook(self) -> None:
        self._bootstrap()
        kinds = {f.kind for f in run_doctor(self.repo, KIT_ROOT).findings}
        self.assertNotIn("missing-worktree-hook", kinds)

        self._hook().unlink()

        kinds = {f.kind for f in run_doctor(self.repo, KIT_ROOT).findings}
        self.assertIn("missing-worktree-hook", kinds)

    def test_remove_keeps_foreign_hook_and_deletes_own(self) -> None:
        from guides.bootstrap import run_bootstrap

        self._bootstrap()
        run_bootstrap(target=self.repo, kit_root=KIT_ROOT, clients="claude", remove=True)
        self.assertFalse(self._hook().exists())

        self._hook().write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
        self._bootstrap()
        run_bootstrap(target=self.repo, kit_root=KIT_ROOT, clients="claude", remove=True)
        self.assertEqual(self._hook().read_text(encoding="utf-8"), "#!/bin/sh\necho foreign\n")

    def test_non_shell_foreign_hook_is_left_alone(self) -> None:
        hook = self._hook()
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text("#!/usr/bin/env python3\nprint('x')\n", encoding="utf-8")

        self._bootstrap()

        self.assertEqual(hook.read_text(encoding="utf-8"), "#!/usr/bin/env python3\nprint('x')\n")

    def test_unreadable_hook_is_left_alone_and_reported(self) -> None:
        hook = self._hook()
        hook.parent.mkdir(parents=True, exist_ok=True)
        raw = "#!/bin/sh\n# zażółć\n".encode("cp1250")
        hook.write_bytes(raw)

        self._bootstrap()

        self.assertEqual(hook.read_bytes(), raw)
        kinds = {f.kind for f in run_doctor(self.repo, KIT_ROOT).findings}
        self.assertIn("missing-worktree-hook", kinds)

    def test_broken_block_is_not_duplicated(self) -> None:
        from guides.worktree import HOOK_BEGIN

        hook = self._hook()
        hook.parent.mkdir(parents=True, exist_ok=True)
        hook.write_text(f"#!/bin/sh\n{HOOK_BEGIN}\necho half\n", encoding="utf-8")

        self._bootstrap()

        self.assertEqual(hook.read_text(encoding="utf-8").count(HOOK_BEGIN), 1)
        findings = [f for f in run_doctor(self.repo, KIT_ROOT).findings if f.kind == "missing-worktree-hook"]
        self.assertTrue(any("uszkodzony" in f.message for f in findings))

    @unittest.skipUnless(shutil.which("node"), "brak node")
    def test_worktree_mjs_add_keeps_hook_for_setup_commands(self) -> None:
        self._bootstrap()
        _write_config(self.repo, {
            "copy": [], "link": [], "venv": "none",
            "setup": [f"{sys.executable} -c \"import os; open('hookvar','w').write(os.environ.get('KIT_WORKTREE_HOOK', 'unset'))\""],
        })

        res = _run_wt(self.repo, "add", str(self.root / "wt-s"), "feat-s")

        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.root / "wt-s" / "hookvar").read_text(encoding="utf-8"), "unset")


class TestOrcaWorktreeConfig(unittest.TestCase):
    """Testy konfiguracji orca.yaml dla worktree w Orce (#450)."""

    def test_orca_yaml_runs_worktree_sync(self) -> None:
        """Szablon templates/orca.yaml istnieje i wywołuje sync (bez add, ADR-0014)."""
        orca_yaml = KIT_ROOT / "templates" / "orca.yaml"
        self.assertTrue(orca_yaml.is_file(), "Brak szablonu templates/orca.yaml w repozytorium")

        content = yaml.safe_load(orca_yaml.read_text(encoding="utf-8"))
        self.assertIsInstance(content, dict)
        self.assertIn("scripts", content)
        scripts = content["scripts"]
        self.assertIsInstance(scripts, dict)
        self.assertIn("setup", scripts)

        setup_cmd = scripts["setup"]
        self.assertIsInstance(setup_cmd, str)
        self.assertEqual(setup_cmd.strip(), "node .ai/worktree.mjs sync .")
        # Orca odpala komendę w katalogu worktree, więc skrypt musi być trackowany pod tą ścieżką.
        self.assertTrue((KIT_ROOT / ".ai" / "worktree.mjs").is_file())


_FAKE_CODEGRAPH_SH = """#!/bin/sh
echo "$@" >> "$FAKE_CG_LOG"
if [ "$1" = init ]; then mkdir -p .codegraph && printf '*\\n!.gitignore\\n' > .codegraph/.gitignore; fi
exit "${FAKE_CG_EXIT:-0}"
"""

_FAKE_CODEGRAPH_CMD = """@echo off
echo %* >> "%FAKE_CG_LOG%"
if "%1"=="init" ( mkdir .codegraph 2>nul & (echo *& echo !.gitignore) > .codegraph\\.gitignore )
exit /b %FAKE_CG_EXIT%
"""


class TestWorktreeCodegraph(unittest.TestCase):
    """Indeks codegraph w worktree (#784): brak indeksu → init, jest → sync, brak CLI → pominięcie."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _init_git_repo(self.repo)
        _write_config(self.repo, {"copy": [], "link": [], "setup": [], "venv": "none"})
        self.log = self.root / "cg.log"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "codegraph.cmd").write_text(_FAKE_CODEGRAPH_CMD, encoding="utf-8")
        script = self.bin / "codegraph"
        script.write_text(_FAKE_CODEGRAPH_SH, encoding="utf-8")
        script.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if k != "KIT_WORKTREE_CODEGRAPH"}
        self.env.update({"FAKE_CG_LOG": str(self.log), "FAKE_CG_EXIT": "0"})
        self.env["PATH"] = str(self.bin) + os.pathsep + os.environ["PATH"]

    def _run(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [NODE, str(WRAPPER), *args], cwd=self.repo, capture_output=True, text=True, encoding="utf-8",
            env=env or self.env,
        )

    def test_add_inits_then_sync_syncs_and_remove_drops_index(self) -> None:
        wt = self.repo / ".worktrees" / "cg-wt"
        res = self._run("add", str(wt), "feat-cg")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[worktree] codegraph: init", res.stdout)
        self.assertTrue((wt / ".codegraph").is_dir())
        # Repo bez `.codegraph/` w .gitignore: indeks nie brudzi drzewa (warunek kroku 1 ticketu).
        status = subprocess.run(["git", "status", "--porcelain"], cwd=wt, capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), "")

        res_sync = self._run("sync", str(wt))
        self.assertEqual(res_sync.returncode, 0, res_sync.stdout + res_sync.stderr)
        self.assertIn("[worktree] codegraph: sync", res_sync.stdout)
        self.assertEqual([line.split()[0] for line in self.log.read_text().splitlines()], ["init", "sync"])

        res_rm = self._run("remove", str(wt))
        self.assertEqual(res_rm.returncode, 0, res_rm.stdout + res_rm.stderr)
        self.assertFalse(wt.exists())

    def test_index_without_cli_is_skipped(self) -> None:
        git_dir = os.path.dirname(shutil.which("git") or "git")
        env = {**self.env, "PATH": git_dir}
        res = self._run("index", ".", env=env)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[worktree] codegraph: pominięty — brak codegraph w PATH", res.stdout)
        self.assertFalse((self.repo / ".codegraph").exists())

    def test_index_failure_does_not_fail_command(self) -> None:
        res = self._run("index", ".", env={**self.env, "FAKE_CG_EXIT": "3"})
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[worktree] codegraph: błąd init (kod 3)", res.stdout)

    def test_index_outside_git_skips_without_crash(self) -> None:
        plain = self.root / "plain"
        plain.mkdir()
        res = self._run("index", str(plain))
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("[worktree] codegraph: błąd info/exclude", res.stdout)
        self.assertFalse((plain / ".codegraph").exists())
