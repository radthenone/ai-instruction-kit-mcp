"""Testy modułu ``guides.github_api`` — wykrywanie sesji chmury i mapowanie REST (#906)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from guides.github_api import (  # noqa: E402
    fetch_rest_pages,
    gh_env,
    is_cloud_session,
    parse_github_repo,
    is_graphql_blocked_error,
    map_check_runs,
    map_commit_statuses,
    map_latest_reviews,
    map_rest_issue,
    map_rest_issue_state,
    map_rest_pr,
)


class TestCloudDetection(unittest.TestCase):
    """Wykrywanie sesji chmury Claude po zmiennych środowiskowych."""

    def test_detects_claude_code_remote(self) -> None:
        self.assertTrue(is_cloud_session({"CLAUDE_CODE_REMOTE": "true"}))
        self.assertTrue(is_cloud_session({"CLAUDE_CODE_REMOTE": "1"}))
        self.assertTrue(is_cloud_session({"CLAUDE_CODE_REMOTE": "TRUE"}))
        self.assertTrue(is_cloud_session({"CLAUDE_CODE_REMOTE": " yes "}))

    def test_detects_proxy_injected_token(self) -> None:
        self.assertTrue(is_cloud_session({"GH_TOKEN": "proxy-injected"}))
        self.assertTrue(is_cloud_session({"GITHUB_TOKEN": "proxy-injected"}))

    def test_returns_false_outside_cloud(self) -> None:
        self.assertFalse(is_cloud_session({}))
        self.assertFalse(is_cloud_session({"CLAUDE_CODE_REMOTE": "false"}))
        self.assertFalse(is_cloud_session({"CLAUDE_CODE_REMOTE": "0"}))
        self.assertFalse(is_cloud_session({"GH_TOKEN": "ghp_real_token"}))

    def test_detects_graphql_blocked_error(self) -> None:
        self.assertTrue(
            is_graphql_blocked_error(
                "HTTP 403: GitHub GraphQL is not available from Claude Code sessions; use the REST API"
            )
        )
        self.assertTrue(
            is_graphql_blocked_error(
                "This GraphQL query is not enabled for this session — only the pinned set of PR-review operations is served."
            )
        )
        self.assertFalse(is_graphql_blocked_error("HTTP 404: Not Found"))
        self.assertFalse(is_graphql_blocked_error(""))


class TestRestPagination(unittest.TestCase):
    """Paginacja odpowiedzi REST z opcjonalnym filtrowaniem PR-ów."""

    def test_stops_on_short_page(self) -> None:
        calls: list[list[str]] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv)
            return json.dumps([{"number": 1}, {"number": 2}])

        items = fetch_rest_pages(
            gh_run, Path("."), "repos/{owner}/{repo}/issues?state=open", limit=100
        )
        self.assertEqual([item["number"] for item in items], [1, 2])
        self.assertEqual(len(calls), 1)
        self.assertIn("per_page=100&page=1", calls[0][2])

    def test_skips_pull_requests_and_fetches_next_page(self) -> None:
        page1 = [{"number": i, "pull_request": {}} for i in range(1, 100)] + [{"number": 100}]
        page2 = [{"number": 101}, {"number": 102}]
        calls: list[str] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv[2])
            if argv[2].endswith("&page=1"):
                return json.dumps(page1)
            return json.dumps(page2)

        items = fetch_rest_pages(
            gh_run,
            Path("."),
            "repos/{owner}/{repo}/issues?state=open",
            limit=2,
            exclude_prs=True,
        )
        self.assertEqual([item["number"] for item in items], [100, 101])
        self.assertEqual(len(calls), 2)


class TestRestMapping(unittest.TestCase):
    """Mapowanie odpowiedzi REST na pola używane przez kit."""

    def test_maps_rest_issue(self) -> None:
        raw = {
            "number": 42,
            "title": "Fix bug",
            "labels": [{"name": "ready-for-agent"}, {"name": "size: S"}],
            "body": None,
            "state": "open",
        }
        self.assertEqual(
            map_rest_issue(raw),
            {
                "number": 42,
                "title": "Fix bug",
                "labels": [{"name": "ready-for-agent"}, {"name": "size: S"}],
                "body": "",
                "state": "OPEN",
            },
        )

    def test_maps_rest_issue_and_pr_states(self) -> None:
        self.assertEqual(map_rest_issue_state({"state": "open"}), "OPEN")
        self.assertEqual(map_rest_issue_state({"state": "closed"}), "CLOSED")
        self.assertEqual(
            map_rest_issue_state({"state": "closed", "pull_request": {"merged_at": "2026-01-01T00:00:00Z"}}),
            "MERGED",
        )
        self.assertEqual(
            map_rest_issue_state({"state": "closed", "pull_request": {"merged_at": None}}),
            "CLOSED",
        )

    def test_maps_rest_pr(self) -> None:
        raw = {
            "number": 7,
            "title": "feat: add rest",
            "base": {"ref": "dev"},
            "head": {"ref": "feat/7-rest", "sha": "abc123"},
            "user": {"login": "alice"},
            "state": "open",
            "draft": True,
            "mergeable": True,
            "body": "Closes #1",
        }
        self.assertEqual(
            map_rest_pr(raw),
            {
                "number": 7,
                "title": "feat: add rest",
                "baseRefName": "dev",
                "headRefName": "feat/7-rest",
                "headSha": "abc123",
                "author": {"login": "alice"},
                "state": "open",
                "isDraft": True,
                "mergeable": "MERGEABLE",
                "body": "Closes #1",
            },
        )
        self.assertEqual(map_rest_pr({**raw, "mergeable": False})["mergeable"], "CONFLICTING")
        self.assertEqual(map_rest_pr({**raw, "mergeable": None})["mergeable"], "UNKNOWN")

    def test_maps_check_runs_and_commit_statuses(self) -> None:
        runs = map_check_runs(
            {
                "check_runs": [
                    {"name": "ci", "status": "completed", "conclusion": "success"},
                    {"name": "lint", "status": "completed", "conclusion": "failure"},
                    {"name": "e2e", "status": "in_progress", "conclusion": None},
                    {"name": "docs", "status": "completed", "conclusion": "skipped"},
                    {"name": "cancel-job", "status": "completed", "conclusion": "cancelled"},
                ]
            }
        )
        self.assertEqual(
            runs,
            [
                {"name": "ci", "state": "SUCCESS", "bucket": "pass"},
                {"name": "lint", "state": "FAILURE", "bucket": "fail"},
                {"name": "e2e", "state": "IN_PROGRESS", "bucket": "pending"},
                {"name": "docs", "state": "SKIPPED", "bucket": "skipping"},
                {"name": "cancel-job", "state": "CANCELLED", "bucket": "cancel"},
            ],
        )
        statuses = map_commit_statuses(
            {
                "statuses": [
                    {"context": "deploy", "state": "success"},
                    {"context": "sec", "state": "error"},
                    {"context": "scan", "state": "pending"},
                ]
            }
        )
        self.assertEqual(
            statuses,
            [
                {"name": "deploy", "state": "SUCCESS", "bucket": "pass"},
                {"name": "sec", "state": "ERROR", "bucket": "fail"},
                {"name": "scan", "state": "PENDING", "bucket": "pending"},
            ],
        )

    def test_maps_latest_reviews_preserving_decisions_and_skipping_pending(self) -> None:
        reviews = map_latest_reviews(
            [
                {"user": {"login": "bob"}, "state": "APPROVED"},
                {"user": {"login": "bob"}, "state": "COMMENTED"},
                {"user": {"login": "carol"}, "state": "PENDING"},
                {"user": {"login": "dave"}, "state": "CHANGES_REQUESTED"},
                {"user": {"login": "dave"}, "state": "APPROVED"},
                {"user": {"login": "coderabbitai[bot]"}, "state": "COMMENTED"},
            ]
        )
        self.assertEqual(
            reviews,
            [
                {"author": {"login": "bob"}, "state": "APPROVED"},
                {"author": {"login": "dave"}, "state": "APPROVED"},
                {"author": {"login": "coderabbitai[bot]"}, "state": "COMMENTED"},
            ],
        )


class TestRepoSlugResolution(unittest.TestCase):
    """Wyliczanie ``GH_REPO`` z URL remote w sesji chmury."""

    def test_parses_standard_and_proxy_remote_urls(self) -> None:
        self.assertEqual(parse_github_repo("https://github.com/acme/demo.git"), "acme/demo")
        self.assertEqual(parse_github_repo("https://github.com/acme/demo"), "acme/demo")
        self.assertEqual(parse_github_repo("git@github.com:acme/demo.git"), "acme/demo")
        self.assertEqual(parse_github_repo("ssh://git@github.com/acme/demo.git"), "acme/demo")
        self.assertEqual(
            parse_github_repo("http://local_proxy@127.0.0.1:4000/git/acme/demo"),
            "acme/demo",
        )
        self.assertIsNone(parse_github_repo("not-a-url"))
        self.assertIsNone(parse_github_repo(""))

    def test_gh_env_sets_gh_repo_only_in_cloud_when_missing(self) -> None:
        with mock.patch("guides.github_api.resolve_repo_slug", return_value="acme/demo"):
            self.assertIsNone(gh_env(Path("."), {}))
            self.assertIsNone(
                gh_env(Path("."), {"CLAUDE_CODE_REMOTE": "true", "GH_REPO": "other/repo"})
            )
            env = gh_env(Path("."), {"CLAUDE_CODE_REMOTE": "true"})
        self.assertIsNotNone(env)
        assert env is not None
        self.assertEqual(env["GH_REPO"], "acme/demo")


if __name__ == "__main__":
    unittest.main()
