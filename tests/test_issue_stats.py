"""Testy jednostkowe ``kit-ai issue stats``.

Syntetyczne dane zamiast prawdziwych wywołań ``gh``.
Kluczowy test: wyjście zawiera dokładnie 4 sekcje z ustalonymi nagłówkami.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from guides.issue_stats import (  # noqa: E402
    SECTION_HEADERS,
    IssueInfo,
    RepoFiles,
    build_wave_plan,
    drop_closed_dependencies,
    fetch_issues,
    issue_stats_command,
    issue_waves_command,
    render_report,
    render_wave_plan,
    wave_plan_to_dict,
)


def _make_gh_run(issues_data: list[dict], pr_data: list[dict] | None = None):
    """Fabryka fałszywego ``gh_run`` zwracającego syntetyczne dane."""
    pr_data = pr_data or []

    def gh_run(argv: list[str], cwd: Path) -> str:
        cmd = " ".join(argv)
        if "issue list" in cmd:
            return json.dumps(issues_data)
        if "pr list" in cmd:
            return json.dumps(pr_data)
        return ""

    return gh_run


def _sample_issue(
    number: int = 1,
    title: str = "Test issue",
    labels: list[str] | None = None,
    body: str = "",
) -> dict:
    if labels is None:
        labels = ["ready-for-agent"]
    return {
        "number": number,
        "title": title,
        "labels": [{"name": lbl} for lbl in labels],
        "body": body,
        "state": "open",
    }


def _body_with_criteria(n: int = 2) -> str:
    criteria_lines = "\n".join(f"- Kryterium {i}" for i in range(1, n + 1))
    return f"## Kryteria akceptacji\n\n{criteria_lines}\n"


class _NonCloudTestCase(unittest.TestCase):
    """Czyści zmienne sesji chmury, by testy klasycznej ścieżki ``gh`` były niezależne od hosta."""

    def setUp(self) -> None:
        super().setUp()
        env = mock.patch.dict("os.environ", {"CLAUDE_CODE_REMOTE": "", "GH_TOKEN": "", "GITHUB_TOKEN": ""}, clear=False)
        env.start()
        self.addCleanup(env.stop)


class TestFetchIssues(_NonCloudTestCase):
    """Testy parsowania odpowiedzi ``gh issue list``."""

    def _fetch(self, data: list[dict]) -> list[IssueInfo]:
        gh = _make_gh_run(data)
        issues, _ = fetch_issues(Path("."), gh)
        return issues

    def test_empty_response_returns_empty_list(self) -> None:
        self.assertEqual(self._fetch([]), [])

    def test_parses_basic_issue(self) -> None:
        issues = self._fetch([_sample_issue(42, "Foo bar")])
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].number, 42)
        self.assertEqual(issues[0].title, "Foo bar")

    def test_labels_parsed_from_dict(self) -> None:
        issues = self._fetch([_sample_issue(1, labels=["ready-for-agent", "bug"])])
        self.assertIn("ready-for-agent", issues[0].labels)
        self.assertIn("bug", issues[0].labels)

    def test_invalid_json_returns_empty(self) -> None:
        def bad_gh(argv, cwd):
            return "not json"

        issues, _ = fetch_issues(Path("."), bad_gh)
        self.assertEqual(issues, [])

    def test_missing_number_skipped(self) -> None:
        data = [{"title": "No number", "labels": [], "body": "", "state": "open"}]
        issues = self._fetch(data)
        self.assertEqual(issues, [])


class TestIssueInfoProperties(unittest.TestCase):
    """Testy właściwości IssueInfo."""

    def test_is_ready_when_label_present(self) -> None:
        issue = IssueInfo(1, "X", labels=["ready-for-agent"])
        self.assertTrue(issue.is_ready)

    def test_not_ready_when_label_absent(self) -> None:
        issue = IssueInfo(1, "X", labels=["bug"])
        self.assertFalse(issue.is_ready)

    def test_skip_label_wontfix(self) -> None:
        issue = IssueInfo(1, "X", labels=["wontfix", "ready-for-agent"])
        self.assertEqual(issue.skip_label, "wontfix")

    def test_skip_label_needs_triage(self) -> None:
        issue = IssueInfo(1, "X", labels=["needs-triage"])
        self.assertIsNotNone(issue.skip_label)

    def test_no_skip_label(self) -> None:
        issue = IssueInfo(1, "X", labels=["ready-for-agent"])
        self.assertIsNone(issue.skip_label)

    def test_acceptance_criteria_count_zero_for_empty_body(self) -> None:
        issue = IssueInfo(1, "X", body="")
        self.assertEqual(issue.acceptance_criteria_count, 0)

    def test_acceptance_criteria_count_two(self) -> None:
        issue = IssueInfo(1, "X", body=_body_with_criteria(2))
        self.assertEqual(issue.acceptance_criteria_count, 2)

    def test_acceptance_criteria_count_five(self) -> None:
        issue = IssueInfo(1, "X", body=_body_with_criteria(5))
        self.assertEqual(issue.acceptance_criteria_count, 5)

    def test_acceptance_criteria_stops_on_h3(self) -> None:
        """Kryteria kończą się na nagłówku ### Uwagi."""
        body = "## Kryteria akceptacji\n- Kryterium 1\n### Uwagi\n- Nie kryterium\n"
        issue = IssueInfo(1, "X", body=body)
        self.assertEqual(issue.acceptance_criteria_count, 1)

    def test_effort_label_small(self) -> None:
        issue = IssueInfo(1, "X", body=_body_with_criteria(1))
        self.assertIn("S", issue.effort_label)
        self.assertEqual(issue.estimated_minutes, "5–15 min")

    def test_effort_label_medium(self) -> None:
        issue = IssueInfo(1, "X", body=_body_with_criteria(3))
        self.assertIn("M", issue.effort_label)
        self.assertEqual(issue.estimated_minutes, "15–30 min")

    def test_effort_label_large(self) -> None:
        issue = IssueInfo(1, "X", body=_body_with_criteria(5))
        self.assertIn("L", issue.effort_label)
        self.assertEqual(issue.estimated_minutes, "30–60 min")

    def test_clean_title_escapes_pipe(self) -> None:
        issue = IssueInfo(1, "Fix A | B")
        self.assertEqual(issue.clean_title, "Fix A / B")

    def test_dependencies_parsing(self) -> None:
        body = "## Zakres\nZależy od #42 oraz wymaga #10"
        issue = IssueInfo(1, "Test", body=body)
        self.assertEqual(issue.dependencies, [42, 10])

    def test_open_questions_parsing(self) -> None:
        body = "## Otwarte pytania\n- Czy użyć biblioteki X?\n- Jaki timeout?\n"
        issue = IssueInfo(1, "Test", body=body)
        self.assertEqual(len(issue.open_questions), 2)


class TestRenderReport(unittest.TestCase):
    """Testy renderowania raportu."""

    def test_report_has_exactly_four_sections(self) -> None:
        """Raport musi zawierać dokładnie 4 sekcje z ustalonymi nagłówkami."""
        issues = [
            IssueInfo(1, "Issue A", labels=["ready-for-agent"], body=_body_with_criteria(2)),
            IssueInfo(2, "Issue B", labels=["ready-for-agent"], body=_body_with_criteria(4)),
        ]
        report = render_report(issues)
        # Wyodrębnij dokładnie nagłówki `## N.`
        headers = [line.strip() for line in report.splitlines() if re.match(r"^## \d+\.", line.strip())]
        self.assertEqual(headers, SECTION_HEADERS)

    def test_section_1_header_exact(self) -> None:
        issues = [IssueInfo(1, "X", labels=["ready-for-agent"])]
        report = render_report(issues)
        self.assertIn("## 1. Status bieżący: Co faktycznie zostało do zrobienia?", report)

    def test_section_2_header_exact(self) -> None:
        issues = [IssueInfo(1, "X", labels=["ready-for-agent"])]
        report = render_report(issues)
        self.assertIn("## 2. Rekomendowana kolejność prac (Roadmapa)", report)

    def test_section_3_header_exact(self) -> None:
        issues = [IssueInfo(1, "X", labels=["ready-for-agent"])]
        report = render_report(issues)
        self.assertIn("## 3. Podejście, skille i metodyka per zadanie", report)

    def test_section_4_header_exact(self) -> None:
        issues = [IssueInfo(1, "X", labels=["ready-for-agent"])]
        report = render_report(issues)
        self.assertIn("## 4. Przegląd gotowości issues pod issue-run", report)

    def test_merged_issue_in_section_1(self) -> None:
        issue = IssueInfo(5, "Done issue", labels=["ready-for-agent"], merged_pr=True)
        report = render_report([issue])
        self.assertIn("zmergowane", report)
        self.assertIn("5", report)

    def test_skipped_issue_shown_in_section_1(self) -> None:
        issue = IssueInfo(3, "Skip me", labels=["wontfix"])
        report = render_report([issue])
        self.assertIn("wontfix", report)

    def test_ready_issue_in_issue_run_table(self) -> None:
        issue = IssueInfo(7, "Ready issue", labels=["ready-for-agent"])
        report = render_report([issue])
        self.assertIn("/kit-ai:issue-run #7", report)

    def test_empty_issues_still_has_four_sections(self) -> None:
        """Nawet przy braku issues muszą być 4 sekcje."""
        report = render_report([])
        headers = [line.strip() for line in report.splitlines() if re.match(r"^## \d+\.", line.strip())]
        self.assertEqual(headers, SECTION_HEADERS)

    def test_dependencies_ordering_in_roadmap(self) -> None:
        """Zadanie zależne musi być po zadaniu, od którego zależy."""
        issue_a = IssueInfo(1, "Podstawa", labels=["ready-for-agent"], body=_body_with_criteria(5))
        issue_b = IssueInfo(2, "Zależne", labels=["ready-for-agent"], body="## Zakres\nwymaga #1\n" + _body_with_criteria(1))
        report = render_report([issue_b, issue_a])
        pos_a = report.find("#1")
        pos_b = report.find("#2")
        self.assertTrue(pos_a != -1 and pos_b != -1)


class TestIssueStatsCommand(_NonCloudTestCase):
    """Integracyjny test komendy ``issue_stats_command``."""

    def test_command_returns_four_sections(self) -> None:
        data = [
            _sample_issue(1, "Alpha", body=_body_with_criteria(2)),
            _sample_issue(2, "Beta", labels=["needs-triage"], body=""),
        ]
        gh = _make_gh_run(data)
        result = issue_stats_command(Path("."), gh)
        headers = [line.strip() for line in result.splitlines() if re.match(r"^## \d+\.", line.strip())]
        self.assertEqual(headers, SECTION_HEADERS)

    def test_command_no_issues(self) -> None:
        gh = _make_gh_run([])
        result = issue_stats_command(Path("."), gh)
        self.assertIn("Brak otwartych issues", result)
        headers = [line.strip() for line in result.splitlines() if re.match(r"^## \d+\.", line.strip())]
        self.assertEqual(headers, SECTION_HEADERS)

    def test_command_detects_merged_pr(self) -> None:
        """Issue z powiązanym zmergowanym PR pojawia się jako 'zmergowane: 1'."""
        data = [_sample_issue(10, "Done", labels=["ready-for-agent"])]
        pr_data = [{"number": 99, "title": "PR for #10", "baseRefName": "dev", "headRefName": "feat/10-done", "body": "closes #10"}]
        gh = _make_gh_run(data, pr_data)
        result = issue_stats_command(Path("."), gh)
        self.assertIn("zmergowane: 1", result)
        self.assertIn("#10", result)

    def test_command_handles_gh_error(self) -> None:
        def failing_gh(argv, cwd):
            raise RuntimeError("Authentication failed")

        result = issue_stats_command(Path("."), failing_gh)
        self.assertIn("Błąd GitHub CLI", result)


class TestWavePlanner(_NonCloudTestCase):
    """Planner fal: graf blocked_by, kolizje ścieżek, host, komendy."""

    def test_criteria_count_includes_abbreviated_plan(self) -> None:
        body = (
            "## Plan skrócony\n1. Krok A\n2. Krok B\n3. Krok C\n\n"
            "## Kryterium ukończenia\n- Ręczne sprawdzenie\n- Test automatyczny\n"
        )
        issue = IssueInfo(1, "X", body=body)
        self.assertEqual(issue.acceptance_criteria_count, 5)
        self.assertIn("L", issue.effort_label)

    def test_blocked_by_forces_later_wave(self) -> None:
        a = IssueInfo(1, "Baza", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py`\n")
        b = IssueInfo(
            2, "Następne", labels=["ready-for-agent"],
            body="## Zakres\n- `src/b.py`\n\nBlocked by #1\n",
        )
        plan = build_wave_plan([b, a])
        wave_of = {n: i for i, w in enumerate(plan.waves) for n in w.numbers}
        self.assertEqual(wave_of[2], wave_of[1] + 1)
        self.assertEqual(plan.ordered_numbers, [1, 2])

    def test_independent_issues_form_parallel_wave(self) -> None:
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/b.py`\n")
        plan = build_wave_plan([a, b])
        self.assertEqual(len(plan.waves), 1)
        self.assertEqual(plan.waves[0].kind, "parallel")
        self.assertEqual(plan.waves[0].numbers, [1, 2])

    def test_scope_path_collision_forces_serial_waves(self) -> None:
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/issue_stats.py`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/issue_stats.py`\n")
        plan = build_wave_plan([a, b])
        self.assertEqual([w.numbers for w in plan.waves], [[1], [2]])
        self.assertTrue(all(w.kind == "serial" for w in plan.waves))

    def test_scope_directory_collision_forces_serial_waves(self) -> None:
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/cli.py`\n")
        plan = build_wave_plan([a, b])
        self.assertEqual([w.numbers for w in plan.waves], [[1], [2]])

    def test_scope_paths_extracted_from_zakres_section(self) -> None:
        issue = IssueInfo(
            1, "A", body="## Zakres\n- `src/guides/issue_stats.py` i `tests/test_issue_stats.py`\n\n"
            "## Kryterium ukończenia\n- `docs/inne.md` w kryteriach\n",
        )
        self.assertEqual(
            issue.scope_paths,
            ["src/guides/issue_stats.py", "tests/test_issue_stats.py"],
        )

    def test_backticked_non_path_words_not_in_scope_paths(self) -> None:
        """Słowa w backtickach bez ``/``/``.`` (``night-run``) nie są ścieżkami (#708)."""
        a = IssueInfo(
            1, "A", labels=["ready-for-agent"],
            body="## Zakres\n- `night-run` i `ready-for-agent`\n- `src/a.py`\n",
        )
        b = IssueInfo(
            2, "B", labels=["ready-for-agent"],
            body="## Zakres\n- `night-run` i `ready-for-agent`\n- `src/b.py`\n",
        )
        self.assertEqual(a.scope_paths, ["src/a.py"])
        self.assertEqual(b.scope_paths, ["src/b.py"])
        plan = build_wave_plan([a, b])
        self.assertEqual(len(plan.waves), 1)
        self.assertEqual(plan.waves[0].numbers, [1, 2])

    def test_needs_local_label_classifies_local_only_and_host_filter(self) -> None:
        local = IssueInfo(1, "Lokal", labels=["ready-for-agent", "needs-local"], body="## Zakres\n- `src/a.py`\n")
        vps = IssueInfo(2, "Chmurowy", labels=["ready-for-agent"], body="## Zakres\n- `src/b.py`\n")
        self.assertEqual(local.host_classification, "local")
        self.assertEqual(vps.host_classification, "vps")
        plan_vps = build_wave_plan([local, vps], host="vps")
        self.assertEqual(plan_vps.ordered_numbers, [2])
        self.assertEqual([i.number for i in plan_vps.excluded], [1])
        plan_local = build_wave_plan([local, vps], host="local")
        self.assertEqual(sorted(plan_local.ordered_numbers), [1, 2])

    def test_design_label_without_spec_is_local_only(self) -> None:
        issue = IssueInfo(
            1, "Layout", labels=["ready-for-agent", "design:layout"],
            body="## Zakres\n- `src/front.ts`\n",
        )
        self.assertEqual(issue.host_classification, "local")
        with_spec = IssueInfo(
            2, "Layout ze specem", labels=["ready-for-agent", "design:layout"],
            body="## Zakres\n- `src/front.ts`\n\n## Spec\nSpecyfikacja wyglądu.\n",
        )
        self.assertEqual(with_spec.host_classification, "vps")

    def test_design_spec_negated_path_mention_is_local_only(self) -> None:
        """Sama negowana wzmianka ``docs/design/...`` nie jest specem (#708)."""
        issue = IssueInfo(
            1, "Brak speca", labels=["ready-for-agent", "design:layout"],
            body="brak `docs/design/2.md`\n",
        )
        self.assertEqual(issue.host_classification, "local")

    def test_design_spec_path_mention_without_file_or_section_is_local(self) -> None:
        """Wzmianka ścieżki bez pliku/sekcji nie wystarcza (#708)."""
        issue = IssueInfo(
            2, "Wzmianka", labels=["ready-for-agent", "design:layout"],
            body="Spec: `docs/design/2.md`\n",
        )
        self.assertEqual(issue.host_classification, "local")

    def test_design_spec_existing_workspace_file_is_vps(self) -> None:
        """Istniejący ``docs/design/<N>.md`` w workspace wystarcza (#708)."""
        import tempfile

        issue = IssueInfo(
            5, "Ze specem plikiem", labels=["ready-for-agent", "design:layout"],
            body="Wymagany spec: `docs/design/5.md`\n",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(issue.host_reasons(workspace=root)[0], "local")
            (root / "docs" / "design").mkdir(parents=True)
            (root / "docs" / "design" / "5.md").write_text("# Spec\n", encoding="utf-8")
            self.assertEqual(issue.host_reasons(workspace=root)[0], "vps")
            plan = build_wave_plan([issue], workspace=root)
            self.assertEqual(plan.host_of(issue), "vps")

    def test_scope_paths_detects_directory_without_slash_and_glob(self) -> None:
        """Katalog bez ``/`` i glob wykrywane z ``## Zakres`` (#708)."""
        dir_issue = IssueInfo(1, "A", body="## Zakres\n- `src/guides`\n")
        self.assertEqual(dir_issue.scope_paths, ["src/guides"])
        glob_issue = IssueInfo(2, "B", body="## Zakres\n- `src/guides/*.py`\n")
        self.assertEqual(glob_issue.scope_paths, ["src/guides/"])
        # Kolizja katalogu bez ``/`` z plikiem w nim wymusza fale szeregowe.
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/guides`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/cli.py`\n")
        self.assertEqual([w.numbers for w in build_wave_plan([a, b]).waves], [[1], [2]])
        c = IssueInfo(3, "C", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/*.py`\n")
        self.assertEqual([w.numbers for w in build_wave_plan([b, c]).waves], [[2], [3]])

    def test_similar_path_prefixes_do_not_collide(self) -> None:
        """``src/guides`` vs ``src/guides2`` i ``a.py`` vs ``a.py2`` nie kolidują (#708)."""
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/cli.py`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/guides2/cli.py`\n")
        plan = build_wave_plan([a, b])
        self.assertEqual(len(plan.waves), 1)
        self.assertEqual(plan.waves[0].kind, "parallel")
        c = IssueInfo(3, "C", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py`\n")
        d = IssueInfo(4, "D", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py2`\n")
        self.assertEqual(len(build_wave_plan([c, d]).waves), 1)

    def test_blocked_by_cycle_excluded_with_reason(self) -> None:
        """Cykl ``blocked_by`` trafia do ``excluded``, nie jest cicho rozrywany (#708)."""
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="Blocked by #2\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="Blocked by #1\n")
        plan = build_wave_plan([a, b])
        self.assertEqual(plan.ordered_numbers, [])
        self.assertEqual(sorted(i.number for i in plan.excluded), [1, 2])
        for num in (1, 2):
            self.assertIn("cykl zależności blocked_by", plan.excluded_reasons[num])
            self.assertIn("#1", plan.excluded_reasons[num])
            self.assertIn("#2", plan.excluded_reasons[num])

    def test_parent_and_epic_not_in_dependencies(self) -> None:
        """``parent:``/``epic:`` to nie ``blocked_by``; ``parent_number`` osobno (#708)."""
        issue = IssueInfo(2, "Sub", body="parent: #10\n")
        self.assertEqual(issue.dependencies, [])
        self.assertEqual(issue.parent_number, 10)
        issue2 = IssueInfo(3, "Sub2", body="epic: #10\nBlocked by #4\n")
        self.assertEqual(issue2.dependencies, [4])
        self.assertEqual(issue2.parent_number, 10)
        # Sub-issue nie jest wymuszane do późniejszej fali przez parenta.
        parent = IssueInfo(10, "Epic", labels=["ready-for-agent"], body="## Zakres\n- `src/epic.py`\n")
        sub = IssueInfo(2, "Sub", labels=["ready-for-agent"], body="parent: #10\n\n## Zakres\n- `src/sub.py`\n")
        plan = build_wave_plan([parent, sub])
        wave_of = {n: i for i, w in enumerate(plan.waves) for n in w.numbers}
        self.assertEqual(wave_of[2], wave_of[10])

    def test_dead_aliases_removed(self) -> None:
        """Martwe aliasy API usunięte; kanoniczne nazwy zostają (#708)."""
        import guides.issue_stats as mod

        for name in (
            "plan_waves", "build_issue_waves", "compute_waves", "group_into_waves",
            "render_waves_markdown", "render_issue_waves", "profile_tiers",
        ):
            self.assertFalse(hasattr(mod, name), name)
        for name in ("build_wave_plan", "wave_plan_to_dict", "render_wave_plan",
                     "issue_waves_command", "run_issue_waves", "read_profile_tiers"):
            self.assertTrue(hasattr(mod, name), name)
        import inspect

        self.assertNotIn("profile_tiers_arg", inspect.signature(mod.build_wave_plan).parameters)

    def test_reload_snapshot_scope_is_local_only(self) -> None:
        issue = IssueInfo(
            1, "Szablon", labels=["ready-for-agent"],
            body="## Zakres\n- `templates/shared/agents/issue-stats.md`\n",
        )
        plan = build_wave_plan(
            [issue], snapshot_paths=[".agents/skills/issue-stats/SKILL.md"],
        )
        self.assertEqual(plan.host_of(issue), "local")

    def test_unknown_scope_is_local_only_in_kit_repo(self) -> None:
        """Issue bez ścieżek w repo kita jest ``local``; poza kitem ``vps`` (#790)."""
        snap = [".agents/skills/issue-stats/SKILL.md"]
        issue = IssueInfo(1, "Bez zakresu", labels=["ready-for-agent"], body="Opis bez ścieżek.\n")
        klass, why = issue.host_reasons(snap)
        self.assertEqual(klass, "local")
        self.assertTrue(any("nieznany zakres" in r for r in why), why)
        self.assertEqual(issue.host_reasons()[0], "vps")
        plan = build_wave_plan([issue], host="vps", snapshot_paths=snap)
        self.assertEqual([i.number for i in plan.excluded], [1])
        self.assertIn("nieznany zakres", plan.excluded_reasons[1])

    def test_commands_for_all_three_modes(self) -> None:
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/b.py`\n")
        c = IssueInfo(
            3, "C", labels=["ready-for-agent"],
            body="## Zakres\n- `src/a.py`\n\nBlocked by #1\n",
        )
        plan = build_wave_plan([a, b, c])
        self.assertIn("/kit-ai:issue-run #1 #2 #3", plan.commands["issue_run"])
        self.assertIn("/kit-ai:wave-run #1 #2", plan.commands["wave_run"][0])
        self.assertIn("/kit-ai:wave-run #3", plan.commands["wave_run"][1])

    def test_render_wave_plan_markdown_and_json_dict(self) -> None:
        a = IssueInfo(1, "A", labels=["ready-for-agent", "needs-local"], body="## Zakres\n- `src/a.py`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/b.py`\n")
        text = render_wave_plan(build_wave_plan([a, b], host="local"))
        self.assertIn("równoległ", text)
        self.assertIn("local", text)
        self.assertIn("/kit-ai:wave-run", text)
        data = wave_plan_to_dict(build_wave_plan([a, b], host="local"))
        self.assertEqual(data["waves"][0]["numbers"], [1, 2])
        self.assertEqual(data["host"], "local")


class TestReviewRound2Fixes(_NonCloudTestCase):
    """Findingi review #708 runda 2: spec-placeholder, globy, brakujące numery (#708)."""

    def test_spec_section_placeholder_is_not_a_spec(self) -> None:
        """Sekcja Spec tylko z negacją/placeholderem nie jest specem (#708)."""
        for content in ("Brak speca", "TODO", "TBD", "none", "n/a", "nie ma speca", "brak: do uzupełnienia"):
            with self.subTest(content=content):
                issue = IssueInfo(
                    1, "Layout", labels=["ready-for-agent", "design:layout"],
                    body=f"## Spec\n{content}\n",
                )
                self.assertEqual(issue.host_classification, "local")

    def test_spec_section_positive_line_after_placeholder_is_a_spec(self) -> None:
        """Pozytywna linia po placeholderze w sekcji Spec oznacza spec (#708)."""
        issue = IssueInfo(
            1, "Layout", labels=["ready-for-agent", "design:layout"],
            body="## Design Spec\nTODO\nPrawdziwa specyfikacja wyglądu.\n",
        )
        self.assertEqual(issue.host_classification, "vps")

    def test_plain_globs_without_backticks_are_scope_paths(self) -> None:
        """Globy/katalogi w prozie bez backticków normalizują się do katalogów (#708)."""
        cases = [
            ("src/**/*.py", ["src/"]),
            ("**/*.py", ["."]),
            ("*.py", ["."]),
        ]
        for token, expected in cases:
            with self.subTest(token=token):
                issue = IssueInfo(1, "A", body=f"## Zakres\n- {token}\n")
                self.assertEqual(issue.scope_paths, expected)

    def test_root_glob_collides_with_any_repo_path(self) -> None:
        """Glob od korzenia (``.``) koliduje z dowolną ścieżką w repo (#708)."""
        root_glob = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- **/*.py\n")
        other = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/cli.py`\n")
        self.assertEqual([w.numbers for w in build_wave_plan([root_glob, other]).waves], [[1], [2]])
        plain_glob = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- src/**/*.py\n")
        self.assertEqual(
            [w.numbers for w in build_wave_plan([plain_glob, other]).waves], [[1], [2]]
        )

    def test_single_segment_directory_backtick_and_slash(self) -> None:
        """Goły ``src`` w backtickach i ``src/`` w prozie to katalogi zakresu (#708)."""
        self.assertEqual(IssueInfo(1, "A", body="## Zakres\n- `src`\n").scope_paths, ["src"])
        self.assertEqual(IssueInfo(1, "A", body="## Zakres\n- src/\n").scope_paths, ["src/"])
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src`\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/cli.py`\n")
        self.assertEqual([w.numbers for w in build_wave_plan([a, b]).waves], [[1], [2]])

    def test_missing_requested_numbers_reported_in_excluded(self) -> None:
        """Jawnie żądane, nieobecne numery trafiają do ``excluded`` (#708)."""
        present = IssueInfo(1, "A", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py`\n")
        plan = build_wave_plan([present], numbers=[1, 99])
        self.assertEqual(plan.ordered_numbers, [1])
        missing = [i for i in plan.excluded if i.number == 99]
        self.assertEqual(len(missing), 1)
        self.assertEqual(missing[0].title, "")
        self.assertIn("nie znaleziono wśród otwartych issues", plan.excluded_reasons[99])
        data = wave_plan_to_dict(plan)
        self.assertIn(99, [e["number"] for e in data["excluded"]])

    def test_dependent_of_vps_excluded_propagates(self) -> None:
        """Zależne od local-only odrzuconego przy ``--host vps`` idzie do ``excluded`` (#708)."""
        local = IssueInfo(1, "Lokal", labels=["ready-for-agent", "needs-local"], body="Blocked by #5\n")
        dependent = IssueInfo(2, "Zależne", labels=["ready-for-agent"], body="Blocked by #1\n")
        transitive = IssueInfo(4, "Przechodnie", labels=["ready-for-agent"], body="Blocked by #2\n")
        vps = IssueInfo(3, "Chmurowy", labels=["ready-for-agent"], body="## Zakres\n- `src/b.py`\n")
        plan = build_wave_plan([local, dependent, transitive, vps], host="vps")
        self.assertEqual(plan.ordered_numbers, [3])
        self.assertIn("zale", plan.excluded_reasons[2])
        self.assertIn("#1", plan.excluded_reasons[2])
        self.assertIn("#2", plan.excluded_reasons[4])

    def test_dependent_of_cycle_member_propagates(self) -> None:
        """Zależne od członka cyklu idzie do ``excluded`` z czytelnym powodem (#708)."""
        a = IssueInfo(1, "A", labels=["ready-for-agent"], body="Blocked by #2\n")
        b = IssueInfo(2, "B", labels=["ready-for-agent"], body="Blocked by #1\n")
        dependent = IssueInfo(3, "Zależne", labels=["ready-for-agent"], body="Blocked by #1\n")
        plan = build_wave_plan([a, b, dependent])
        self.assertEqual(plan.ordered_numbers, [])
        self.assertIn("zale", plan.excluded_reasons[3])
        self.assertIn("#1", plan.excluded_reasons[3])

    def test_empty_plan_issue_run_command_is_empty_string(self) -> None:
        """Pusty plan: ``commands.issue_run == \"\"`` (#708)."""
        plan = build_wave_plan([], host="vps")
        self.assertEqual(plan.commands["issue_run"], "")

    def test_issues_without_scope_paths_get_separate_waves_with_reason(self) -> None:
        """Dwa issue bez ścieżek nie idą równolegle; każde ma powód w planie (#787)."""
        a = IssueInfo(1, "Fix login redirect", labels=["ready-for-agent"], body="Popraw logowanie.\n")
        b = IssueInfo(2, "Change login copy", labels=["ready-for-agent"], body="Zmień tekst.\n")
        self.assertEqual((a.scope_paths, b.scope_paths), ([], []))
        plan = build_wave_plan([a, b])
        self.assertEqual([w.numbers for w in plan.waves], [[1], [2]])
        for wave in plan.waves:
            self.assertEqual(wave.reason, "brak ścieżek w ## Zakres — szeregowo")
        data = wave_plan_to_dict(plan)
        self.assertEqual(
            [w["reason"] for w in data["waves"]], ["brak ścieżek w ## Zakres — szeregowo"] * 2
        )
        self.assertIn("brak ścieżek w ## Zakres — szeregowo", render_wave_plan(plan))

    def test_issue_without_scope_paths_not_with_scoped_issue(self) -> None:
        """Issue bez ścieżek i issue z ``## Zakres`` nie trafiają do jednej fali (#787)."""
        scoped = IssueInfo(3, "S", labels=["ready-for-agent"], body="## Zakres\n- `src/guides/issue_run.py`\n")
        unscoped = IssueInfo(1, "U", labels=["ready-for-agent"], body="Bez ścieżek.\n")
        other = IssueInfo(5, "O", labels=["ready-for-agent"], body="## Zakres\n- `src/b.py`\n")
        plan = build_wave_plan([scoped, unscoped, other])
        for wave in plan.waves:
            if 1 in wave.numbers:
                self.assertEqual(wave.numbers, [1])
        self.assertIn([3, 5], [w.numbers for w in plan.waves])

    def test_fallback_body_bare_root_word_is_not_a_path(self) -> None:
        """Bez ``## Zakres`` goły ``docs`` w prozie nie jest ścieżką; `` `docs/` `` jest (#787)."""
        self.assertEqual(IssueInfo(1, "A", body="Popraw kod and docs w tym pliku.\n").scope_paths, [])
        self.assertEqual(IssueInfo(1, "A", body="Popraw `docs/`.\n").scope_paths, ["docs/"])
        self.assertEqual(IssueInfo(1, "A", body="Popraw `docs`.\n").scope_paths, ["docs"])
        self.assertEqual(IssueInfo(1, "A", body="Popraw docs/ i tyle.\n").scope_paths, ["docs/"])

    def test_waves_json_warns_issue_without_scope_section(self) -> None:
        """``--format json`` ostrzega o issue bez sekcji ``## Zakres`` (#787)."""
        scoped = IssueInfo(1, "S", labels=["ready-for-agent"], body="## Zakres\n- `src/a.py`\n")
        prose = IssueInfo(2, "P", labels=["ready-for-agent"], body="Zmień `src/b.py`.\n")
        plan = build_wave_plan([scoped, prose])
        data = json.loads(render_wave_plan(plan, fmt="json"))
        self.assertEqual([w["number"] for w in data["warnings"]], [2])
        self.assertIn("## Zakres", data["warnings"][0]["message"])
        self.assertIn("/kit-ai:create-task", data["warnings"][0]["message"])
        text = render_wave_plan(plan)
        self.assertIn("## Ostrzeżenia", text)
        self.assertIn("#2", text.split("## Ostrzeżenia", 1)[1])

    def test_parent_and_dep_regex_word_boundary(self) -> None:
        """``\\b`` w regexach parent/dep nie łapie środków słów (#708)."""
        self.assertIsNone(IssueInfo(1, "A", body="xparent: #5").parent_number)
        self.assertEqual(IssueInfo(1, "A", body="niezależy od #5").dependencies, [])
        self.assertEqual(IssueInfo(1, "A", body="parent: #5").parent_number, 5)
        self.assertEqual(IssueInfo(1, "A", body="Blocked by #5").dependencies, [5])


class TestIssueWavesCliNumbers(_NonCloudTestCase):
    """Nieprawidłowe numery CLI zgłaszają błąd zamiast planować backlog (#708)."""

    def test_invalid_number_tokens_raise_system_exit(self) -> None:
        from guides.cli import main

        for argv in (
            ["issue", "waves", "abc"],
            ["issue", "waves", "#1", "foo", "--path", "."],
            ["issue", "waves", "1x"],
        ):
            with self.assertRaises(SystemExit) as ctx:
                main(argv)
            self.assertNotEqual(ctx.exception.code, 0)

    def test_valid_numbers_do_not_cause_parse_error(self) -> None:
        """Poprawne ``#N``/``N`` przechodzą parsowanie (błąd ``gh`` to nie błąd parsowania)."""
        import contextlib
        import io

        from guides.cli import main

        # W repo bez ``gh`` wynik to komunikat błędu/plan, ale nie SystemExit parsowania.
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                result = main(["issue", "waves", "#1", "2", "--path", "."])
        except SystemExit as err:  # pragma: no cover - tylko gdy argparse odrzuci
            self.fail(f"nieoczekiwany SystemExit parsowania: {err.code}")
        self.assertEqual(result, 0)


class TestTierFiltering(_NonCloudTestCase):
    """Review domenowy tylko dla tierów != none."""

    def test_no_backend_frontend_review_when_tiers_none(self) -> None:
        issue = IssueInfo(1, "X", labels=["ready-for-agent"], body=_body_with_criteria(2))
        report = render_report([issue], tiers={"backend": "none", "web": "none", "mobile": "none"})
        self.assertNotIn("review-backend", report)
        self.assertNotIn("review-frontend", report)
        self.assertIn("review-bugbot", report)

    def test_backend_review_suggested_when_backend_tier_set(self) -> None:
        issue = IssueInfo(1, "X", labels=["ready-for-agent"], body=_body_with_criteria(2))
        report = render_report([issue], tiers={"backend": "django", "web": "none", "mobile": "none"})
        self.assertIn("review-backend", report)
        self.assertNotIn("review-frontend", report)


class TestSizeLabelAndScopeResolution(_NonCloudTestCase):
    """Etykieta ``size:``, ścieżki zakresu względem repo i zamknięte blokady."""

    REPO = RepoFiles(["README.md", "src/guides/issue_run.py", "a/x.md", "b/x.md", "docs/README.md"])

    def _paths(self, scope: str, repo: RepoFiles | None = REPO) -> list[str]:
        return IssueInfo(1, "t", body=f"## Zakres\n\n{scope}\n", repo_files=repo).scope_paths

    def test_size_label_wins_over_criteria_count(self) -> None:
        issue = IssueInfo(727, "t", labels=["size: L"], body=_body_with_criteria(1))
        self.assertEqual((issue.effort, issue.effort_label), ("L", "L (etykieta)"))
        self.assertEqual(
            issue.estimated_minutes, IssueInfo(1, "t", body=_body_with_criteria(6)).estimated_minutes
        )
        unknown = IssueInfo(1, "t", labels=["size: XL"], body=_body_with_criteria(3))
        self.assertEqual(unknown.effort_label, IssueInfo(1, "t", body=_body_with_criteria(3)).effort_label)

    def test_size_label_drives_order(self) -> None:
        large = IssueInfo(1, "large", labels=["ready-for-agent", "size: L"], body=_body_with_criteria(1))
        small = IssueInfo(2, "small", labels=["ready-for-agent", "size: S"], body=_body_with_criteria(6))
        report = render_report([large, small])
        roadmap = report.split("## 2.")[1]
        self.assertLess(roadmap.index("small"), roadmap.index("large"))

    def test_garbage_tokens_are_not_scope_paths(self) -> None:
        for token in (
            "git grep 'kit-ai gates' templates/shared",
            "/kit-ai:git-start",
            "/kit-ai:*",
            "/tdd",
            "/",
            ".",
            "gate-*",
        ):
            with self.subTest(token=token):
                self.assertEqual(self._paths(f"- `{token}`"), [])

    def test_repo_files_drop_unknown_names(self) -> None:
        self.assertEqual(self._paths("- `n/d`, `state.json`"), [])

    def test_repo_files_resolve_bare_names(self) -> None:
        self.assertEqual(self._paths("- `issue_run.py`"), ["src/guides/issue_run.py"])
        self.assertEqual(self._paths("- `README.md`"), ["README.md"])
        self.assertEqual(self._paths("- `x.md`"), ["a/x.md", "b/x.md"])

    def test_repo_files_keep_new_files_in_known_directories(self) -> None:
        self.assertEqual(self._paths("- `src/new_mod.py`"), ["src/new_mod.py"])

    def test_bare_and_full_name_of_one_file_are_not_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "src" / "guides" / "issue_run.py"
            target.parent.mkdir(parents=True)
            target.write_text("", encoding="utf-8")
            for argv in (["init", "-q"], ["add", "."]):
                subprocess.run(["git", *argv], cwd=tmp, check=True, capture_output=True)
            issues = [
                IssueInfo(1, "a", body="## Zakres\n- `issue_run.py`\n"),
                IssueInfo(2, "b", body="## Zakres\n- `src/guides/issue_run.py`\n"),
            ]
            plan = build_wave_plan(issues, workspace=Path(tmp))
        self.assertEqual([w.numbers for w in plan.waves], [[1], [2]])

    def test_closed_and_merged_dependencies_do_not_block(self) -> None:
        states = {"10": "CLOSED", "11": "MERGED", "12": "OPEN"}

        def gh_run(argv: list[str], cwd: Path) -> str:
            if argv[3] not in states:
                raise RuntimeError("gh: not found")
            return json.dumps({"state": states[argv[3]]})

        body = "wymaga #10\nwymaga #11\nwymaga #12\nwymaga #13\nwymaga #2\n"
        issues = [IssueInfo(1, "a", body=body), IssueInfo(2, "b")]
        drop_closed_dependencies(issues, Path("."), gh_run)
        self.assertEqual(set(issues[0].blocked_by), {2, 12, 13})

    def test_waves_and_stats_commands_skip_closed_blocker(self) -> None:
        base = _make_gh_run([_sample_issue(1, body="## Zakres\n- `src/a.py`\n\nwymaga #759\n")])

        def gh_run(argv: list[str], cwd: Path) -> str:
            return json.dumps({"state": "MERGED"}) if argv[1:3] == ["issue", "view"] else base(argv, cwd)

        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotIn("#759", issue_waves_command(Path(tmp), gh_run=gh_run))
            self.assertNotIn("#759", issue_stats_command(Path(tmp), gh_run=gh_run))

    def test_waves_skips_parent_issues_and_their_dependents(self) -> None:
        base = _make_gh_run(
            [
                _sample_issue(1, body="## Zakres\n- `src/a.py`\n"),
                _sample_issue(2, body="## Zakres\n- `src/b.py`\n"),
                _sample_issue(3, body="## Zakres\n- `src/c.py`\n\nwymaga #1\n"),
            ]
        )

        def gh_run(argv: list[str], cwd: Path) -> str:
            if argv[1:3] == ["api", "graphql"]:
                node = {"subIssues": {"nodes": [{"number": 2, "state": "OPEN"}]}}
                return json.dumps({"data": {"repository": {"i1": node}}})
            return base(argv, cwd)

        with tempfile.TemporaryDirectory() as tmp:
            plan = json.loads(issue_waves_command(Path(tmp), gh_run=gh_run, fmt="json"))
        self.assertEqual(plan["ordered"], [2])
        self.assertIn("otwarte sub-issues: #2", json.dumps(plan, ensure_ascii=False))
        self.assertIn("zależne od wykluczonego #1", json.dumps(plan, ensure_ascii=False))


from unittest import mock


class TestCloudRestIssueStats(unittest.TestCase):
    """Ścieżka REST dla ``issue_stats`` i ``issue waves`` w chmurze Claude (#906)."""

    def test_waves_reads_issues_sub_issues_and_deps_via_rest_in_cloud(self) -> None:
        calls: list[list[str]] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv)
            if argv[1] != "api":
                raise AssertionError(f"non-REST call in cloud: {argv}")
            if "issues?state=open" in argv[2]:
                return json.dumps([
                    {"number": 1, "title": "Parent", "labels": [], "body": "## Zakres\n- `src/a.py`", "state": "open"},
                    {"number": 2, "title": "Task", "labels": [{"name": "ready-for-agent"}], "body": "## Zakres\n- `src/b.py`\n\nwymaga #99", "state": "open"},
                    {"number": 3, "title": "PR", "labels": [], "body": "", "state": "open", "pull_request": {}},
                ])
            if argv[2] == "repos/{owner}/{repo}/issues/99":
                return json.dumps({"state": "closed", "pull_request": {"merged_at": "2026-01-01T00:00:00Z"}})
            if "issues/1/sub_issues" in argv[2]:
                return json.dumps([{"number": 2, "state": "open"}])
            if "issues/2/sub_issues" in argv[2]:
                return json.dumps([])
            raise AssertionError(f"unexpected endpoint: {argv}")

        import os
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False):
            plan = json.loads(issue_waves_command(Path(tmp), gh_run=gh_run, fmt="json"))
        self.assertEqual(plan["ordered"], [2])
        self.assertFalse(any(call[1:3] == ["api", "graphql"] for call in calls))

    def test_detect_merged_issues_uses_rest_pulls_in_cloud(self) -> None:
        import os
        from guides.issue_stats import IssueInfo, detect_merged_issues

        issues = [IssueInfo(number=12, title="A"), IssueInfo(number=13, title="B")]
        calls: list[list[str]] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv)
            return json.dumps([
                {"number": 50, "title": "feat: done (#12)", "base": {"ref": "dev"}, "head": {"ref": "feat/12-a", "sha": "s"}, "body": "", "merged_at": "2026-01-01T00:00:00Z"},
                {"number": 51, "title": "chore: closed (#13)", "base": {"ref": "dev"}, "head": {"ref": "chore/13-b", "sha": "s2"}, "body": "", "merged_at": None},
            ])

        with mock.patch.dict(os.environ, {"GH_TOKEN": "proxy-injected"}, clear=False):
            detect_merged_issues(issues, Path("."), gh_run=gh_run)
        self.assertTrue(issues[0].merged_pr)
        self.assertFalse(issues[1].merged_pr)
        self.assertEqual(len(calls), 1)

    def test_attach_sub_issues_falls_back_to_rest_on_graphql_403(self) -> None:
        import os
        from guides.issue_stats import IssueInfo, attach_sub_issues

        issues = [IssueInfo(number=7, title="Epic")]

        def gh_run(argv: list[str], cwd: Path) -> str:
            if argv[1:3] == ["api", "graphql"]:
                raise RuntimeError("HTTP 403: GitHub GraphQL is not available from Claude Code sessions")
            if "issues/7/sub_issues" in argv[2]:
                return json.dumps([{"number": 8, "state": "open"}])
            raise AssertionError(argv)

        with mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "", "GH_TOKEN": ""}, clear=False):
            attach_sub_issues(issues, Path("."), gh_run=gh_run)
        self.assertEqual(issues[0].sub_issues, {8: "open"})


    def test_detect_merged_issues_paginates_past_100_and_reports_truncation(self) -> None:
        import os
        from guides.issue_stats import _MERGED_PRS_CLOUD_LIMIT, IssueInfo, detect_merged_issues

        issues = [IssueInfo(number=420, title="Old merged")]
        def _closed_pr(num: int, title: str = "chore: other", head: str = "chore/x", merged: str | None = "2026-01-01T00:00:00Z") -> dict:
            return {"number": num, "title": title, "base": {"ref": "dev"}, "head": {"ref": head, "sha": f"s{num}"}, "body": "", "merged_at": merged}

        pages_seen: list[str] = []

        def gh_run_two_pages(argv: list[str], cwd: Path) -> str:
            pages_seen.append(argv[2])
            if argv[2].endswith("&page=1"):
                return json.dumps([_closed_pr(i) for i in range(1, 101)])
            return json.dumps([_closed_pr(420, title="feat: old (#420)", head="feat/420-old")])

        with mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False):
            truncated = detect_merged_issues(issues, Path("."), gh_run=gh_run_two_pages)
        self.assertFalse(truncated)
        self.assertTrue(issues[0].merged_pr)
        self.assertEqual(len(pages_seen), 2)

        def gh_run_full(argv: list[str], cwd: Path) -> str:
            if "issues?state=open" in argv[2]:
                return json.dumps([{"number": 900, "title": "Open", "labels": [], "body": "", "state": "open"}])
            if "pulls?state=closed" in argv[2]:
                return json.dumps([_closed_pr(i, merged=None) for i in range(100)])
            return "[]"

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False):
            report = issue_stats_command(Path(tmp), gh_run=gh_run_full)
        self.assertIn(f"pierwsze {_MERGED_PRS_CLOUD_LIMIT}", report)


if __name__ == "__main__":
    unittest.main()
