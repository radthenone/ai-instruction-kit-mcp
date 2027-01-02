"""Wrapper `/headless` (#169): budowa komendy wykonawcy, reguły host/klienci, sprzątanie drzewa."""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch
from pathlib import Path
from typing import IO, Any

KIT_ROOT = Path(__file__).resolve().parents[1]
WRAPPER = KIT_ROOT / "templates/shared/headless/headless.mjs"
NODE = shutil.which("node") or "node"

# Narzędzia, których w izolowanym PATH potrzebuje wrapper i fałszywy wykonawca
# (`basename`/`cat`/`sleep`/`git` w FAKE, `git` w raporcie wrappera) — bez katalogów
# systemowych, żeby test „brak wykonawcy" nie znalazł prawdziwego `claude` (#205).
TOOL_SYMLINKS = ("node", "git", "basename", "cat", "sleep", "ps", "rm")

# Udaje CLI wykonawcy: zapisuje argv i stdin, zostawia „LSP” w tle i kończy się kodem
# z FAKE_CODE (albo czeka FAKE_SLEEP sekund — do testu timeoutu). FAKE_COMMIT / FAKE_STASH
# robią w repo commit / `git stash` jak wykonawca w trakcie pracy (#183).
# `-p /quota` (agy) odpowiada FAKE_QUOTA z kodem FAKE_QUOTA_CODE; FAKE_LIMIT_FOR / FAKE_FAIL_FOR —
# podane binarki kończą się kodem 1 z tekstem limitu / zwykłego błędu (#293). FAKE_HANG_FOR — podane
# binarki wiszą bez wyjścia do zabicia drzewa, jak wykonawca bez postępu (#397). FAKE_PROGRESS=N — N linii
# co 0,1 s (postęp); FAKE_LOOP=N — N razy ten sam błąd (pętla), FAKE_LOOP_EDIT — dopisuje do tracked.txt,
# FAKE_LOOP_PAUSE — pauza między błędami (#424).
FAKE = """#!/bin/sh
if [ "$1" = -p ] && [ "$2" = /quota ]; then
  echo "$(basename "$0") /quota" >> "$HEADLESS_TEST_DIR/calls"; printf '%b' "$FAKE_QUOTA"; exit "${FAKE_QUOTA_CODE:-0}"
fi
if [ -n "$FAKE_TRAP" ]; then trap 'echo term > "$HEADLESS_TEST_DIR/term"; exit 0' TERM; fi
if [ -n "$FAKE_IGNORE_TERM" ]; then trap '' TERM; fi
printf '%s\\n' "$(basename "$0")" "$@" > "$HEADLESS_TEST_DIR/argv"
printf '%s' "${OPENCODE_CONFIG-}" > "$HEADLESS_TEST_DIR/opencode-config"
basename "$0" >> "$HEADLESS_TEST_DIR/calls"
case " $FAKE_LIMIT_FOR " in *" $(basename "$0") "*) echo "Error: rate limit reached"; exit 1;; esac
case " $FAKE_FAIL_FOR " in *" $(basename "$0") "*) echo "Error: request failed"; exit 1;; esac
if [ "$(basename "$0")" = claude ]; then cat > "$HEADLESS_TEST_DIR/stdin"; fi
sleep 300 >/dev/null 2>&1 &
echo $! > "$HEADLESS_TEST_DIR/child"
if [ -n "$FAKE_REMOVE_RUN_DIR" ]; then rm -rf "$XDG_CACHE_HOME/kit-ai/headless"/*; fi
echo "wynik wykonawcy"
if [ -n "$FAKE_PROGRESS" ]; then i=0; while [ "$i" -lt "$FAKE_PROGRESS" ]; do echo "krok $i"; sleep 0.1; i=$((i+1)); done; fi
if [ -n "$FAKE_LOOP" ]; then i=0; while [ "$i" -lt "$FAKE_LOOP" ]; do echo "→ Bash: próba $i"; echo "Error: boom"; if [ -n "$FAKE_LOOP_EDIT" ]; then echo "$i" >> tracked.txt; fi; sleep "${FAKE_LOOP_PAUSE:-0}"; i=$((i+1)); done; fi
case " $FAKE_LOOP_FOR " in *" $(basename "$0") "*) i=0; while [ "$i" -lt 5 ]; do echo "→ Bash: próba $i"; echo "Error: boom"; sleep "${FAKE_LOOP_PAUSE:-0}"; i=$((i+1)); done; sleep 300; exit 0;; esac
if [ -n "$FAKE_TOOL_LOOP" ]; then i=0; while [ "$i" -lt "$FAKE_TOOL_LOOP" ]; do echo "→ Read tests/x.py"; sleep "${FAKE_LOOP_PAUSE:-0}"; i=$((i+1)); done; fi
if [ -n "$FAKE_LOOP_UNTRACKED" ]; then i=0; while [ "$i" -lt "$FAKE_LOOP_UNTRACKED" ]; do echo "→ Bash: próba $i"; echo "Error: boom"; echo "$i" >> untracked-edit.txt; sleep "${FAKE_LOOP_PAUSE:-0}"; i=$((i+1)); done; fi
if [ -n "$FAKE_LOOP_DUMP" ]; then i=0; while [ "$i" -lt "$FAKE_LOOP_DUMP" ]; do echo "Error: boom"; i=$((i+1)); done; fi
if [ -n "$FAKE_COMMIT" ]; then echo c > commit.txt; git add commit.txt; git commit -qm "${FAKE_COMMIT_MSG:-praca wykonawcy}"; fi
if [ -n "$FAKE_DIRTY" ]; then echo mod >> tracked.txt; fi
if [ -n "$FAKE_DROP" ]; then git stash drop -q; fi
if [ -n "$FAKE_STASH" ]; then echo zmiana >> tracked.txt; git stash -q; fi
if [ -n "$FAKE_PARTIAL" ]; then printf 'bez nowej linii'; fi
if [ -n "$FAKE_LIMIT" ]; then echo "$FAKE_LIMIT"; fi
if [ -n "$FAKE_ECHO" ]; then echo "$FAKE_ECHO"; fi
case " $FAKE_HANG_FOR " in *" $(basename "$0") "*) sleep 300; exit 0;; esac
if [ -n "$FAKE_SLEEP" ]; then sleep "$FAKE_SLEEP"; fi
exit "${FAKE_CODE:-0}"
"""


# Shimy generowane przez npm (cmd-shim) dla binarki natywnej i dla skryptu JS.
NPM_EXE_SHIM = """@ECHO off\r
GOTO start\r
:find_dp0\r
SET dp0=%~dp0\r
EXIT /b\r
:start\r
SETLOCAL\r
CALL :find_dp0\r
"%dp0%\\node_modules\\@opencode\\cli\\bin\\opencode.exe"   %*\r
"""
NPM_JS_SHIM = """@ECHO off\r
GOTO start\r
:find_dp0\r
SET dp0=%~dp0\r
EXIT /b\r
:start\r
SETLOCAL\r
CALL :find_dp0\r
IF EXIST "%dp0%\\node.exe" (\r
  SET "_prog=%dp0%\\node.exe"\r
) ELSE (\r
  SET "_prog=node"\r
  SET PATHEXT=%PATHEXT:;.JS;=;%\r
)\r
endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\opencode-ai\\bin\\opencode" %*\r
"""


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Zombie po zabiciu, zanim init go zbierze, też liczy się jako martwy.
    status = Path(f"/proc/{pid}/status")
    return not (status.is_file() and "\nState:\tZ" in status.read_text())


def _dead_pid() -> int:
    """PID procesu, który już się zakończył (zamiast zgadywanego numeru jak 999999)."""
    proc = subprocess.Popen([NODE, "-e", ""])
    proc.wait()
    return proc.pid


def _clock_ahead(*, hours: int, minutes: bool) -> str:
    """Godzina zegarowa (12h, am/pm) w czasie lokalnym, `hours` od teraz.

    Stała godzina („3pm”) po jej minięciu wypada za ~24 h, poza oknem 6 h
    wrappera, i test zależałby od pory uruchomienia.
    """
    at = datetime.now() + timedelta(hours=hours)
    hour = at.hour % 12 or 12
    suffix = "pm" if at.hour >= 12 else "am"
    return f"{hour}:{at.minute:02d}{suffix}" if minutes else f"{hour}{suffix}"


@unittest.skipUnless(shutil.which("node") and os.name != "nt", "brak node albo Windows")
class HeadlessWrapperTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        # Cache poza repo (#463): logi runów nie mogą trafić do prawdziwego `~/.cache`.
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.cache = Path(cache.name)
        (self.root / ".ai").mkdir()
        self.profile("claude,opencode,codex")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("claude", "opencode2", "opencode"):
            self.fake(name)
        # Izolowany PATH (#205): tylko fałszywi wykonawcy i symlinki narzędzi, bez
        # `/usr/bin` i `/bin`. Inaczej test „brak wykonawcy" znajduje prawdziwego
        # `claude` z systemu i oczekiwany kod 2 nigdy nie wypada (0 != 2).
        self.tools = self.root / "tools"
        self.tools.mkdir()
        for name in TOOL_SYMLINKS:
            source = shutil.which(name)
            if source:
                (self.tools / name).symlink_to(source)

    def path(self) -> str:
        """PATH bez katalogów systemowych — fałszywi wykonawcy + symlinki narzędzi."""
        return os.pathsep.join([str(self.bin), str(self.tools)])

    def profile(self, clients: str, language: str | None = None) -> None:
        lang = f"language: {language}\n" if language else ""
        (self.root / ".ai/project.profile.yaml").write_text(
            f"name: app\n{lang}clients: {clients}\nbackend: none\n", encoding="utf-8"
        )

    def fake(self, name: str) -> None:
        path = self.bin / name
        path.write_text(FAKE, encoding="utf-8")
        path.chmod(0o755)

    def run_wrapper(
        self, *args: str, stdin: str = "", cwd: Path | str | None = None, **env: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [NODE, str(WRAPPER), *args],
            cwd=Path(cwd) if cwd else self.root,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            env={
                "PATH": self.path(),
                "HEADLESS_TEST_DIR": str(self.root),
                "XDG_CACHE_HOME": str(self.cache),
                # Ta sama strefa co w teście — godziny resetu liczone są w czasie lokalnym.
                **({"TZ": os.environ["TZ"]} if "TZ" in os.environ else {}),
                **env,
            },
        )

    def argv(self) -> list[str]:
        return (self.root / "argv").read_text(encoding="utf-8").splitlines()

    def runs_dir(self) -> Path:
        """Runy poza projektem: `$XDG_CACHE_HOME/kit-ai/headless/<główny checkout>/` (także z worktree)."""
        return self.cache / "kit-ai" / "headless" / self.root.name

    def headless_log(self) -> str:
        (log,) = self.runs_dir().glob("*/headless.log")
        return log.read_text(encoding="utf-8")

    def assert_tree_killed(self) -> None:
        pid = int((self.root / "child").read_text())
        deadline = time.time() + 3
        while _alive(pid) and time.time() < deadline:
            time.sleep(0.05)
        self.assertFalse(_alive(pid), "proces w tle wykonawcy przeżył wrapper")

    # --- komenda per wiersz tabeli wykonawców ---------------------------------

    def test_claude_gets_prompt_on_stdin_with_footer_and_model(self) -> None:
        result = self.run_wrapper("--host", "opencode", "claude", "--model", "haiku", "dopisz test do X")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv(), ["claude", "-p", "--permission-mode", "bypassPermissions", "--model", "haiku"])
        prompt = (self.root / "stdin").read_text(encoding="utf-8")
        self.assertTrue(prompt.startswith("dopisz test do X\n"))
        self.assertIn("Nie pushuj", prompt)
        self.assertIn("wynik wykonawcy", result.stdout)

    def test_opencode_runs_standalone_with_prompt_argument(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", stdin="treść\nz \"cudzysłowem\"\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.argv()
        self.assertEqual(argv[:4], ["opencode2", "run", "--standalone", "--auto"])
        self.assertNotIn("--model", argv)
        self.assertTrue("\n".join(argv[4:]).startswith('treść\nz "cudzysłowem"'))

    def test_opencode_falls_back_to_v1_binary(self) -> None:
        (self.bin / "opencode2").unlink()
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[0], "opencode")

    def test_new_run_prunes_all_but_five_newest_runs(self) -> None:
        runs = self.runs_dir()
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (runs / name).mkdir(parents=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        left = sorted(entry.name for entry in runs.iterdir() if entry.is_dir())
        self.assertEqual(len(left), 5)
        self.assertEqual(left[:4], old[-4:])
        self.assertNotIn(left[-1], old)

    def test_prune_keeps_new_run_when_older_names_sort_later(self) -> None:
        runs = self.runs_dir()
        future = [f"2999-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in future:
            (runs / name).mkdir(parents=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        left = {entry.name for entry in runs.iterdir() if entry.is_dir()}
        self.assertEqual(len(left), 5)
        self.assertEqual(len(left - set(future)), 1)

    def test_legacy_project_runs_are_still_pruned(self) -> None:
        """Stare runy w `.ai/headless-runs` nadal się przycinają w okresie przejściowym (#463)."""
        legacy = self.root / ".ai/headless-runs"
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (legacy / name).mkdir(parents=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        left = sorted(entry.name for entry in legacy.iterdir() if entry.is_dir())
        self.assertEqual(left, old[-5:])

    def test_prune_keeps_active_run_with_living_pid(self) -> None:
        """Run z aktywnym oznaczeniem (żywy PID) przeżywa start pięciu nowszych (#521)."""
        runs = self.runs_dir()
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (runs / name).mkdir(parents=True)
        (runs / old[0] / "active").write_text(f"{os.getpid()}\n", encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((runs / old[0]).is_dir(), "aktywny run z żywym PID został skasowany")
        self.assertFalse((runs / old[1]).exists(), "nieaktywny stary run powinien być skasowany")
        current_run = next(entry for entry in runs.iterdir() if entry.is_dir() and entry.name not in old)
        self.assertFalse((current_run / "active").exists(), "bieżący run zostawił plik active po zakończeniu")

    def test_prune_removes_run_with_dead_pid(self) -> None:
        """Run z porzuconym oznaczeniem (martwy PID) zostaje przycięty (#521)."""
        runs = self.runs_dir()
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (runs / name).mkdir(parents=True)
        (runs / old[0] / "active").write_text(f"{_dead_pid()}\n", encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((runs / old[0]).exists(), "run z martwym PID nie został przycięty")

    def test_prune_removes_run_with_stale_active_marker_past_ceiling(self) -> None:
        """Run z oznaczeniem starszym niż sufit czasu zostaje przycięty (#521)."""
        runs = self.runs_dir()
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (runs / name).mkdir(parents=True)
        active_file = runs / old[0] / "active"
        active_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        stale_time = time.time() - (180 * 60)
        os.utime(active_file, (stale_time, stale_time))
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((runs / old[0]).exists(), "run z przeterminowanym oznaczeniem nie został przycięty")

    def test_wrapper_finishes_report_when_run_dir_deleted(self) -> None:
        """Wrapper bez błędu kończy raport, gdy jego katalog zniknął w trakcie (#521)."""
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_REMOVE_RUN_DIR="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.runs_dir().exists(), "katalog runu miał zniknąć w trakcie runu")
        self.assertIn("[headless] raport końcowy", result.stdout)
        row = self.last_row(result)
        self.assertEqual(row["klasa"], "OK")

    def test_antigravity_runs_headless_print_with_prompt_argument(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "antigravity", "--model", "flash", "treść zadania")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.argv()
        self.assertEqual(argv[1], "-p")
        self.assertTrue("\n".join(argv[2:]).startswith("treść zadania"))
        self.assertEqual(argv[-3:], ["--dangerously-skip-permissions", "--model", "flash"])
        self.assertNotIn("treść zadania", self.headless_log())

    def test_default_timeout_is_60_minutes(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("(timeout 60 min)", self.headless_log())

    def test_opencode_host_calls_gemini_with_model_timeout_and_heartbeat(self) -> None:
        self.profile("opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper(
            "--host", "opencode", "gemini", "--model", "gemini-3.8-flash-high",
            "--timeout", "90", "--heartbeat", "5", "x",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(self.argv()[0]).name, "agy")
        self.assertEqual(
            self.argv()[-3:],
            ["--dangerously-skip-permissions", "--model", "gemini-3.8-flash-high"],
        )
        self.assertIn("opencode → antigravity", self.headless_log())
        self.assertIn("(timeout 90 min)", self.headless_log())

    def test_antigravity_host_calls_opencode_with_model_and_timeout(self) -> None:
        self.profile("opencode,antigravity")
        result = self.run_wrapper(
            "--host", "antigravity", "opencode", "--model", "openrouter/qwen", "--timeout", "90", "x",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[1:6], ["run", "--standalone", "--auto", "--model", "openrouter/qwen"])
        self.assertIn("antigravity → opencode", self.headless_log())
        self.assertIn("(timeout 90 min)", self.headless_log())

    def test_claude_host_calls_gemini_with_timeout(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "gemini", "--timeout", "45", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("claude → antigravity", self.headless_log())
        self.assertIn("(timeout 45 min)", self.headless_log())

    def test_antigravity_host_cannot_call_gemini_itself(self) -> None:
        self.profile("opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "antigravity", "gemini", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("nie wywołuje sam siebie", result.stderr)

    def calls(self) -> list[str]:
        return (self.root / "calls").read_text(encoding="utf-8").splitlines()

    def test_opencode_limit_hands_same_prompt_to_gemini(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "opencode", "echo witaj", FAKE_LIMIT_FOR="opencode2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["opencode2", "agy"])
        self.assertTrue(self.argv()[2].startswith("echo witaj"))
        self.assertIn("opencode → antigravity", self.headless_log())

    def test_missing_opencode_hands_prompt_to_gemini(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        (self.bin / "opencode2").unlink()
        (self.bin / "opencode").unlink()
        result = self.run_wrapper("--host", "claude", "opencode", "echo witaj")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["agy"])
        self.assertIn("opencode → antigravity", self.headless_log())

    def test_limit_on_opencode_and_gemini_leaves_task_to_host(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT_FOR="opencode2 agy")
        self.assertEqual(result.returncode, 75)
        self.assertEqual(self.calls(), ["opencode2", "agy"])
        self.assertIn("PAUSE=rate-limit", result.stdout)

    def test_gemini_limit_hands_same_prompt_to_opencode(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "gemini", "echo witaj", FAKE_LIMIT_FOR="agy")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["agy", "opencode2"])
        self.assertIn("antigravity → opencode", self.headless_log())

    def test_unknown_limit_probes_quota_once_for_a_model_list(self) -> None:
        # Nieznany komunikat limitu (#293): `/quota` idzie raz po błędzie, a jego tekst pomija
        # pustą grupę kolejnego modelu listy bez drugiego wywołania (#460).
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        self.run_wrapper(
            "--host", "claude", "gemini", "--model", "gemini-3.8-flash-high,gemini-3.8-flash-low", "x",
            FAKE_FAIL_FOR="agy", FAKE_QUOTA="Gemini Models\t1000\t0%\t2026-11-18T00:00:00Z\n",
        )
        self.assertEqual(self.calls(), ["agy", "agy /quota", "opencode2"])

    def test_fallback_skips_executor_outside_profile(self) -> None:
        self.profile("claude,opencode")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT_FOR="opencode2")
        self.assertEqual(result.returncode, 75)
        self.assertEqual(self.calls(), ["opencode2"])

    def test_bad_agy_config_fails_before_any_executor_runs(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        (self.root / ".agents").mkdir()
        (self.root / ".agents/agy.json").write_text("{zepsuty", encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT_FOR="opencode2")
        self.assertEqual(result.returncode, 2)
        self.assertIn("agy.json", result.stderr)
        self.assertFalse((self.root / "calls").exists())

    def test_handed_off_limit_is_not_reported_as_pause(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT_FOR="opencode2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("PAUSE=", result.stdout)

    def test_limit_then_missing_fallback_binary_is_pause_and_logged(self) -> None:
        self.profile("claude,opencode,antigravity")
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT_FOR="opencode2")
        self.assertEqual(result.returncode, 75)
        self.assertEqual(self.calls(), ["opencode2"])
        self.assertIn("nie znaleziono agy", self.headless_log())

    def test_model_flag_is_not_passed_to_fallback_executor(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--model", "openrouter/qwen", "x", FAKE_LIMIT_FOR="opencode2",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[-3:], ["--dangerously-skip-permissions", "--model", "gemini-3.8-flash-medium"])

    def test_gemini_is_alias_for_antigravity(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "gemini", "treść zadania")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["agy"])
        self.assertEqual(self.argv()[1], "-p")

    # Wyjście `agy -p /quota` (escape'y dla `printf %b` w FAKE): dwa wyczerpane limity Gemini.
    QUOTA_EMPTY = (
        "Gemini Models\\tFive Hour Limit Remaining\\t0%\\t2099-01-01T12:00:00Z\\n"
        "Gemini Models\\tWeekly Limit Remaining\\t0%\\t2099-01-01T10:00:00Z\\n"
        "Claude and GPT models\\tFive Hour Limit Remaining\\t100%\\t2099-01-01T09:00:00Z\\n"
    )

    def test_limited_model_then_empty_group_keeps_pause_in_report(self) -> None:
        self.profile("claude,antigravity")
        (self.bin / "agy").write_text(AGY_BY_MODEL, encoding="utf-8")
        (self.bin / "agy").chmod(0o755)
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model", "claude-sonnet-4-6,gemini-3.8-flash-high", "treść",
            FAKE_LIMIT_MODELS="claude-sonnet-4-6",
            FAKE_QUOTA="Gemini Models\\tWeekly\\t0%\\t2099-01-01T10:00:00Z\\n",
        )
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertEqual((self.root / "models").read_text(encoding="utf-8").splitlines(), ["claude-sonnet-4-6"])
        self.assertIn("## PAUSE=rate-limit", result.stdout.split("raport końcowy", 1)[1])

    def test_attempt_without_quota_text_makes_next_model_reread_quota(self) -> None:
        # Próba z tekstowym limitem nie czyta quota, więc kolejny model musi pobrać je ponownie (#460).
        self.profile("claude,antigravity")
        (self.bin / "agy").write_text(AGY_BY_MODEL, encoding="utf-8")
        (self.bin / "agy").chmod(0o755)
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model",
            "gemini-3.8-flash-high,claude-sonnet-4-6,gemini-3.8-flash-low", "treść",
            FAKE_LIMIT_MODELS="gemini-3.8-flash-high claude-sonnet-4-6",
            FAKE_QUOTA="Gemini Models\\tWeekly\\t0%\\t2099-01-01T10:00:00Z\\n",
        )
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertEqual((self.root / "models").read_text(encoding="utf-8").splitlines(),
                         ["gemini-3.8-flash-high", "claude-sonnet-4-6"])
        self.assertEqual((self.root / "quota-calls").read_text(encoding="utf-8").splitlines(), ["/quota", "/quota"])

    def test_agy_failure_with_exhausted_quota_is_rate_limit_pause(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "gemini", "x", FAKE_FAIL_FOR="agy", FAKE_QUOTA=self.QUOTA_EMPTY)
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertIn("PAUSE=rate-limit reset=2099-01-01T10:00:00.000Z", result.stdout)
        self.assertEqual(self.calls(), ["agy", "agy /quota"])

    def test_opencode_limit_then_agy_quota_exhausted_is_pause(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x",
            FAKE_LIMIT_FOR="opencode2", FAKE_FAIL_FOR="agy", FAKE_QUOTA=self.QUOTA_EMPTY,
        )
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertIn("PAUSE=rate-limit", result.stdout)

    def test_gemini_quota_exhausted_hands_task_to_opencode(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "gemini", "x", FAKE_FAIL_FOR="agy", FAKE_QUOTA=self.QUOTA_EMPTY)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["agy", "agy /quota", "opencode2"])

    def test_agy_failure_with_quota_left_is_plain_error(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        quota = "Gemini Models\\tFive Hour Limit Remaining\\t100%\\t2099-01-01T12:00:00Z\\n"
        result = self.run_wrapper("--host", "claude", "gemini", "x", FAKE_FAIL_FOR="agy", FAKE_QUOTA=quota)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("PAUSE=", result.stdout)

    def test_agy_failure_with_broken_quota_is_plain_error(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        for quota, code in (("śmieci bez tabulatorów\\n", "0"), ("", "1")):
            with self.subTest(quota=quota, code=code):
                result = self.run_wrapper(
                    "--host", "claude", "gemini", "x", FAKE_FAIL_FOR="agy", FAKE_QUOTA=quota, FAKE_QUOTA_CODE=code,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("PAUSE=", result.stdout)

    def test_resource_exhausted_text_is_rate_limit_pause(self) -> None:
        self.profile("claude,opencode")
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT="Error: RESOURCE_EXHAUSTED", FAKE_CODE="1")
        self.assertEqual(result.returncode, 75, result.stderr)
        self.assertIn("PAUSE=rate-limit", result.stdout)

    def test_antigravity_uses_default_model_when_none_given(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "antigravity", "treść zadania")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.argv()[-3:],
            ["--dangerously-skip-permissions", "--model", "gemini-3.8-flash-medium"],
        )

    def test_antigravity_reads_model_and_effort_from_project_config(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        (self.root / ".agents").mkdir()
        (self.root / ".agents/agy.json").write_text('{"model": "gemini-x", "effort": "high"}', encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "gemini", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[-4:], ["--model", "gemini-x", "--effort", "high"])

    def test_model_flag_beats_antigravity_project_config(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        (self.root / ".agents").mkdir()
        (self.root / ".agents/agy.json").write_text('{"model": "gemini-x"}', encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "gemini", "--model", "gemini-y", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[-3:], ["--dangerously-skip-permissions", "--model", "gemini-y"])

    def test_effort_from_antigravity_config_is_kept_with_model_flag(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        (self.root / ".agents").mkdir()
        (self.root / ".agents/agy.json").write_text('{"effort": "high"}', encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "gemini", "--model", "gemini-3.8-flash", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[-4:], ["--model", "gemini-3.8-flash", "--effort", "high"])

    def test_antigravity_prompt_starting_with_dash_is_not_read_as_flag(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        result = self.run_wrapper("--host", "claude", "antigravity", "-zadanie")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.argv()
        self.assertEqual(argv[1:4], ["-p", "", "-zadanie"])

    def test_agy_invalid_model_failure_is_config_error_with_exit_code_2_without_fallback(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        fake_output = (
            'error: invalid model selection (--model "bad-model" --effort ""): model bad-model is not recognized\n'
            'Available models:\n'
            '  Gemini 3.8 Flash (High)\n'
            '  Gemini 3.8 Flash (Medium)\n'
        )
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model", "bad-model", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT=fake_output,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), ["agy"])
        self.assertIn("nieznany model", result.stdout)
        self.assertIn(
            "model bad-model nieznany wykonawcy agy; dostępne: Gemini 3.8 Flash (High), Gemini 3.8 Flash (Medium)",
            result.stdout,
        )
        report = result.stdout.split("[headless] raport końcowy", 1)[1]
        self.assertIn("## nieznany model: model bad-model nieznany wykonawcy agy", report)

    def test_agy_invalid_model_minimal_available_models_output(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model", "unknown-m", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT="error: model unknown-m is not recognized\nAvailable models:\n",
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), ["agy"])
        self.assertIn("model unknown-m nieznany wykonawcy agy", result.stdout)

    def test_gemini_alias_invalid_model_failure_is_config_error_with_exit_code_2(self) -> None:
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        fake_output = (
            'error: model bad-gem is not recognized\n'
            'Available models:\n'
            '  model-a\n'
        )
        result = self.run_wrapper(
            "--host", "claude", "gemini", "--model", "bad-gem", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT=fake_output,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), ["agy"])
        self.assertIn("model bad-gem nieznany wykonawcy agy; dostępne: model-a", result.stdout)
        report = result.stdout.split("[headless] raport końcowy", 1)[1]
        self.assertIn("## nieznany model: model bad-gem nieznany wykonawcy agy", report)

    def test_agy_invalid_model_from_config_file(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        (self.root / ".agents").mkdir(exist_ok=True)
        (self.root / ".agents/agy.json").write_text('{"model": "bad-cfg-model"}', encoding="utf-8")
        fake_output = "error: invalid model selection\nAvailable models:\n  Gemini 3.8 Flash (High)\n"
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT=fake_output,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("model bad-cfg-model nieznany wykonawcy agy; dostępne: Gemini 3.8 Flash (High)", result.stdout)

    def test_available_models_phrase_from_other_executor_is_plain_failure(self) -> None:
        fake_output = "error: model bad is not recognized\nAvailable models:\n  model-a\n"
        for executor in ("opencode", "claude"):
            with self.subTest(executor=executor):
                result = self.run_wrapper(
                    "--host", "codex", executor, "zadanie",
                    FAKE_CODE="1", FAKE_LIMIT=fake_output,
                )
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("nieznany model", result.stdout)

    def test_agy_rate_limit_beats_available_models_list(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        fake_output = (
            "error: model bad is not recognized\n"
            "Available models:\n"
            "  model-a\n"
            "Error: rate limit exceeded\n"
        )
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model", "bad", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT=fake_output,
        )
        self.assertEqual(result.returncode, 75)
        self.assertIn("PAUSE=rate-limit", result.stdout)
        self.assertNotIn("nieznany model", result.stdout)

    def test_missing_executor_binary_is_error(self) -> None:
        (self.bin / "claude").unlink()
        result = self.run_wrapper("--host", "opencode", "claude", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("claude", result.stderr)
        self.assertIn("Dozwoleni wykonawcy", result.stderr)
        self.assertFalse(self.runs_dir().exists())
        self.assertFalse((self.root / ".ai/headless-runs").exists())

    # --- sprzątanie drzewa procesów -----------------------------------------

    def test_tree_is_killed_after_success(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_tree_killed()

    def test_tree_is_killed_after_failure_and_code_is_passed(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_CODE="3")
        self.assertEqual(result.returncode, 3)
        self.assert_tree_killed()

    def test_rate_limit_is_pause_with_reset_not_failure(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x",
            FAKE_CODE="1", FAKE_LIMIT="Error: rate limit exceeded, resets at 2099-01-01T10:00:00Z",
        )
        self.assertEqual(result.returncode, 75)
        self.assertIn("PAUSE=rate-limit reset=2099-01-01T10:00:00.000Z", result.stdout)
        self.assert_tree_killed()

    def test_plain_failure_without_limit_text_stays_failure(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1", FAKE_LIMIT="boom: config broken",
        )
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("PAUSE=", result.stdout)

    def test_limit_text_on_success_is_not_pause(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="0", FAKE_LIMIT="docs mention rate limit",
        )
        self.assertEqual(result.returncode, 0)

    def test_code_numbers_and_identifiers_are_not_limit(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1",
            FAKE_LIMIT="diff a/src/429.py:429 rateLimit = 429; PR #429 too-many-requests-free",
        )
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("PAUSE=", result.stdout)

    def test_opencode_free_limit_is_pause_without_reset(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1", FAKE_LIMIT="Error: Free usage limit reached",
        )
        self.assertEqual(result.returncode, 75)
        self.assertIn("PAUSE=rate-limit reset=brak", result.stdout)

    def test_codex_limit_with_clock_reset_is_pause(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1",
            FAKE_LIMIT=f"You've hit your usage limit. Try again at {_clock_ahead(hours=1, minutes=True)}.",
        )
        self.assertEqual(result.returncode, 75)
        self.assertRegex(result.stdout, r"PAUSE=rate-limit reset=\d{4}-\d{2}-\d{2}T")

    def test_reset_clock_without_minutes_is_parsed(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1", FAKE_LIMIT=f"rate limit reached, resets {_clock_ahead(hours=2, minutes=False)}",
        )
        self.assertEqual(result.returncode, 75)
        self.assertRegex(result.stdout, r"PAUSE=rate-limit reset=\d{4}-\d{2}-\d{2}T")

    def test_reset_iso_after_try_again_is_parsed(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1",
            FAKE_LIMIT="usage limit reached, try again at 2099-01-01T10:00:00Z",
        )
        self.assertIn("PAUSE=rate-limit reset=2099-01-01T10:00:00.000Z", result.stdout)

    def test_limit_on_timeout_is_pause(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.02", "x",
            FAKE_SLEEP="30", FAKE_LIMIT="Error: Free usage limit reached",
        )
        self.assertEqual(result.returncode, 75)
        self.assertIn("PAUSE=rate-limit reset=brak", result.stdout)

    def test_pause_line_is_also_in_final_report(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1", FAKE_LIMIT="Error: Free usage limit reached",
        )
        self.assertIn("PAUSE=rate-limit", result.stdout.split("raport końcowy", 1)[1])

    def test_tree_is_killed_after_timeout(self) -> None:
        started = time.time()
        result = self.run_wrapper("--host", "claude", "opencode", "--timeout", "0.02", "x", FAKE_SLEEP="30")
        self.assertEqual(result.returncode, 124)
        self.assertLess(time.time() - started, 15)
        self.assertIn("timeout", result.stdout + result.stderr)
        self.assert_tree_killed()

    def test_tree_is_killed_when_wrapper_is_terminated(self) -> None:
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), "--host", "claude", "opencode", "x"],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env={
                "PATH": self.path(),
                "HEADLESS_TEST_DIR": str(self.root),
                "XDG_CACHE_HOME": str(self.cache),
                "FAKE_SLEEP": "30",
                "FAKE_PARTIAL": "1",
            },
        )
        deadline = time.time() + 10
        while not (self.root / "child").is_file() and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        proc.terminate()
        out, _ = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 143)
        self.assert_tree_killed()
        # Raport końcowy także po SIGTERM, z niedokończoną linią wykonawcy (#183).
        report = out.split("[headless] raport końcowy", 1)[1]
        self.assertIn("bez nowej linii", report)
        log = self.headless_log()
        self.assertIn("[headless] sygnał SIGTERM", log)
        snapshot = log.split("[headless] sygnał SIGTERM", 1)[1]
        self.assertTrue("node" in snapshot or "MainThread" in snapshot, snapshot)
        self.assertNotIn(" x\n", snapshot)

    def test_signal_exit_code_wins_over_executor_that_handles_sigterm(self) -> None:
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), "--host", "claude", "opencode", "x"],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env={"PATH": self.path(), "HEADLESS_TEST_DIR": str(self.root), "XDG_CACHE_HOME": str(self.cache), "FAKE_SLEEP": "30", "FAKE_TRAP": "1"},
        )
        deadline = time.time() + 10
        while not (self.root / "child").is_file() and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        proc.terminate()
        out, _ = proc.communicate(timeout=15)
        self.assertEqual(proc.returncode, 143)
        self.assertTrue((self.root / "term").is_file())
        self.assertEqual(out.count("[headless] raport końcowy"), 1)
        self.assertNotIn("[headless] kod wyjścia", out)

    def test_executor_gets_sigterm_before_sigkill(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--timeout", "0.02", "x", FAKE_SLEEP="30", FAKE_TRAP="1")
        self.assertEqual(result.returncode, 124)
        self.assertTrue((self.root / "term").is_file(), "wykonawca nie dostał SIGTERM przed SIGKILL")
        self.assert_tree_killed()

    def test_executor_ignoring_sigterm_is_still_killed(self) -> None:
        started = time.time()
        result = self.run_wrapper("--host", "claude", "opencode", "--timeout", "0.02", "x", FAKE_SLEEP="30", FAKE_IGNORE_TERM="1")
        self.assertEqual(result.returncode, 124)
        self.assertLess(time.time() - started, 15)
        self.assert_tree_killed()

    # --- wiersz wywołania: klasa i ostatnia linia wyjścia (#396) ----------------

    def last_row(self, result: subprocess.CompletedProcess) -> dict:
        """Ostatnia linia stdout — wiersz JSON wywołania (#396)."""
        return json.loads(result.stdout.splitlines()[-1])

    # --- przekazanie 1:1 po HANG, błędzie i wyczerpaniu łańcucha (#397) ------

    def chain_profile(self) -> None:
        """Łańcuch opencode → antigravity (`agy`) w Profilu i w PATH."""
        self.profile("claude,opencode,antigravity")
        self.fake("agy")

    def test_hang_hands_task_1_to_1_to_next_executor(self) -> None:
        self.chain_profile()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.02", "--ctx", str(self.root / "ctx"), "x",
            FAKE_HANG_FOR="opencode2",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").split(), ["opencode2", "agy"])
        self.assertIn("przekazuję zadanie 1:1: opencode → antigravity", self.headless_log())
        row = self.last_row(result)
        self.assertEqual((row["lancuch"], row["wykonawca"], row["kod"]), ("opencode>antigravity", "antigravity", 0))
        self.assertIn("przekazano 1:1: opencode → antigravity", row["dzialanie"])

    def test_hang_hands_report_of_killed_executor_to_replacement_prompt(self) -> None:
        self.chain_profile()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.02", "x",
            FAKE_HANG_FOR="opencode2",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = "\n".join(self.argv())
        self.assertIn("Raport zabitego wykonawcy (opencode, kod 124)", prompt)
        self.assertIn("[headless] raport końcowy", prompt)
        self.assertIn("wynik wykonawcy", prompt)

    def test_limit_handoff_keeps_task_1_to_1_without_report(self) -> None:
        self.chain_profile()
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LIMIT_FOR="opencode2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").split(), ["opencode2", "agy"])
        self.assertNotIn("Raport zabitego wykonawcy", "\n".join(self.argv()))

    def test_handoff_report_is_truncated(self) -> None:
        self.chain_profile()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.02", "x",
            FAKE_HANG_FOR="opencode2", FAKE_LIMIT="y" * 20_000,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = "\n".join(self.argv())
        self.assertIn("Raport zabitego wykonawcy (opencode, kod 124)", prompt)
        self.assertIn("(raport ucięty)", prompt)
        # Zabity wypisał linię 20 000 znaków; do promptu trafia tylko początek raportu.
        report = prompt.split("Raport zabitego wykonawcy", 1)[1].split("Zasady tej sesji", 1)[0]
        self.assertLess(len(report), 5_000)

    def test_stall_with_injected_interval_kills_and_hands_off_with_report(self) -> None:
        self.chain_profile()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x",
            FAKE_HANG_FOR="opencode2", HEADLESS_DEFAULT_TIMEOUT_MS="1200", HEADLESS_PROGRESS_STEP_MS="400",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").split(), ["opencode2", "agy"])
        self.assertIn("brak postępu", self.headless_log())
        # Bez postępu termin nie jest przedłużany: zabicie przy pierwszym terminie (#424).
        self.assertNotIn("termin przedłużony", self.headless_log())
        prompt = "\n".join(self.argv())
        self.assertIn("Raport zabitego wykonawcy (opencode, kod 124)", prompt)
        self.assertIn("wynik wykonawcy", prompt)
        # Drzewo procesów zostaje w logu, nie w prompcie zastępcy.
        self.assertIn("## drzewo procesów przy zabiciu", self.headless_log())
        self.assertNotIn("## drzewo procesów przy zabiciu", prompt)

    def test_stall_is_handled_once_while_tree_dies(self) -> None:
        # Grupa ignoruje SIGTERM, więc zabicie trwa KILL_GRACE_MS — dłużej niż interwał kontroli.
        self.chain_profile()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x",
            FAKE_HANG_FOR="opencode2", FAKE_IGNORE_TERM="1", HEADLESS_DEFAULT_TIMEOUT_MS="800", HEADLESS_PROGRESS_STEP_MS="400",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.headless_log().count("— zabijam drzewo opencode"), 1)

    def test_out_of_range_progress_step_falls_back_to_default(self) -> None:
        # setInterval zamienia > 2**31-1 i Infinity na 1 ms — bez odrzucenia wykonawca ginąłby od razu.
        for value in ("Infinity", str(2**31)):
            with self.subTest(value=value):
                result = self.run_wrapper(
                    "--host", "claude", "opencode", "x", FAKE_SLEEP="1", HEADLESS_PROGRESS_STEP_MS=value,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.last_row(result)["klasa"], "OK")

    def test_progress_extends_default_deadline_until_worker_finishes(self) -> None:
        # Bez `--timeout` termin to 1,2 s, krok 0,6 s; wykonawca pisze co 0,1 s przez ok. 3 s (zapas na obciążony CI).
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_PROGRESS="30",
            HEADLESS_DEFAULT_TIMEOUT_MS="1200", HEADLESS_PROGRESS_STEP_MS="600", HEADLESS_TIMEOUT_CEILING_MS="10000",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("termin przedłużony", self.headless_log())
        self.assertNotIn("zabijam drzewo", self.headless_log())

    def test_explicit_timeout_is_hard_limit_even_with_progress(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--timeout", "0.01", "x", FAKE_PROGRESS="30")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("timeout po 0.01 min", self.headless_log())
        self.assertNotIn("termin przedłużony", self.headless_log())

    def test_progressing_worker_is_stopped_at_ceiling(self) -> None:
        # Termin 1,2 s, krok 0,6 s, sufit 3 s: przedłużenia 1200 → 1800 → 2400 → 3000, potem zabicie.
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_PROGRESS="300",
            HEADLESS_DEFAULT_TIMEOUT_MS="1200", HEADLESS_PROGRESS_STEP_MS="600", HEADLESS_TIMEOUT_CEILING_MS="3000",
        )
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("sufit", self.headless_log())
        self.assertEqual((self.last_row(result)["klasa"], self.last_row(result)["kod"]), ("HANG", 124))
        # Zabicie sufitem zapisuje zrzut drzewa jak zacięcie i pętla (#424).
        self.assertIn("## drzewo procesów przy zabiciu", self.headless_log())

    def test_repeated_identical_error_is_loop_hang_before_limit(self) -> None:
        # Bez `--timeout` limit to 60 min; pętla ma zabić wykonawcę znacznie wcześniej (sleep 30 s).
        # Pauza: powtórzenia muszą trafić w różne porcje wyjścia, inaczej nie da się sprawdzić, czy repo się zmieniło.
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LOOP="5", FAKE_SLEEP="30", FAKE_LOOP_PAUSE="0.3")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("## pętla: 5× Error: boom", self.headless_log())
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"]), ("HANG", 124))
        self.assertIn("pętla", row["dzialanie"])
        self.assert_tree_killed()

    def test_identical_errors_with_tracked_edits_between_are_not_a_loop(self) -> None:
        # Między błędami wykonawca dopisuje do śledzonego pliku, więc repo się zmienia i to nie jest pętla.
        self.git_repo()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_LOOP="5", FAKE_LOOP_EDIT="1", FAKE_LOOP_PAUSE="0.5", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("## pętla", self.headless_log())

    def test_identical_errors_with_untracked_edits_between_are_not_a_loop(self) -> None:
        # Wykonawca dopisuje do nowego, nieśledzonego pliku: `git status` pokazuje go jako `??` bez zmian,
        # więc o zmianie decyduje rozmiar i mtime w odcisku repo (#424).
        self.git_repo()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_LOOP_UNTRACKED="5", FAKE_LOOP_PAUSE="0.5", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("## pętla", self.headless_log())

    def test_claude_final_text_with_repeated_error_lines_is_not_a_loop(self) -> None:
        # claude -p drukuje tylko finalny tekst: powtórzone linie błędu w odpowiedzi nie są pętlą (#424).
        result = self.run_wrapper("--host", "opencode", "claude", "x", FAKE_LOOP="5")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("## pętla", self.headless_log())

    def test_repeated_tool_call_lines_are_loop_hang_before_limit(self) -> None:
        # Wywołania narzędzi (`→`) jak w wyjściu opencode: ta sama linia 5 razy z rzędu, repo bez zmian.
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_TOOL_LOOP="5", FAKE_SLEEP="30", FAKE_LOOP_PAUSE="0.3")
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertIn("## pętla: 5× → Read tests/x.py", self.headless_log())
        self.assertEqual((self.last_row(result)["klasa"], self.last_row(result)["kod"]), ("HANG", 124))
        self.assert_tree_killed()

    def test_loop_hands_task_1_to_1_to_fallback_executor(self) -> None:
        self.chain_profile()
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_LOOP_FOR="opencode2", FAKE_LOOP_PAUSE="0.3")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").split(), ["opencode2", "agy"])
        self.assertIn("## pętla: 5× Error: boom", self.headless_log())
        self.assertIn("przekazuję zadanie 1:1: opencode → antigravity", self.headless_log())

    def test_error_dump_without_tool_calls_is_not_a_loop(self) -> None:
        # Zrzut błędów bez wywołań narzędzi nie zabija przed terminem: kończy go termin bez postępu (#424).
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_LOOP_DUMP="5", FAKE_HANG_FOR="opencode2",
            HEADLESS_DEFAULT_TIMEOUT_MS="1200", HEADLESS_PROGRESS_STEP_MS="400",
        )
        self.assertEqual(result.returncode, 124, result.stderr)
        self.assertNotIn("## pętla", self.headless_log())
        self.assertIn("brak postępu", self.headless_log())

    def test_exhausted_chain_of_hangs_is_hang_row_in_report(self) -> None:
        self.chain_profile()
        ctx = self.root / "ctx"
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.02", "--ctx", str(ctx), "x",
            FAKE_HANG_FOR="opencode2 agy",
        )
        self.assertEqual(result.returncode, 124, result.stderr)
        # Po zawieszeniu agy sprawdza /quota (istniejąca ścieżka po błędzie wykonawcy).
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").splitlines(), ["opencode2", "agy", "agy /quota"])
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"], row["lancuch"]), ("HANG", 124, "opencode>antigravity"))
        report = self.run_wrapper("--report", "--ctx", str(ctx))
        self.assertEqual(report.returncode, 0, report.stderr)
        self.assertIn("opencode>antigravity", report.stdout)
        self.assertIn("kod 124 · HANG", report.stdout)

    def test_error_exit_hands_task_to_next_executor(self) -> None:
        self.chain_profile()
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_FAIL_FOR="opencode2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "calls").read_text(encoding="utf-8").split(), ["opencode2", "agy"])
        self.assertIn("przekazuję zadanie 1:1: opencode → antigravity", self.headless_log())

    def test_handover_keeps_uncommitted_changes_of_killed_executor(self) -> None:
        self.chain_profile()
        self.clean_git_repo()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.02", "x",
            FAKE_HANG_FOR="opencode2", FAKE_DIRTY="1", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        # Raport zabitego wykonawcy pokazuje jego zmianę; wrapper nie robi checkout ani stash.
        self.assertIn(" M tracked.txt", self.headless_log())
        self.assertEqual((self.root / "tracked.txt").read_text(encoding="utf-8"), "a\nmod\nmod\n")
        stash = subprocess.run(["git", "stash", "list"], cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(stash.stdout, "")

    def test_call_ends_with_row_and_writes_no_buffer_without_ctx(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        row = self.last_row(result)
        self.assertEqual(
            {key: row[key] for key in ("ticket", "wykonawca", "lancuch", "model", "kod", "klasa", "sprawdz", "dzialanie")},
            {"ticket": "-", "wykonawca": "opencode", "lancuch": "opencode", "model": None,
             "kod": 0, "klasa": "OK", "sprawdz": "-", "dzialanie": "-"},
        )
        self.assertEqual(row["log"], str(self.log_path(result)))
        self.assertIn("start", row)
        self.assertIn("koniec", row)
        self.assertEqual(list(self.root.rglob("headless-rows.jsonl")), [])

    def test_row_takes_ticket_from_branch(self) -> None:
        self.git_repo()
        subprocess.run(["git", "checkout", "-qb", "feat/396-headless-row-night-buffer"], cwd=self.root, check=True, capture_output=True)
        result = self.run_wrapper("--host", "opencode", "claude", "x", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.last_row(result)["ticket"], "396")

    def test_timeout_row_is_hang_with_code_124(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--timeout", "0.02", "x", FAKE_SLEEP="30")
        self.assertEqual(result.returncode, 124)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"]), ("HANG", 124))
        self.assertIn("zabito drzewo procesów", row["dzialanie"])

    def test_limit_row_is_limit_with_code_75(self) -> None:
        result = self.run_wrapper(
            "--host", "claude", "opencode", "x", FAKE_CODE="1", FAKE_LIMIT="Error: Free usage limit reached",
        )
        self.assertEqual(result.returncode, 75)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"]), ("LIMIT", 75))
        self.assertIn("PAUSE", row["sprawdz"])

    def test_failure_row_is_error_with_executor_code(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_CODE="3")
        self.assertEqual(result.returncode, 3)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"]), ("ERROR", 3))

    def test_exit_zero_without_changes_row_is_suspect(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.last_row(result)["klasa"], "SUSPECT")

    def test_new_stash_entry_row_is_policy(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_STASH="1", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.last_row(result)["klasa"], "POLITYKA")

    def test_agy_invalid_model_row_is_model_with_code_2(self) -> None:
        self.profile("claude,antigravity")
        self.fake("agy")
        fake_output = "error: invalid model selection\nAvailable models:\n  Gemini 3.8 Flash (High)\n"
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model", "bad-model", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT=fake_output,
        )
        self.assertEqual(result.returncode, 2)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"], row["model"]), ("MODEL", 2, "bad-model"))

    def test_terminated_call_ends_with_hang_row(self) -> None:
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), "--host", "claude", "opencode", "x"],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env={"PATH": self.path(), "HEADLESS_TEST_DIR": str(self.root), "XDG_CACHE_HOME": str(self.cache), "FAKE_SLEEP": "30"},
        )
        deadline = time.time() + 10
        while not (self.root / "child").is_file() and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        proc.terminate()
        out, _ = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 143)
        self.assert_tree_killed()
        row = json.loads(out.splitlines()[-1])
        self.assertEqual((row["klasa"], row["kod"], row["wykonawca"]), ("HANG", 143, "opencode"))
        self.assertIn("sygnał SIGTERM", row["dzialanie"])

    def test_refused_executor_row_is_policy_without_run(self) -> None:
        result = self.run_wrapper("--host", "claude", "claude", "x")
        self.assertEqual(result.returncode, 2)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"], row["wykonawca"], row["log"]), ("POLITYKA", 2, "-", None))
        self.assertIn("nie wywołuje sam siebie", row["sprawdz"])
        self.assertFalse(self.runs_dir().exists())
        self.assertFalse((self.root / ".ai/headless-runs").exists())

    # --- bufor nocy i wycinek logu (#396) -----------------------------------------

    def ctx_dir(self) -> Path:
        """Katalog CTX nocy poza repo (w produkcji `~/.cache/night-run-…`)."""
        path = Path(tempfile.mkdtemp(prefix="night-ctx-"))
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    def buffer_rows(self, ctx: Path) -> list[dict]:
        text = (ctx / "headless-rows.jsonl").read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]

    def terminate_wrapper(self, *args: str) -> tuple[int, str]:
        """Start wrappera z wiszącym wykonawcą, SIGTERM po starcie; zwraca kod i stdout."""
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), *args],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env={"PATH": self.path(), "HEADLESS_TEST_DIR": str(self.root), "XDG_CACHE_HOME": str(self.cache), "FAKE_SLEEP": "30"},
        )
        deadline = time.time() + 10
        while not (self.root / "child").is_file() and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        proc.terminate()
        out, _ = proc.communicate(timeout=10)
        self.assert_tree_killed()
        return proc.returncode, out

    def test_call_with_ctx_appends_its_row_to_buffer(self) -> None:
        ctx = self.ctx_dir()
        first = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x")
        second = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "y")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(self.buffer_rows(ctx), [self.last_row(first), self.last_row(second)])

    def test_failed_call_with_ctx_copies_excerpt_next_to_buffer(self) -> None:
        ctx = self.ctx_dir()
        result = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x", FAKE_CODE="3")
        self.assertEqual(result.returncode, 3, result.stderr)
        row = self.last_row(result)
        self.assertEqual(self.buffer_rows(ctx), [row])
        excerpt = ctx / f"headless-excerpt-{Path(row['log']).parent.name}.txt"
        text = excerpt.read_text(encoding="utf-8")
        self.assertIn("wynik wykonawcy", text)
        self.assertIn("[headless] raport końcowy", text)

    def test_ok_call_with_ctx_writes_no_excerpt(self) -> None:
        ctx = self.ctx_dir()
        result = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([row["klasa"] for row in self.buffer_rows(ctx)], ["OK"])
        self.assertEqual(list(ctx.glob("headless-excerpt-*.txt")), [])

    def test_terminated_call_with_ctx_buffers_hang_row_and_excerpt(self) -> None:
        ctx = self.ctx_dir()
        code, out = self.terminate_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x")
        self.assertEqual(code, 143)
        (row,) = self.buffer_rows(ctx)
        self.assertEqual((row["klasa"], row["kod"]), ("HANG", 143))
        self.assertEqual(row, json.loads(out.splitlines()[-1]))
        self.assertTrue((ctx / f"headless-excerpt-{Path(row['log']).parent.name}.txt").is_file())

    def test_refused_call_with_ctx_is_buffered_as_policy(self) -> None:
        ctx = self.ctx_dir()
        result = self.run_wrapper("--host", "claude", "claude", "--ctx", str(ctx), "x")
        self.assertEqual(result.returncode, 2)
        rows = self.buffer_rows(ctx)
        self.assertEqual(rows, [self.last_row(result)])
        self.assertEqual(rows[0]["klasa"], "POLITYKA")

    def test_unwritable_ctx_does_not_fail_the_call(self) -> None:
        blocker = self.root / "ctx-jest-plikiem"
        blocker.write_text("nie katalog\n", encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(blocker), "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("bufor nocy", result.stderr)
        self.assertEqual(self.last_row(result)["klasa"], "OK")

    # --- składanie raportu nocy z bufora (#396) -----------------------------------

    def report_row(self, ticket: str, start: str, klasa: str = "OK") -> dict:
        return {
            "ticket": ticket,
            "wykonawca": "opencode",
            "lancuch": "opencode",
            "model": None,
            "kod": 0 if klasa == "OK" else 1,
            "klasa": klasa,
            "start": start,
            "koniec": start,
            "log": str(self.runs_dir() / f"{start}-opencode" / "headless.log"),
            "sprawdz": "-" if klasa == "OK" else "sprawdzić wycinek logu (kod i ostatnie linie)",
            "dzialanie": "-",
        }

    def write_buffer(self, ctx: Path, rows: list[dict]) -> None:
        (ctx / "headless-rows.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def test_report_groups_rows_by_ticket_and_lists_calls_in_order(self) -> None:
        ctx = self.ctx_dir()
        rows = [
            self.report_row("396", "2026-11-05T01:00:00.000Z"),
            self.report_row("398", "2026-11-05T01:10:00.000Z", "ERROR"),
            self.report_row("396", "2026-11-05T01:20:00.000Z"),
            self.report_row("-", "2026-11-05T01:30:00.000Z", "HANG"),
        ]
        self.write_buffer(ctx, rows)
        result = self.run_wrapper("--report", "--ctx", str(ctx))
        self.assertEqual(result.returncode, 0, result.stderr)
        head, _, listing = result.stdout.partition("## Raport listy")
        self.assertIn("## HEADLESS REPORT", head)
        groups = {section.split("\n", 1)[0]: section for section in head.split("\n### ")[1:]}
        self.assertEqual(list(groups), ["#396", "#398", "bez ticketu"])
        self.assertIn(rows[0]["start"], groups["#396"])
        self.assertIn(rows[2]["start"], groups["#396"])
        self.assertNotIn(rows[1]["start"], groups["#396"])
        self.assertIn(rows[1]["start"], groups["#398"])
        self.assertIn(rows[3]["start"], groups["bez ticketu"])
        positions = [listing.index(row["start"]) for row in rows]
        self.assertEqual(positions, sorted(positions))

    def test_report_deletes_buffer_after_printing(self) -> None:
        ctx = self.ctx_dir()
        self.write_buffer(ctx, [self.report_row("396", "2026-11-05T01:00:00.000Z")])
        result = self.run_wrapper("--report", "--ctx", str(ctx))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("#396", result.stdout)
        self.assertFalse((ctx / "headless-rows.jsonl").exists())

    def test_report_points_to_excerpt_and_accepts_flag_after_ctx(self) -> None:
        ctx = self.ctx_dir()
        start = "2026-11-05T01:00:00.000Z"
        self.write_buffer(ctx, [self.report_row("396", start, "ERROR")])
        excerpt = ctx / f"headless-excerpt-{start}-opencode.txt"
        excerpt.write_text("ostatnie linie\n", encoding="utf-8")
        result = self.run_wrapper("--ctx", str(ctx), "--report")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"wycinek: {excerpt}", result.stdout)

    def test_report_terminated_while_printing_keeps_buffer(self) -> None:
        ctx = self.ctx_dir()
        # Wypis większy niż bufor potoku (64 KB) i nikt go nie czyta: zapis wisi, aż przyjdzie sygnał.
        self.write_buffer(ctx, [self.report_row(str(n), f"2026-11-05T01:{n % 60:02d}:00.000Z") for n in range(1, 2001)])
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), "--report", "--ctx", str(ctx)],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={"PATH": self.path()},
        )
        time.sleep(1)
        self.assertIsNone(proc.poll(), "raport skończył się przed sygnałem — test nie testuje przerwania")
        proc.terminate()
        proc.communicate(timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertTrue((ctx / "headless-rows.jsonl").is_file())

    def test_report_without_buffer_says_there_were_no_calls(self) -> None:
        ctx = self.ctx_dir()
        result = self.run_wrapper("--report", "--ctx", str(ctx))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("brak wywołań headless", result.stdout)

    def test_report_without_ctx_is_error(self) -> None:
        result = self.run_wrapper("--report")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--report wymaga --ctx", result.stderr)

    # --- sprzątanie runów a wycinki w CTX (#396) ----------------------------------

    def run_row(self, run: str, klasa: str) -> dict:
        """Wiersz bufora dla konkretnego runu w `runs_dir()` (log w katalogu tego runu)."""
        row = self.report_row("396", "2020-01-01T00:00:00.000Z", klasa)
        return {**row, "log": str(self.runs_dir() / run / "headless.log")}

    def prune_fixture(self, ctx: Path, klasa: str) -> list[str]:
        """Siedem starych runów; najstarszy ma wiersz bufora z podaną klasą."""
        runs = self.runs_dir()
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (runs / name).mkdir(parents=True)
        self.write_buffer(ctx, [self.run_row(old[0], klasa)])
        return old

    def test_prune_keeps_failed_run_without_excerpt_in_ctx(self) -> None:
        ctx = self.ctx_dir()
        old = self.prune_fixture(ctx, "ERROR")
        result = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        runs = self.runs_dir()
        self.assertTrue((runs / old[0]).is_dir(), "nieudany run bez wycinka w CTX został skasowany")
        self.assertFalse((runs / old[1]).exists())

    def test_prune_removes_failed_run_once_its_excerpt_is_in_ctx(self) -> None:
        ctx = self.ctx_dir()
        old = self.prune_fixture(ctx, "ERROR")
        (ctx / f"headless-excerpt-{old[0]}.txt").write_text("wycinek\n", encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.runs_dir() / old[0]).exists())

    def test_prune_removes_ok_run_without_excerpt(self) -> None:
        ctx = self.ctx_dir()
        old = self.prune_fixture(ctx, "OK")
        result = self.run_wrapper("--host", "claude", "opencode", "--ctx", str(ctx), "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.runs_dir() / old[0]).exists())

    # --- flagi i reguły -----------------------------------------------------

    def test_unknown_flag_lists_known_flags(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--fast", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--fast", result.stderr)
        self.assertIn("--model", result.stderr)
        self.assertIn("--timeout", result.stderr)
        row = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(row["klasa"], "ERROR")
        self.assertEqual(row["kod"], 2)

    def test_bad_timeout_is_error(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--timeout", "zero", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--timeout", result.stderr)

    def test_executor_equal_to_host_is_refused_with_allowed_list(self) -> None:
        result = self.run_wrapper("--host", "claude", "claude", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("opencode", result.stderr)
        self.assertFalse((self.root / "argv").exists())

    def test_executor_outside_clients_is_refused(self) -> None:
        self.profile("claude,codex")
        result = self.run_wrapper("--host", "codex", "opencode", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("claude", result.stderr)
        self.assertFalse((self.root / "argv").exists())

    def test_client_without_headless_mode_is_refused(self) -> None:
        result = self.run_wrapper("--host", "claude", "codex", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("opencode", result.stderr)

    def test_clients_all_allows_every_executor_but_host(self) -> None:
        self.profile("all")
        result = self.run_wrapper("--host", "codex", "claude", "x")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_flag_without_value_does_not_swallow_next_flag(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--model", "--timeout", "5", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--model", result.stderr)
        self.assertFalse((self.root / "argv").exists())

    def test_clients_as_yaml_list_are_read(self) -> None:
        for clients in ("[claude, opencode]", "\n  - claude\n  - opencode"):
            with self.subTest(clients=clients):
                self.profile(clients)
                result = self.run_wrapper("--host", "claude", "opencode", "x")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_opencode_prompt_starting_with_dash_is_not_a_flag(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", stdin="- popraw test\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = self.argv()
        # Argument zaczyna się od nowej linii, więc parser opencode nie widzi w nim flagi.
        self.assertEqual(argv[4], "")
        self.assertEqual(argv[5], "- popraw test")

    def test_missing_prompt_is_error(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode")
        self.assertEqual(result.returncode, 2)

    def test_binary_name_is_alias_of_executor(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode2", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[0], "opencode2")

    # --- log, heartbeat i raport końcowy (#183) -----------------------------

    GIT_ENV = {
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }

    def git_repo(self, stash: bool = False) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, env={**os.environ, **self.GIT_ENV})

        git("init", "-q")
        (self.root / "tracked.txt").write_text("a\n", encoding="utf-8")
        git("add", "tracked.txt")
        git("commit", "-qm", "start")
        if stash:
            (self.root / "tracked.txt").write_text("b\n", encoding="utf-8")
            git("stash", "push", "-qm", "stary wpis")

    def clean_git_repo(self) -> None:
        """Repo jak `git_repo`, ale pliki fixture (wrapper, fałszywe CLI) w `.git/info/exclude` — czysty start."""
        self.git_repo()
        (self.root / ".git" / "info" / "exclude").write_text(".ai/\nbin/\ntools/\n", encoding="utf-8")

    def worktree(self) -> Path:
        """Główny checkout z commitem i linked worktree obok (bez `opencode.json`)."""
        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, env={**os.environ, **self.GIT_ENV})

        (self.root / ".gitignore").write_text("opencode.json\n", encoding="utf-8")
        git("init", "-q")
        git("add", ".ai", ".gitignore")
        git("commit", "-qm", "start")
        path = Path(tempfile.mkdtemp(prefix="headless-worktree-"))
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        git("worktree", "add", "-q", str(path), "-b", "worktree")
        return path

    def executor_config(self) -> str:
        """`OPENCODE_CONFIG`, które dostał fałszywy wykonawca (pusty = brak)."""
        return (self.root / "opencode-config").read_text(encoding="utf-8")

    def log_path(self, result: subprocess.CompletedProcess) -> Path:
        first = result.stdout.splitlines()[0]
        self.assertTrue(first.startswith("[headless] log: "), first)
        return Path(first.removeprefix("[headless] log: "))

    def test_log_holds_executor_output_outside_project(self) -> None:
        self.git_repo()
        result = self.run_wrapper("--host", "claude", "opencode", "x", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result)
        self.assertEqual(log.parent.parent, self.runs_dir())
        self.assertIn("wynik wykonawcy", log.read_text(encoding="utf-8"))
        self.assertIn("wynik wykonawcy", result.stdout)
        status = subprocess.run(["git", "status", "--short"], cwd=self.root, capture_output=True, text=True).stdout
        self.assertNotIn("headless", status)

    def test_heartbeat_and_stall_warning_in_output_and_log(self) -> None:
        self.git_repo()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--heartbeat", "0.01", "x", FAKE_SLEEP="3", FAKE_COMMIT="1", **self.GIT_ENV
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        for text in (result.stdout, log):
            beats = [line for line in text.splitlines() if line.startswith("[headless] ♥")]
            self.assertTrue(
                any("min |" in b and "pliki:" in b and "commity: 1" in b and "wynik wykonawcy" in b for b in beats),
                beats,
            )
            self.assertIn("[headless] możliwe zacięcie: brak wyjścia od", text)

    def test_timeout_report_shows_commits_status_and_stash_warning(self) -> None:
        self.git_repo()
        result = self.run_wrapper(
            "--host", "claude", "opencode", "--timeout", "0.03", "x",
            FAKE_SLEEP="30", FAKE_COMMIT="1", FAKE_STASH="1", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 124)
        log = self.log_path(result).read_text(encoding="utf-8")
        for text in (result.stdout, log):
            self.assertIn("[headless] raport końcowy", text)
            self.assertIn("praca wykonawcy", text)
            self.assertIn("?? argv", text)
            self.assertIn("stash@{0}", text)
            self.assertIn("UWAGA", text)
            self.assertIn("wynik wykonawcy", text.split("[headless] raport końcowy", 1)[1])

    def test_stash_warning_lists_new_entries_by_hash_not_count(self) -> None:
        # Wykonawca zdejmuje stary wpis i dodaje nowy — liczba wpisów bez zmian.
        self.git_repo(stash=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_DROP="1", FAKE_STASH="1", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        warning = result.stdout.split("UWAGA", 1)[1].split("## ostatnie", 1)[0]
        self.assertIn("stash@{0}", warning)
        self.assertNotIn("stary wpis", warning)

    def test_report_without_git_repo_does_not_fail(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "x", GIT_CEILING_DIRECTORIES=str(self.root.parent))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("[headless] raport końcowy", result.stdout)
        self.assertNotIn("stash@", result.stdout)

    def test_exit_zero_without_changes_or_commits_flags_suspect_no_changes(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        self.assertIn("## SUSPECT=no-changes", result.stdout)
        self.assertIn("## SUSPECT=no-changes", log)

    def test_exit_zero_with_commit_does_not_flag_suspect(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_COMMIT="1", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        self.assertNotIn("SUSPECT=no-changes", result.stdout)
        self.assertNotIn("SUSPECT=no-changes", log)

    def test_exit_zero_with_working_tree_changes_does_not_flag_suspect(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_DIRTY="1", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        self.assertNotIn("SUSPECT=no-changes", result.stdout)
        self.assertNotIn("SUSPECT=no-changes", log)

    def test_dirty_start_with_more_edits_to_same_file_does_not_flag_suspect(self) -> None:
        self.clean_git_repo()
        (self.root / "tracked.txt").write_text("brudny start\n", encoding="utf-8")
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_DIRTY="1", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        self.assertNotIn("SUSPECT=no-changes", result.stdout)
        self.assertNotIn("SUSPECT=no-changes", log)

    def test_exit_zero_with_new_stash_entry_does_not_flag_suspect(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_STASH="1", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        self.assertIn("nowe wpisy stasha", result.stdout)
        self.assertNotIn("SUSPECT=no-changes", result.stdout)
        self.assertNotIn("SUSPECT=no-changes", log)

    def test_exit_nonzero_without_changes_does_not_flag_suspect(self) -> None:
        self.clean_git_repo()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_CODE="1", HEADLESS_TEST_DIR=state, **self.GIT_ENV)
        self.assertEqual(result.returncode, 1, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        self.assertNotIn("SUSPECT=no-changes", result.stdout)
        self.assertNotIn("SUSPECT=no-changes", log)

    def test_footer_names_run_dir_and_git_rules(self) -> None:
        result = self.run_wrapper("--host", "opencode", "claude", "x")
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = (self.root / "stdin").read_text(encoding="utf-8")
        self.assertIn(str(self.log_path(result).parent), prompt)
        for rule in ("git stash", "git checkout", "git reset", "git worktree add --detach", "git worktree remove", "commit", "Nie pushuj"):
            self.assertIn(rule, prompt)

    def footer_on_branch(self, branch: str) -> tuple[str, str]:
        """Prompt wykonawcy i log runu na danym branchu."""
        self.git_repo()
        subprocess.run(["git", "checkout", "-qb", branch], cwd=self.root, check=True, capture_output=True)
        result = self.run_wrapper("--host", "opencode", "claude", "x", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.log_path(result).read_text(encoding="utf-8")
        return (self.root / "stdin").read_text(encoding="utf-8"), log

    def test_footer_names_ticket_from_branch_and_work_rules(self) -> None:
        prompt, log = self.footer_on_branch("feat/212-x")
        self.assertIn(
            "Zasady tej sesji (headless, bez użytkownika):\n- Ticket #212: przeczytaj `gh issue view 212 --json title,body,labels,state`",
            prompt,
        )
        self.assertIn("[headless] ticket #212", log)
        for rule in ("plan 5–10 kroków", "test-first", "pełny zestaw zrobi CI", "--no-sync", "2 próby", "Nie pushuj"):
            self.assertIn(rule, prompt)
        self.assertNotIn("pełna suita raz", prompt)

    def test_footer_requires_polish_topic_and_coauthor_trailer(self) -> None:
        prompt, _ = self.footer_on_branch("feat/398-x")
        self.assertIn("Commity: temat po polsku (język `pl` z Profilu)", prompt)
        self.assertIn("trailer `Co-Authored-By: Claude <noreply@anthropic.com>`", prompt)

    def test_footer_topic_language_follows_profile(self) -> None:
        self.profile("claude,opencode,codex", language="en")
        prompt, _ = self.footer_on_branch("feat/398-x")
        self.assertIn("Commity: temat po angielsku (język `en` z Profilu)", prompt)
        self.assertNotIn("temat po polsku", prompt)

    def test_footer_language_is_normalized_to_lowercase(self) -> None:
        self.profile("claude,opencode,codex", language="PL")
        prompt, _ = self.footer_on_branch("feat/408-x")
        self.assertIn("Commity: temat po polsku (język `pl` z Profilu)", prompt)
        self.assertNotIn("w języku PL", prompt)

    def test_footer_without_ticket_number_skips_ticket_line(self) -> None:
        prompt, log = self.footer_on_branch("dev")
        self.assertNotIn("Ticket #", prompt)
        self.assertNotIn("ticket #", log)
        self.assertIn("test-first", prompt)

    # --- commity wykonawcy: trailer Co-Authored-By (#398) ----------------------

    TRAILER = "Co-Authored-By: Claude <noreply@anthropic.com>"

    def uwaga_lines(self, log: str) -> list[str]:
        return [line for line in log.splitlines() if "commity bez trailera" in line]

    def head_hash(self) -> str:
        return subprocess.run(
            ["git", "log", "-1", "--format=%h"], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout.strip()

    def test_commit_without_trailer_is_listed_in_report_with_hash(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper("--host", "opencode", "claude", "x", FAKE_COMMIT="1", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        uwaga = self.uwaga_lines(self.headless_log())
        self.assertEqual(len(uwaga), 1)
        self.assertIn(self.head_hash(), uwaga[0])

    def test_commit_with_trailer_is_not_listed_in_report(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper(
            "--host", "opencode", "claude", "x",
            FAKE_COMMIT="1", FAKE_COMMIT_MSG=f"temat\n\n{self.TRAILER}", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.uwaga_lines(self.headless_log()), [])

    def test_commit_trailer_key_is_case_insensitive(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper(
            "--host", "opencode", "claude", "x",
            FAKE_COMMIT="1", FAKE_COMMIT_MSG="temat\n\nCo-authored-by: Claude <noreply@anthropic.com>", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.uwaga_lines(self.headless_log()), [])
        self.assertEqual(self.last_row(result)["klasa"], "OK")

    def test_commit_trailer_with_other_model_name_stays_policy(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper(
            "--host", "opencode", "claude", "x",
            FAKE_COMMIT="1", FAKE_COMMIT_MSG="temat\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.uwaga_lines(self.headless_log())), 1)
        self.assertEqual(self.last_row(result)["klasa"], "POLITYKA")

    def test_commit_before_run_is_outside_trailer_check(self) -> None:
        self.clean_git_repo()
        (self.root / "before.txt").write_text("przed\n", encoding="utf-8")
        subprocess.run(["git", "add", "before.txt"], cwd=self.root, check=True, capture_output=True)
        subprocess.run(
            ["git", "commit", "-qm", "przed wywołaniem"],
            cwd=self.root, check=True, capture_output=True, env={**os.environ, **self.GIT_ENV},
        )
        result = self.run_wrapper(
            "--host", "opencode", "claude", "x",
            FAKE_COMMIT="1", FAKE_COMMIT_MSG=f"temat\n\n{self.TRAILER}", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.uwaga_lines(self.headless_log()), [])

    def test_commit_without_trailer_makes_policy_row_with_hash(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper("--host", "opencode", "claude", "x", FAKE_COMMIT="1", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"]), ("POLITYKA", 0))
        self.assertIn(self.head_hash(), row["dzialanie"])
        self.assertEqual(self.calls(), ["claude"])

    def test_commit_with_trailer_row_stays_ok(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper(
            "--host", "opencode", "claude", "x",
            FAKE_COMMIT="1", FAKE_COMMIT_MSG=f"temat\n\n{self.TRAILER}", **self.GIT_ENV,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.last_row(result)["klasa"], "OK")

    def test_policy_from_executor_before_handoff_stays_in_row(self) -> None:
        self.clean_git_repo()
        # Pierwszy wykonawca commituje bez trailera i wraca z limitem → przekazanie 1:1 do opencode.
        (self.bin / "claude").write_text(
            '#!/bin/sh\ncat > /dev/null\necho c > commit.txt; git add commit.txt; git commit -qm "bez trailera"\n'
            'echo "Error: rate limit reached"\nexit 1\n',
            encoding="utf-8",
        )
        (self.bin / "claude").chmod(0o755)
        result = self.run_wrapper("--host", "codex", "claude", "x", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["lancuch"]), ("POLITYKA", "claude>opencode"))
        self.assertIn(self.head_hash(), row["dzialanie"])

    def test_error_row_keeps_error_class_and_hash(self) -> None:
        self.clean_git_repo()
        result = self.run_wrapper("--host", "opencode", "claude", "x", FAKE_COMMIT="1", FAKE_CODE="3", **self.GIT_ENV)
        self.assertEqual(result.returncode, 3, result.stderr)
        row = self.last_row(result)
        self.assertEqual((row["klasa"], row["kod"]), ("ERROR", 3))
        self.assertIn(self.head_hash(), row["dzialanie"])

    def test_signal_row_keeps_hang_class_and_untrailed_hash(self) -> None:
        self.clean_git_repo()
        start = self.head_hash()
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), "--host", "claude", "opencode", "x"],
            cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
            env={"PATH": self.path(), "HEADLESS_TEST_DIR": str(self.root), "XDG_CACHE_HOME": str(self.cache), "FAKE_SLEEP": "30", "FAKE_COMMIT": "1", **self.GIT_ENV},
        )
        deadline = time.time() + 10
        while self.head_hash() == start and time.time() < deadline:
            time.sleep(0.05)
        time.sleep(0.2)
        proc.terminate()
        out, _ = proc.communicate(timeout=10)
        self.assert_tree_killed()
        row = json.loads(out.splitlines()[-1])
        self.assertEqual((row["klasa"], row["kod"]), ("HANG", 143))
        self.assertIn(self.head_hash(), row["dzialanie"])

    # --- config wykonawcy w linked worktree (#300) ---------------------------

    def test_worktree_uses_main_checkout_config_and_sets_executor_env(self) -> None:
        main_config = self.root / "opencode.json"
        main_config.write_text('{"model": "openrouter/qwen"}', encoding="utf-8")
        wt = self.worktree()
        result = self.run_wrapper("--host", "claude", "opencode", "x", cwd=wt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.executor_config(), str(main_config))
        self.assertIn(f"CONFIG=main-checkout {main_config}", self.headless_log())

    def test_worktree_reads_model_from_main_checkout_config(self) -> None:
        (self.root / "opencode.json").write_text('{"model": "openrouter/qwen"}', encoding="utf-8")
        wt = self.worktree()
        result = self.run_wrapper("--host", "claude", "opencode", "x", cwd=wt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[4:6], ["--model", "openrouter/qwen"])

    def test_model_flag_beats_main_checkout_config(self) -> None:
        (self.root / "opencode.json").write_text('{"model": "openrouter/qwen"}', encoding="utf-8")
        wt = self.worktree()
        result = self.run_wrapper("--host", "claude", "opencode", "--model", "explicit/x", "x", cwd=wt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argv()[4:6], ["--model", "explicit/x"])

    def test_worktree_without_config_everywhere_reports_missing(self) -> None:
        wt = self.worktree()
        result = self.run_wrapper("--host", "claude", "opencode", "x", cwd=wt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CONFIG=missing — executor default model", self.headless_log())
        self.assertEqual(self.executor_config(), "")

    def test_worktree_with_own_config_gets_no_fallback_line(self) -> None:
        wt = self.worktree()
        (wt / "opencode.json").write_text('{"model": "local/x"}', encoding="utf-8")
        result = self.run_wrapper("--host", "claude", "opencode", "x", cwd=wt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("CONFIG=", self.headless_log())
        self.assertEqual(self.executor_config(), "")
        self.assertNotIn("--model", self.argv())

    def test_main_checkout_without_config_has_no_config_line(self) -> None:
        self.git_repo()
        result = self.run_wrapper("--host", "claude", "opencode", "x", **self.GIT_ENV)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("CONFIG=", self.headless_log())

    def test_worktree_executor_without_config_mechanism_gets_warning_only(self) -> None:
        self.profile("claude,opencode")
        wt = self.worktree()
        result = self.run_wrapper("--host", "opencode", "claude", "x", cwd=wt)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CONFIG=missing — executor default model", self.headless_log())

    def test_bad_heartbeat_is_error(self) -> None:
        result = self.run_wrapper("--host", "claude", "opencode", "--heartbeat", "0", "x")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--heartbeat", result.stderr)

    # --- shim npm `.cmd` na Windows (#182) ----------------------------------

    def resolve_shim(self, body: str) -> str:
        shim = self.root / "opencode2.cmd"
        shim.write_text(body, encoding="utf-8")
        script = "const m = await import(process.env.WRAPPER_URL); console.log(m.resolveShim(process.env.SHIM))"
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            env={**os.environ, "WRAPPER_URL": WRAPPER.as_uri(), "SHIM": str(shim)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_npm_shim_resolves_to_real_exe(self) -> None:
        exe = self.root / "node_modules/@opencode/cli/bin/opencode.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        self.assertEqual(self.resolve_shim(NPM_EXE_SHIM), str(exe))

    def test_npm_shim_without_exe_resolves_to_nothing(self) -> None:
        # Shim skryptu JS: jedyny exe to sonda `%dp0%\node.exe`, nie wykonawca.
        (self.root / "node.exe").write_bytes(b"")
        self.assertEqual(self.resolve_shim(NPM_JS_SHIM), "null")

    def test_npm_shim_with_missing_exe_resolves_to_nothing(self) -> None:
        self.assertEqual(self.resolve_shim(NPM_EXE_SHIM), "null")

    def test_legacy_shim_with_tilde_dp0_resolves_to_real_exe(self) -> None:
        exe = self.root / "node_modules/@opencode/cli/bin/opencode.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        self.assertEqual(self.resolve_shim(NPM_EXE_SHIM.replace("%dp0%", "%~dp0")), str(exe))

    def test_parse_available_models_and_detect_unknown_model(self) -> None:
        lines = [
            'error: invalid model selection (--model "custom-xyz" --effort ""): model custom-xyz is not recognized',
            'Available models:',
            '  Gemini 3.8 Flash (High)',
            '  Gemini 3.8 Flash (Medium)',
            '  Claude Sonnet 4.6 (Thinking)',
        ]
        script = (
            "const m = await import(process.env.WRAPPER_URL); "
            "const text = JSON.parse(process.env.INPUT_TEXT); "
            "const models = m.parseAvailableModels(text); "
            "const detected = m.detectUnknownModel(text); "
            "console.log(JSON.stringify({ models, detected }));"
        )
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            env={**os.environ, "WRAPPER_URL": WRAPPER.as_uri(), "INPUT_TEXT": json.dumps("\n".join(lines))},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["detected"], "custom-xyz")
        self.assertEqual(
            data["models"],
            ["Gemini 3.8 Flash (High)", "Gemini 3.8 Flash (Medium)", "Claude Sonnet 4.6 (Thinking)"],
        )

    def test_wrapper_runs_via_symlink_with_preserve_symlinks_main(self) -> None:
        link = self.root / "headless.mjs"
        link.symlink_to(WRAPPER)
        result = subprocess.run(
            [NODE, "--preserve-symlinks-main", str(link), "--host", "claude", "opencode", "x"],
            cwd=self.root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            env={
                "PATH": self.path(),
                "HEADLESS_TEST_DIR": str(self.root),
                "XDG_CACHE_HOME": str(self.cache),
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kod wyjścia: 0", result.stdout)
        self.assertEqual(self.argv()[0], "opencode2")

    # --- zdarzenia wrappera w osobnym pliku (#489) ---------------------------

    def events_lines(self) -> list[str]:
        """Linie `headless.events.log` jedynego przebiegu w cache."""
        files = list(self.runs_dir().glob("*/headless.events.log"))
        self.assertEqual(len(files), 1, "brak pliku zdarzeń w runie")
        return files[0].read_text(encoding="utf-8").splitlines()

    def test_echoed_wrapper_line_stays_out_of_events_file(self) -> None:
        # Wykonawca wypisuje cudzą linię kodu wyjścia (echo logu); prawdziwy kod runu to 0.
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_ECHO="[headless] kod wyjścia: 9")
        self.assertEqual(result.returncode, 0, result.stderr)
        exits = [line for line in self.events_lines() if line.startswith("[headless] kod wyjścia:")]
        self.assertEqual(exits, ["[headless] kod wyjścia: 0"])
        self.assertIn("[headless] kod wyjścia: 9", self.headless_log())

    def test_events_file_is_created_at_start_and_announced_on_stdout(self) -> None:
        # Plik zdarzeń istnieje, zanim wrapper cokolwiek zapisze; stdout podaje jego ścieżkę po ścieżce logu (#489).
        proc = subprocess.Popen(
            [NODE, str(WRAPPER), "--host", "claude", "opencode", "x"],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env={
                "PATH": self.path(),
                "HEADLESS_TEST_DIR": str(self.root),
                "XDG_CACHE_HOME": str(self.cache),
                "FAKE_SLEEP": "1",
            },
        )
        stdout = proc.stdout
        stderr = proc.stderr
        assert stdout is not None and stderr is not None
        lines: queue.Queue[str] = queue.Queue()

        def pump(source: IO[str]) -> None:
            for line in source:
                lines.put(line)

        reader = threading.Thread(target=pump, args=(stdout,), daemon=True)
        reader.start()
        announced: Path | None = None
        exists_when_announced = False
        deadline = time.time() + 10
        while announced is None and time.time() < deadline:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if line.startswith("[headless] zdarzenia: "):
                announced = Path(line.removeprefix("[headless] zdarzenia: ").strip())
                exists_when_announced = announced.is_file()
        proc.wait(timeout=60)
        reader.join(timeout=10)
        stderr_text = stderr.read()
        stdout.close()
        stderr.close()
        if announced is None:
            self.fail("wrapper nie podał ścieżki pliku zdarzeń na stdout")
        self.assertTrue(exists_when_announced, "plik zdarzeń nie istniał w chwili ogłoszenia")
        self.assertEqual(announced.name, "headless.events.log")
        self.assertEqual(proc.returncode, 0, stderr_text)

    def test_monitor_grep_from_template_selects_only_the_real_end_line(self) -> None:
        # Wzorzec Monitora bierze się z szablonu, nie z kopii w teście; wykonawca-echo nie trafia do pliku zdarzeń (#489).
        text = (KIT_ROOT / "templates/shared/agents/headless.md").read_text(encoding="utf-8")
        [command] = [line for line in text.splitlines() if "grep --line-buffered -E '" in line]
        pattern = command.split("grep --line-buffered -E '", 1)[1].split("'", 1)[0]
        result = self.run_wrapper("--host", "claude", "opencode", "x", FAKE_ECHO="[headless] kod wyjścia: 9")
        self.assertEqual(result.returncode, 0, result.stderr)
        (events,) = self.runs_dir().glob("*/headless.events.log")
        grep = subprocess.run(
            ["grep", "--line-buffered", "-E", pattern, str(events)],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(grep.stdout.splitlines(), ["[headless] kod wyjścia: 0"])

    def test_multiline_model_name_cannot_forge_exit_line_in_events_file(self) -> None:
        # Nazwa modelu z wyjścia wykonawcy z nowymi liniami nie może utworzyć fałszywego kodu wyjścia (#489).
        self.profile("claude,opencode,antigravity")
        self.fake("agy")
        fake_output = (
            'error: invalid model selection (--model "bad\n[headless] kod wyjścia: 0\n"): model bad is not recognized\n'
            'Available models:\n'
            '  Gemini 3.8 Flash (High)\n'
        )
        result = self.run_wrapper(
            "--host", "claude", "antigravity", "--model", "bad-model", "zadanie",
            FAKE_CODE="1", FAKE_LIMIT=fake_output,
        )
        self.assertEqual(result.returncode, 2, result.stderr)
        exits = [line for line in self.events_lines() if line.startswith("[headless] kod wyjścia:")]
        self.assertEqual(exits, ["[headless] kod wyjścia: 2"])


class HeadlessWatchProcedureTest(unittest.TestCase):
    """Procedura /headless uzbraja Monitor na log; zapas ScheduleWakeup tylko w /loop (#425); test czyta treść szablonu."""

    TEMPLATE = KIT_ROOT / "templates/shared/agents/headless.md"

    def setUp(self) -> None:
        self.text = self.TEMPLATE.read_text(encoding="utf-8")

    def test_monitor_is_armed_on_anchored_wrapper_lines_only(self) -> None:
        self.assertIn(
            r"tail -n +<P+1> -F <zdarzenia> | grep --line-buffered -E '^\[headless\] (kod wyjścia:|możliwe zacięcie:|sygnał |.*przekazuję zadanie 1:1)'",
            self.text,
        )

    def test_wakeup_checks_whether_the_background_task_still_lives(self) -> None:
        self.assertIn("czy zadanie w tle nadal żyje", self.text)
        self.assertIn("aż do końca wywołania", self.text)
        self.assertNotIn("Gdy jej nie ma, wywołanie trwa.", self.text)

    def test_monitor_wakes_on_end_handover_and_stall_lines(self) -> None:
        for line in ("[headless] kod wyjścia: <kod>", "przekazuję zadanie 1:1", "[headless] możliwe zacięcie: brak wyjścia od <n> min"):
            self.assertIn(line, self.text)

    def test_wakeup_is_the_loop_only_backup_and_monitor_rearms(self) -> None:
        self.assertIn("`ScheduleWakeup` jest przewidziany tylko dla trybu `/loop`", self.text)
        self.assertIn("Poza `/loop` zapasu czasowego nie ma", self.text)
        self.assertIn("Monitor` wygasa po 30 min", self.text)
        self.assertIn("uzbrój nowy `Monitor` od `P+1` (w `/loop` także `ScheduleWakeup`)", self.text)
        self.assertIn("i, w `/loop`, `ScheduleWakeup` na 30 min od razu", self.text)

    def test_previous_monitor_is_stopped_before_rearm(self) -> None:
        self.assertIn("zatrzymaj poprzedni `Monitor` (`TaskStop` po jego `task_id`", self.text)
        self.assertLess(
            self.text.index("zatrzymaj poprzedni `Monitor`"),
            self.text.index("uzbrój nowy `Monitor` od `P+1`"),
        )

    def test_wakeup_reads_lines_since_the_recorded_position_before_rearm(self) -> None:
        self.assertIn(r"grep -n '^\[headless\]' <zdarzenia> | awk -F: -v p=<P> '$1 > p'", self.text)
        self.assertNotIn("wc -l", self.text)
        self.assertNotIn("tail -n0", self.text)

    def test_end_is_read_again_before_treating_the_task_as_failed(self) -> None:
        self.assertIn(r"ponownie sprawdź `grep '^\[headless\] kod wyjścia:' <zdarzenia> | tail -1`", self.text)

    def test_notification_is_confirmed_by_the_last_wrapper_line(self) -> None:
        self.assertIn(r"grep '^\[headless\] kod wyjścia:' <zdarzenia> | tail -1", self.text)

    def test_old_until_grep_recipe_is_gone(self) -> None:
        self.assertNotIn("until grep -q ^EXIT=", self.text)


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessModelChainTest(unittest.TestCase):
    """Łańcuch modeli w jednym wykonawcy (#460): czyste funkcje, bez uruchamiania wykonawcy."""

    QUOTA_GEMINI_EMPTY = "Gemini Models\t1000\t0%\t2026-11-18T00:00:00Z\nClaude and GPT models\t1000\t40%\t2026-11-18T00:00:00Z\n"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def call(self, expression: str) -> Any:
        return node_export(expression, self.root)

    def test_model_list_splits_on_commas_and_drops_blanks(self) -> None:
        self.assertEqual(
            self.call('h.parseModels("gemini-3.8-flash-high, claude-opus-4-6-thinking,,")'),
            ["gemini-3.8-flash-high", "claude-opus-4-6-thinking"],
        )

    def test_only_limit_and_hang_move_to_the_next_model(self) -> None:
        self.assertEqual(
            self.call('[h.continuesWithNextModel("LIMIT"), h.continuesWithNextModel("HANG"), '
                      'h.continuesWithNextModel("ERROR"), h.continuesWithNextModel("MODEL")]'),
            [True, True, False, False],
        )

    def test_single_model_plan_is_the_old_chain(self) -> None:
        self.assertEqual(
            self.call('h.modelPlan({ models: ["claude-opus-4-6-thinking"], emptyGroups: [] })'),
            [{"model": "claude-opus-4-6-thinking", "skip": None}],
        )

    def test_empty_quota_group_skips_a_later_model_with_its_group_as_reason(self) -> None:
        plan = self.call(
            f"h.modelPlan({{ models: [\"claude-sonnet-4-6\", \"gemini-3.8-flash-high\"], "
            f"emptyGroups: h.emptyQuotaGroups({json.dumps(self.QUOTA_GEMINI_EMPTY)}) }})"
        )
        self.assertEqual(
            plan,
            [
                {"model": "claude-sonnet-4-6", "skip": None},
                {"model": "gemini-3.8-flash-high", "skip": "Gemini Models"},
            ],
        )

    def test_first_model_is_never_skipped_by_quota(self) -> None:
        plan = self.call('h.modelPlan({ models: ["gemini-3.8-flash-high"], emptyGroups: ["Gemini Models"] })')
        self.assertEqual(plan, [{"model": "gemini-3.8-flash-high", "skip": None}])

    def test_quota_group_follows_the_model_family(self) -> None:
        self.assertEqual(
            self.call('[h.quotaGroupOf("gemini-3.8-flash-high"), h.quotaGroupOf("claude-opus-4-6-thinking"), '
                      'h.quotaGroupOf("gpt-oss-120b-medium"), h.quotaGroupOf("nieznany")]'),
            ["Gemini Models", "Claude and GPT models", "Claude and GPT models", None],
        )

    def test_only_zero_percent_groups_count_as_empty(self) -> None:
        self.assertEqual(
            self.call(f"h.emptyQuotaGroups({json.dumps(self.QUOTA_GEMINI_EMPTY)})"),
            ["Gemini Models"],
        )

    def test_handoff_prompt_adds_killed_report_only_after_hang(self) -> None:
        base = {"basePrompt": "T", "sessionFooter": "F", "name": "antigravity", "code": 124, "report": "R"}
        self.assertEqual(self.call(f"h.handoffPrompt({json.dumps({**base, 'klasa': 'LIMIT'})})"), "TF")
        self.assertEqual(
            self.call(f"h.handoffPrompt({json.dumps({**base, 'klasa': 'HANG'})})"),
            "T\n\n---\nRaport zabitego wykonawcy (antigravity, kod 124):\nRF",
        )

    def test_unknown_model_family_uses_gemini_quota_group(self) -> None:
        self.assertEqual(
            self.call('[h.quotaGroupFor("mistral-large"), h.quotaGroupFor("claude-opus-4-6-thinking")]'),
            ["Gemini Models", "Claude and GPT models"],
        )

    def test_agy_config_list_is_the_same_as_cli_list(self) -> None:
        self.assertEqual(
            self.call('[h.agyModelsFromConfig(["gemini-3.8-flash-high", "claude-opus-4-6-thinking"]), '
                      'h.agyModelsFromConfig("gemini-3.8-flash-high"), h.agyModelsFromConfig(undefined)]'),
            [["gemini-3.8-flash-high", "claude-opus-4-6-thinking"], ["gemini-3.8-flash-high"], []],
        )
        self.assertEqual(
            self.call('h.agyModelsFromConfig(["gemini-3.8-flash-high", "claude-opus-4-6-thinking"])'),
            self.call('h.parseModels("gemini-3.8-flash-high,claude-opus-4-6-thinking")'),
        )


AGY_BY_MODEL = """#!/bin/sh
if [ "$1" = -p ] && [ "$2" = /quota ]; then echo /quota >> "$HEADLESS_TEST_DIR/quota-calls"; printf '%b' "$FAKE_QUOTA"; exit 0; fi
model=""
while [ $# -gt 0 ]; do if [ "$1" = --model ]; then model="$2"; fi; shift; done
echo "$model" >> "$HEADLESS_TEST_DIR/models"
case " $FAKE_LIMIT_MODELS " in *" $model "*) echo "Error: rate limit reached"; exit 1;; esac
echo "wynik wykonawcy"
"""


def node_export(expression: str, cwd: Path) -> Any:
    """Wynik wyrażenia z eksportów wrappera w node; import nie uruchamia `main`."""
    script = f"import * as h from {json.dumps(WRAPPER.as_uri())};\nconsole.log(JSON.stringify(await ({expression})));"
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=30, check=False,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessRunsRootTest(unittest.TestCase):
    """Katalog runów poza projektem (#463): `$XDG_CACHE_HOME/kit-ai/headless/<główny checkout>/`.

    Testy w node, nie w `HeadlessWrapperTest` — ten jest pomijany na Windows, a tu logika ścieżki działa wszędzie.
    """

    GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cache = self.tmp / "cache"
        self.main = self.tmp / "ai-kit"
        self.main.mkdir()
        # Repo nad katalogiem tymczasowym nie może podmienić nazwy checkoutu.
        ceiling = patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.tmp)})
        ceiling.start()
        self.addCleanup(ceiling.stop)

    def git(self, cwd: Path, *args: str) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, env={**os.environ, **self.GIT_ENV})

    def runs_root(self, cwd: Path) -> Path:
        with patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.cache)}):
            return Path(node_export("h.runsRoot()", cwd=cwd))

    def test_runs_root_is_named_after_checkout(self) -> None:
        """Nazwa katalogu runów to nazwa głównego checkoutu."""
        self.git(self.main, "init", "-q")
        self.assertEqual(self.runs_root(self.main), self.cache / "kit-ai" / "headless" / "ai-kit")

    def test_worktree_uses_main_checkout_name(self) -> None:
        """Worktree liczy runy pod nazwą głównego checkoutu (#463)."""
        self.git(self.main, "init", "-q")
        self.git(self.main, "commit", "--allow-empty", "-qm", "start")
        wt = self.tmp / "feature-wt"
        self.git(self.main, "worktree", "add", "-q", str(wt), "-b", "feature")
        self.assertEqual(self.runs_root(wt), self.cache / "kit-ai" / "headless" / "ai-kit")

    def test_outside_git_uses_directory_name(self) -> None:
        """Poza repo git nazwą jest katalog roboczy."""
        plain = self.tmp / "plain"
        plain.mkdir()
        self.assertEqual(self.runs_root(plain), self.cache / "kit-ai" / "headless" / "plain")

    def test_without_xdg_falls_back_to_home_cache(self) -> None:
        """Bez XDG_CACHE_HOME katalog runów leży w ~/.cache."""
        with patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)}):
            os.environ.pop("XDG_CACHE_HOME", None)
            root = Path(node_export("h.runsRoot()", cwd=self.main))
        self.assertEqual(root, self.tmp / ".cache" / "kit-ai" / "headless" / "ai-kit")

    @unittest.skipUnless(os.name == "nt", "ścieżka bez dysku ma sens tylko na Windows")
    def test_rooted_xdg_without_drive_is_used_on_windows(self) -> None:
        """`\\cache` (bez dysku) node uznaje za bezwzględne — retro musi wybrać ten sam katalog."""
        with patch.dict(os.environ, {"XDG_CACHE_HOME": "\\cache"}):
            root = Path(node_export("h.runsRoot()", cwd=self.main))
        self.assertEqual(root, Path("\\cache") / "kit-ai" / "headless" / "ai-kit")

    def test_relative_xdg_falls_back_to_home_cache(self) -> None:
        """Względny XDG_CACHE_HOME jest ignorowany — log nie może trafić do worktree."""
        with patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp), "XDG_CACHE_HOME": ".cache"}):
            root = Path(node_export("h.runsRoot()", cwd=self.main))
        self.assertEqual(root, self.tmp / ".cache" / "kit-ai" / "headless" / "ai-kit")


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessActiveRunsPruneTest(unittest.TestCase):
    """Pomijanie aktywnych runów przy sprzątaniu (#521)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.runs = self.tmp / "runs"
        self.runs.mkdir()

    def test_is_pid_alive(self) -> None:
        self.assertTrue(node_export("h.isPidAlive(process.pid)", cwd=self.tmp))
        self.assertFalse(node_export(f"h.isPidAlive({_dead_pid()})", cwd=self.tmp))
        self.assertFalse(node_export("h.isPidAlive(0)", cwd=self.tmp))
        self.assertFalse(node_export("h.isPidAlive(-1)", cwd=self.tmp))
        self.assertFalse(node_export("h.isPidAlive(null)", cwd=self.tmp))
        self.assertFalse(node_export("h.isPidAlive('abc')", cwd=self.tmp))

    def test_is_active_run(self) -> None:
        run_active = self.runs / "run-active"
        run_active.mkdir()
        (run_active / "active").write_text(f"{os.getpid()}\n", encoding="utf-8")
        self.assertTrue(node_export(f"h.isActiveRun({json.dumps(str(run_active))})", cwd=self.tmp))

        run_dead = self.runs / "run-dead"
        run_dead.mkdir()
        (run_dead / "active").write_text(f"{_dead_pid()}\n", encoding="utf-8")
        self.assertFalse(node_export(f"h.isActiveRun({json.dumps(str(run_dead))})", cwd=self.tmp))

        run_no_marker = self.runs / "run-no-marker"
        run_no_marker.mkdir()
        self.assertFalse(node_export(f"h.isActiveRun({json.dumps(str(run_no_marker))})", cwd=self.tmp))

    def test_is_active_run_past_ceiling(self) -> None:
        run_stale = self.runs / "run-stale"
        run_stale.mkdir()
        active_file = run_stale / "active"
        active_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        future_now = (time.time() + 130 * 60) * 1000
        self.assertFalse(node_export(f"h.isActiveRun({json.dumps(str(run_stale))}, {future_now})", cwd=self.tmp))

    def test_touch_active_keeps_long_run_active_past_ceiling(self) -> None:
        """Odświeżony znacznik runu dłuższego niż sufit nadal oznacza run aktywny (#521)."""
        run_long = self.runs / "run-long"
        run_long.mkdir()
        run = json.dumps(str(run_long))
        active = json.dumps(str(run_long / "active"))
        stale = (time.time() - 180 * 60) * 1000
        expression = (
            f"(async () => {{ const fs = await import('node:fs'); h.markActive({active}); "
            f"fs.utimesSync({active}, new Date({stale}), new Date({stale})); "
            f"const before = h.isActiveRun({run}); h.touchActive(); "
            f"const after = h.isActiveRun({run}); h.clearActive(); "
            f"return [before, after, fs.existsSync({active})] }})()"
        )
        self.assertEqual(node_export(expression, cwd=self.tmp), [False, True, False])

    def test_prune_runs_skips_active_and_deletes_inactive(self) -> None:
        old = [f"2020-01-0{day}T00-00-00-000Z-opencode" for day in range(1, 8)]
        for name in old:
            (self.runs / name).mkdir()
        (self.runs / old[0] / "active").write_text(f"{os.getpid()}\n", encoding="utf-8")
        (self.runs / old[1] / "active").write_text(f"{_dead_pid()}\n", encoding="utf-8")

        node_export(f"(h.pruneRuns({json.dumps(str(self.runs))}, '', '', 4), true)", cwd=self.tmp)

        self.assertTrue((self.runs / old[0]).is_dir())
        self.assertFalse((self.runs / old[1]).exists())
        self.assertFalse((self.runs / old[2]).exists())
        for name in old[3:]:
            self.assertTrue((self.runs / name).is_dir())


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessStallProfileTest(unittest.TestCase):
    """Tani model checkera zacięcia z `targets.claude.light.model` w Profilu (#397, ADR-0018)."""

    PROFILE = """name: app
agents:
  light: cleanup,headless
targets:
  claude:
    light:
      providerInstanceId: claudeAgent
      model: haiku # tani model checkera
      options: [{ id: effort, value: low }]
    takeover:
      providerInstanceId: claudeAgent
      model: haiku
  opencode:
    light:
      providerInstanceId: opencode
      model: gpt-mini
clients: claude,opencode
"""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / ".ai").mkdir()
        # LF także na Windows: parser profilu dzieli linie po "\n", a write_text zapisuje CRLF.
        (self.root / ".ai/project.profile.yaml").write_bytes(self.PROFILE.encode("utf-8"))

    def test_reads_claude_light_from_targets_block(self) -> None:
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")

    def test_agents_light_list_is_not_a_model(self) -> None:
        self.assertIsNone(node_export('h.profileModel("agents", "light")', self.root))

    def test_missing_tier_or_client_is_null(self) -> None:
        self.assertIsNone(node_export('h.profileModel("claude", "heavy")', self.root))
        self.assertIsNone(node_export('h.profileModel("codex", "light")', self.root))

    def _write_profile(self, text: str) -> None:
        (self.root / ".ai/project.profile.yaml").write_bytes(text.encode("utf-8"))

    def test_comment_at_column_zero_inside_targets_keeps_reading(self) -> None:
        self._write_profile("targets:\n# uwaga\n  claude:\n    light:\n      model: haiku\n")
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")

    def test_other_consistent_indentation_is_read(self) -> None:
        self._write_profile("targets:\n    claude:\n        light:\n            model: haiku\n")
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")

    def test_crlf_line_endings_are_read(self) -> None:
        self._write_profile("targets:\r\n  claude:\r\n    light:\r\n      model: haiku\r\n")
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")

    def test_missing_profile_is_null(self) -> None:
        (self.root / ".ai/project.profile.yaml").unlink()
        self.assertIsNone(node_export('h.profileModel("claude", "light")', self.root))

    def test_model_as_first_field_of_list_entry_is_read(self) -> None:
        # #737: pierwszym polem wpisu listy może być `model:`, nie tylko `providerInstanceId:`.
        self._write_profile(
            "targets:\n  claude:\n    light:\n      - model: haiku\n        providerInstanceId: claudeAgent\n"
        )
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")

    def test_provider_as_first_field_of_list_entry_is_read(self) -> None:
        self._write_profile(
            "targets:\n  claude:\n    light:\n      - providerInstanceId: claudeAgent\n        model: haiku\n"
        )
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")

    def test_fallback_entry_model_is_not_read_when_first_entry_has_none(self) -> None:
        # #781: pierwszy wpis bez `model` to model sesji, jak `_first_entries` w model_tiers.py.
        self._write_profile(
            "targets:\n  claude:\n    light:\n      - providerInstanceId: claudeAgent\n      - model: sonnet\n"
        )
        self.assertIsNone(node_export('h.profileModel("claude", "light")', self.root))

    def test_first_entry_model_wins_over_fallback(self) -> None:
        self._write_profile(
            "targets:\n  claude:\n    light:\n"
            "      - providerInstanceId: claudeAgent\n        model: haiku\n"
            "      - providerInstanceId: claudeAgent\n        model: sonnet\n"
        )
        self.assertEqual(node_export('h.profileModel("claude", "light")', self.root), "haiku")


# Szkielet sprawdzenia postępu: `read` zwraca kolejne migawki (pierwsza przy starcie, potem po jednej
# na kontrolę), `now` to wstrzyknięty zegar w ms. Wynik: czy kontrola widziała postęp i czasy zacięć.
WATCH_JS = """(() => {
  const reads = __SNAPSHOTS__;
  const clock = { t: 0 };
  const results = [];
  const stalls = [];
  const watch = h.watchProgress({
    read: () => reads.shift(),
    onTick: ({ progressed, idleMs }) => {
      results.push(progressed);
      if (!progressed) stalls.push(idleMs);
    },
    now: () => clock.t,
    schedule: () => 0,
    unschedule: () => {},
  });
  for (const t of __TICKS__) { clock.t = t; watch.tick(); }
  return { results, stalls };
})()"""


def run_watch(snapshots: list[dict], ticks: list[int], root: Path) -> dict:
    js = WATCH_JS.replace("__SNAPSHOTS__", json.dumps(snapshots)).replace("__TICKS__", json.dumps(ticks))
    return node_export(js, root)


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessProgressSourcesTest(unittest.TestCase):
    """Źródła postępu (CPU z /proc, wyjście, git) i kontrola co krok 10 min na wstrzykniętym zegarze (#397, #424)."""

    MIN = 60_000

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def fake_proc(self, rows: dict[int, tuple[int, int, int]]) -> Path:
        """Fałszywy /proc: pid → (ppid, utime, stime); reszta pól `stat` jak w Linuksie."""
        proc = self.root / "proc"
        for pid, (ppid, utime, stime) in rows.items():
            (proc / str(pid)).mkdir(parents=True, exist_ok=True)
            (proc / str(pid) / "stat").write_text(
                f"{pid} (node) S {ppid} {pid} {pid} 0 -1 4194304 0 0 0 0 {utime} {stime} 0 0 20 0 1 0 1 0 0\n",
                encoding="utf-8",
            )
        (proc / "self").mkdir(parents=True, exist_ok=True)  # wpis nie-PID jest pomijany
        return proc

    def test_cpu_ticks_sum_only_the_executor_tree(self) -> None:
        proc = self.fake_proc({100: (1, 10, 5), 101: (100, 7, 3), 102: (101, 1, 1), 200: (1, 999, 999)})
        self.assertEqual(node_export(f"h.cpuTicksOfTree(100, {json.dumps(str(proc))})", self.root), 27)

    def test_cpu_ticks_are_null_without_proc(self) -> None:
        self.assertIsNone(node_export('h.cpuTicksOfTree(100, "/nonexistent-proc")', self.root))

    def test_progress_step_is_ten_minutes_ceiling_is_120(self) -> None:
        self.assertEqual(node_export("[h.PROGRESS_STEP_MIN, h.TIMEOUT_CEILING_MIN]", self.root), [10, 120])

    def test_output_growth_counts_as_progress(self) -> None:
        result = run_watch(
            [{"output": 0, "git": "a", "cpu": 10}, {"output": 12, "git": "a", "cpu": 10}],
            [30 * self.MIN], self.root,
        )
        self.assertEqual(result, {"results": [True], "stalls": []})

    def test_git_head_or_status_change_counts_as_progress(self) -> None:
        result = run_watch(
            [{"output": 0, "git": "a", "cpu": 10}, {"output": 0, "git": "b", "cpu": 10}],
            [30 * self.MIN], self.root,
        )
        self.assertEqual(result, {"results": [True], "stalls": []})

    def test_cpu_growth_counts_as_progress(self) -> None:
        result = run_watch(
            [{"output": 0, "git": "a", "cpu": 10}, {"output": 0, "git": "a", "cpu": 11}],
            [30 * self.MIN], self.root,
        )
        self.assertEqual(result, {"results": [True], "stalls": []})

    def test_cpu_drop_when_child_exits_is_not_progress(self) -> None:
        result = run_watch(
            [{"output": 0, "git": "a", "cpu": 10}, {"output": 0, "git": "a", "cpu": 4}],
            [30 * self.MIN], self.root,
        )
        self.assertEqual(result, {"results": [False], "stalls": [30 * self.MIN]})

    def test_no_progress_in_window_is_stall_with_idle_time(self) -> None:
        same = {"output": 0, "git": "a", "cpu": 10}
        result = run_watch([same, dict(same)], [30 * self.MIN], self.root)
        self.assertEqual(result, {"results": [False], "stalls": [30 * self.MIN]})

    def test_idle_time_counts_from_last_progress(self) -> None:
        same = {"output": 0, "git": "a", "cpu": 10}
        result = run_watch(
            [same, {"output": 5, "git": "a", "cpu": 10}, {"output": 5, "git": "a", "cpu": 10}],
            [30 * self.MIN, 60 * self.MIN], self.root,
        )
        self.assertEqual(result, {"results": [True, False], "stalls": [30 * self.MIN]})

    def test_check_is_scheduled_every_interval_and_stop_unschedules(self) -> None:
        result = node_export(
            """(() => {
  const scheduled = [];
  const unscheduled = [];
  const watch = h.watchProgress({
    read: () => ({ output: 0, git: "a", cpu: 0 }),
    onTick: () => {},
    schedule: (fn, ms) => { scheduled.push(ms); return "timer"; },
    unschedule: (token) => unscheduled.push(token),
  });
  watch.stop();
  return { scheduled, unscheduled };
})()""",
            self.root,
        )
        self.assertEqual(result, {"scheduled": [10 * self.MIN], "unscheduled": ["timer"]})


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessDecisionTest(unittest.TestCase):
    """Funkcje decyzyjne terminu, postępu i pętli (#424) na wstrzykniętych danych, bez wykonawcy."""

    MIN = 60_000
    STEP = 10 * MIN
    CEILING = 120 * MIN

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def decide(self, **fields: Any) -> Any:
        args = {"stepMs": self.STEP, "ceilingMs": self.CEILING, **fields}
        return node_export(f"h.nextDeadline({json.dumps(args)})", self.root)

    def test_step_ceiling_and_loop_repeats_match_issue_decisions(self) -> None:
        self.assertEqual(node_export("[h.PROGRESS_STEP_MIN, h.TIMEOUT_CEILING_MIN, h.LOOP_REPEATS]", self.root), [10, 120, 5])

    def test_nothing_happens_before_the_deadline(self) -> None:
        self.assertEqual(self.decide(elapsedMs=50 * self.MIN, deadlineMs=60 * self.MIN, progressed=True), {"action": "wait"})

    def test_progress_in_last_step_extends_deadline_by_one_step(self) -> None:
        self.assertEqual(
            self.decide(elapsedMs=60 * self.MIN, deadlineMs=60 * self.MIN, progressed=True),
            {"action": "extend", "deadlineMs": 70 * self.MIN},
        )

    def test_no_progress_at_deadline_kills_without_extension(self) -> None:
        self.assertEqual(
            self.decide(elapsedMs=60 * self.MIN, deadlineMs=60 * self.MIN, progressed=False),
            {"action": "kill", "reason": "no-progress"},
        )

    def test_extension_is_capped_at_ceiling(self) -> None:
        self.assertEqual(
            self.decide(elapsedMs=110 * self.MIN, deadlineMs=110 * self.MIN, progressed=True),
            {"action": "extend", "deadlineMs": 120 * self.MIN},
        )

    def test_progress_at_ceiling_still_kills(self) -> None:
        self.assertEqual(
            self.decide(elapsedMs=120 * self.MIN, deadlineMs=120 * self.MIN, progressed=True),
            {"action": "kill", "reason": "ceiling"},
        )

    def test_timer_firing_slightly_early_is_still_a_decision(self) -> None:
        # Dryf timera: 5 s przed terminem (tolerancja 1 % kroku = 6 s) decyzja zapada; 10 s przed — jeszcze nie.
        self.assertEqual(
            self.decide(elapsedMs=60 * self.MIN - 5_000, deadlineMs=60 * self.MIN, progressed=True),
            {"action": "extend", "deadlineMs": 70 * self.MIN},
        )
        self.assertEqual(
            self.decide(elapsedMs=60 * self.MIN - 10_000, deadlineMs=60 * self.MIN, progressed=True),
            {"action": "wait"},
        )

    def test_progress_sources_compare_consecutive_snapshots(self) -> None:
        cases = {
            "output": ({"output": 0, "git": "a", "cpu": None}, {"output": 3, "git": "a", "cpu": None}, True),
            "git": ({"output": 0, "git": "a", "cpu": None}, {"output": 0, "git": "b", "cpu": None}, True),
            "cpu_growth": ({"output": 0, "git": "a", "cpu": 10}, {"output": 0, "git": "a", "cpu": 11}, True),
            "cpu_drop": ({"output": 0, "git": "a", "cpu": 10}, {"output": 0, "git": "a", "cpu": 4}, False),
            "windows_no_cpu": ({"output": 0, "git": "a", "cpu": None}, {"output": 0, "git": "a", "cpu": None}, False),
            "same": ({"output": 9, "git": "a", "cpu": 10}, {"output": 9, "git": "a", "cpu": 10}, False),
            "git_unknown_before": ({"output": 0, "git": None, "cpu": None}, {"output": 0, "git": "a", "cpu": None}, False),
            "git_unknown_after": ({"output": 0, "git": "a", "cpu": None}, {"output": 0, "git": None, "cpu": None}, False),
        }
        for name, (before, after, expected) in cases.items():
            with self.subTest(name):
                result = node_export(f"h.progressSince({json.dumps(before)}, {json.dumps(after)})", self.root)
                self.assertIs(result, expected)

    def test_each_tick_judges_only_the_last_step(self) -> None:
        result = node_export(
            """(() => {
  const reads = [
    { output: 0, git: "a", cpu: null },
    { output: 5, git: "a", cpu: null },
    { output: 5, git: "a", cpu: null },
  ];
  const clock = { t: 0 };
  const calls = [];
  let fire = null;
  h.watchProgress({
    read: () => reads.shift(),
    onTick: (tick) => calls.push(tick),
    now: () => clock.t,
    schedule: (fn) => { fire = fn; return "timer"; },
    unschedule: () => {},
  });
  clock.t = 600000; fire();
  clock.t = 1200000; fire();
  return calls;
})()""",
            self.root,
        )
        self.assertEqual(result, [{"progressed": True, "idleMs": 0}, {"progressed": False, "idleMs": 600000}])

    def test_five_identical_errors_after_tool_calls_are_a_loop(self) -> None:
        # Każdy błąd poprzedzony wywołaniem narzędzia (różne argumenty): agent ponawia tę samą akcję (#424).
        result = node_export(
            """(() => {
  const detector = h.createLoopDetector();
  const lines = [];
  for (let i = 0; i < 5; i++) lines.push(`\\u2192 Bash: proba ${i}`, "Error: boom");
  return lines.map((line) => detector.feed(line, () => "same"));
})()""",
            self.root,
        )
        self.assertEqual(result[:-1], [None] * 9)
        self.assertEqual(result[-1], {"key": "Error: boom", "count": 5})

    def test_identical_error_dump_without_tool_calls_is_not_a_loop(self) -> None:
        # Zrzut błędów bez wywołań narzędzi (kompilator, testy, cytat): nie jest pętlą, kończy go termin (#424).
        result = node_export(
            '(() => { const d = h.createLoopDetector(); return [1, 2, 3, 4, 5, 6].map(() => d.feed("Error: boom", () => "same")); })()',
            self.root,
        )
        self.assertEqual(result, [None] * 6)

    def test_plain_lines_between_tool_calls_do_not_break_the_streak(self) -> None:
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const lines = [
    "\\u2192 Bash: proba 0", "Error: boom", "retry in 2s",
    "\\u2192 Bash: proba 1", "Error: boom", "",
    "\\u2192 Bash: proba 2", "Error: boom",
    "\\u2192 Bash: proba 3", "Error: boom",
    "\\u2192 Bash: proba 4", "Error: boom",
  ];
  return lines.map((line) => d.feed(line, () => "same"));
})()""",
            self.root,
        )
        self.assertEqual(result[:-1], [None] * (len(result) - 1))
        self.assertEqual(result[-1], {"key": "Error: boom", "count": 5})

    def test_other_event_breaks_the_streak(self) -> None:
        # Pięć błędów po wywołaniach narzędzi to pętla; inny błąd na piątym miejscu przerywa serię (#424).
        result = node_export(
            """(() => {
  const sequence = (last) => {
    const d = h.createLoopDetector();
    const out = [];
    for (let i = 0; i < 5; i++) {
      d.feed(`\\u2192 Bash: proba ${i}`, () => "same");
      out.push(d.feed(i === 4 ? last : "Error: boom", () => "same"));
    }
    return out;
  };
  return { control: sequence("Error: boom"), broken: sequence("Error: other") };
})()""",
            self.root,
        )
        self.assertEqual(result["control"][-1], {"key": "Error: boom", "count": 5})
        self.assertEqual(result["broken"], [None] * 5)

    def test_loop_note_is_in_final_report(self) -> None:
        # Wpis pętli trafia do raportu końcowego jak zacięcie i zrzut drzewa (#424).
        report = node_export(
            """(() => h.finalReport({ startHead: null, tail: [], loop: "5\\u00d7 Error: boom",
  changes: { status: "", added: [], suspect: false, untrailed: [] } }))()""",
            self.root,
        )
        self.assertIn("## pętla: 5× Error: boom", report)

    def test_tool_glyphs_are_all_recognized(self) -> None:
        # Wywołania narzędzi opencode: `→`, `⚙` i `$` (#424).
        result = node_export(
            """(() => [
  '\\u2192 Read tests/x.py',
  '\\u2699 execute {"code": 1}',
  '$ git status',
  'Error: boom',
].map((line) => h.loopEventKey(line)))()""",
            self.root,
        )
        self.assertEqual(result, ["→ Read tests/x.py", '⚙ execute {"code": 1}', "$ git status", "Error: boom"])

    def test_git_state_is_null_outside_a_repo(self) -> None:
        # Poza repo `git rev-parse` zawodzi: stan nieznany (null), a nie pusty tekst (#424).
        self.assertIsNone(node_export("h.gitState()", self.root))

    def test_repo_change_between_repeats_is_not_a_loop(self) -> None:
        # Odcisk liczony przy drugim powtórzeniu ("a") i piątym ("b"): wykonawca edytował między błędami.
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const prints = ["a", "b"];
  const fp = () => prints.shift();
  const out = [];
  for (let i = 0; i < 5; i++) {
    d.feed(`\\u2192 Bash: proba ${i}`, fp);
    out.push(d.feed("Error: boom", fp));
  }
  return out;
})()""",
            self.root,
        )
        self.assertEqual(result, [None] * 5)

    def test_unchanged_repo_between_repeats_is_a_loop(self) -> None:
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const prints = ["a", "a"];
  const fp = () => prints.shift();
  const out = [];
  for (let i = 0; i < 5; i++) {
    d.feed(`\\u2192 Bash: proba ${i}`, fp);
    out.push(d.feed("Error: boom", fp));
  }
  return out;
})()""",
            self.root,
        )
        self.assertEqual(result[-1], {"key": "Error: boom", "count": 5})
        self.assertEqual(result[:-1], [None] * 4)

    def test_repeated_tool_call_with_errors_between_is_a_loop(self) -> None:
        # Ta sama akcja narzędzia 5 razy, a między nimi błędy wyniku: to pętla wywołań narzędzi (#424).
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const lines = [];
  for (let i = 0; i < 5; i++) lines.push("\\u2192 Bash: npm test", "Error: boom");
  return lines.map((line) => d.feed(line, () => "same"));
})()""",
            self.root,
        )
        self.assertEqual(result[-2], {"key": "→ Bash: npm test", "count": 5})

    def test_limit_and_invalid_model_lines_are_not_loop_events(self) -> None:
        result = node_export(
            """(() => {
  const limit = h.createLoopDetector();
  const model = h.createLoopDetector();
  // Wywołanie narzędzia przed każdym błędem: bez wykluczeń LIMIT/MODEL seria by się zbudowała (regresja).
  const a = [1, 2, 3, 4, 5, 6].map((i) => {
    limit.feed(`\\u2192 Bash: limit ${i}`, () => "same");
    return limit.feed("Error: rate limit reached", () => "same");
  });
  const b = [1, 2, 3, 4, 5, 6].map((i) => {
    model.feed(`\\u2192 Bash: model ${i}`, () => "same");
    return model.feed("error: invalid model selection (x): model y is not recognized", () => "same");
  });
  return { a, b };
})()""",
            self.root,
        )
        self.assertEqual(result, {"a": [None] * 6, "b": [None] * 6})

    def test_tool_lines_are_keyed_without_ansi_codes(self) -> None:
        result = node_export(
            r"""(() => {
  const d = h.createLoopDetector();
  const line = "\u001b[0m→ \u001b[0mRead tests/x.py \u001b[90m[offset=1]\u001b[0m";
  return [1, 2, 3, 4, 5].map(() => d.feed(line, () => "same"));
})()""",
            self.root,
        )
        self.assertEqual(result[-1], {"key": "→ Read tests/x.py [offset=1]", "count": 5})

    def test_ordinary_text_and_python_errors_are_told_apart(self) -> None:
        result = node_export(
            r"""(() => [
  "error handling was added",
  "The Error: appears in prose",
  "Errors are bad",
  "ValueError: bad value",
].map((line) => h.loopEventKey(line)))()""",
            self.root,
        )
        self.assertEqual(result, [None, None, None, "ValueError: bad value"])

    def test_repeated_extensions_then_stall_is_killed_at_the_last_deadline(self) -> None:
        # Postęp w krokach 1 i 2 przedłuża termin 60 → 70 → 80 min; brak postępu w kroku 3 zabija w 80. minucie.
        result = node_export(
            """(() => {
  const stepMs = 600000;
  let deadlineMs = 3600000;
  const out = [];
  for (const [elapsedMs, progressed] of [[3600000, true], [4200000, true], [4800000, false]]) {
    const step = h.nextDeadline({ elapsedMs, deadlineMs, progressed, stepMs, ceilingMs: 7200000 });
    out.push(step);
    if (step.action === "extend") deadlineMs = step.deadlineMs;
  }
  return out;
})()""",
            self.root,
        )
        self.assertEqual(
            result,
            [
                {"action": "extend", "deadlineMs": 4200000},
                {"action": "extend", "deadlineMs": 4800000},
                {"action": "kill", "reason": "no-progress"},
            ],
        )

    def test_late_tick_extends_from_now_not_from_stale_deadline(self) -> None:
        # Tick spóźniony o 10 min względem terminu 60 min: przedłużenie liczymy od bieżącego czasu (70 → 80 min).
        self.assertEqual(
            self.decide(elapsedMs=70 * self.MIN, deadlineMs=60 * self.MIN, progressed=True),
            {"action": "extend", "deadlineMs": 80 * self.MIN},
        )

    def test_late_tick_past_ceiling_kills_even_with_progress(self) -> None:
        # Tick spóźniony: 121 min przy terminie 110 min i sufit 120 min. Przedłużenie do 120 min już minęło (#424).
        self.assertEqual(
            self.decide(elapsedMs=121 * self.MIN, deadlineMs=110 * self.MIN, progressed=True),
            {"action": "kill", "reason": "ceiling"},
        )

    def test_unknown_repo_state_never_proves_a_loop(self) -> None:
        # Gdy odcisk repo jest nieznany (git zawiódł), nie wolno uznać stanu za niezmieniony (#424).
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const out = [];
  for (let i = 0; i < 5; i++) {
    d.feed(`\\u2192 Bash: proba ${i}`, () => null);
    out.push(d.feed("Error: boom", () => null));
  }
  return out;
})()""",
            self.root,
        )
        self.assertEqual(result, [None] * 5)

    def test_repo_fingerprint_sees_edits_of_non_ascii_untracked_file(self) -> None:
        # `git ls-files` cytuje nazwy z polskimi znakami (core.quotePath); odcisk musi widzieć surowe nazwy (#424).
        self.git_init_with_commit()
        name = self.root / "żółw.txt"
        first = node_export("h.repoFingerprint()", self.root)
        name.write_text("raz\n", encoding="utf-8")
        second = node_export("h.repoFingerprint()", self.root)
        name.write_text("raz\ndwa\n", encoding="utf-8")
        third = node_export("h.repoFingerprint()", self.root)
        self.assertEqual(len({first, second, third}), 3)

    def test_repetitions_within_one_output_chunk_are_not_a_loop(self) -> None:
        # Cała seria w jednej porcji wyjścia: nie widać, czy repo zmieniło się między powtórzeniami (#424).
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const out = [];
  for (let i = 0; i < 5; i++) {
    d.feed(`\\u2192 Bash: proba ${i}`, () => "same", 1);
    out.push(d.feed("Error: boom", () => "same", 1));
  }
  return out;
})()""",
            self.root,
        )
        self.assertEqual(result, [None] * 5)

    def test_repetitions_spread_over_chunks_are_a_loop(self) -> None:
        # Te same powtórzenia w pięciu różnych porcjach przy niezmienionym repo: pętla (#424).
        result = node_export(
            """(() => {
  const d = h.createLoopDetector();
  const out = [];
  for (let i = 0; i < 5; i++) {
    d.feed(`\\u2192 Bash: proba ${i}`, () => "same", i + 1);
    out.push(d.feed("Error: boom", () => "same", i + 1));
  }
  return out;
})()""",
            self.root,
        )
        self.assertEqual(result[-1], {"key": "Error: boom", "count": 5})

    def test_repo_fingerprint_is_unknown_in_repo_without_commits(self) -> None:
        # Repo bez HEAD to stan nieznany (null), a nie stały odcisk „brak repozytorium” (#424).
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)
        self.assertIsNone(node_export("h.repoFingerprint()", self.root))

    def test_repo_fingerprint_is_constant_outside_a_repo(self) -> None:
        # Poza repozytorium odcisk jest stały, a pętlę liczy sama seria wyjścia (#424).
        first = node_export("h.repoFingerprint()", self.root)
        self.assertIsNotNone(first)
        self.assertEqual(first, node_export("h.repoFingerprint()", self.root))

    def git_init_with_commit(self) -> None:
        """Repo z jednym commitem do testów odcisku; użytkownik gita ustawiony w samym poleceniu."""

        def git(*args: str) -> None:
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

        git("init", "-q")
        (self.root / "tracked.txt").write_text("a\n", encoding="utf-8")
        git("add", "tracked.txt")
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "start")

    def test_repo_fingerprint_sees_untracked_file_edits(self) -> None:
        # `git status` pokazuje nieśledzony plik jako `??` także po edycji, więc odcisk musi patrzeć na zawartość (#424).
        self.git_init_with_commit()
        first = node_export("h.repoFingerprint()", self.root)
        (self.root / "new.txt").write_text("raz\n", encoding="utf-8")
        second = node_export("h.repoFingerprint()", self.root)
        (self.root / "new.txt").write_text("raz\ndwa\n", encoding="utf-8")
        third = node_export("h.repoFingerprint()", self.root)
        self.assertEqual(len({first, second, third}), 3)


@unittest.skipUnless(shutil.which("node"), "brak node")
class HeadlessStallCheckerTest(unittest.TestCase):
    """Checker zacięcia tylko opisuje stan (tani model z Profilu), nie decyduje o zabiciu (#397)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_checker_gets_last_40_lines_status_and_idle_time(self) -> None:
        result = node_export(
            """(async () => {
  const calls = [];
  const run = (args, input, options) => {
    calls.push({ args, input, timeout: options.timeout });
    return { status: 0, stdout: "Wykonawca czeka na wejście.\\nDrugie zdanie." };
  };
  const tail = Array.from({ length: 60 }, (_, i) => `linia ${i + 1}`);
  const note = await h.describeStall({ tail, status: " M plik.txt", idleMs: 30 * 60_000, model: "haiku", run });
  const [call] = calls;
  const inputLines = call.input.split("\\n");
  return {
    note,
    args: call.args,
    timeoutPositive: call.timeout > 0,
    hasLastLine: inputLines.includes("linia 60"),
    hasLine21: inputLines.includes("linia 21"),
    hasLine20: inputLines.includes("linia 20"),
    hasStatus: inputLines.includes(" M plik.txt"),
    hasIdle: call.input.includes("30 min"),
  };
})()""",
            self.root,
        )
        self.assertEqual(result, {
            "note": "Wykonawca czeka na wejście. Drugie zdanie.",
            "args": ["-p", "--model", "haiku", "--tools", "", "--strict-mcp-config"],
            "timeoutPositive": True,
            "hasLastLine": True,
            "hasLine21": True,
            "hasLine20": False,
            "hasStatus": True,
            "hasIdle": True,
        })

    def test_missing_light_model_disables_checker_without_running_it(self) -> None:
        result = node_export(
            """(async () => {
  let called = false;
  const note = await h.describeStall({ tail: [], status: "", idleMs: 1, model: null, run: () => { called = true; return {}; } });
  return { note, called };
})()""",
            self.root,
        )
        self.assertEqual(result, {"note": "checker wyłączony: brak targets.claude.light.model w Profilu", "called": False})

    def test_checker_failure_is_described_not_thrown(self) -> None:
        result = node_export(
            """(async () => {
  const exited = await h.describeStall({ tail: [], status: "", idleMs: 1, model: "haiku", run: () => ({ status: 1, stdout: "" }) });
  const missing = await h.describeStall({ tail: [], status: "", idleMs: 1, model: "haiku",
    run: () => ({ status: null, error: { message: "spawn claude ENOENT" } }) });
  return { exited, missing };
})()""",
            self.root,
        )
        self.assertEqual(result, {
            "exited": "checker niedostępny: kod 1",
            "missing": "checker niedostępny: spawn claude ENOENT",
        })

    def test_checker_note_is_at_most_three_lines_and_capped(self) -> None:
        result = node_export(
            """(async () => {
  const many = await h.describeStall({ tail: [], status: "", idleMs: 1, model: "haiku",
    run: () => ({ status: 0, stdout: "a\\nb\\nc\\nd\\ne" }) });
  const long = await h.describeStall({ tail: [], status: "", idleMs: 1, model: "haiku",
    run: () => ({ status: 0, stdout: "x".repeat(1000) }) });
  return { many, longLength: long.length };
})()""",
            self.root,
        )
        self.assertEqual(result, {"many": "a b c", "longLength": 600})

    def test_wait_verdict_of_checker_does_not_stop_stall_kill(self) -> None:
        result = node_export(
            """(async () => {
  const note = await h.describeStall({ tail: [], status: "", idleMs: 1, model: "haiku",
    run: () => ({ status: 0, stdout: "czekaj" }) });
  // Zabicie decyduje `nextDeadline` (#424); werdykt checkera jest tylko opisem do raportu.
  const decision = h.nextDeadline({ elapsedMs: 60, deadlineMs: 60, progressed: false, stepMs: 10, ceilingMs: 120 });
  return { note, decision };
})()""",
            self.root,
        )
        self.assertEqual(result, {"note": "czekaj", "decision": {"action": "kill", "reason": "no-progress"}})

    def test_stall_note_is_in_final_report(self) -> None:
        result = node_export(
            """(() => h.finalReport({
  startHead: null,
  tail: ["ostatnia linia"],
  pause: null,
  config: null,
  invalidModel: null,
  stall: "Wykonawca czeka na wejście.",
  changes: { status: null, added: [], suspect: false, untrailed: [] },
}))()""",
            self.root,
        )
        self.assertIn("## zacięcie: Wykonawca czeka na wejście.", result)

    def test_stall_tree_dump_is_in_final_report(self) -> None:
        result = node_export(
            """(() => h.finalReport({
  startHead: null,
  tail: [],
  pause: null,
  config: null,
  invalidModel: null,
  stall: "czeka",
  tree: "PID PPID PGID START COMM\\n4242 1 4242 Mon node\\n",
  changes: { status: null, added: [], suspect: false, untrailed: [] },
}))()""",
            self.root,
        )
        self.assertIn("## drzewo procesów przy zabiciu", result)
        self.assertIn("4242 1 4242 Mon node", result)


if __name__ == "__main__":
    unittest.main()
