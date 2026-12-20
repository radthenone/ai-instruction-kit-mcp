"""
Testy gałęzi Taskfile bramki `git-hooks/pre-push` (#705).

Atrapa `task` to funkcja bash, ładowana przed hookiem: Git Bash na Windows nie wybiera
pliku bez rozszerzenia z PATH. Format wyjścia `task --list-all` odpowiada go-task 3.46.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from _shell import is_ci, posix_path, resolve_bash

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "git-hooks" / "pre-push"

# Opakowanie: definiuje `task` jako funkcję i ładuje hook przez `source`.
WRAPPER = """#!/usr/bin/env bash
task() {
  echo "$*" >> "$FAKE_TASK_LOG"
  if [ "$1" = "--list-all" ]; then
    if [ -n "${FAKE_LIST_RC:-}" ]; then return "$FAKE_LIST_RC"; fi
    printf '%s\\n' "$FAKE_LIST"
    return 0
  fi
  return "${FAKE_RUN_RC:-0}"
}
source "$1"
"""

LIST_UNIT = (
    "task: Available tasks for this project:\n"
    "* test:backend-local-unit:       Testy jednostkowe\n"
)
LIST_LOCAL = "task: Available tasks for this project:\n* test:backend-local:\n"
LIST_CI_ONLY = (
    "task: Available tasks for this project:\n"
    "* lint:                          uruchamia test:backend-local-unit w opisie\n"
    "* test:backend-local-ci:         \n"
)


class TestPrePushTaskfileBranch(unittest.TestCase):
    """Gałąź Taskfile: błąd testu blokuje push, a podobna nazwa zadania nie uruchamia testów."""

    def setUp(self) -> None:
        bash = resolve_bash()
        if bash is None:
            if is_ci():
                self.fail("brak bash na CI")
            self.skipTest("brak bash w PATH")
        self.bash = bash
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workdir = Path(tmp.name)
        (self.workdir / "Taskfile.yml").write_text("version: '3'\n", encoding="utf-8")
        self.wrapper = self.workdir / "wrap.sh"
        self.wrapper.write_text(WRAPPER, encoding="utf-8", newline="\n")
        self.log = self.workdir / "task.log"

    def run_hook(
        self, listing: str, *, run_rc: int = 0, list_rc: int | None = None
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """
        Uruchom hook z atrapą `task`.

        Args:
            listing: Wyjście `task --list-all` zwracane przez atrapę.
            run_rc: Kod zwracany przez uruchomienie zadania testowego.
            list_rc: Kod zwracany przez `task --list-all`; ``None`` = sukces.

        Returns:
            tuple: Wynik procesu oraz lista wywołań atrapy `task` (argumenty).
        """
        env = {
            **os.environ,
            "FAKE_LIST": listing,
            "FAKE_RUN_RC": str(run_rc),
            "FAKE_TASK_LOG": posix_path(self.log),
        }
        env.pop("FAKE_LIST_RC", None)
        if list_rc is not None:
            env["FAKE_LIST_RC"] = str(list_rc)
        result = subprocess.run(
            [self.bash, "--noprofile", "--norc", posix_path(self.wrapper), posix_path(HOOK)],
            cwd=self.workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        calls = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return result, calls

    def test_failing_unit_tests_block_push(self) -> None:
        """Błąd `task test:backend-local-unit` daje kod 1, czyli push zablokowany."""
        result, calls = self.run_hook(LIST_UNIT, run_rc=1)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("test:backend-local-unit", calls)
        self.assertIn("pre-push: task test:backend-local-unit...", result.stdout)

    def test_passing_unit_tests_allow_push(self) -> None:
        """Zielone testy: hook kończy się kodem 0 i pokazuje podpowiedź o AI review."""
        result, calls = self.run_hook(LIST_UNIT, run_rc=0)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test:backend-local-unit", calls)
        self.assertIn("Przed pushem uruchom AI review", result.stdout)

    def test_task_name_substring_does_not_run_tests(self) -> None:
        """`test:backend-local-ci` i opis z frazą nie wyzwalają testów; listowanie jedyne wywołanie."""
        result, calls = self.run_hook(LIST_CI_ONLY, run_rc=1)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(calls, ["--list-all"])

    def test_local_task_runs_when_unit_missing(self) -> None:
        """Bez `test:backend-local-unit` hook uruchamia `test:backend-local` i blokuje przy błędzie."""
        result, calls = self.run_hook(LIST_LOCAL, run_rc=1)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("test:backend-local", calls)

    def test_listing_failure_blocks_push(self) -> None:
        """Gdy `task --list-all` się nie powiedzie, push zostaje zablokowany (fail-closed)."""
        result, calls = self.run_hook(LIST_UNIT, list_rc=2)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(calls, ["--list-all"])
        self.assertIn("task --list-all nie powiodło się", result.stderr)


if __name__ == "__main__":
    unittest.main()
