import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from guides.bootstrap import find_bash

KIT_ROOT =Path(__file__).resolve().parents[1]
AGENTS = KIT_ROOT / "templates" / "shared" / "agents"
HOOK = KIT_ROOT / "templates" / "claude" / "language-reminder.mjs"
FILES = ["git-start.md", "git-check.md", "git-end.md", "night-run.md"]


def base_block(text):
    start = text.index("Baza (ta sama reguła")
    return text[start : text.index("```\n", text.index("```bash", start) + 7)]


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return proc.stdout.strip()


def _init_repo(repo: Path, *, dev: str | None = "same", default: str = "main") -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q", "-b", default)
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "README.md").write_text("x\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    _git(repo, "branch", "-M", default)
    _git(repo, "update-ref", f"refs/remotes/origin/{default}", default)
    if dev == "same":
        _git(repo, "branch", "dev", default)
        _git(repo, "update-ref", "refs/remotes/origin/dev", "dev")
    elif dev == "ahead":
        _git(repo, "branch", "dev", default)
        _git(repo, "checkout", "-q", "dev")
        (repo / "dev.txt").write_text("dev\n", encoding="utf-8")
        _git(repo, "add", "dev.txt")
        _git(repo, "commit", "-q", "-m", "dev ahead")
        _git(repo, "update-ref", "refs/remotes/origin/dev", "dev")
        _git(repo, "checkout", "-q", default)
    elif dev == "behind":
        _git(repo, "branch", "dev", default)
        _git(repo, "update-ref", "refs/remotes/origin/dev", "dev")
        (repo / "main.txt").write_text("main ahead\n", encoding="utf-8")
        _git(repo, "add", "main.txt")
        _git(repo, "commit", "-q", "-m", "main ahead")
        _git(repo, "update-ref", f"refs/remotes/origin/{default}", default)


def _git_start_base_script() -> str:
    """Wycinek bloku bazy z git-start.md: od ``BASE=$(sed`` do ``fi`` przed ``LAST=``."""
    block = base_block((AGENTS / "git-start.md").read_text(encoding="utf-8"))
    start = block.index("BASE=$(sed")
    return block[start : block.index("LAST=", start)]


def _eval_bash_base(repo: Path, default: str) -> str:
    """Uruchamia logikę bazy z git-start.md w ``repo`` i zwraca wybraną gałąź."""
    script = f'DEFAULT="{default}"\n{_git_start_base_script()}printf "%s" "$BASE"'
    proc = subprocess.run([find_bash(), "-c", script], cwd=repo, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


class BaseBranchRuleTest(unittest.TestCase):
    def test_old_dev_if_exists_rule_is_gone(self):
        for name in FILES:
            text = (AGENTS / name).read_text(encoding="utf-8")
            for old in ("`dev` jeśli istnieje", "`dev` jeśli na remote", "`dev` jeśli `origin/dev`"):
                self.assertNotIn(old, text, name)

    def test_same_block_everywhere(self):
        inline_files = [n for n in FILES if n != "night-run.md"]
        blocks = {n: base_block((AGENTS / n).read_text(encoding="utf-8")) for n in inline_files}
        first = blocks[inline_files[0]]
        for name, block in blocks.items():
            self.assertEqual(block, first, name)
        # night-run.md odsyła do .ai/night-run-reference.md §1, gdzie mieszka ten sam blok ```bash.
        nr_text = (AGENTS / "night-run.md").read_text(encoding="utf-8")
        self.assertIn("Baza (ta sama reguła", nr_text)
        self.assertIn(".ai/night-run-reference.md` §1", nr_text)
        ref_text = (KIT_ROOT / "templates" / "shared" / "night-run" / "reference.md").read_text(encoding="utf-8")
        ref_bash = ref_text[ref_text.index("```bash") : ref_text.index("```\n", ref_text.index("```bash") + 7)]
        first_bash = first[first.index("```bash") :]
        self.assertEqual(ref_bash, first_bash, "night-run/reference.md")
        for needle in ("^base:", "merge-base --is-ancestor origin/dev", "baseRefName"):
            self.assertIn(needle, first)

    def test_base_fallback_rule_exported_and_matches_hook(self):
        from guides.resolver import BASE_FALLBACK_RULE_PL

        rule = BASE_FALLBACK_RULE_PL.format(overlay_rel=".ai/project.md")
        self.assertIn(rule, HOOK.read_text(encoding="utf-8"))

    def test_base_regex_parity_between_python_and_hook(self):
        from guides import resolver

        hook_re = re.search(r"match\(overlay, /(.+?)/m,", HOOK.read_text(encoding="utf-8"))
        self.assertIsNotNone(hook_re)
        assert hook_re is not None
        self.assertEqual("(?m)" + hook_re.group(1), resolver._BASE_LINE.pattern)

    def test_night_ctx_base_branch_parity_with_git_start_bash(self):
        from guides.night_ctx import base_branch

        scenarios = [
            ("overlay_forced", "custom-base", "same", "custom-base", "base: z project.md"),
            ("no_overlay_dev_same", None, "same", "dev", "dev aktywny"),
            ("no_overlay_dev_ahead", None, "ahead", "dev", "dev aktywny"),
            ("no_overlay_dev_behind", None, "behind", "main", "dev w tyle"),
            ("no_overlay_no_dev", None, None, "main", "brak dev"),
        ]

        for name, overlay_base_val, dev_mode, expected_branch, expected_reason in scenarios:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp) / "repo"
                _init_repo(repo, dev=dev_mode, default="main")
                (repo / ".ai").mkdir()
                overlay_text = f"base: {overlay_base_val}\n" if overlay_base_val else "# Overlay\n"
                (repo / ".ai" / "project.md").write_text(overlay_text, encoding="utf-8")

                branch, reason = base_branch(repo, overlay_text)
                self.assertEqual(branch, expected_branch)
                self.assertEqual(reason, expected_reason)

                bash_branch = _eval_bash_base(repo, "main")
                self.assertEqual(branch, bash_branch, f"Parzystość night_ctx i bash /git-start dla {name}")


if __name__ == "__main__":
    unittest.main()
