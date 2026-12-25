"""`kit-ai cloud run`: fałszywy `claude` i lokalne repo bare jako `origin`, bez sieci (#871)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guides import cloud
from guides.cli import main

URL = "https://claude.ai/code/session_01Fake"

# Atrapa wykonuje blok bash z polecenia w osobnym klonie, czyli prawdziwy skrypt z chmury.
FAKE_CLAUDE = """#!{python}
import json, os, re, subprocess, sys
assert sys.argv[1] == "--cloud" and sys.stdout.isatty()
mode = os.environ["FAKE_MODE"]
if mode == "no-session":
    print("Please run /login")
    sys.exit(1)
prompt = sys.argv[2]
if mode == "wrong-sha":
    prompt = prompt.replace(
        'result["sha"] = git("rev-parse", "HEAD")', 'result["sha"] = "0" * 40')
if mode == "wrong-commands":
    prompt = prompt.replace('"commands": ["', '"commands": ["true; ')
if mode != "silent":
    block = re.search(r"~~~~bash\\n(.*?)~~~~", prompt, re.S)[1]
    block = block.replace("/tmp/", os.environ["FAKE_TMP"] + "/")
    subprocess.run(["bash", "-c", block], cwd=os.environ["FAKE_CLONE"], check=True,
                   stdout=subprocess.DEVNULL)
print("\\x1b[1mView: {url}\\x1b[0m?m=0")
"""


@unittest.skipIf(cloud.pty is None, "wymaga pty")
class CloudRunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.origin, self.repo, clone = root / "origin.git", root / "repo", root / "clone"
        self.bin = root / "bin"
        self.bin.mkdir()
        fake = self.bin / "claude"
        fake.write_text(FAKE_CLAUDE.format(python=sys.executable, url=URL), encoding="utf-8")
        fake.chmod(0o755)
        # Atrapy Dockera: test nie może włączyć prawdziwego demona na maszynie dewelopera.
        self.script("docker", f'test -e "{root}/docker-up"')
        self.script("dockerd", f'touch "{root}/docker-up"; sleep 5')
        self.docker_up = root / "docker-up"
        self.docker_up.touch()
        env = {
            "FAKE_TMP": str(root),
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "FAKE_CLONE": str(clone),
            "FAKE_MODE": "run",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.repo)],
                       check=True, capture_output=True)
        self.commit("one")
        self.git("push", "-q", "origin", "HEAD:main")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(clone)], check=True)

    def script(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_text(f"#!/usr/bin/env bash\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.repo), *args],
                              check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, text: str) -> None:
        (self.repo / "file.txt").write_text(text, encoding="utf-8")
        self.git("add", "file.txt")
        self.git("commit", "-q", "-m", text)

    def run_cli(self, *args: str, mode: str = "run") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.chdir(self.repo),
            mock.patch.dict(os.environ, {"FAKE_MODE": mode}),
            mock.patch.object(cloud, "_EXIT_GRACE_SECONDS", 1),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = main(["cloud", "run", *args])
        return code, out.getvalue(), err.getvalue()

    def assert_no_result_branch(self):
        self.assertEqual(self.git("ls-remote", "origin", "refs/heads/claude/*"), "")

    def test_all_commands_pass(self):
        code, out, err = self.run_cli("--", "cat file.txt", "echo \"it's\" '~`$HOME'")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(URL, out)
        self.assertIn("one\n→ kod 0", out)
        self.assertIn("it's ~`$HOME", out)
        self.assertIn(self.git("rev-parse", "HEAD"), out)
        self.assert_no_result_branch()

    def test_failed_command_does_not_stop_the_next_one(self):
        code, out, _ = self.run_cli("--", "seq 1 150; exit 7", "echo after")
        self.assertEqual(code, 1)
        self.assertIn("→ kod 7", out)
        self.assertIn("\n51\n", out)
        self.assertNotIn("\n50\n", out)
        self.assertIn("after\n→ kod 0", out)
        self.assert_no_result_branch()

    def test_ref_selects_an_older_commit_unknown_to_branch_tips(self):
        self.commit("two")
        self.git("push", "-q", "origin", "HEAD:main")
        code, out, _ = self.run_cli("--ref", "HEAD~1", "--", "cat file.txt")
        self.assertEqual(code, 0)
        self.assertIn("one\n→ kod 0", out)

    def test_timeout_prints_session_url(self):
        code, _, err = self.run_cli("--timeout", "0.001", "--", "true", mode="silent")
        self.assertEqual(code, 2)
        self.assertIn(URL, err)

    def test_commit_missing_on_origin(self):
        self.commit("local only")
        code, out, err = self.run_cli("--", "true")
        self.assertEqual((code, out), (3, ""))
        self.assertIn("nie ma na origin", err)

    def test_origin_tip_unknown_locally_is_fetched(self):
        other = self.repo.parent / "clone"
        subprocess.run(["git", "-C", str(other), "commit", "-q", "--allow-empty", "-m", "newer"],
                       check=True)
        subprocess.run(["git", "-C", str(other), "push", "-q", "origin", "HEAD:main"], check=True)
        self.assertEqual(self.run_cli("--", "true")[0], 0)

    def test_stale_tracking_ref_does_not_count_as_origin(self):
        self.commit("deleted later")
        self.git("push", "-q", "origin", "HEAD:gone")
        subprocess.run(["git", "-C", str(self.origin), "update-ref", "-d", "refs/heads/gone"],
                       check=True)
        self.assertTrue(self.git("rev-parse", "origin/gone"))
        self.assertEqual(self.run_cli("--", "true")[0], 3)

    def test_uncommitted_changes_warn(self):
        (self.repo / "file.txt").write_text("dirty", encoding="utf-8")
        code, out, err = self.run_cli("--", "cat file.txt")
        self.assertEqual(code, 0)
        self.assertIn("niezacommitowane", err)
        self.assertNotIn("dirty", out)

    def test_missing_claude(self):
        with mock.patch.object(cloud.shutil, "which", return_value=None):
            code, _, err = self.run_cli("--", "true")
        self.assertEqual(code, 3)
        self.assertIn("claude", err)

    def test_missing_pty(self):
        with mock.patch.object(cloud, "pty", None):
            code, _, err = self.run_cli("--", "true")
        self.assertEqual(code, 3)
        self.assertIn("pty", err)

    def test_claude_without_session_url_shows_its_output(self):
        code, _, err = self.run_cli("--", "true", mode="no-session")
        self.assertEqual(code, 3)
        self.assertIn("Please run /login", err)

    def test_sha_mismatch_fails_and_removes_branch(self):
        code, _, err = self.run_cli("--", "true", mode="wrong-sha")
        self.assertEqual(code, 1)
        self.assertIn("innego commita", err)
        self.assert_no_result_branch()

    def test_changed_command_list_fails(self):
        code, _, err = self.run_cli("--", "false", mode="wrong-commands")
        self.assertEqual(code, 1)
        self.assertIn("lista poleceń", err)

    def test_empty_commands_are_rejected_before_start(self):
        for command in ("", "   ", "# x", " \n# x\n"):
            with self.subTest(command=command):
                code, out, err = self.run_cli("--", "true", command)
                self.assertEqual((code, out), (3, ""))
                self.assertIn("puste polecenie", err)

    def test_dockerd_starts_even_when_commands_do_not_mention_docker(self):
        self.docker_up.unlink()
        self.assertEqual(self.run_cli("--", "true")[0], 0)
        self.assertTrue(self.docker_up.exists())

    def test_progress_bar_keeps_only_its_last_state(self):
        _, out, _ = self.run_cli("--", "printf '10%%\\r99%%\\ndone\\r\\n'")
        self.assertIn("\n99%\ndone\n→ kod 0", out)

    def test_interrupt_while_waiting_prints_session_and_cleanup(self):
        with mock.patch.object(cloud, "_wait_for_result", side_effect=KeyboardInterrupt):
            code, _, err = self.run_cli("--", "true", mode="silent")
        self.assertEqual(code, 130)
        self.assertIn(URL, err)
        self.assertRegex(err, "git push origin --delete claude/kit-cloud/[0-9a-f]+")

    def test_interrupt_during_launch_prints_cleanup(self):
        with mock.patch.object(cloud, "start_session", side_effect=KeyboardInterrupt):
            code, _, err = self.run_cli("--", "true")
        self.assertEqual(code, 130)
        self.assertIn("git push origin --delete", err)

    def failing_fetch(self, failures: int):
        """`_git`, w którym pierwsze `failures` pobrań wyniku kończy się błędem sieci."""
        real, left = cloud._git, [failures]

        def fake(repo, *args, **kwargs):
            if args[0] == "fetch" and left[0]:
                left[0] -= 1
                raise cloud.CloudError("git fetch: sieć")
            return real(repo, *args, **kwargs)

        return mock.patch.multiple(cloud, _git=fake, _FETCH_RETRY_SECONDS=(0, 0, 0))

    def test_result_fetch_is_retried(self):
        with self.failing_fetch(3):
            self.assertEqual(self.run_cli("--", "true")[0], 0)
        self.assert_no_result_branch()

    def test_unreadable_result_prints_how_to_read_and_clean_it(self):
        with self.failing_fetch(4):
            code, _, err = self.run_cli("--", "true")
        self.assertEqual(code, 1)
        self.assertRegex(err, r"git fetch origin refs/heads/\S+ && git show [0-9a-f]{40}:result\.json")
        self.assertIn("git push origin --delete", err)
        self.assertIn("refs/heads/claude/kit-cloud/", self.git("ls-remote", "origin"))

    def test_usage_errors_are_not_reported_as_timeout(self):
        for args in ([], ["--timeout", "0", "--", "true"], ["--timeout", "nan", "--", "true"],
                     ["--bogus", "--", "true"]):
            with self.subTest(args=args), self.assertRaises(SystemExit) as raised:
                self.run_cli(*args)
            self.assertEqual(raised.exception.code, 3)


class CloudResultTest(unittest.TestCase):
    def test_malformed_results_fail(self):
        bad_code = {"sha": "a", "commands": [{"command": "x", "exit_code": None, "tail": []}]}
        for raw in ("not json", "[]", json.dumps(bad_code), json.dumps({"sha": "a", "commands": []}),
                    json.dumps({"sha": "a", "commands": [], "error": "git fetch"})):
            with self.subTest(raw=raw), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cloud._report(raw, "a", ["x"]), 1)

    def test_output_is_stripped_of_terminal_sequences(self):
        entry = {"command": "x", "exit_code": 0, "tail": ["\x1b]0;title\x07\x1b[31mred\x1b[0m"]}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cloud._report(json.dumps({"sha": "a", "commands": [entry]}), "a", ["x"]), 0)
        self.assertIn("\nred\n", out.getvalue())


if __name__ == "__main__":
    unittest.main()
