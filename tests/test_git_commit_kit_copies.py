"""Kit Copy poza commitem w szablonie git-commit: lista ze Stampu, zdjęcie z indeksu (ADR-0020, #615)."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from _shell import resolve_bash

KIT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "git-commit.md"
SECTION_HEADING = "### 0a. Kit Copy poza commitem"
PROHIBITION = "nigdy `git add -A`, `git add .` ani `git commit -a`"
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


def _write(repo: Path, rel: str, text: str) -> None:
    """Zapisuje plik ``rel`` w ``repo``, tworząc brakujące katalogi.

    Args:
        repo: Katalog repo testowego.
        rel: Ścieżka pliku względem ``repo``.
        text: Treść pliku.
    """
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _stamp(repo: Path, agents: list[str]) -> None:
    """Zapisuje Stamp z kluczami ``copies`` dla agentów w ``.claude/agents``.

    Args:
        repo: Katalog repo testowego.
        agents: Nazwy agentów bez rozszerzenia.
    """
    copies = {f".claude/agents/{name}.md": "hash" for name in agents}
    _write(repo, ".ai/.kit-bootstrap.json", json.dumps({"language": "pl", "copies": copies}))


def _run_snippet(cwd: Path) -> subprocess.CompletedProcess[str]:
    """Uruchamia blok bash z szablonu tak, jak agent z katalogu ``cwd``.

    Args:
        cwd: Katalog startowy; może być podkatalogiem repo.

    Returns:
        subprocess.CompletedProcess[str]: Kod wyjścia, stdout i stderr.
    """
    return subprocess.run(
        [resolve_bash() or "bash", "-c", _snippet()],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )


class KitCopyOutsideCommitTest(unittest.TestCase):
    """Polecenie z szablonu na prawdziwym repo: lista Kit Copy ze Stampu i zdjęcie z indeksu."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        _git(self.repo, "init", "-q")
        _write(self.repo, ".gitignore", ".ai/.kit-bootstrap.json\n")
        _write(self.repo, "README.md", "readme\n")
        _write(self.repo, ".claude/agents/git-commit.md", "old\n")
        _write(self.repo, ".claude/agents/git-start.md", "start\n")
        _write(self.repo, "src/app.py", "print(1)\n")
        _git(self.repo, "add", "-A")
        _git(self.repo, *COMMIT_IDENTITY, "commit", "-q", "-m", "init")
        _stamp(self.repo, ["git-commit", "git-start"])

    def tearDown(self) -> None:
        self._tmp.cleanup()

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
        self.assertIn(PROHIBITION, TEMPLATE.read_text(encoding="utf-8"))

    def test_lists_only_changed_kit_copies(self) -> None:
        _write(self.repo, ".claude/agents/git-commit.md", "new\n")
        _write(self.repo, "src/app.py", "print(2)\n")
        _write(self.repo, "src/new.py", "x\n")
        result = _run_snippet(self.repo)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.splitlines(), [".claude/agents/git-commit.md"])

    def test_lists_from_subdirectory(self) -> None:
        _write(self.repo, ".claude/agents/git-commit.md", "new\n")
        _write(self.repo, "src/new.py", "x\n")
        result = _run_snippet(self.repo / "src")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout.splitlines(), [".claude/agents/git-commit.md"])

    def test_lists_untracked_and_staged_kit_copies(self) -> None:
        _write(self.repo, ".claude/agents/git-review.md", "review\n")
        _stamp(self.repo, ["git-commit", "git-review", "git-start"])
        _write(self.repo, ".claude/agents/git-start.md", "changed\n")
        _git(self.repo, "add", ".claude/agents/git-start.md")
        result = _run_snippet(self.repo)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [".claude/agents/git-review.md", ".claude/agents/git-start.md"],
        )

    def test_lists_before_first_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-q")
            _stamp(repo, ["git-commit", "git-review"])
            _write(repo, ".claude/agents/git-commit.md", "staged\n")
            _git(repo, "add", ".claude/agents/git-commit.md")
            _write(repo, ".claude/agents/git-review.md", "untracked\n")
            _write(repo, "src/app.py", "print(1)\n")
            _git(repo, "add", "src/app.py")
            result = _run_snippet(repo)
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertEqual(
                result.stdout.splitlines(),
                [".claude/agents/git-commit.md", ".claude/agents/git-review.md"],
            )
            _git(repo, "reset", "-q", "--", ".claude/agents/git-commit.md")
            self.assertEqual(
                _git(repo, "diff", "--cached", "--name-only").split(),
                ["src/app.py"],
            )

    def test_no_stamp_lists_nothing(self) -> None:
        (self.repo / ".ai/.kit-bootstrap.json").unlink()
        _write(self.repo, ".claude/agents/git-commit.md", "new\n")
        result = _run_snippet(self.repo)
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertEqual(result.stdout, "")

    def test_reset_unstages_kit_copy_and_keeps_file(self) -> None:
        _write(self.repo, ".claude/agents/git-commit.md", "new\n")
        _git(self.repo, "add", ".claude/agents/git-commit.md")
        _git(self.repo, "reset", "-q", "--", ".claude/agents/git-commit.md")
        self.assertEqual(_git(self.repo, "diff", "--cached", "--name-only"), "")
        self.assertEqual(
            (self.repo / ".claude/agents/git-commit.md").read_text(encoding="utf-8"),
            "new\n",
        )

    def test_reset_accepts_untracked_kit_copy(self) -> None:
        _write(self.repo, ".claude/agents/git-review.md", "review\n")
        _stamp(self.repo, ["git-commit", "git-review", "git-start"])
        _git(self.repo, "reset", "-q", "--", ".claude/agents/git-review.md")

    def test_planned_commit_keeps_kit_copy_out_and_rest_in(self) -> None:
        _write(self.repo, ".claude/agents/git-commit.md", "new\n")
        _write(self.repo, "src/app.py", "print(2)\n")
        _write(self.repo, "src/new.py", "x\n")
        listed = _run_snippet(self.repo).stdout.splitlines()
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
