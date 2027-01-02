"""Testy jednostkowe ``kit-ai pr stats``.

Syntetyczne dane zamiast prawdziwych wywołań ``gh``.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from guides.pr_stats import (  # noqa: E402
    PR_SECTION_HEADERS,
    CheckRun,
    PRInfo,
    Review,
    fetch_prs,
    pr_stats_command,
    render_pr_report,
)


def _make_gh_run(
    prs_data: list[dict] | None = None,
    checks_data: dict[int, list[dict]] | None = None,
    reviews_data: dict[int, list[dict]] | None = None,
):
    """Fabryka fałszywego ``gh_run`` zwracającego syntetyczne dane."""
    prs_data = prs_data or []
    checks_data = checks_data or {}
    reviews_data = reviews_data or {}

    def gh_run(argv: list[str], cwd: Path) -> str:
        cmd = " ".join(argv)
        if "pr list" in cmd:
            return json.dumps(prs_data)
        if "pr checks" in cmd:
            # Odrzuć nieobsługiwane pola JSON
            if "status" in cmd or "conclusion" in cmd:
                raise RuntimeError("gh: unknown JSON fields: status, conclusion")
            for arg in argv:
                try:
                    num = int(arg)
                    if num in checks_data:
                        return json.dumps(checks_data[num])
                except (ValueError, IndexError):
                    pass
            return "[]"
        if "pr view" in cmd:
            for arg in argv:
                try:
                    num = int(arg)
                    if num in reviews_data:
                        return json.dumps({"latestReviews": reviews_data[num]})
                except (ValueError, IndexError):
                    pass
            return json.dumps({"latestReviews": []})
        return ""

    return gh_run


def _sample_pr(
    number: int = 1,
    title: str = "Test PR",
    base: str = "dev",
    head: str = "feat/test",
    author: str = "developer",
    is_draft: bool = False,
    mergeable: str = "MERGEABLE",
) -> dict:
    return {
        "number": number,
        "title": title,
        "baseRefName": base,
        "headRefName": head,
        "author": {"login": author},
        "state": "open",
        "isDraft": is_draft,
        "mergeable": mergeable,
    }


def _check(name: str, state: str = "SUCCESS", bucket: str = "pass") -> dict:
    return {"name": name, "state": state, "bucket": bucket}


def _review(login: str, state: str = "APPROVED") -> dict:
    return {"author": {"login": login}, "state": state}


class _NonCloudTestCase(unittest.TestCase):
    """Czyści zmienne sesji chmury, by testy klasycznej ścieżki ``gh`` były niezależne od hosta."""

    def setUp(self) -> None:
        super().setUp()
        env = mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": "", "GH_TOKEN": "", "GITHUB_TOKEN": ""}, clear=False)
        env.start()
        self.addCleanup(env.stop)


class TestFetchPRs(_NonCloudTestCase):
    """Testy parsowania odpowiedzi ``gh pr list``."""

    def _fetch(self, data: list[dict]) -> list[PRInfo]:
        gh = _make_gh_run(data)
        prs, _ = fetch_prs(Path("."), gh)
        return prs

    def test_empty_response_returns_empty_list(self) -> None:
        self.assertEqual(self._fetch([]), [])

    def test_parses_basic_pr(self) -> None:
        prs = self._fetch([_sample_pr(42, "My PR")])
        self.assertEqual(len(prs), 1)
        self.assertEqual(prs[0].number, 42)
        self.assertEqual(prs[0].title, "My PR")

    def test_parses_draft_flag(self) -> None:
        prs = self._fetch([_sample_pr(1, is_draft=True)])
        self.assertTrue(prs[0].is_draft)

    def test_parses_author_login(self) -> None:
        prs = self._fetch([_sample_pr(1, author="alice")])
        self.assertEqual(prs[0].author, "alice")

    def test_invalid_json_returns_empty(self) -> None:
        def bad_gh(argv, cwd):
            return "not json"
        prs, _ = fetch_prs(Path("."), bad_gh)
        self.assertEqual(prs, [])

    def test_missing_number_skipped(self) -> None:
        data = [{"title": "No number", "baseRefName": "dev", "state": "open"}]
        prs = self._fetch(data)
        self.assertEqual(prs, [])


class TestPRInfoProperties(unittest.TestCase):
    """Testy właściwości PRInfo."""

    def _pr(self, checks: list[CheckRun] | None = None, reviews: list[Review] | None = None, **kw) -> PRInfo:
        pr = PRInfo(
            number=kw.get("number", 1),
            title=kw.get("title", "X"),
            base_ref=kw.get("base_ref", "dev"),
            head_ref=kw.get("head_ref", "feat/x"),
            author=kw.get("author", "user"),
            state=kw.get("state", "open"),
            is_draft=kw.get("is_draft", False),
            mergeable=kw.get("mergeable", "MERGEABLE"),
        )
        pr.checks = checks or []
        pr.reviews = reviews or []
        return pr

    def test_checks_summary_empty(self) -> None:
        pr = self._pr()
        self.assertEqual(pr.checks_summary, "brak")

    def test_checks_summary_all_success(self) -> None:
        pr = self._pr(checks=[
            CheckRun("ci", "SUCCESS", "pass"),
            CheckRun("lint", "SUCCESS", "pass"),
        ])
        self.assertIn("✓2", pr.checks_summary)

    def test_checks_summary_has_failure(self) -> None:
        pr = self._pr(checks=[
            CheckRun("ci", "FAILURE", "fail"),
        ])
        self.assertIn("✗1", pr.checks_summary)

    def test_has_failing_checks(self) -> None:
        pr = self._pr(checks=[CheckRun("ci", "FAILURE", "fail")])
        self.assertTrue(pr.has_failing_checks)

    def test_no_failing_checks(self) -> None:
        pr = self._pr(checks=[CheckRun("ci", "SUCCESS", "pass")])
        self.assertFalse(pr.has_failing_checks)

    def test_risk_high_on_failing_checks(self) -> None:
        pr = self._pr(checks=[CheckRun("ci", "FAILURE", "fail")])
        self.assertEqual(pr.risk_level, "HIGH")

    def test_risk_high_on_changes_requested(self) -> None:
        pr = self._pr(reviews=[Review("alice", "CHANGES_REQUESTED")])
        self.assertEqual(pr.risk_level, "HIGH")

    def test_risk_high_on_conflict(self) -> None:
        pr = self._pr(mergeable="CONFLICTING")
        self.assertEqual(pr.risk_level, "HIGH")

    def test_risk_medium_pending_checks(self) -> None:
        pr = self._pr(checks=[CheckRun("ci", "PENDING", "pending")])
        self.assertEqual(pr.risk_level, "MEDIUM")

    def test_risk_medium_no_human_approval(self) -> None:
        pr = self._pr()  # brak reviews
        self.assertEqual(pr.risk_level, "MEDIUM")

    def test_risk_medium_empty_checks(self) -> None:
        """PR bez checków nie może dostać LOW nawet z akceptacją."""
        pr = self._pr(checks=[], reviews=[Review("alice", "APPROVED")])
        self.assertEqual(pr.risk_level, "MEDIUM")

    def test_risk_low_approved_all_pass(self) -> None:
        pr = self._pr(
            checks=[CheckRun("ci", "SUCCESS", "pass")],
            reviews=[Review("alice", "APPROVED")],
        )
        self.assertEqual(pr.risk_level, "LOW")

    def test_bot_review_detected(self) -> None:
        pr = self._pr(reviews=[Review("coderabbit[bot]", "APPROVED", is_bot=True)])
        self.assertTrue(pr.is_bot_reviewed)

    def test_human_approval(self) -> None:
        pr = self._pr(reviews=[Review("alice", "APPROVED", is_bot=False)])
        self.assertTrue(pr.has_human_approval)

    def test_no_human_approval_when_only_bot(self) -> None:
        pr = self._pr(reviews=[Review("coderabbit[bot]", "APPROVED", is_bot=True)])
        self.assertFalse(pr.has_human_approval)

    def test_clean_title_escapes_pipe(self) -> None:
        pr = self._pr(title="Fix A | B")
        self.assertEqual(pr.clean_title, "Fix A / B")


class TestRenderPRReport(unittest.TestCase):
    """Testy renderowania raportu PR."""

    def test_report_has_exactly_three_sections(self) -> None:
        """Raport musi zawierać dokładnie 3 sekcje z ustalonymi nagłówkami."""
        pr = PRInfo(1, "My PR", "dev", "feat/x", "alice", "open")
        pr.checks = [CheckRun("ci", "SUCCESS", "pass")]
        pr.reviews = [Review("alice", "APPROVED")]
        report = render_pr_report([pr])
        for header in PR_SECTION_HEADERS:
            self.assertIn(header, report, f"Brak nagłówka: {header!r}")

    def test_section_1_header_exact(self) -> None:
        report = render_pr_report([])
        self.assertIn("## 1. Tabela PR", report)

    def test_section_2_header_exact(self) -> None:
        report = render_pr_report([])
        self.assertIn("## 2. Analiza ryzyk", report)

    def test_section_3_header_exact(self) -> None:
        report = render_pr_report([])
        self.assertIn("## 3. Rekomendowane akcje", report)

    def test_empty_prs_still_has_three_sections(self) -> None:
        report = render_pr_report([])
        for header in PR_SECTION_HEADERS:
            self.assertIn(header, report, f"Brak nagłówka przy pustej liście: {header!r}")

    def test_pr_appears_in_table(self) -> None:
        pr = PRInfo(42, "Feature X", "dev", "feat/x", "bob", "open")
        report = render_pr_report([pr])
        self.assertIn("42", report)
        self.assertIn("Feature X", report)

    def test_high_risk_shown_in_analysis(self) -> None:
        pr = PRInfo(1, "Failing PR", "dev", "feat/x", "alice", "open", mergeable="CONFLICTING")
        report = render_pr_report([pr])
        self.assertIn("HIGH", report)

    def test_merge_ready_in_recommendations(self) -> None:
        pr = PRInfo(5, "Ready PR", "dev", "feat/x", "alice", "open", mergeable="MERGEABLE")
        pr.checks = [CheckRun("ci", "SUCCESS", "pass")]
        pr.reviews = [Review("bob", "APPROVED", is_bot=False)]
        report = render_pr_report([pr])
        self.assertIn("merge", report.lower())
        self.assertIn("5", report)

    def test_conflict_shown_in_recommendations(self) -> None:
        pr = PRInfo(3, "Conflict PR", "dev", "feat/x", "alice", "open", mergeable="CONFLICTING")
        report = render_pr_report([pr])
        self.assertIn("Konflikty", report)


class TestPRStatsCommand(_NonCloudTestCase):
    """Integracyjny test komendy ``pr_stats_command``."""

    def test_command_returns_three_sections(self) -> None:
        data = [
            _sample_pr(1, "Alpha"),
            _sample_pr(2, "Beta", is_draft=True),
        ]
        gh = _make_gh_run(data)
        result = pr_stats_command(Path("."), gh)
        for header in PR_SECTION_HEADERS:
            self.assertIn(header, result, f"Brak sekcji: {header!r}")

    def test_command_no_prs(self) -> None:
        gh = _make_gh_run([])
        result = pr_stats_command(Path("."), gh)
        self.assertIn("Brak otwartych PR", result)

    def test_command_risk_assessment_with_failing_check(self) -> None:
        data = [_sample_pr(10, "Failing", mergeable="MERGEABLE")]
        checks = {10: [_check("ci", "FAILURE", "fail")]}
        gh = _make_gh_run(data, checks)
        result = pr_stats_command(Path("."), gh)
        self.assertIn("HIGH", result)

    def test_command_handles_gh_error(self) -> None:
        def failing_gh(argv, cwd):
            raise RuntimeError("Authentication failed")

        result = pr_stats_command(Path("."), failing_gh)
        self.assertIn("Błąd GitHub CLI", result)


class TestBaseAndFailingChecks(_NonCloudTestCase):
    """Baza inna niż gałąź integracyjna i pełna liczba czerwonych checków."""

    def _pr(self, number: int, base: str, head: str) -> PRInfo:
        return PRInfo(
            number,
            f"PR {number}",
            base,
            head,
            "dev",
            "open",
            mergeable="MERGEABLE",
            checks=[CheckRun("ci", "SUCCESS", "pass")],
            reviews=[Review("alice", "APPROVED")],
        )

    def test_wrong_base_is_flagged_without_changing_risk(self) -> None:
        pr = self._pr(7, "master", "dependabot/x")
        report = render_pr_report([pr], base="dev")
        self.assertIn("`master` ⚠", report)
        self.assertIn("**Baza inna niż `dev` (1):**", report)
        self.assertIn("gh pr edit 7 --base dev", report)
        self.assertNotIn("gh pr merge 7", report)
        self.assertEqual(pr.risk_level, "LOW")

    def test_integration_and_release_prs_are_not_flagged(self) -> None:
        report = render_pr_report([self._pr(1, "dev", "feat/a"), self._pr(2, "master", "dev")], base="dev")
        self.assertNotIn("Baza inna", report)

    def test_stacked_pr_points_to_parent(self) -> None:
        report = render_pr_report([self._pr(1, "dev", "feat/a"), self._pr(2, "feat/a", "feat/b")], base="dev")
        self.assertIn("stos na #1", report)
        self.assertNotIn("gh pr edit 2", report)

    def test_command_reads_base_from_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("guides.pr_stats.base_branch", return_value=("dev", "")):
                report = pr_stats_command(Path(tmp), gh_run=_make_gh_run([_sample_pr(3, base="master")]))
        self.assertIn("gh pr edit 3 --base dev", report)

    def test_truncated_failing_checks_show_remaining_count(self) -> None:
        pr = self._pr(1, "dev", "feat/a")
        pr.checks = [CheckRun(f"c{i}", "FAILURE", "fail") for i in range(5)]
        self.assertIn("c0, c1, c2 … +2", render_pr_report([pr]))
        pr.checks = pr.checks[:3]
        self.assertNotIn("… +", render_pr_report([pr]))


class TestCloudRestPRStats(unittest.TestCase):
    """Ścieżka REST dla ``pr_stats`` w chmurze Claude (#906)."""

    def test_pr_stats_reads_prs_checks_and_reviews_via_rest_in_cloud(self) -> None:
        import os
        calls: list[list[str]] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv)
            if argv[1] != "api":
                raise AssertionError(f"non-REST call in cloud: {argv}")
            if "pulls?state=open" in argv[2]:
                # Lista REST nie zwraca pola ``mergeable`` — przychodzi z ``GET /pulls/{n}``.
                return json.dumps([{
                    "number": 10,
                    "title": "feat: rest",
                    "base": {"ref": "dev"},
                    "head": {"ref": "feat/10-rest", "sha": "deadbeef"},
                    "user": {"login": "alice"},
                    "state": "open",
                    "draft": False,
                }])
            if argv[2] == "repos/{owner}/{repo}/pulls/10":
                return json.dumps({"number": 10, "head": {"sha": "deadbeef"}, "mergeable": True})
            if "commits/deadbeef/check-runs" in argv[2]:
                return json.dumps({"check_runs": [{"name": "ci", "status": "completed", "conclusion": "success"}]})
            if "commits/deadbeef/status" in argv[2]:
                return json.dumps({"statuses": [{"context": "legacy", "state": "success"}]})
            if "pulls/10/reviews" in argv[2]:
                return json.dumps([
                    {"user": {"login": "bob"}, "state": "APPROVED"},
                    {"user": {"login": "bob"}, "state": "COMMENTED"},
                ])
            raise AssertionError(f"unexpected endpoint: {argv}")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False), mock.patch("guides.pr_stats.base_branch", return_value=("dev", "")):
            report = pr_stats_command(Path(tmp), gh_run=gh_run)
        self.assertIn("✓2", report)
        self.assertIn("approved:1", report)
        self.assertIn("LOW", report)
        self.assertTrue(all(call[1] == "api" for call in calls))


    def test_pr_stats_fetches_conflicting_mergeable_from_pr_detail(self) -> None:
        import os

        def gh_run(argv: list[str], cwd: Path) -> str:
            if "pulls?state=open" in argv[2]:
                return json.dumps([{
                    "number": 11,
                    "title": "fix: conflict",
                    "base": {"ref": "dev"},
                    "head": {"ref": "fix/11-conflict", "sha": "cafebabe"},
                    "user": {"login": "alice"},
                    "state": "open",
                    "draft": False,
                }])
            if argv[2] == "repos/{owner}/{repo}/pulls/11":
                return json.dumps({"number": 11, "head": {"sha": "cafebabe"}, "mergeable": False})
            if "check-runs" in argv[2]:
                return json.dumps({"check_runs": [{"name": "ci", "status": "completed", "conclusion": "success"}]})
            if "/status" in argv[2]:
                return json.dumps({"statuses": []})
            if "reviews" in argv[2]:
                return json.dumps([{"user": {"login": "bob"}, "state": "APPROVED"}])
            raise AssertionError(f"unexpected endpoint: {argv}")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False), mock.patch("guides.pr_stats.base_branch", return_value=("dev", "")):
            report = pr_stats_command(Path(tmp), gh_run=gh_run)
        self.assertIn("konflikt", report.lower())
        self.assertIn("HIGH", report)

    def test_pr_checks_does_not_keep_partial_green_status_when_check_runs_fail(self) -> None:
        import os
        from guides.pr_stats import fetch_pr_checks

        pr = PRInfo(12, "PR", "dev", "feat/12", "alice", "open", head_sha="abcd", mergeable="MERGEABLE")

        def gh_run(argv: list[str], cwd: Path) -> str:
            if "check-runs" in argv[2]:
                raise RuntimeError("HTTP 502")
            if "/status" in argv[2]:
                return json.dumps({"statuses": [{"context": "legacy", "state": "success"}]})
            raise AssertionError(f"unexpected endpoint: {argv}")

        with mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False):
            fetch_pr_checks(pr, Path("."), gh_run=gh_run)
        self.assertEqual(pr.checks, [])
        self.assertEqual(pr.risk_level, "MEDIUM")


if __name__ == "__main__":
    unittest.main()
