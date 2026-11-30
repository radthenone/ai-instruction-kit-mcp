"""Kit Copy poza commitem w szablonie git-commit: lista ze Stampu, zdjęcie z indeksu (ADR-0020, #615)."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "git-commit.md"
SECTION_HEADING = "### 0a. Kit Copy poza commitem"
TIMEOUT_SECONDS = 60
COMMIT_IDENTITY = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")


def _section() -> str:
    """Sekcja szablonu od nagłówka Kit Copy do następnego nagłówka `###`.

    Returns:
        str: Tekst sekcji; pusty, gdy nagłówka brak.
    """
    text = TEMPLATE.read_text(encoding="utf-8")
    start = text.find(SECTION_HEADING)
    if start == -1:
        return ""
    end = text.find("\n### ", start + len(SECTION_HEADING))
    return text[start:] if end == -1 else text[start:end]


def _snippet() -> str:
    """Pierwszy blok ```bash sekcji Kit Copy: polecenie wypisujące zmienione Kit Copy.

    Returns:
        str: Treść bloku bash.

    Raises:
        AssertionError: Gdy sekcja albo blok bash nie istnieje.
    """
    match = re.search(r"```bash\n(.*?)\n```", _section(), re.DOTALL)
    if match is None:
        raise AssertionError(f"brak bloku bash w sekcji „{SECTION_HEADING}”")
    return match.group(1)


def _git(repo: Path, *args: str) -> str:
    """Uruchamia git w ``repo`` i zwraca standardowe wyjście.

    Args:
        repo: Katalog repo testowego.
        *args: Argumenty git.

    Returns:
        str: Standardowe wyjście git.
    """
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=True,
    )
    return result.stdout


class KitCopyOutsideCommitTest(unittest.TestCase):
    """Polecenie z szablonu na prawdziwym repo: lista Kit Copy ze Stampu i zdjęcie z indeksu."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        _git(self.repo, "init", "-q")
        self._write(".gitignore", ".ai/.kit-bootstrap.json\n")
        self._write("README.md", "readme\n")
        self._write(".claude/agents/git-commit.md", "old\n")
        self._write(".claude/agents/git-start.md", "start\n")
        self._write("src/app.py", "print(1)\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, *COMMIT_IDENTITY, "commit", "-q", "-m", "init")
        self._stamp(["git-commit", "git-start"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write(self, rel: str, text: str) -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def _stamp(self, agents: list[str]) -> None:
        """Zapisuje Stamp z kluczami ``copies`` dla agentów w ``.claude/agents``."""
        copies = {f".claude/agents/{name}.md": "hash" for name in agents}
        self._write(".ai/.kit-bootstrap.json", json.dumps({"language": "pl", "copies": copies}))

    def _run_snippet(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-c", _snippet()],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )

    def test_template_section_states_rules(self) -> None:
        section = _section()
        self.assertTrue(section, msg=f"brak sekcji „{SECTION_HEADING}” w szablonie")
        for needle in (
            ".ai/.kit-bootstrap.json",
            "`copies`",
            "chore: sync kit files",
            "git reset -q --",
        ):
            self.assertIn(needle, section)
        self.assertIn("git add -A", TEMPLATE.read_text(encoding="utf-8"))

    def test_lists_only_changed_kit_copies(self) -> None:
        self._write(".claude/agents/git-commit.md", "new\n")
        self._write("src/app.py", "print(2)\n")
        self._write("src/new.py", "x\n")
        result = self._run_snippet()
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.splitlines(), [".claude/agents/git-commit.md"])

    def test_lists_untracked_and_staged_kit_copies(self) -> None:
        self._write(".claude/agents/git-review.md", "review\n")
        self._stamp(["git-commit", "git-review", "git-start"])
        self._write(".claude/agents/git-start.md", "changed\n")
        _git(self.repo, "add", ".claude/agents/git-start.md")
        result = self._run_snippet()
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [".claude/agents/git-review.md", ".claude/agents/git-start.md"],
        )

    def test_no_stamp_lists_nothing(self) -> None:
        (self.repo / ".ai/.kit-bootstrap.json").unlink()
        self._write(".claude/agents/git-commit.md", "new\n")
        result = self._run_snippet()
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout, "")

    def test_reset_unstages_kit_copy_and_keeps_file(self) -> None:
        self._write(".claude/agents/git-commit.md", "new\n")
        _git(self.repo, "add", ".claude/agents/git-commit.md")
        _git(self.repo, "reset", "-q", "--", ".claude/agents/git-commit.md")
        self.assertEqual(_git(self.repo, "diff", "--cached", "--name-only"), "")
        self.assertEqual(
            (self.repo / ".claude/agents/git-commit.md").read_text(encoding="utf-8"),
            "new\n",
        )

    def test_reset_accepts_untracked_kit_copy(self) -> None:
        self._write(".claude/agents/git-review.md", "review\n")
        self._stamp(["git-commit", "git-review", "git-start"])
        _git(self.repo, "reset", "-q", "--", ".claude/agents/git-review.md")

    def test_planned_commit_keeps_kit_copy_out_and_rest_in(self) -> None:
        self._write(".claude/agents/git-commit.md", "new\n")
        self._write("src/app.py", "print(2)\n")
        self._write("src/new.py", "x\n")
        listed = self._run_snippet().stdout.splitlines()
        self.assertEqual(listed, [".claude/agents/git-commit.md"])
        _git(self.repo, "add", "--", "src/app.py", "src/new.py")
        _git(self.repo, *COMMIT_IDENTITY, "commit", "-q", "-m", "fix: example")
        committed = _git(self.repo, "show", "--name-only", "--format=", "HEAD").split()
        self.assertEqual(committed, ["src/app.py", "src/new.py"])
        self.assertEqual(
            _git(self.repo, "status", "--porcelain").split(),
            ["M", ".claude/agents/git-commit.md"],
        )


if __name__ == "__main__":
    unittest.main()
