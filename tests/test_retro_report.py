"""``kit-ai retro report`` — progi sesji i repo (#373, część (c) #338).

Fikstury to syntetyczne wpisy ``finding`` w kształcie zapisu ``kit-ai retro scan``
w ``<cache>/<repo>/<sesja>.jsonl``. Żadna prawdziwa wiadomość z sesji nie trafia do repo.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from guides import cli, retro_report

FP_GUARD = "0123456789abcdef"
FP_TOOL = "fedcba9876543210"


def _finding(fingerprint: str, *, count: int = 1, replay: str = "deny") -> dict:
    return {
        "type": "finding",
        "kind": "guard_deny",
        "fingerprint": fingerprint,
        "guard": "git-guard",
        "tool": "Bash",
        "count": count,
        "replay": replay,
        "evidence": "git-guard: syntetyczna odmowa z fikstury",
    }


def _write_session(
    cache: Path,
    repo: str,
    session: str,
    findings: list[dict],
    *,
    kit_sha: str = "aaaaaaaaaaaa",
    scanned_at: str | None = None,
) -> Path:
    session_record: dict = {"type": "session", "repo": repo, "session": session, "findings": len(findings)}
    if scanned_at is not None:
        session_record["scanned_at"] = scanned_at
    records: list[dict] = [session_record]
    records += [{**finding, "repo": repo, "session": session, "kit_sha": kit_sha} for finding in findings]
    path = cache / repo / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return path


def _issues(*bodies: str) -> str:
    """Wyjście ``gh api --jq '.[].body'``: body kolejnych issue, linia po linii."""
    return "\n".join(bodies)


def _issue_payload(
    body: str, *, state: str = "open", labels: list[str] | None = None, closed_at: str | None = None
) -> str:
    """Jedna strona ``gh api --jq`` z issue: stan, etykiety, ``closed_at`` i body (format z #706)."""
    return json.dumps(
        [{"state": state, "closed_at": closed_at, "labels": [{"name": name} for name in labels or []], "body": body}]
    )


def _marker(fingerprint: str) -> str:
    return f"Opis karty\n\n<!-- retro-fingerprint: {fingerprint} -->\n"


def _no_open_issues(argv: list[str], cwd: Path) -> str:
    return ""


class ThresholdTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache = self.root / "cache"
        self.workspace = self.root / "kit"
        self.workspace.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _report(self) -> str:
        return retro_report.report_command(self.workspace, cache_root=self.cache, gh_run=_no_open_issues)

    def test_empty_cache_says_so(self) -> None:
        self.assertIn("brak znalezisk", self._report())

    def test_three_sessions_in_one_repo_reach_the_threshold(self) -> None:
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)])
        self.assertIn(FP_GUARD, self._report())

    def test_two_sessions_in_one_repo_stay_below_the_threshold(self) -> None:
        for session in ("s1", "s2"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)])
        report = self._report()
        self.assertNotIn(FP_GUARD, report)
        self.assertIn("Brak propozycji", report)

    def test_two_repos_reach_the_threshold_with_one_session_each(self) -> None:
        _write_session(self.cache, "alpha", "s1", [_finding(FP_GUARD)])
        _write_session(self.cache, "beta", "s2", [_finding(FP_GUARD)])
        self.assertIn(FP_GUARD, self._report())

    def test_sessions_without_the_finding_do_not_count(self) -> None:
        """Repo ma cztery sesje, ale znalezisko jest tylko w jednej — próg dotyczy wystąpień znaleziska."""
        _write_session(self.cache, "alpha", "s1", [_finding(FP_GUARD)])
        _write_session(self.cache, "alpha", "s2", [_finding(FP_TOOL)])
        _write_session(self.cache, "alpha", "s3", [_finding(FP_TOOL)])
        _write_session(self.cache, "alpha", "s4", [])
        self.assertNotIn(FP_GUARD, self._report())

    def test_count_sums_occurrences_across_sessions(self) -> None:
        for session, count in (("s1", 2), ("s2", 1), ("s3", 4)):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD, count=count)])
        self.assertIn("wystąpienia: 7", self._report())

    def test_proposal_shows_replay_status_and_kit_versions(self) -> None:
        _write_session(self.cache, "alpha", "s1", [_finding(FP_GUARD, replay="deny")], kit_sha="aaaaaaaaaaaa")
        _write_session(self.cache, "alpha", "s2", [_finding(FP_GUARD, replay="unknown")], kit_sha="bbbbbbbbbbbb")
        _write_session(self.cache, "alpha", "s3", [_finding(FP_GUARD, replay="deny")], kit_sha="bbbbbbbbbbbb")
        report = self._report()
        self.assertIn("replay: deny, unknown", report)
        self.assertIn("kit: aaaaaaaaaaaa, bbbbbbbbbbbb", report)

    def test_malformed_lines_and_staging_files_are_not_counted(self) -> None:
        """Uszkodzona linia nie wywala raportu, a plik ``.tmp`` po przerwanym zapisie nie liczy się jako sesja."""
        _write_session(self.cache, "alpha", "s1", [_finding(FP_GUARD)])
        _write_session(self.cache, "alpha", "s2", [_finding(FP_GUARD)])
        broken = _write_session(self.cache, "alpha", "s3", [_finding(FP_GUARD)])
        broken.write_text(broken.read_text(encoding="utf-8") + "{nie json\n", encoding="utf-8")
        _write_session(self.cache, "beta", "s4", [_finding(FP_TOOL)])
        for staging_name in ("s5.jsonl.tmp", "s6.jsonl.tmp"):
            staging = self.cache / "beta" / staging_name
            staging.write_text(json.dumps(_finding(FP_TOOL)) + "\n", encoding="utf-8")
        report = self._report()
        self.assertIn(FP_GUARD, report)
        self.assertNotIn(FP_TOOL, report)


class DedupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache = self.root / "cache"
        self.workspace = self.root / "kit"
        self.workspace.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _report(self, issues: str = "") -> str:
        return retro_report.report_command(self.workspace, cache_root=self.cache, gh_run=lambda argv, cwd: issues)

    def _three_sessions(self, *fingerprints: str) -> None:
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(fp) for fp in fingerprints])

    def test_issue_with_marker_drops_the_proposal(self) -> None:
        self._three_sessions(FP_GUARD)
        report = self._report(_issue_payload(_marker(FP_GUARD)))
        self.assertNotIn(FP_GUARD, report)
        self.assertIn("pominięte (issue z markerem): 1", report)
        self.assertIn("propozycje 0", report)

    def test_other_fingerprints_are_still_proposed(self) -> None:
        self._three_sessions(FP_GUARD, FP_TOOL)
        report = self._report(_issue_payload(_marker(FP_GUARD)))
        self.assertNotIn(FP_GUARD, report)
        self.assertIn(FP_TOOL, report)
        self.assertIn("pominięte (issue z markerem): 1", report)

    def test_marker_must_carry_a_full_fingerprint(self) -> None:
        self._three_sessions(FP_GUARD)
        self.assertIn(FP_GUARD, self._report(_issue_payload("<!-- retro-fingerprint: 0123 -->")))

    def test_github_is_asked_for_issues_in_every_state_across_pages(self) -> None:
        """ADR-0017: zamknięte issue też wyciszają, a lista nie jest ucinana na jednej stronie."""
        self._three_sessions(FP_GUARD)
        gh_run = mock.Mock(return_value="")
        retro_report.report_command(self.workspace, cache_root=self.cache, gh_run=gh_run)
        gh_run.assert_called_once()
        argv, cwd = gh_run.call_args.args
        self.assertEqual(argv[:3], ["gh", "api", "--paginate"])
        self.assertIn("state=all", argv[3])
        self.assertEqual(argv[argv.index("--jq") + 1], retro_report._ISSUES_JQ)
        self.assertEqual(cwd, self.workspace)

    def test_markers_from_every_page_drop_their_proposals(self) -> None:
        """``--paginate`` skleja strony; marker z drugiej strony liczy się tak samo."""
        self._three_sessions(FP_GUARD, FP_TOOL)
        pages = _issue_payload(_marker(FP_GUARD)) + "\n" + _issue_payload(_marker(FP_TOOL))
        report = self._report(pages)
        self.assertNotIn(FP_GUARD, report)
        self.assertNotIn(FP_TOOL, report)
        self.assertIn("pominięte (issue z markerem): 2", report)

    def test_large_issue_list_is_not_refused(self) -> None:
        self._three_sessions(FP_GUARD)
        self.assertIn(FP_GUARD, self._report(_issues(*["x"] * 1500)))

    def test_github_is_not_asked_without_candidates(self) -> None:
        _write_session(self.cache, "alpha", "s1", [_finding(FP_GUARD)])
        gh_run = mock.Mock(return_value="")
        retro_report.report_command(self.workspace, cache_root=self.cache, gh_run=gh_run)
        gh_run.assert_not_called()

    def test_missing_gh_refuses_the_report_instead_of_listing_duplicates(self) -> None:
        self._three_sessions(FP_GUARD)
        with mock.patch("guides.retro_report.subprocess.run", side_effect=OSError("brak gh")):
            with self.assertRaises(ValueError) as context:
                retro_report.report_command(self.workspace, cache_root=self.cache)
        self.assertIn("gh", str(context.exception))

    def test_gh_output_is_decoded_as_utf8_whatever_the_locale(self) -> None:
        """Body issue mają polskie znaki; dekodowanie kodowaniem systemu (cp1250) wywracało raport."""
        self._three_sessions(FP_GUARD)
        done = subprocess.CompletedProcess([], 0, stdout=_issue_payload(_marker(FP_GUARD)), stderr="")
        with mock.patch("guides.retro_report.subprocess.run", return_value=done) as run:
            report = retro_report.report_command(self.workspace, cache_root=self.cache)
        self.assertEqual(run.call_args.kwargs.get("encoding"), "utf-8")
        self.assertEqual(run.call_args.kwargs.get("errors"), "replace")
        self.assertNotIn(f"fingerprint {FP_GUARD}", report)

    def test_proposal_carries_marker_for_the_card(self) -> None:
        self._three_sessions(FP_GUARD)
        self.assertIn(f"<!-- retro-fingerprint: {FP_GUARD} -->", self._report())

    def test_proposal_names_both_card_routes(self) -> None:
        self._three_sessions(FP_GUARD)
        report = self._report()
        self.assertIn("/kit-ai:create-task", report)
        self.assertIn("/kit-ai:kit-project-edit", report)

    def test_proposal_omits_kit_project_edit_when_deselected(self) -> None:
        profile = self.workspace / ".ai" / "project.profile.yaml"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text("language: pl\ncommands: [create-task]\n", encoding="utf-8")
        self._three_sessions(FP_GUARD)
        report = self._report()
        self.assertIn("/kit-ai:create-task", report)
        self.assertNotIn("kit-project-edit", report)

    def test_proposal_keeps_both_routes_without_commands_key(self) -> None:
        profile = self.workspace / ".ai" / "project.profile.yaml"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text("language: pl\n", encoding="utf-8")
        self._three_sessions(FP_GUARD)
        report = self._report()
        self.assertIn("/kit-ai:create-task", report)
        self.assertIn("/kit-ai:kit-project-edit", report)

    def test_closed_issue_silences_only_signals_before_closing(self) -> None:
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)], scanned_at="2026-01-01T00:00:00+00:00")
        report = self._report(_issue_payload(_marker(FP_GUARD), state="closed", closed_at="2026-02-01T00:00:00Z"))
        self.assertNotIn(f"fingerprint {FP_GUARD}", report)
        self.assertIn("pominięte (issue z markerem): 1", report)

    def test_closed_issue_does_not_silence_regression_after_closing(self) -> None:
        """Sygnały po zamknięciu (i z nowszego kit_sha) to powrót regresji: propozycja wraca (#706)."""
        for session in ("s1", "s2", "s3"):
            _write_session(
                self.cache,
                "alpha",
                session,
                [_finding(FP_GUARD)],
                kit_sha="bbbbbbbbbbbb",
                scanned_at="2026-03-01T00:00:00+00:00",
            )
        report = self._report(_issue_payload(_marker(FP_GUARD), state="closed", closed_at="2026-02-01T00:00:00Z"))
        self.assertIn(f"fingerprint {FP_GUARD}", report)
        self.assertIn("propozycje 1", report)

    def test_mixed_signals_around_closing_still_propose_regression(self) -> None:
        _write_session(self.cache, "alpha", "s1", [_finding(FP_GUARD)], scanned_at="2026-01-01T00:00:00+00:00")
        _write_session(self.cache, "alpha", "s2", [_finding(FP_GUARD)], scanned_at="2026-01-15T00:00:00+00:00")
        _write_session(self.cache, "alpha", "s3", [_finding(FP_GUARD)], scanned_at="2026-03-01T00:00:00+00:00")
        report = self._report(_issue_payload(_marker(FP_GUARD), state="closed", closed_at="2026-02-01T00:00:00Z"))
        self.assertIn(f"fingerprint {FP_GUARD}", report)

    def test_wontfix_issue_silences_even_signals_after_closing(self) -> None:
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)], scanned_at="2026-03-01T00:00:00+00:00")
        payload = _issue_payload(
            _marker(FP_GUARD), state="closed", labels=["wontfix"], closed_at="2026-02-01T00:00:00Z"
        )
        report = self._report(payload)
        self.assertNotIn(f"fingerprint {FP_GUARD}", report)
        self.assertIn("pominięte (issue z markerem): 1", report)

    def test_closed_issue_without_scanned_at_silences_like_pre_close(self) -> None:
        """Brak `scanned_at` w cache: nieznany wiek sygnału liczy się jak „sprzed zamknięcia” (#706)."""
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)])
        report = self._report(_issue_payload(_marker(FP_GUARD), state="closed", closed_at="2026-02-01T00:00:00Z"))
        self.assertNotIn(f"fingerprint {FP_GUARD}", report)
        self.assertIn("pominięte (issue z markerem): 1", report)

    def test_closed_issue_without_closed_at_silences(self) -> None:
        """`closed_at` nieznane (None): zamknięte issue wycisza, jak brak czasu sygnałów."""
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)], scanned_at="2026-03-01T00:00:00+00:00")
        report = self._report(_issue_payload(_marker(FP_GUARD), state="closed", closed_at=None))
        self.assertNotIn(f"fingerprint {FP_GUARD}", report)

    def test_open_issue_still_silences_signals_after_its_creation(self) -> None:
        for session in ("s1", "s2", "s3"):
            _write_session(self.cache, "alpha", session, [_finding(FP_GUARD)], scanned_at="2026-03-01T00:00:00+00:00")
        report = self._report(_issue_payload(_marker(FP_GUARD), state="open"))
        self.assertNotIn(f"fingerprint {FP_GUARD}", report)


class ParseIssueMarkersTests(unittest.TestCase):
    def test_collects_markers_from_every_issue_body(self) -> None:
        payload = _issues(_marker(FP_GUARD), "bez markera", _marker(FP_TOOL))
        self.assertEqual(retro_report.parse_issue_markers(payload), {FP_GUARD, FP_TOOL})

    def test_output_without_markers_contributes_nothing(self) -> None:
        self.assertEqual(retro_report.parse_issue_markers("null\nbez markera"), set())

    def test_parse_issues_reads_one_json_object_per_line(self) -> None:
        """``gh --jq '.[] | {...}'`` zwraca obiekt na wiersz (potwierdzone na żywym gh, #706)."""
        line_guard = json.dumps(
            {"state": "closed", "closed_at": "2026-02-01T00:00:00Z", "labels": ["wontfix"], "body": _marker(FP_GUARD)}
        )
        line_tool = json.dumps({"state": "open", "closed_at": None, "labels": [], "body": _marker(FP_TOOL)})
        markers = retro_report.parse_issues(f"{line_guard}\n{line_tool}")
        self.assertEqual({m.fingerprint for m in markers}, {FP_GUARD, FP_TOOL})
        by_fp = {m.fingerprint: m for m in markers}
        self.assertEqual(by_fp[FP_GUARD].state, "closed")
        self.assertEqual(by_fp[FP_GUARD].labels, frozenset({"wontfix"}))
        self.assertEqual(by_fp[FP_GUARD].closed_at, "2026-02-01T00:00:00Z")


def _run_cli(*argv: str, env: dict[str, str]) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.dict(os.environ, env, clear=False):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = cli.main(list(argv))
    return code, out.getvalue()


class RetroReportCliTests(unittest.TestCase):
    def test_report_reads_every_repo_cache_under_xdg_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            workspace = Path(tmp) / "kit"
            workspace.mkdir()
            cache = xdg / "kit-ai" / "retro"
            _write_session(cache, "alpha", "s1", [_finding(FP_GUARD)])
            _write_session(cache, "beta", "s2", [_finding(FP_GUARD)])
            with mock.patch("guides.retro_report.issue_markers", return_value=[]) as dedup:
                code, out = _run_cli("retro", "report", str(workspace), env={"XDG_CACHE_HOME": str(xdg)})
            self.assertEqual(code, 0, out)
            self.assertIn(FP_GUARD, out)
            dedup.assert_called_once()

    def test_report_without_findings_exits_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code, out = _run_cli("retro", "report", tmp, env={"XDG_CACHE_HOME": tmp})
            self.assertEqual(code, 0, out)
            self.assertIn("brak znalezisk", out)

    def test_github_refusal_exits_with_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xdg = Path(tmp) / "xdg"
            workspace = Path(tmp) / "kit"
            workspace.mkdir()
            cache = xdg / "kit-ai" / "retro"
            for session in ("s1", "s2", "s3"):
                _write_session(cache, "alpha", session, [_finding(FP_GUARD)])
            with mock.patch("guides.retro_report.subprocess.run", side_effect=OSError("brak gh")):
                code, out = _run_cli("retro", "report", str(workspace), env={"XDG_CACHE_HOME": str(xdg)})
            self.assertEqual(code, 1)
            self.assertIn("gh", out)


if __name__ == "__main__":
    unittest.main()
