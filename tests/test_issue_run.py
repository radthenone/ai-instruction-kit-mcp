"""``kit-ai run`` i ``kit-ai gates`` — plan, rozmiary, stan, wybudzenia, raport, bramki (#751–#754)."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest import mock

from guides import issue_run as night
from guides.issue_stats import IssueInfo

PROFILE = """name: demo
language: pl
agents:
  standard: review-bugbot,review-edge
  heavy: review-security
targets:
  claude:
    light:
      providerInstanceId: claudeAgent
      model: claude-haiku-5-5
      options: [{ id: effort, value: low }]
    standard:
      providerInstanceId: claudeAgent
      model: claude-haiku-5-5
      options: [{ id: effort, value: high }]
    heavy:
      - providerInstanceId: claudeAgent
        model: claude-opus-5-5
        options: [{ id: effort, value: medium }]
      - providerInstanceId: claudeAgent
        model: claude-haiku-5-5
        options: [{ id: effort, value: max }]
"""

# Łańcuch trzech dostawców opencode (#793).
CHAIN_PROFILE = PROFILE + """  opencode:
    heavy:
      - providerInstanceId: opencode
        model: opencode/a
      - providerInstanceId: opencode
        model: nvidia/b
      - providerInstanceId: opencode
        model: tokenrouter/c
"""


def _issue(number: int, title: str = "Change", labels: list[str] | None = None, body: str = "", state: str = "OPEN") -> dict:
    return {"number": number, "title": title, "labels": [{"name": n} for n in labels or []], "body": body, "state": state}


class FakeGh:
    """Atrapa ``gh``: ``issue view``, ``issue list`` i ``api …/blocked_by``."""

    def __init__(self, issues: list[dict], blockers: dict[int, list[tuple[int, str]]] | None = None) -> None:
        self.issues = {item["number"]: item for item in issues}
        self.blockers = blockers or {}
        self.merged: set[int] = set()
        self.sub_issues: dict[int, list[tuple[int, str]]] = {}
        self.graphql: list[str] = []

    def __call__(self, argv: list[str], cwd: Path) -> str:
        if argv[1:3] == ["api", "graphql"]:
            self.graphql.append(argv[-1])
            found = {
                f"i{num}": {"subIssues": {"nodes": [{"number": n, "state": s.upper()} for n, s in subs]}}
                for num, subs in self.sub_issues.items()
            }
            return json.dumps({"data": {"repository": found}})
        if argv[1:3] == ["issue", "view"]:
            return json.dumps(self.issues[int(argv[3])])
        if argv[1:3] == ["issue", "list"]:
            return json.dumps(
                [i for i in self.issues.values() if any(lbl["name"] == "ready-for-agent" for lbl in i["labels"])]
            )
        if argv[1:3] == ["pr", "list"]:
            num = int(argv[argv.index("--search") + 1].lstrip("#"))
            return json.dumps([{"baseRefName": "dev", "headRefName": f"feat/{num}-x"}] if num in self.merged else [])
        if argv[1] == "api":
            num = int(argv[2].split("/")[4])
            return json.dumps([{"number": n, "state": s} for n, s in self.blockers.get(num, [])])
        raise AssertionError(argv)


class NightTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = self.root / "repo"
        (self.ws / ".ai").mkdir(parents=True)
        (self.ws / ".ai" / "project.profile.yaml").write_text(PROFILE, encoding="utf-8")
        (self.ws / ".ai" / "project.md").write_text("base: dev\n", encoding="utf-8")
        # Testy odpalane z Claude Code mają własne id sesji w środowisku.
        env = mock.patch.dict("os.environ")
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(night.SESSION_ENV, None)
        for var in ("CLAUDE_CODE_REMOTE", "GH_TOKEN", "GITHUB_TOKEN"):
            os.environ.pop(var, None)
        # Pamięć limitów (#840) nie może trafić do prawdziwego ~/.cache.
        os.environ["XDG_CACHE_HOME"] = str(self.root / "xdg")
        # Start z --with agy w sesji T3 nie może wołać prawdziwego `t3 usage limits`.
        os.environ["T3CODE_CLI_PATH"] = str(self.root / "no-t3")

    def plan(self, gh: night.GhRun, numbers: list[int] | None, **kwargs) -> dict:
        return night.build_plan(
            self.ws, numbers, host=kwargs.pop("host", "local"), gh_run=gh, design_spec=kwargs.pop("spec", lambda *_: None), **kwargs
        )

    def start(self, **kwargs) -> dict:
        gh = FakeGh([_issue(1, labels=["size: S"]), _issue(2, labels=["size: M"])])
        defaults: dict[str, Any] = {
            "root": self.root / "cache",
            "clock": lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC),
            "header_fn": lambda _ws: "# Kontekst nocy",
            "plan_fn": lambda ws, nums, **kw: night.build_plan(
                ws, nums, host="local", gh_run=gh, design_spec=lambda *_: None, **kw
            ),
        }
        defaults.update(kwargs)
        return night.start_night(self.ws, [1, 2], **defaults)


class SizeTest(unittest.TestCase):
    def test_label_wins_over_heuristic(self) -> None:
        issue = IssueInfo(1, "Fix auth bypass", ["size: S", "type: fix"])
        self.assertEqual(night.size_of(issue), ("S", "etykieta"))

    def test_heuristic_large_for_risky_title_or_many_criteria(self) -> None:
        self.assertEqual(night.size_of(IssueInfo(1, "Add migration for orders", ["type: feature"]))[0], "L")
        body = "## Kryterium ukończenia\n" + "\n".join(f"- k{i}" for i in range(5))
        self.assertEqual(night.size_of(IssueInfo(2, "Add list", ["type: feature"], body)), ("L", "heurystyka"))

    def test_heuristic_large_for_protected_path_from_profile(self) -> None:
        protected = ["backend/src/apps/accounts/**"]
        cases = {
            "Zmiana w `backend/src/apps/accounts/x.py`.": "L",
            "Katalog backend/src/apps/accounts/, reszta bez zmian.": "L",
            "Patrz [plik](./backend/src/apps/accounts/x.py:12).": "L",
            "Zmiana w `frontend/web/src/components/auth/Login.tsx`.": "M",
        }
        for body, size in cases.items():
            issue = IssueInfo(1, "Add field", ["type: feature"], body)
            self.assertEqual(night.size_of(issue, protected), (size, "heurystyka"), body)

    def test_heuristic_uses_default_protected_without_merge_block(self) -> None:
        issue = IssueInfo(1, "Add field", ["type: feature"], "Plik app/migrations/0001.py.")
        self.assertEqual(night.size_of(issue, night.merge_policy({})[0]), ("L", "heurystyka"))

    def test_heuristic_small_for_docs_and_medium_default(self) -> None:
        self.assertEqual(night.size_of(IssueInfo(1, "Fix typo", ["type: docs"])), ("S", "heurystyka"))
        self.assertEqual(night.size_of(IssueInfo(2, "Add filter", ["type: feature"])), ("M", "heurystyka"))

    def test_default_reviewer_sets_grow_with_size(self) -> None:
        routing = night.size_routing({})
        self.assertEqual(routing["S"], {"implement": "standard", "reviews": ["review-bugbot"]})
        self.assertEqual(routing["M"]["reviews"], ["review-bugbot", "review-edge"])
        self.assertEqual(routing["L"]["reviews"], ["review-bugbot", "review-edge", "open-code-review-delegate"])

    def test_profile_sizes_override_and_validation(self) -> None:
        routing = night.size_routing({"sizes": {"L": {"reviews": ["review-bugbot"]}, "M": {"reviews": "none"}}})
        self.assertEqual(routing["L"], {"implement": "standard", "reviews": ["review-bugbot"]})
        self.assertEqual(routing["M"]["reviews"], [])
        self.assertEqual(routing["S"]["reviews"], ["review-bugbot"])
        with self.assertRaisesRegex(ValueError, "sizes.m"):
            night.size_routing({"sizes": {"m": {"reviews": []}}})
        with self.assertRaisesRegex(ValueError, "sizes.XL"):
            night.size_routing({"sizes": {"XL": {"implement": "heavy"}}})
        with self.assertRaisesRegex(ValueError, "sizes.S.foo"):
            night.size_routing({"sizes": {"S": {"foo": 1}}})
        with self.assertRaisesRegex(ValueError, "sizes.L.reviews"):
            night.size_routing({"sizes": {"L": {"reviews": 3}}})
        self.assertEqual(night.size_routing({"sizes": {"M": {"review": "ultra"}}})["M"]["review"], "ultra")
        with self.assertRaisesRegex(ValueError, "sizes.M.review"):
            night.size_routing({"sizes": {"M": {"review": "mega"}}})
        with self.assertRaises(ValueError):
            night.size_routing({"sizes": {"L": {"implement": "mega"}}})

    def test_branch_name_follows_convention(self) -> None:
        issue = IssueInfo(42, "Zażółć: add Size-based routing (v2)!", ["type: feature"])
        self.assertEqual(night.branch_name(issue), "feat/42-zazoc-add-size-based-routing-v2")


class PlanTest(NightTestCase):
    def test_reviewers_follow_size_and_agent_tier(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"]), _issue(2, labels=["size: L"])])
        plan = self.plan(gh, [1, 2])
        small, large = plan["tickets"]
        self.assertEqual(small["implement"]["ref"], "claude.standard")
        self.assertEqual([(r["agent"], r["ref"]) for r in small["reviews"]], [("review-bugbot", "claude.standard")])
        self.assertEqual(small["reviews"][0]["target"]["model"], "claude-haiku-5-5")
        self.assertEqual(large["implement"]["ref"], "claude.standard")
        self.assertEqual(
            [(r["agent"], r["ref"]) for r in large["reviews"]],
            [("review-bugbot", "claude.standard"), ("review-edge", "claude.standard"), ("open-code-review-delegate", "claude.heavy")],
        )
        ocr = large["reviews"][2]
        self.assertEqual((ocr["target"]["model"], ocr["fallback"][0]["model"]), ("claude-opus-5-5", "claude-haiku-5-5"))
        self.assertEqual(ocr["source"], "profil")
        self.assertEqual(plan["base"], "dev")

    def test_agent_tier_in_profile_changes_review_ref(self) -> None:
        profile = PROFILE.replace("  standard: review-bugbot,review-edge\n", "  standard: review-edge,open-code-review-delegate\n")
        profile = profile.replace("  heavy: review-security\n", "  heavy: review-security,review-bugbot\n")
        (self.ws / ".ai" / "project.profile.yaml").write_text(profile, encoding="utf-8")
        reviews = self.plan(FakeGh([_issue(1, labels=["size: L"])]), [1])["tickets"][0]["reviews"]
        self.assertEqual([r["ref"] for r in reviews], ["claude.heavy", "claude.standard", "claude.standard"])

    def test_size_review_tier_overrides_agent_tier_and_falls_back_without_ultra(self) -> None:
        path = self.ws / ".ai" / "project.profile.yaml"
        sizes = "sizes:\n  L: { implement: heavy, review: ultra }\n"
        gh = FakeGh([_issue(1, labels=["size: L"])])
        path.write_text(PROFILE + sizes, encoding="utf-8")
        ticket = self.plan(gh, [1])["tickets"][0]
        self.assertEqual({r["ref"] for r in ticket["reviews"]}, {"claude.heavy"})
        ultra = "    ultra:\n      providerInstanceId: claudeAgent\n      model: claude-opus-5-6\n"
        path.write_text(PROFILE + ultra + sizes, encoding="utf-8")
        ticket = self.plan(gh, [1])["tickets"][0]
        self.assertEqual(ticket["implement"]["ref"], "claude.heavy")
        self.assertEqual({r["ref"] for r in ticket["reviews"]}, {"claude.ultra"})
        self.assertEqual(ticket["protected_review"]["ref"], "claude.ultra")
        self.assertEqual(self.plan(gh, [1], impl="claude.ultra")["tickets"][0]["implement"]["ref"], "claude.ultra")

    def test_local_env_takes_needs_local_on_vps(self) -> None:
        gh = FakeGh([_issue(1, labels=["needs-local"]), _issue(2)])
        without = self.plan(gh, [1, 2], host="vps")
        self.assertEqual([(s["number"], s["reason"]) for s in without["skipped"]], [(1, "needs-local")])
        plan = self.plan(gh, [1, 2], host="vps", local_env="env-1")
        self.assertEqual(plan["skipped"], [])
        self.assertEqual([t.get("env") for t in plan["tickets"]], ["env-1", None])
        local = self.plan(gh, [1, 2], host="local", local_env="env-1")
        self.assertTrue(all("env" not in t for t in local["tickets"]))

    def test_size_label_outside_s_m_l_warns_in_plan(self) -> None:
        plan = self.plan(FakeGh([_issue(1, labels=["size: XL"]), _issue(2, labels=["size: M"])]), [1, 2])
        self.assertEqual(plan["tickets"][0]["size_source"], "heurystyka")
        self.assertEqual(len(plan["warnings"]), 1)
        self.assertIn("#1", plan["warnings"][0])
        self.assertIn("size: XL", plan["warnings"][0])

    def test_overrides_apply_to_all_tickets(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"])])
        ticket = self.plan(gh, [1], impl="claude.heavy", review="claude.light")["tickets"][0]
        self.assertEqual(ticket["implement"]["ref"], "claude.heavy")
        self.assertEqual([(r["agent"], r["ref"]) for r in ticket["reviews"]], [("review-bugbot", "claude.light")])
        self.assertEqual(self.plan(gh, [1], review="none")["tickets"][0]["reviews"], [])

    def test_per_ticket_override_hits_only_that_ticket(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"]), _issue(2, labels=["size: M"])])
        first, second = self.plan(gh, [1, 2], impl=["2=claude.heavy"], review=["#1=claude.light"])["tickets"]
        self.assertEqual((first["implement"]["ref"], first["implement"]["source"]), ("claude.standard", "profil"))
        self.assertEqual((second["implement"]["ref"], second["implement"]["source"]), ("claude.heavy", "argument #2"))
        self.assertEqual((first["reviews"][0]["ref"], first["reviews"][0]["source"]), ("claude.light", "argument #1"))
        self.assertEqual({r["source"] for r in second["reviews"]}, {"profil"})
        first, second = self.plan(gh, [1, 2], impl=["claude.light", "2=claude.heavy"], review=["2=none"])["tickets"]
        self.assertEqual((first["implement"]["ref"], first["implement"]["source"]), ("claude.light", "argument globalny"))
        self.assertEqual(second["implement"]["ref"], "claude.heavy")
        self.assertEqual(second["reviews"], [])

    def test_explicit_model_is_target_and_tier_chain_is_fallback(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: M"])])
        entry = self.plan(gh, [1], impl=["1=claude:claude-opus-5-5@medium"])["tickets"][0]["implement"]
        self.assertEqual(
            entry["target"],
            {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5", "options": [{"id": "effort", "value": "medium"}]},
        )
        self.assertEqual([item["model"] for item in entry["fallback"]], ["claude-haiku-5-5"])
        self.assertTrue(entry["explicit"])
        self.assertEqual(entry["source"], "argument #1")

    def test_unknown_ref_errors_ticket_and_unlisted_number_fails(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: M"]), _issue(2, labels=["size: M"])])
        first, second = self.plan(gh, [1, 2], impl=["1=claude.mega"], review=["2=nope"])["tickets"]
        self.assertIn("error", first["implement"])
        self.assertIn("error", second["reviews"][0])
        self.assertNotIn("error", second["implement"])
        self.assertIn("error", self.plan(gh, [1], impl=["1=codex:gpt-x"])["tickets"][0]["implement"])
        self.assertIn("error", self.plan(gh, [1], impl=["1=none"])["tickets"][0]["implement"])
        with self.assertRaisesRegex(ValueError, "#7"):
            self.plan(gh, [1, 2], impl=["7=claude.heavy"])

    def test_missing_tier_is_reported_not_guessed(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"])])
        ticket = self.plan(gh, [1], client="codex")["tickets"][0]
        self.assertIn("error", ticket["implement"])

    def test_skip_reasons(self) -> None:
        gh = FakeGh(
            [
                _issue(1, state="CLOSED"),
                _issue(2, labels=["ready-for-human"]),
                _issue(3, labels=["needs-local"]),
                _issue(4, labels=["design: tokens"]),
                _issue(5, labels=["design: layout"]),
                _issue(6),
            ]
        )
        plan = self.plan(gh, [1, 2, 3, 4, 5, 6], host="vps", busy={6: "issue-run-demo-2026-12-20"})
        reasons = {item["number"]: item["reason"] for item in plan["skipped"]}
        self.assertEqual(reasons[1], "zamknięte")
        self.assertEqual(reasons[2], "ready-for-human")
        self.assertEqual(reasons[3], "needs-local")
        self.assertEqual(reasons[4], "design: tokens")
        self.assertEqual(reasons[5], "brak specu designu na bazie")
        self.assertEqual(reasons[6], "w innej nocy issue-run-demo-2026-12-20")
        self.assertEqual(plan["tickets"], [])

    def test_needs_local_taken_on_local_host_and_layout_with_spec(self) -> None:
        gh = FakeGh([_issue(3, labels=["needs-local"]), _issue(5, labels=["design: layout"])])
        plan = self.plan(gh, [3, 5], spec=lambda *_: "# Spec\n")
        self.assertEqual([t["number"] for t in plan["tickets"]], [3, 5])

    def test_layout_waits_for_open_tokens_issue(self) -> None:
        spec = "# Spec\n## Nowe / zmienione tokeny\n- #8 kolor\n- #9 cień\n## Layout\n#10\n"
        issues = [_issue(5, labels=["design: layout"]), _issue(8, state="CLOSED"), _issue(9)]
        plan = self.plan(FakeGh(issues), [5], spec=lambda *_: spec)
        self.assertEqual(plan["skipped"][0]["reason"], "design tokens pending (#9)")
        empty = "# Spec\n## Nowe / zmienione tokeny\nbrak\n"
        self.assertEqual([t["number"] for t in self.plan(FakeGh(issues), [5], spec=lambda *_: empty)["tickets"]], [5])

    def test_topological_order_and_blocked_skips(self) -> None:
        gh = FakeGh(
            [_issue(1), _issue(2), _issue(3), _issue(4, labels=["wontfix"]), _issue(5)],
            blockers={1: [(2, "open")], 3: [(99, "open")], 5: [(4, "open")], 2: [(98, "closed")]},
        )
        plan = self.plan(gh, [1, 2, 3, 4, 5])
        self.assertEqual([t["number"] for t in plan["tickets"]], [2, 1])
        self.assertEqual(plan["tickets"][1]["blocked_by"], [2])
        reasons = {item["number"]: item["reason"] for item in plan["skipped"]}
        self.assertEqual(reasons[3], "zablokowane przez otwarte #99")
        self.assertEqual(reasons[5], "zależność #4 pominięta")

    def test_queue_without_numbers_takes_ready_for_agent(self) -> None:
        gh = FakeGh([_issue(1, labels=["ready-for-agent"]), _issue(2)])
        self.assertEqual([t["number"] for t in self.plan(gh, None)["tickets"]], [1])

    def test_parent_issues_are_skipped(self) -> None:
        gh = FakeGh([_issue(1), _issue(2), _issue(3), _issue(4)], blockers={4: [(1, "open")]})
        gh.sub_issues = {1: [(2, "open"), (9, "closed")], 3: [(8, "closed")]}
        for parallel in (False, True):
            with self.subTest(parallel=parallel):
                gh.graphql.clear()
                plan = self.plan(gh, [1, 2, 3, 4], parallel=parallel)
                self.assertEqual([t["number"] for t in plan["tickets"]], [2])
                reasons = {item["number"]: item["reason"] for item in plan["skipped"]}
                self.assertEqual(reasons[1], "issue nadrzędne, otwarte sub-issues: #2")
                self.assertIn("wszystkie sub-issues zamknięte (1)", reasons[3])
                self.assertEqual(reasons[4], "zależność #1 pominięta")
                self.assertEqual(len(gh.graphql), 1)

    def test_sub_issues_api_error_keeps_plan(self) -> None:
        gh = FakeGh([_issue(1)])

        def failing(argv: list[str], cwd: Path) -> str:
            if argv[1:3] == ["api", "graphql"]:
                raise RuntimeError("Field 'subIssues' doesn't exist")
            return gh(argv, cwd)

        self.assertEqual([t["number"] for t in self.plan(failing, [1])["tickets"]], [1])


class StateTest(NightTestCase):
    def test_start_writes_state_and_resume_keeps_it(self) -> None:
        first = self.start()
        ctx = Path(first["ctx"])
        self.assertFalse(first["resumed"])
        self.assertEqual(ctx.name, "issue-run-demo-2026-12-20")
        self.assertEqual(first["state"]["deadline"], "2026-12-21T06:00:00Z")
        self.assertTrue((ctx / "context.md").is_file())
        night.set_fields(ctx, 1, ["status=working"])
        again = self.start(clock=lambda: datetime(2026, 12, 21, 1, 0, tzinfo=UTC))
        self.assertTrue(again["resumed"])
        self.assertEqual(again["state"]["tickets"]["1"]["status"], "working")

    def test_resume_warns_about_ignored_plan_flags(self) -> None:
        plan_before = self.start()["state"]
        again = self.start(with_client="codex", impl=["1=claude.heavy"], review=["none"])
        self.assertTrue(again["resumed"])
        self.assertEqual(len(again["warnings"]), 1)
        self.assertIn("--with, --impl, --review", again["warnings"][0])
        self.assertEqual(again["state"], plan_before)
        self.assertEqual(night.read_state(Path(again["ctx"])), plan_before)

        others = self.start(parallel=True, sessions=2, local_env="env-1", host="vps")
        self.assertIn("--local-env, --host, --parallel, --sessions", others["warnings"][0])

    def test_resume_without_plan_flags_has_no_warning(self) -> None:
        self.start()
        again = self.start(with_client=None, impl=None, review=None, host=None, local_env=None, client="claude")
        self.assertTrue(again["resumed"])
        self.assertEqual(again["warnings"], [])

    def test_parallel_suffix_skips_busy_tickets(self) -> None:
        first = Path(self.start()["ctx"])
        night.set_fields(first, 1, ["status=working"])
        night.set_fields(first, 2, ["status=merged"])
        other = self.start(suffix="b")
        self.assertTrue(other["ctx"].endswith("-b"))
        self.assertEqual(list(other["state"]["tickets"]), ["2"])
        self.assertIn("w innej nocy", other["state"]["skipped"][0]["reason"])

    def test_finished_night_gets_new_directory(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, None, ["finished=now"])
        self.assertTrue(self.start()["ctx"].endswith("-2026-12-20-b"))

    def _lean_files(self) -> Path:
        claude = self.ws / ".claude"
        claude.mkdir()
        (claude / "issue-run-settings.json").write_text(
            json.dumps(
                {
                    "deniedMcpServers": [{"serverName": "mikrus"}, {"serverName": "wmux"}],
                    "disableClaudeAiConnectors": True,
                    "enabledPlugins": {"context7@claude-plugins-official": False},
                }
            ),
            encoding="utf-8",
        )
        local = claude / "settings.local.json"
        local.write_text(
            json.dumps(
                {
                    "permissions": {"allow": ["Bash(ls *)"]},
                    "deniedMcpServers": [{"serverName": "wmux"}],
                    "enabledPlugins": {"moj@market": True},
                }
            ),
            encoding="utf-8",
        )
        return local

    def test_t3_night_applies_lean_set_and_finished_reverts_it(self) -> None:
        local = self._lean_files()
        before = json.loads(local.read_text(encoding="utf-8"))
        ctx = Path(self.start(lean=True)["ctx"])
        during = json.loads(local.read_text(encoding="utf-8"))
        self.assertEqual(during["deniedMcpServers"], [{"serverName": "wmux"}, {"serverName": "mikrus"}])
        self.assertIs(during["disableClaudeAiConnectors"], True)
        self.assertEqual(during["enabledPlugins"], {"moj@market": True, "context7@claude-plugins-official": False})
        self.assertEqual(during["permissions"], before["permissions"])
        self.assertIn(str(local), night.read_state(ctx)["lean"])
        self.assertTrue(self.start(lean=True)["resumed"])  # wznowienie nie dubluje wpisów
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")), during)
        night.set_fields(ctx, None, ["finished=now"])
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")), before)
        self.assertNotIn("lean", night.read_state(ctx))

    def test_lean_set_stays_until_last_parallel_night_finishes(self) -> None:
        local = self._lean_files()
        before = json.loads(local.read_text(encoding="utf-8"))
        first = Path(self.start(lean=True)["ctx"])
        night.set_fields(first, 1, ["status=working"])
        second = Path(self.start(lean=True, suffix="b", clock=lambda: datetime(2026, 12, 20, 23, 0, tzinfo=UTC))["ctx"])
        during = json.loads(local.read_text(encoding="utf-8"))
        night.set_fields(first, None, ["finished=now"])
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")), during)  # druga noc trwa
        night.set_fields(second, None, ["finished=now"])
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")), before)

    def test_lean_set_reverts_when_later_parallel_night_finishes_first(self) -> None:
        local = self._lean_files()
        before = json.loads(local.read_text(encoding="utf-8"))
        first = Path(self.start(lean=True)["ctx"])
        night.set_fields(first, 1, ["status=working"])
        second = Path(self.start(lean=True, suffix="b", clock=lambda: datetime(2026, 12, 20, 23, 0, tzinfo=UTC))["ctx"])
        night.set_fields(second, None, ["finished=now"])
        night.set_fields(first, None, ["finished=now"])
        self.assertEqual(json.loads(local.read_text(encoding="utf-8")), before)

    def test_lean_revert_keeps_key_changed_during_night(self) -> None:
        local = self._lean_files()
        ctx = Path(self.start(lean=True)["ctx"])
        data = json.loads(local.read_text(encoding="utf-8"))
        data["disableClaudeAiConnectors"] = False  # użytkownik zmienił w nocy: zostaje
        local.write_text(json.dumps(data), encoding="utf-8")
        night.set_fields(ctx, None, ["finished=now"])
        after = json.loads(local.read_text(encoding="utf-8"))
        self.assertIs(after["disableClaudeAiConnectors"], False)
        self.assertEqual(after["deniedMcpServers"], [{"serverName": "wmux"}])

    def test_lean_revert_restores_other_plugins_when_one_changed_during_night(self) -> None:
        local = self._lean_files()
        ctx = Path(self.start(lean=True)["ctx"])
        data = json.loads(local.read_text(encoding="utf-8"))
        data["enabledPlugins"]["nowy@market"] = True  # użytkownik dodał w nocy: zostaje
        local.write_text(json.dumps(data), encoding="utf-8")
        night.set_fields(ctx, None, ["finished=now"])
        after = json.loads(local.read_text(encoding="utf-8"))
        self.assertEqual(after["enabledPlugins"], {"moj@market": True, "nowy@market": True})

    def test_lean_set_skipped_outside_t3_and_on_broken_local_settings(self) -> None:
        local = self._lean_files()
        before = local.read_text(encoding="utf-8")
        ctx = Path(self.start(lean=False)["ctx"])
        self.assertEqual(local.read_text(encoding="utf-8"), before)
        self.assertNotIn("lean", night.read_state(ctx))
        night.set_fields(ctx, None, ["finished=now"])
        local.write_text("{zepsuty", encoding="utf-8")
        ctx = Path(self.start(lean=True)["ctx"])
        self.assertEqual(local.read_text(encoding="utf-8"), "{zepsuty")  # nie nadpisujemy pliku, którego nie umiemy czytać
        self.assertEqual(night.read_state(ctx)["lean"], {})

    def test_set_fields_counters_and_errors(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 2, ["rounds+=1", "pr=https://x/pull/7"])
        night.set_fields(ctx, 2, ["rounds+=1"])
        self.assertEqual(night.read_state(ctx)["tickets"]["2"]["rounds"], 2)
        with self.assertRaises(ValueError):
            night.set_fields(ctx, 9, ["status=x"])
        with self.assertRaises(ValueError):
            night.set_fields(ctx, 2, ["status"])

    def test_tick_halt_stuck_ok_and_end(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 2, ["status=working", "worktree=/wt"])
        at = lambda h: (lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC) + timedelta(hours=h))  # noqa: E731
        self.assertEqual(night.tick(ctx, clock=at(1), fp=lambda _: "aaa"), ["ok"])
        self.assertEqual(night.tick(ctx, clock=at(2), fp=lambda _: "aaa"), ["stuck #2 (k=1)"])
        self.assertEqual(night.tick(ctx, clock=at(3), fp=lambda _: "aaa"), ["cancel #2 (k=2)"])
        self.assertEqual(night.tick(ctx, clock=at(4), fp=lambda _: "bbb"), ["ok"])
        self.assertTrue(night.tick(ctx, clock=at(9), fp=lambda _: "bbb")[0].startswith("halt: sufit nocy"))
        night.set_fields(ctx, None, ["finished=now"])
        self.assertEqual(night.tick(ctx, clock=at(10)), ["koniec"])

    def test_tick_detects_stuck_working_ticket_without_worktree(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 2, ["status=working", "task=t-2"])
        at = lambda h: (lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC) + timedelta(hours=h))  # noqa: E731
        fp = mock.Mock(side_effect=AssertionError("bez worktree nie ma odcisku git"))
        self.assertEqual(night.tick(ctx, clock=at(1), fp=fp), ["ok"])
        self.assertEqual(night.tick(ctx, clock=at(2), fp=fp), ["stuck #2 (k=1)"])
        night.set_fields(ctx, 2, ["model=claude-haiku-5-5"])  # hand-back zmienia stan ticketu
        self.assertEqual(night.tick(ctx, clock=at(3), fp=fp), ["ok"])

    def test_fingerprint_follows_untracked_file_content(self) -> None:
        repo = self.root / "wt"
        repo.mkdir()
        for args in (["init", "-q"], ["-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x"]):
            night.subprocess.run(["git", "-C", str(repo), *args], check=True)
        (repo / "new.py").write_text("a = 1\n", encoding="utf-8")
        first = night.fingerprint(str(repo))
        (repo / "new.py").write_text("a = 2\n", encoding="utf-8")
        self.assertNotEqual(night.fingerprint(str(repo)), first)

    def test_start_with_other_numbers_on_active_night_is_error(self) -> None:
        ctx = Path(self.start()["ctx"])
        with self.assertRaisesRegex(ValueError, f"ctx: <sufiks>.*{ctx.name}.*finished=now"):
            night.start_night(self.ws, [3], root=self.root / "cache", clock=lambda: datetime(2026, 12, 21, 22, 0, tzinfo=UTC))
        resumed = night.start_night(self.ws, None, root=self.root / "cache")
        self.assertEqual((resumed["resumed"], resumed["ctx"]), (True, str(ctx)))

    def test_watchdog_resumes_dead_orchestrator_and_halts_after_limit(self) -> None:
        ctx = Path(self.start()["ctx"])
        self.assertEqual(night.watchdog(ctx, "running"), "ok")
        for n in range(1, night.MAX_RESUMES + 1):
            self.assertEqual(night.watchdog(ctx, "interrupted"), f"resume ({n}/{night.MAX_RESUMES})")
        self.assertEqual(night.watchdog(ctx, "idle"), "ok")
        self.assertEqual(night.read_state(ctx)["resumes"], 0)
        for _ in range(night.MAX_RESUMES):
            night.watchdog(ctx, "failed")
        self.assertTrue(night.watchdog(ctx, "failed").startswith("halt: orkiestrator"))
        self.assertIn("orkiestrator", night.read_state(ctx)["halt"])
        self.assertEqual(night.watchdog(ctx, "failed"), "koniec")
        self.assertTrue(night.tick(ctx, clock=lambda: datetime(2026, 12, 20, 23, 0, tzinfo=UTC))[0].startswith("halt: orkiestrator"))

    def test_missing_night_dir_is_value_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "brak stanu nocy"):
            night.read_state(self.root / "nie-ma")

    def test_limit_with_empty_fallback_pauses_instead_of_needs_human(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 2, ["status=working", "idle_ticks=1"])
        at = lambda h: (lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC) + timedelta(hours=h))  # noqa: E731
        verdict = night.limit(ctx, 2, reset="2026-12-20T23:00:00Z", clock=at(0))
        self.assertEqual(verdict, {"verdict": "paused", "until": "2026-12-20T23:05:00Z"})
        state = night.read_state(ctx)
        ticket = state["tickets"]["2"]
        self.assertEqual(
            (ticket["status"], ticket["until"], ticket["paused_from"], ticket["pauses"], ticket["idle_ticks"]),
            ("paused", "2026-12-20T23:05:00Z", "working", 1, 0),
        )
        self.assertEqual(state["pauses"], 1)
        night.set_fields(ctx, 2, ["status=working"])
        self.assertEqual(night.limit(ctx, 2, clock=at(1))["until"], "2026-12-20T23:30:00Z")

    def test_failure_takes_next_entry_but_limit_covers_whole_provider(self) -> None:
        ctx = Path(self.start(impl="claude.heavy")["ctx"])
        night.set_fields(ctx, 1, ["status=working"])
        verdict = night.limit(ctx, 1, reason="provider")
        self.assertEqual((verdict["verdict"], verdict["index"]), ("fallback", 1))
        self.assertEqual(verdict["target"]["options"], [{"id": "effort", "value": "max"}])
        self.assertEqual(night.read_state(ctx)["tickets"]["1"]["status"], "working")
        # Zegar przed sufitem nocy: realny czas po 2026-12-21T06:00Z dawał halt zamiast pauzy.
        clock = lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC)  # noqa: E731
        self.assertEqual(night.limit(ctx, 1, clock=clock)["verdict"], "paused")
        # Limit dotyczy konta: drugi wpis tego samego providera nie jest próbowany (#840).
        night.set_fields(ctx, 2, ["status=working"])
        self.assertEqual(night.limit(ctx, 2, clock=clock)["verdict"], "paused")
        self.assertNotIn("implement_fallback", night.read_state(ctx)["tickets"]["2"])

    def test_tick_resumes_after_until_and_halts_past_pause_ceiling(self) -> None:
        ctx = Path(self.start(max_pauses=1)["ctx"])
        night.set_fields(ctx, 2, ["status=review"])
        at = lambda m: (lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC) + timedelta(minutes=m))  # noqa: E731
        night.limit(ctx, 2, role="review", agent="review-edge", clock=at(0))
        self.assertEqual(night.tick(ctx, clock=at(20)), ["ok"])
        self.assertEqual(night.tick(ctx, clock=at(31)), ["resume #2 (review)"])
        night.set_fields(ctx, 2, ["status=review"])
        verdict = night.limit(ctx, 2, role="review", agent="review-bugbot", clock=at(40))
        self.assertEqual(verdict["verdict"], "halt")
        self.assertIn("limit pauz", verdict["reason"])
        self.assertTrue(night.tick(ctx, clock=at(41))[0].startswith("halt: limit pauz"))

    def test_review_fallback_moves_only_that_agent(self) -> None:
        ctx = Path(self.start(review="claude.heavy")["ctx"])
        night.set_fields(ctx, 2, ["status=review", "worktree=/wt/2"])
        with self.assertRaisesRegex(ValueError, "--agent"):
            night.limit(ctx, 2, role="review")
        with self.assertRaisesRegex(ValueError, "review-tests"):
            night.limit(ctx, 2, role="review", agent="review-tests")
        verdict = night.limit(ctx, 2, role="review", agent="review-edge", reason="provider")
        self.assertEqual((verdict["verdict"], verdict["target"]["model"]), ("fallback", "claude-haiku-5-5"))
        brief = lambda agent: night.brief(ctx, 2, "review", workspace=self.ws, agent=agent)  # noqa: E731
        self.assertEqual(brief("review-edge")["target"]["model"], "claude-haiku-5-5")
        self.assertEqual(brief("review-bugbot")["target"]["model"], "claude-opus-5-5")
        transitions = night.read_state(ctx)["tickets"]["2"]["transitions"]
        self.assertEqual(transitions, ["review-edge: claude-opus-5-5@medium → claude-haiku-5-5@max (błąd providera)"])

    def test_limit_reset_after_deadline_halts_night(self) -> None:
        ctx = Path(self.start()["ctx"])
        verdict = night.limit(ctx, 2, reset="2026-12-21T07:00:00Z", clock=lambda: datetime(2026, 12, 20, 23, 0, tzinfo=UTC))
        self.assertEqual(verdict["verdict"], "halt")
        self.assertIn("po sufitie nocy", verdict["reason"])

    def test_limit_rejects_bad_reset_and_finished_ticket(self) -> None:
        ctx = Path(self.start()["ctx"])
        with self.assertRaisesRegex(ValueError, "--reset"):
            night.limit(ctx, 2, reset="2026-12-21T03:00+00:00")
        night.set_fields(ctx, 1, ["status=merged"])
        with self.assertRaisesRegex(ValueError, "merged"):
            night.limit(ctx, 1)
        self.assertEqual(night.read_state(ctx).get("pauses"), 0)

    def chain_night(self, name: str) -> Path:
        (self.ws / ".ai" / "project.profile.yaml").write_text(CHAIN_PROFILE, encoding="utf-8")
        os.environ["XDG_CACHE_HOME"] = str(self.root / f"xdg-{name}")
        return Path(self.start(impl="opencode.heavy", root=self.root / name)["ctx"])

    def test_any_executor_failure_moves_target_and_records_transition(self) -> None:
        clock = lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC)  # noqa: E731
        for reason, label in (("limit", "limit"), ("provider", "błąd providera"), ("no-handback", "brak hand-backu")):
            with self.subTest(reason=reason):
                ctx = self.chain_night(reason)
                night.set_fields(ctx, 2, ["status=working", "idle_ticks=2"])
                verdict = night.limit(ctx, 2, reason=reason, clock=clock)
                self.assertEqual((verdict["verdict"], verdict["target"]["model"]), ("fallback", "nvidia/b"))
                self.assertEqual(night.brief(ctx, 2, "implement", workspace=self.ws, clock=clock)["target"]["model"], "nvidia/b")
                night.limit(ctx, 2, reason=reason, clock=clock)
                ticket = night.read_state(ctx)["tickets"]["2"]
                self.assertEqual((ticket["status"], ticket["model"], ticket["idle_ticks"]), ("working", "tokenrouter/c", 0))
                self.assertEqual(
                    ticket["transitions"],
                    [f"opencode/a → nvidia/b ({label})", f"nvidia/b → tokenrouter/c ({label})"],
                )

    def test_exhausted_chain_pauses_on_limit_and_needs_human_otherwise(self) -> None:
        ctx = self.chain_night("exhausted")
        night.limit(ctx, 2, reason="provider")
        night.limit(ctx, 2, reason="stuck")
        verdict = night.limit(ctx, 2, reason="provider")
        self.assertEqual(verdict["verdict"], "needs-human")
        self.assertIn("błąd providera", verdict["reason"])
        ticket = night.read_state(ctx)["tickets"]["2"]
        self.assertEqual(ticket["status"], "needs-human")
        self.assertIn("łańcuch wyczerpany", ticket["note"])
        self.assertEqual(night.read_state(ctx).get("pauses"), 0)
        with self.assertRaisesRegex(ValueError, "powód"):
            night.limit(self.chain_night("bad"), 2, reason="other")

    def test_unavailable_first_entry_is_skipped_before_start(self) -> None:
        ctx = self.chain_night("unavailable")
        self.assertEqual(night.limit(ctx, 2, reason="unavailable")["target"]["model"], "nvidia/b")
        out = night.brief(ctx, 2, "implement", workspace=self.ws)
        self.assertEqual((out["target"]["model"], out["clientRequestId"]), ("nvidia/b", "issue-run-demo-2026-12-20-2"))
        night.limit(ctx, 2, reason="unavailable")
        verdict = night.limit(ctx, 2, reason="unavailable")
        self.assertEqual(verdict["verdict"], "needs-human")
        self.assertIn("niedostępny", verdict["reason"])

    def test_unavailable_explicit_model_is_needs_human_not_fallback(self) -> None:
        ctx = Path(self.start(impl=["2=claude:claude-opus-5-5@medium"])["ctx"])
        verdict = night.limit(ctx, 2, reason="unavailable")
        self.assertEqual(verdict["verdict"], "needs-human")
        self.assertIn("claude-opus-5-5@medium", verdict["reason"])
        ctx = Path(self.start(impl=["2=claude:claude-opus-5-5@medium"], root=self.root / "b")["ctx"])
        self.assertEqual(night.limit(ctx, 2, reason="provider")["verdict"], "fallback")

    def test_start_error_leaves_no_night_dir(self) -> None:
        with self.assertRaisesRegex(ValueError, "#7"):
            self.start(impl=["7=claude.heavy"])
        self.assertEqual(list((self.root / "cache").iterdir()), [])

    def test_report_shows_model_and_source(self) -> None:
        ctx = Path(self.start(impl=["2=claude:claude-opus-5-5@medium"])["ctx"])
        report = night.render_report(ctx)
        self.assertIn(
            "| claude-opus-5-5@medium · argument #2 | review-bugbot: claude-haiku-5-5@high · profil;"
            " review-edge: claude-haiku-5-5@high · profil |",
            report,
        )

    def test_cli_plan_and_start_pass_local_env(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        from guides import cli

        for command, target in (("plan", "build_plan"), ("start", "start_night")):
            with (
                self.subTest(command),
                mock.patch.object(cli, target, return_value={}) as called,
                redirect_stdout(StringIO()),
            ):
                cli.main(["run", command, "#1", "--path", str(self.ws), "--host", "vps", "--local-env", "env-1"])
                self.assertEqual(called.call_args.kwargs["local_env"], "env-1")

    def test_cli_impl_and_review_repeat_per_ticket(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        from guides import cli

        gh = FakeGh([_issue(1, labels=["size: M"]), _issue(2, labels=["size: M"])])
        real = night.build_plan
        buf = StringIO()
        with (
            mock.patch.object(cli, "build_plan", lambda *a, **kw: real(*a, gh_run=gh, design_spec=lambda *_: None, **kw)),
            redirect_stdout(buf),
        ):
            cli.main(["run", "plan", "#1", "#2", "--path", str(self.ws), "--host", "local",
                      "--impl", "claude.light", "--impl", "2=claude.heavy", "--review", "1=none"])
        first, second = json.loads(buf.getvalue())["tickets"]
        self.assertEqual((first["implement"]["ref"], second["implement"]["ref"]), ("claude.light", "claude.heavy"))
        self.assertEqual(first["reviews"], [])

    def test_report_shows_transition_chain(self) -> None:
        ctx = self.chain_night("report")
        night.limit(ctx, 2, reason="unavailable")
        night.limit(ctx, 2, reason="provider")
        self.assertIn(
            "przejścia: opencode/a → nvidia/b (niedostępny); nvidia/b → tokenrouter/c (błąd providera)",
            night.render_report(ctx),
        )

    def test_cli_limit_takes_reason(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        from guides import cli

        ctx = self.chain_night("cli")
        buf = StringIO()
        with redirect_stdout(buf):
            cli.main(["run", "limit", "--ctx", str(ctx), "--path", str(self.ws), "#2", "--reason", "provider"])
        self.assertEqual(json.loads(buf.getvalue())["target"]["model"], "nvidia/b")
        self.assertEqual(night.read_state(ctx)["tickets"]["2"]["transitions"], ["opencode/a → nvidia/b (błąd providera)"])

    def test_report_shows_pauses(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.limit(ctx, 2, clock=lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC))
        report = night.render_report(ctx)
        self.assertIn("Pauzy: 1/3", report)
        self.assertIn("| pauzy: 1 |", report)

    def test_report_lists_tickets_skips_and_handoffs(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 1, ["status=merged", "pr=https://x/pull/7"])
        (ctx / "handoff-1.md").write_text("- nowy endpoint /api/x", encoding="utf-8")
        report = night.render_report(ctx)
        self.assertIn("## ISSUE-RUN REPORT", report)
        self.assertIn(
            "| #1 | S (etykieta) | merged | https://x/pull/7 | claude-haiku-5-5@high · profil | review-bugbot: claude-haiku-5-5@high · profil |",
            report,
        )
        self.assertIn("### #1\n- nowy endpoint /api/x", report)
        self.assertIn("## Odroczone\n\nbrak\n", report)

    def test_report_collects_deferred_from_handoffs(self) -> None:
        ctx = Path(self.start()["ctx"])
        (ctx / "handoff-1.md").write_text(
            "- endpoint /api/x\n\n## Odroczone\n- Low: `profileModel` bez testu\n\n## Migracje\n- 0007\n", encoding="utf-8"
        )
        (ctx / "handoff-2.md").write_text("- fakt\n## Odroczone\n- brak\n", encoding="utf-8")
        deferred, handoffs = night.render_report(ctx).split("## Odroczone")[1].split("## Przekazania")
        self.assertEqual(deferred.strip(), "### #1\n- Low: `profileModel` bez testu")
        self.assertIn("- endpoint /api/x", handoffs)
        self.assertIn("## Migracje\n- 0007", handoffs)
        self.assertNotIn("profileModel", handoffs)

    def transcript(self, rel: str, msg_id: str, cache_read: int, minutes: int) -> None:
        """Transkrypt z jednym wywołaniem API i wpisem ``minutes`` minut później."""
        path = self.root / "projects" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        start = datetime(2026, 12, 20, 22, 0, tzinfo=UTC)
        usage = {"input_tokens": 10, "output_tokens": 500, "cache_read_input_tokens": cache_read}
        records = [
            {"timestamp": start.isoformat().replace("+00:00", "Z"), "message": {"id": msg_id, "usage": usage}},
            {"timestamp": (start + timedelta(minutes=minutes)).isoformat(), "type": "system"},
        ]
        path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")

    def test_report_shows_cost_from_retro(self) -> None:
        with mock.patch.dict("os.environ", {night.SESSION_ENV: "orch"}):
            ctx = Path(self.start()["ctx"])
        self.transcript("main/orch.jsonl", "m0", 1_000, 90)
        self.transcript("wt/ticket-a.jsonl", "m1", 2_000_000, 5)
        self.transcript("wt/ticket-b.jsonl", "m2", 1_000_000, 10)
        night.set_fields(ctx, 1, ["status=merged", "session+=ticket-a"])
        night.set_fields(ctx, 1, ["session+=ticket-b"])
        night.set_fields(ctx, 1, ["session+=ticket-b"])
        night.set_fields(ctx, 2, ["status=needs-human"])
        report = night.render_report(ctx, projects_root=self.root / "projects")
        self.assertIn("| Koszt (tury / cache_read / output / kontekst / czas) |", report)
        self.assertIn("| 2 / 3.0M / 1k / 2.0M / 10m |", report)
        self.assertIn("| n/d — brak `session` |", report)
        self.assertIn("Koszt orkiestratora (tury / cache_read / output / kontekst / czas): 1 / 1k / 500 / 1k / 1h 30m", report)
        self.assertIn("Suma nocy (orkiestrator + tickety, bez osobnych sesji review): 3 / 3.0M / 2k / 2.0M / 1h 30m · niepełna, brak: #2", report)

    def test_report_cost_of_subagent_ticket_is_not_counted_twice(self) -> None:
        with mock.patch.dict("os.environ", {night.SESSION_ENV: "orch"}):
            ctx = Path(self.start()["ctx"])
        self.transcript("main/orch.jsonl", "m0", 1_000, 1)
        self.transcript("main/orch/subagents/agent-a1.jsonl", "m1", 5_000, 1)
        night.set_fields(ctx, 1, ["status=merged", "session=a1"])
        # Id rodzica odczytane w subagencie nie jest sesją ticketu.
        night.set_fields(ctx, 2, ["status=merged", "session=orch"])
        report = night.render_report(ctx, projects_root=self.root / "projects")
        self.assertIn("| 1 / 5k / 500 / 5k / 1m |", report)
        self.assertIn("kontekst / czas): 1 / 1k / 500 / 1k / 1m", report)
        self.assertIn("sesji review): 2 / 6k / 1k / 5k / 1m · niepełna, brak: #2", report)

    def test_report_cost_without_transcript(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 1, ["status=merged", "session=thread:x%3A1"])
        report = night.render_report(ctx, projects_root=self.root / "projects")
        self.assertIn("| n/d — brak transkryptu thread:x%3A1 |", report)
        self.assertIn("Suma nocy (orkiestrator + tickety, bez osobnych sesji review): n/d · niepełna, brak: orkiestrator, #1", report)

    def test_report_marks_cost_incomplete_after_fallback(self) -> None:
        ctx = Path(self.start()["ctx"])
        self.transcript("wt/second.jsonl", "m1", 5_000, 1)
        night.set_fields(ctx, 1, ["status=merged", "implement_fallback=1", "session+=second"])
        self.assertIn("brak: orkiestrator, #1", night.render_report(ctx, projects_root=self.root / "projects"))

    def test_session_append_splits_ids_and_skips_placeholder(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 1, ["session+=n/d"])
        night.set_fields(ctx, 1, ["session+=a, b"])
        self.assertEqual(night.read_state(ctx)["tickets"]["1"]["session"], ["a", "b"])

    def test_split_deferred_keeps_heading_text_and_code_blocks(self) -> None:
        self.assertEqual(night._split_deferred("## Odroczone: Low: brak testu"), ("", "Low: brak testu"))
        block = "```sh\n# komentarz\n```\n- Low: x"
        self.assertEqual(night._split_deferred(f"## Odroczone\n{block}\n## Dalej\n- fakt"), ("## Dalej\n- fakt", block))

    def test_report_skips_handoff_without_facts(self) -> None:
        ctx = Path(self.start()["ctx"])
        (ctx / "handoff-1.md").write_text("## Odroczone\n- Low: x\n", encoding="utf-8")
        self.assertTrue(night.render_report(ctx).endswith("## Przekazania\n\nbrak\n"))

    def test_resumed_night_adds_orchestrator_session(self) -> None:
        for session in ("orch-1", "orch-2", "orch-2"):
            with mock.patch.dict("os.environ", {night.SESSION_ENV: session}):
                ctx = Path(self.start()["ctx"])
        self.assertEqual(night.read_state(ctx)["session"], ["orch-1", "orch-2"])

    def test_report_model_from_handback_keeps_effort(self) -> None:
        ctx = Path(self.start(impl="claude.heavy")["ctx"])
        night.set_fields(ctx, 1, ["model=claude-opus-5-5"])
        night.limit(ctx, 2)
        night.set_fields(ctx, 2, ["model=claude-haiku-5-5"])
        report = night.render_report(ctx)
        self.assertIn("| claude-opus-5-5@medium · argument globalny |", report)
        self.assertIn("| claude-haiku-5-5@max · argument globalny |", report)

    def test_report_says_resume_is_manual_without_t3_tick(self) -> None:
        ctx = Path(self.start()["ctx"])
        self.assertIn("Wznowienie: ręczne", night.render_report(ctx))
        night.set_fields(ctx, None, ["tick=st-1"])
        self.assertNotIn("Wznowienie: ręczne", night.render_report(ctx))


# Zlecenie sesji ticketu dosłownie z karty `issue-run.md` sprzed #799: `brief` ma dawać ten sam tekst.
ORDER = """Ticket #{n}, baza {base}, CTX {ctx}, branch {branch}, rozmiar {size}
Review: {review}
Handoffy blokujących: {handoffs}
Polecenia z celu: {goal}
Język wyjścia: {lang}"""


class BriefTest(NightTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ctx = Path(self.start(impl="claude.heavy")["ctx"])

    def brief(self, number: int | None, role: str, **kwargs) -> dict:
        return night.brief(self.ctx, number, role, workspace=self.ws, **kwargs)

    def test_implement_brief_keeps_order_text_and_t3_fields(self) -> None:
        ticket = night.read_state(self.ctx)["tickets"]["2"]
        out = self.brief(2, "implement")
        self.assertEqual(out["title"], ticket["branch"])
        self.assertEqual(out["clientRequestId"], "issue-run-demo-2026-12-20-2")
        self.assertEqual(
            out["target"],
            {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-5", "options": {"effort": "medium"}},
        )
        self.assertEqual(out["alias"], "opus")
        expected = ORDER.format(
            n=2, base="dev", ctx=self.ctx, branch=ticket["branch"], size="M",
            review="przez orkiestratora", handoffs="brak", goal="brak", lang="pl",
        )
        self.assertTrue(out["task"].startswith("Wykonaj procedurę `issue-run-ticket`"))
        self.assertIn(expected, out["task"])
        self.assertIn("dalszą delegację", out["task"])

    def test_ticket_without_reviews_checks_spec_itself_and_gets_handoffs_and_goal(self) -> None:
        state = night.read_state(self.ctx)
        state["tickets"]["1"]["blocked_by"] = [7, 9]
        state["tickets"]["1"]["reviews"] = []
        night.write_state(self.ctx, state)
        task = self.brief(1, "implement", goal="#1 pomiń PDF")["task"]
        self.assertIn("Review: brak — sam sprawdzasz Spec", task)
        self.assertIn(f"Handoffy blokujących: {self.ctx / 'handoff-7.md'}, {self.ctx / 'handoff-9.md'}", task)
        self.assertIn("Polecenia z celu: #1 pomiń PDF", task)

    def test_remote_ticket_goes_to_local_environment(self) -> None:
        state = night.read_state(self.ctx)
        state["tickets"]["2"] |= {"env": "env-1", "blocked_by": [1, 7], "status": "working", "worktree": "/remote/2"}
        night.write_state(self.ctx, state)
        (self.ctx / "handoff-1.md").write_text("- model Order\n", encoding="utf-8")
        out = self.brief(2, "implement")
        self.assertEqual(out["target"]["environmentId"], "env-1")
        self.assertIn("Host wykonania: local (env-1). Pierwszy krok: `kit-ai host`", out["task"])
        self.assertIn("#1:\n- model Order\n#7:\nbrak pliku", out["task"])
        self.assertNotIn(str(self.ctx), out["task"])
        self.assertRegex(out["task"], r"git switch -c \S+ origin/dev")
        self.assertNotIn("git switch -c", self.brief(2, "resume")["task"])
        self.assertEqual(self.brief(2, "resume")["target"]["environmentId"], "env-1")
        self.assertEqual(self.brief(2, "review", agent="review-edge")["target"]["environmentId"], "env-1")
        self.assertNotIn("environmentId", self.brief(1, "implement")["target"])
        self.assertIn("`env` (#2)", self.brief(None, "tick")["prompt"])
        self.assertIn("host wykonania: local (env-1)", night.render_report(self.ctx))

    def test_tick_reads_remote_progress_from_state(self) -> None:
        state = night.read_state(self.ctx)
        state["tickets"]["2"] |= {"env": "env-1", "status": "working", "worktree": "/remote/2"}
        night.write_state(self.ctx, state)

        def tick() -> list[str]:
            return night.tick(
                self.ctx, clock=lambda: datetime(2026, 12, 20, 23, 0, tzinfo=UTC), fp=lambda _: self.fail("odcisk zdalnej ścieżki")
            )

        self.assertEqual(tick(), ["ok"])
        self.assertEqual(tick(), ["stuck #2 (k=1)"])
        night.set_fields(self.ctx, 2, ["progress=item-9"])
        self.assertEqual(tick(), ["ok"])

    def test_fallback_and_resume_suffixes_follow_limit_state(self) -> None:
        with self.assertRaisesRegex(ValueError, "kit-ai run limit"):
            self.brief(2, "fallback")
        night.set_fields(self.ctx, 2, ["status=working"])
        night.limit(self.ctx, 2, reason="provider")
        night.set_fields(self.ctx, 2, ["worktree=/wt/2"])
        out = self.brief(2, "fallback")
        self.assertEqual(out["clientRequestId"], "issue-run-demo-2026-12-20-2-zapas-1")
        self.assertEqual(out["target"]["options"], {"effort": "max"})
        self.assertEqual(out["alias"], "haiku")
        # Po zapasie zwykłe zlecenie i wznowienie też idą na bieżący wpis łańcucha.
        self.assertEqual(self.brief(2, "implement")["target"]["model"], "claude-haiku-5-5")
        night.limit(self.ctx, 2, clock=lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC))
        resume = self.brief(2, "resume")
        self.assertEqual(resume["clientRequestId"], "issue-run-demo-2026-12-20-2-wznowienie-1")
        self.assertIn("kontynuuj z brancha", resume["task"].lower())

    def test_fallback_continues_in_ticket_worktree(self) -> None:
        self.assertEqual(self.brief(2, "implement")["isolation"], "worktree")
        night.limit(self.ctx, 2, reason="no-handback")
        with self.assertRaisesRegex(ValueError, "worktree="):
            self.brief(2, "fallback")
        night.set_fields(self.ctx, 2, ["worktree=/wt/2"])
        for role in ("fallback", "resume"):
            out = self.brief(2, role)
            self.assertEqual(out["isolation"], "shared")
            branch = night.read_state(self.ctx)["tickets"]["2"]["branch"]
            self.assertIn(f"Kontynuacja: worktree /wt/2, branch {branch}", out["task"])
            self.assertIn("nie zaczynaj od nowa", out["task"])
            self.assertIn("WIP", out["task"])

    def test_review_brief_per_agent_needs_worktree(self) -> None:
        with self.assertRaisesRegex(ValueError, "worktree"):
            self.brief(2, "review", agent="review-edge")
        night.set_fields(self.ctx, 2, ["worktree=/wt/2"])
        with self.assertRaisesRegex(ValueError, "--agent"):
            self.brief(2, "review")
        out = self.brief(2, "review", agent="review-edge")
        self.assertNotIn("clientRequestId", out)
        self.assertEqual((out["agent"], out["target"]["model"]), ("review-edge", "claude-haiku-5-5"))
        for needle in (
            "/wt/2", "git diff origin/dev...HEAD", "`/kit-ai:review-edge`", "Severity | Location | Finding | Fix",
            "Kryterium ukończenia", "Nie edytuj plików", "Język wyjścia: pl",
        ):
            self.assertIn(needle, out["task"])
        self.assertNotIn("review-bugbot", out["task"])
        night.set_fields(self.ctx, 1, ["worktree=/wt/1"])
        self.assertIn("`/kit-ai:review-bugbot`", self.brief(1, "review")["task"])
        state = night.read_state(self.ctx)
        state["tickets"]["2"]["reviews"].append({**state["tickets"]["2"]["reviews"][0], "agent": "open-code-review-delegate"})
        state["tickets"]["1"]["reviews"] = []
        night.write_state(self.ctx, state)
        self.assertIn("`/open-code-review-delegate`", self.brief(2, "review", agent="open-code-review-delegate")["task"])
        with self.assertRaisesRegex(ValueError, "bez review"):
            self.brief(1, "review")

    def test_missing_target_is_error(self) -> None:
        state = night.read_state(self.ctx)
        state["tickets"]["2"]["implement"] = {"ref": "claude.x", "error": "brak targets.claude.x w Profilu"}
        night.write_state(self.ctx, state)
        with self.assertRaisesRegex(ValueError, "brak targets.claude.x"):
            self.brief(2, "implement")

    def test_tick_and_watchdog_schedules(self) -> None:
        tick = self.brief(None, "tick")
        self.assertEqual(tick["clientRequestId"], "issue-run-demo-2026-12-20-tick")
        self.assertEqual(tick["schedule"], {"type": "interval", "everyMs": 3600000})
        self.assertTrue(tick["bindToCurrentThread"])
        self.assertIn(f"kit-ai run tick --ctx {self.ctx}", tick["prompt"])
        self.assertIn("/kit-ai:issue-run", tick["prompt"])
        self.assertIn("--reason stuck", tick["prompt"])
        with mock.patch.dict("os.environ", {"T3CODE_THREAD_ID": "th-1"}):
            dog = self.brief(None, "watchdog")
        self.assertEqual(dog["clientRequestId"], "issue-run-demo-2026-12-20-watchdog")
        self.assertEqual(dog["schedule"], {"type": "interval", "everyMs": 1800000})
        self.assertEqual((dog["bindToCurrentThread"], dog["freshSession"]), (False, True))
        self.assertIn("t3_thread_read(threadId: th-1", dog["prompt"])
        self.assertIn(f"kit-ai run watchdog --ctx {self.ctx}", dog["prompt"])
        # Każda świeża sesja watchdoga sama dołącza do grupy runu: orkiestrator nie zna jej id.
        self.assertIn(f"kit-ai run brief --ctx {self.ctx} --role group", dog["prompt"])
        # Halt po nieudanych wznowieniach zamyka grupę z watchdoga, bo orkiestrator już nie wstanie.
        self.assertIn("„Koniec grupy” z `.ai/issue-run-t3.md` §0", dog["prompt"])
        with mock.patch.dict("os.environ", {"T3CODE_THREAD_ID": ""}), self.assertRaisesRegex(ValueError, "T3CODE_THREAD_ID"):
            self.brief(None, "watchdog")

    def test_thread_group_is_constant_for_run_and_unique_between_runs(self) -> None:
        first = self.brief(None, "group")
        self.assertEqual(first["action"], "group")
        group = first["group"]
        self.assertEqual(str(uuid.UUID(group["id"])), group["id"])
        numbers = night.read_state(self.ctx)["tickets"]
        self.assertEqual(group["name"], "issue-run " + " ".join(f"#{num}" for num in numbers))
        self.assertEqual((group["icon"]["kind"], group["icon"]["name"]), ("lucide", "list-checks"))
        # Postęp runu i wznowienie nie zmieniają grupy.
        night.set_fields(self.ctx, 1, ["status=merged"])
        night.set_fields(self.ctx, None, ["tick=sch-1", "pauses+=1"])
        self.assertEqual(self.brief(None, "group"), first)
        state = night.read_state(self.ctx)
        for key, value in (("ctx", f"{self.ctx}-b"), ("started", "2026-12-21T00:00:00Z")):
            night.write_state(self.ctx, {**state, key: value})
            self.assertNotEqual(self.brief(None, "group")["group"]["id"], group["id"], key)

    def other_night(self, suffix: str) -> Path:
        """Druga trwająca noc w tym samym katalogu cache, także innego repo."""
        ctx = self.ctx.parent / f"issue-run-{suffix}"
        ctx.mkdir()
        state = night.read_state(self.ctx)
        state.pop("color", None)
        night.write_state(ctx, {**state, "ctx": str(ctx), "repo": suffix})
        return ctx

    def group_color(self, ctx: Path | None = None, **kwargs) -> str:
        return night.brief(ctx or self.ctx, None, "group", workspace=self.ws, **kwargs)["group"]["icon"]["color"]

    def test_group_color_avoids_taken_and_result_colors(self) -> None:
        self.assertFalse({"green", "yellow", "red"} & set(night.GROUP_COLORS))
        free = night.GROUP_COLORS[3]
        taken = [color for color in night.GROUP_COLORS if color != free]
        self.assertEqual(self.group_color(taken=taken), free)
        self.assertEqual(night.read_state(self.ctx)["color"], free)
        # Zapisany kolor wygrywa z późniejszą listą zajętych (wznowienie widzi na niej własną grupę).
        self.assertEqual(self.group_color(taken=[free]), free)

    def test_parallel_nights_get_different_colors_until_pool_is_empty(self) -> None:
        nights = [self.ctx, *(self.other_night(f"repo{i}-2026-12-20") for i in range(len(night.GROUP_COLORS)))]
        colors = [self.group_color(ctx) for ctx in nights]
        self.assertEqual(set(colors[:-1]), set(night.GROUP_COLORS))
        self.assertIn(colors[-1], night.GROUP_COLORS)

    def test_finished_night_releases_color(self) -> None:
        other = self.other_night("repo-2026-12-20")
        color = self.group_color(other)
        night.set_fields(other, None, ["finished=now"])
        self.assertEqual(self.group_color(taken=[item for item in night.GROUP_COLORS if item != color]), color)

    def test_group_result_color_and_settle(self) -> None:
        work = self.group_color()
        cases = (
            (("merged", "merged"), "finished=now", "green", True),
            (("merged", "needs-human"), "finished=now", "yellow", False),
            (("needs-human", "skipped"), "halt=sufit", "yellow", False),
            (("merged", "pr"), "finished=now", "red", False),
            (("merged", "skipped"), "finished=now", "red", False),
            (("merged", "working"), "halt=sufit", "red", False),
            (("merged", "merged"), "halt=sufit", "green", False),
        )
        for statuses, end, color, settle in cases:
            with self.subTest(statuses=statuses, end=end):
                for num, status in zip((1, 2), statuses, strict=True):
                    night.set_fields(self.ctx, num, [f"status={status}"])
                running = self.brief(None, "group")
                self.assertEqual(running["group"]["icon"]["color"], work)
                self.assertNotIn("settle", running)
                night.set_fields(self.ctx, None, [end])
                out = self.brief(None, "group")
                self.assertEqual((out["group"]["icon"]["color"], out["settle"]), (color, settle))
                self.assertEqual(out["group"]["id"], running["group"]["id"])
                night.set_fields(self.ctx, None, ["finished=null", "halt=null"])
                self.assertEqual(self.group_color(), work)

    def test_group_result_counts_open_skipped_issues(self) -> None:
        closed_skip = {"number": 3, "title": "zamknięte issue", "reason": "zamknięte"}
        open_skip = {"number": 3, "title": "zależne issue", "reason": "zależność #1 pominięta"}
        parent_skip = {
            "number": 4,
            "title": "parent issue",
            "reason": "issue nadrzędne, wszystkie sub-issues zamknięte (2) — sprawdź i zamknij",
        }
        cases = (
            (("merged", "merged"), [], "finished=now", "green", True),
            (("merged", "merged"), [closed_skip], "finished=now", "green", True),
            (("merged", "merged"), [closed_skip], "halt=sufit", "green", False),
            (("merged", "merged"), [open_skip], "finished=now", "red", False),
            (("merged", "merged"), [closed_skip, open_skip], "finished=now", "red", False),
            (("merged", "needs-human"), [open_skip], "finished=now", "yellow", False),
            (("merged", "merged"), [parent_skip], "finished=now", "red", False),
        )
        for statuses, skipped, end, color, settle in cases:
            with self.subTest(statuses=statuses, skipped=[s["reason"] for s in skipped], end=end):
                state = night.read_state(self.ctx)
                state["skipped"] = skipped
                for num, status in zip((1, 2), statuses, strict=True):
                    state["tickets"][str(num)]["status"] = status
                night.write_state(self.ctx, state)
                night.set_fields(self.ctx, None, [end])
                out = self.brief(None, "group")
                self.assertEqual((out["group"]["icon"]["color"], out["settle"]), (color, settle))
                night.set_fields(self.ctx, None, ["finished=null", "halt=null"])

    def test_resumed_halted_night_returns_to_work_color(self) -> None:
        work = self.group_color()
        for _ in range(night.MAX_RESUMES + 1):
            night.watchdog(self.ctx, "failed")
        self.assertEqual(self.group_color(), "red")
        self.assertTrue(self.start()["resumed"])
        self.assertEqual(self.group_color(), work)
        self.assertEqual(night.watchdog(self.ctx, "failed"), f"resume (1/{night.MAX_RESUMES})")

    def test_ticket_roles_need_number(self) -> None:
        with self.assertRaisesRegex(ValueError, "#N"):
            self.brief(None, "implement")

    def test_cli_prints_brief_json(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO

        from guides import cli

        buf = StringIO()
        with redirect_stdout(buf):
            code = cli.main(["run", "brief", "--ctx", str(self.ctx), "--path", str(self.ws), "#1", "--role", "implement"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue())["clientRequestId"], "issue-run-demo-2026-12-20-1")
        free = night.GROUP_COLORS[0]
        taken = ", ".join([*night.GROUP_COLORS[1:], "green"])
        buf = StringIO()
        with redirect_stdout(buf):
            cli.main(["run", "brief", "--ctx", str(self.ctx), "--path", str(self.ws), "--role", "group", "--taken", taken])
        self.assertEqual(json.loads(buf.getvalue())["group"]["icon"]["color"], free)
        night.set_fields(self.ctx, 2, ["worktree=/wt/2"])
        buf = StringIO()
        with redirect_stdout(buf):
            cli.main(["run", "brief", "--ctx", str(self.ctx), "--path", str(self.ws), "#2", "--role", "review", "--agent", "review-edge"])
        self.assertEqual(json.loads(buf.getvalue())["agent"], "review-edge")
        buf = StringIO()
        with redirect_stdout(buf):
            cli.main(["run", "limit", "--ctx", str(self.ctx), "--path", str(self.ws), "#2", "--role", "review",
                      "--agent", "review-edge", "--reason", "provider"])
        self.assertEqual(json.loads(buf.getvalue())["verdict"], "needs-human")


class GatesTest(unittest.TestCase):
    OVERLAY = (
        "## Komendy\n- x\n\n## Bramki po ścieżkach\n\n"
        "- `templates/**`, `manifest.yaml`: `uv run python -m unittest tests.test_reload_snapshot`\n"
        "- `src/**/*.py`: `uv run ruff check src`\n\n## Inne\n- `docs/**`: `nie bramka`\n"
    )
    # Te same reguły co w sekcji OVERLAY, zapisane blokiem `gates:` Profilu (#776).
    GATES = [
        {"paths": ["templates/**", "manifest.yaml"], "run": "uv run python -m unittest tests.test_reload_snapshot"},
        {"paths": ["src/**/*.py"], "run": "uv run ruff check src"},
    ]
    FILES = ["templates/a.md", "src/guides/x.py", "docs/x.md"]

    def test_glob_match(self) -> None:
        self.assertTrue(night.glob_match("**/auth/**", "backend/auth/views.py"))
        self.assertTrue(night.glob_match("**/auth/**", "auth/x.py"))
        self.assertTrue(night.glob_match(".env*", "backend/.env.local"))
        self.assertTrue(night.glob_match("src/**/*.py", "src/guides/night.py"))
        self.assertFalse(night.glob_match("src/*.py", "src/guides/night.py"))

    def test_profile_gates_match_overlay_section_commands(self) -> None:
        legacy = night.evaluate_gates(self.FILES, "dev", overlay_text=self.OVERLAY)
        profile = night.evaluate_gates(self.FILES, "dev", profile={"gates": self.GATES}, overlay_text=self.OVERLAY)
        commands = ["uv run python -m unittest tests.test_reload_snapshot", "uv run ruff check src"]
        self.assertEqual([c["command"] for c in legacy["checks"]], commands)
        self.assertEqual([c["command"] for c in profile["checks"]], commands)
        self.assertEqual(profile["gates_source"], "profil")
        self.assertEqual(profile["warnings"], [])

    def test_overlay_section_gives_migration_warning(self) -> None:
        result = night.evaluate_gates(self.FILES, "dev", overlay_text=self.OVERLAY)
        self.assertEqual(result["gates_source"], "overlay")
        self.assertTrue(any("gates:" in warning and "Bramki po ścieżkach" in warning for warning in result["warnings"]))

    def test_empty_gates_fall_back_to_derived_with_warning(self) -> None:
        result = night.evaluate_gates(["a.py"], "dev", profile={"gates": []}, fallback=["uv run ruff check ."])
        self.assertEqual([c["command"] for c in result["checks"]], ["uv run ruff check ."])
        self.assertEqual(result["gates_source"], "CI")
        self.assertTrue(any("gates:" in warning for warning in result["warnings"]))
        self.assertIn("gates:", night.render_gates(result))
        empty = night.evaluate_gates(["a.py"], "dev")
        self.assertEqual(empty["checks"], [])
        self.assertTrue(empty["warnings"])

    def test_default_protected_list_without_kit_guards(self) -> None:
        globs, mode = night.merge_policy({})
        self.assertEqual(mode, "review")
        self.assertNotIn("templates/shared/guards/**", globs)
        result = night.evaluate_gates([".github/workflows/ci.yml", "templates/shared/guards/git-guard.mjs"], "dev")
        self.assertEqual(result["protected"], [".github/workflows/ci.yml"])

    def test_profile_change_is_always_protected(self) -> None:
        result = night.evaluate_gates([".ai/project.profile.yaml"], "dev", profile={"merge": {"protected": []}})
        self.assertEqual(result["protected"], [".ai/project.profile.yaml"])

    def test_changed_files_keeps_rename_source_and_fails_closed(self) -> None:
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True)  # noqa: E731
            git("init", "-q")
            git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            (repo / "auth").mkdir()
            (repo / "auth" / "x.py").write_text("x = 1\n" * 20, encoding="utf-8")
            git("add", ".")
            git("commit", "-qm", "init")
            git("update-ref", "refs/remotes/origin/dev", "HEAD")
            (repo / "core").mkdir()
            git("mv", "auth/x.py", "core/x.py")
            self.assertEqual(sorted(night.changed_files(repo, "dev")), ["auth/x.py", "core/x.py"])
            with self.assertRaisesRegex(ValueError, "origin/brak"):
                night.changed_files(repo, "brak")

    def test_profile_protected_replaces_default_list(self) -> None:
        profile = {"merge": {"protected": ["backend/src/apps/accounts/**", "backend/src/core/services/allauth/**"]}}
        files = [
            "backend/src/apps/accounts/models.py",
            "frontend/web/src/components/auth/LoginForm.tsx",
            "backend/src/apps/orders/migrations/0002_x.py",
        ]
        result = night.evaluate_gates(files, "dev", profile=profile)
        self.assertEqual(result["protected"], ["backend/src/apps/accounts/models.py"])

    def test_protected_mode_review_merges_after_security_review(self) -> None:
        result = night.evaluate_gates([".github/workflows/ci.yml", "docs/x.md"], "dev")
        self.assertTrue(result["auto_merge"])
        self.assertEqual(result["protected_mode"], "review")
        self.assertEqual(result["required_reviews"], ["review-security"])
        self.assertIn("review-security", night.render_gates(result))
        plain = night.evaluate_gates(["docs/x.md"], "dev")
        self.assertEqual((plain["auto_merge"], plain["required_reviews"]), (True, []))

    def test_protected_mode_human_blocks_auto_merge(self) -> None:
        profile = {"merge": {"protected_mode": "human"}}
        blocked = night.evaluate_gates([".github/workflows/ci.yml"], "dev", profile=profile)
        self.assertFalse(blocked["auto_merge"])
        self.assertEqual(blocked["required_reviews"], [])
        self.assertIn(".github/workflows/ci.yml", blocked["auto_merge_reason"])
        self.assertTrue(night.evaluate_gates(["docs/x.md"], "dev", profile=profile)["auto_merge"])

    def test_invalid_blocks_name_the_key(self) -> None:
        cases = {
            "merge": {"merge": "x"},
            "merge.when": {"merge": {"when": 1}},
            "merge.protected": {"merge": {"protected": "a/**"}},
            r"merge.protected\[1\]": {"merge": {"protected": ["a/**", " "]}},
            "merge.protected_mode": {"merge": {"protected_mode": "auto"}},
            "gates": {"gates": {"paths": ["a"]}},
            r"gates\[0\].run": {"gates": [{"paths": ["a/**"]}]},
            r"gates\[0\].paths": {"gates": [{"paths": [], "run": "x"}]},
            r"gates\[0\].when": {"gates": [{"paths": ["a/**"], "run": "x", "when": "y"}]},
            r"gates\[0\].host: nieznany host 'windows'": {
                "gates": [{"paths": ["a/**"], "run": "x", "host": "windows"}]
            },
            r"gates\[0\].host: nieznany host None": {"gates": [{"paths": ["a/**"], "run": "x", "host": None}]},
            r"merge.protected\[0\]: glob": {"merge": {"protected": ["./backend/**"]}},
            r"gates\[0\].paths: glob": {"gates": [{"paths": ["**/*.{py,md}"], "run": "x"}]},
            r"gates\[1\].paths: glob": {"gates": [{"paths": ["a/**"], "run": "x"}, {"paths": ["src\\**"], "run": "y"}]},
        }
        for key, profile in cases.items():
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                night.validate_gate_config(profile)

    def test_host_scoped_gate_runs_on_its_host_and_is_skipped_elsewhere(self) -> None:
        profile = {
            "gates": [
                {"paths": ["backend/**"], "run": "lint"},
                {"paths": ["backend/**"], "run": "smoke", "host": "local"},
                {"paths": ["docs/**"], "run": "docs", "host": "local"},
            ]
        }
        files = ["backend/app.py"]
        local = night.evaluate_gates(files, "dev", profile=profile, host="local")
        self.assertEqual([c["command"] for c in local["checks"]], ["lint", "smoke"])
        self.assertEqual(local["skipped"], [])
        with mock.patch("guides.issue_run.get_host_profile", return_value="vps"):
            vps = night.evaluate_gates(files, "dev", profile=profile)
        self.assertEqual([c["command"] for c in vps["checks"]], ["lint"])
        self.assertEqual(
            [(s["command"], s["host"], s["reason"]) for s in vps["skipped"]],
            [("smoke", "local", "tylko host local, weryfikuje CI")],
        )
        self.assertIn("- pominięte: `smoke` — tylko host local, weryfikuje CI", night.render_gates(vps))

    def test_only_skipped_gates_are_reported_and_do_not_fall_back(self) -> None:
        profile = {"gates": [{"paths": ["**"], "run": "smoke", "host": "local"}]}
        result = night.evaluate_gates(["a.py"], "dev", profile=profile, fallback=["ruff"], host="vps")
        self.assertEqual((result["checks"], result["gates_source"]), ([], "profil"))
        self.assertNotIn("brak bramek", night.render_gates(result))
        lines: list[str] = []
        self.assertEqual(night.run_gates(Path("."), result, out=lines.append), 0)
        self.assertEqual(
            lines, ["Brak bramek dla zmienionych ścieżek; pominięte: `smoke` (tylko host local, weryfikuje CI)."]
        )

    def test_command_running_on_this_host_is_not_listed_as_skipped(self) -> None:
        gates = [
            {"paths": ["src/**"], "run": "x", "host": "vps"},
            {"paths": ["src/**"], "run": "x", "host": "local"},
            {"paths": ["src/**"], "run": "y", "host": "vps"},
        ]
        result = night.evaluate_gates(["src/a.py"], "dev", profile={"gates": gates}, host="local")
        self.assertEqual([c["command"] for c in result["checks"]], ["x"])
        self.assertEqual([(s["command"], s["reason"]) for s in result["skipped"]], [("y", "tylko host vps")])

    def test_run_gates_stops_at_first_failure(self) -> None:
        result = {"checks": [{"command": "exit 3", "files": []}, {"command": "exit 0", "files": []}]}
        lines: list[str] = []
        with (
            mock.patch("guides.issue_run.shutil.which", return_value=None),
            mock.patch("guides.issue_run.subprocess.run", return_value=mock.Mock(returncode=3)) as run,
        ):
            self.assertEqual(night.run_gates(Path("."), result, out=lines.append), 1)
        # Bez rtk w PATH komenda idzie jak dotąd: wyjście wprost na terminal (#786).
        run.assert_called_once_with("exit 3", cwd=Path("."), shell=True, check=False)
        self.assertEqual(run.call_count, 1)
        self.assertIn("BRAMKA CZERWONA", lines[-1])

    def _run_real_gate(self, body: str) -> tuple[int, str]:
        """Bramka z prawdziwym `unittest` i cudzysłowami w komendzie, na hoście z rtk."""
        lines: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "test_gate_case.py").write_text(body, encoding="utf-8")
            # Wiodące `cd .`: cmd.exe zdejmuje skrajne cudzysłowy, gdy linia się nimi zaczyna.
            command = f'cd . && "{sys.executable}" -m unittest discover -v -s . -p "test_gate_case.py"'
            with mock.patch("guides.issue_run.shutil.which", return_value="rtk"):
                code = night.run_gates(Path(tmp), {"checks": [{"command": command, "files": []}]}, out=lines.append)
        return code, "\n".join(lines)

    def test_red_gate_keeps_failures_and_code_with_rtk(self) -> None:
        code, output = self._run_real_gate(
            "import unittest\n\n\nclass Case(unittest.TestCase):\n"
            "    def test_fine(self): pass\n"
            "    def test_first_red(self): self.fail('żółty komunikat')\n"
            "    def test_second_red(self): raise RuntimeError('boom')\n"
        )
        log = Path(output.split("Pełne wyjście: ")[1].splitlines()[0])
        self.addCleanup(log.unlink)
        self.assertEqual(code, 1)
        for expected in ("FAIL: test_first_red", "ERROR: test_second_red", "żółty komunikat", "boom", "(kod 1)"):
            self.assertIn(expected, output)
        self.assertNotIn("test_fine", output)
        self.assertIn(b"test_fine", log.read_bytes())

    def test_green_gate_prints_only_tail_with_rtk(self) -> None:
        tests = "".join(f"    def test_n{i}(self): pass\n" for i in range(30))
        code, output = self._run_real_gate(f"import unittest\n\n\nclass Case(unittest.TestCase):\n{tests}")
        self.assertEqual(code, 0)
        self.assertIn("Ran 30 tests", output)
        self.assertIn("Bramki zielone.", output)
        self.assertLessEqual(len(output.splitlines()), night.GREEN_TAIL + 2)
        self.assertNotIn("Pełne wyjście", output)

    def test_condensed_red_drops_only_passing_noise(self) -> None:
        kept = [
            "....F..s [ 50%]",
            "u.py .F. [ 90%]",
            "t.py::test_c FAILED [ 30%]",
            "E   assert 'x PASSED y'",
            "E   waiting ... ok",
            "ERROR t.py::test_d - fixture",
        ]
        noise = [
            "........ [100%]",
            "t.py ..s [ 66%]",
            "test_a (t.C.test_a) ... ok",
            "t.py::test_a PASSED [ 10%]",
            "[gw0] [ 20%] PASSED t.py::test_b",
        ]
        self.assertEqual(night.condense_gate_output("\n".join([*noise, *kept]), ok=False).splitlines(), kept)


CLOUD_BODY = """## Zakres
- plik

## Sprawdzenie w chmurze

```bash
# komentarz
docker compose up -d db
npm ci && \\
  npm run build

echo 'it works'
```

## Kontekst
```bash
echo poza sekcją
```
"""
CLOUD_COMMANDS = ["docker compose up -d db", "npm ci && npm run build", "echo 'it works'"]


class CloudCheckTest(NightTestCase):
    def enable(self, value: str = "true") -> None:
        (self.ws / ".ai" / "project.profile.yaml").write_text(PROFILE + f"cloud_check: {value}\n", encoding="utf-8")

    def cloud_night(self, body: str = CLOUD_BODY) -> Path:
        self.enable()
        gh = FakeGh([_issue(1, labels=["size: S"], body=body), _issue(2)])
        return Path(
            self.start(plan_fn=lambda ws, nums, **kw: night.build_plan(
                ws, nums, host="vps", gh_run=gh, design_spec=lambda *_: None, **kw
            ))["ctx"]
        )

    def test_plan_reads_commands_on_vps_with_key(self) -> None:
        self.enable()
        gh = FakeGh([_issue(1, body=CLOUD_BODY), _issue(2)])
        first, second = self.plan(gh, [1, 2], host="vps")["tickets"]
        self.assertEqual(first["cloud_check"], CLOUD_COMMANDS)
        self.assertNotIn("cloud_check", second)

    def test_plan_is_unchanged_without_key_section_or_vps(self) -> None:
        with_section, plain = FakeGh([_issue(1, body=CLOUD_BODY)]), FakeGh([_issue(1)])
        for value, host in (("true", "local"), ("false", "vps"), (None, "vps"), (None, "local")):
            with self.subTest(value=value, host=host):
                if value:
                    self.enable(value)
                else:
                    (self.ws / ".ai" / "project.profile.yaml").write_text(PROFILE, encoding="utf-8")
                self.assertEqual(self.plan(with_section, [1], host=host), self.plan(plain, [1], host=host))
        without_key = self.plan(plain, [1], host="vps")
        self.enable()
        self.assertEqual(self.plan(plain, [1], host="vps"), without_key)

    def test_heading_inside_code_block_is_not_a_section(self) -> None:
        self.enable()
        example = "Przykład:\n````markdown\n## Sprawdzenie w chmurze\n```bash\necho przykład\n```\n````\n"
        plan = self.plan(FakeGh([_issue(1, body=example)]), [1], host="vps")
        self.assertNotIn("cloud_check", plan["tickets"][0])

    def test_crlf_body_and_heading_after_section(self) -> None:
        self.enable()
        plan = self.plan(FakeGh([_issue(1, body=CLOUD_BODY.replace("\n", "\r\n"))]), [1], host="vps")
        self.assertEqual(plan["tickets"][0]["cloud_check"], CLOUD_COMMANDS)

    def test_section_without_commands_skips_ticket(self) -> None:
        self.enable()
        for body in ("## Sprawdzenie w chmurze\nnpm test\n", "## Sprawdzenie w chmurze\n```bash\n# nic\n```\n"):
            with self.subTest(body=body):
                plan = self.plan(FakeGh([_issue(1, body=body)]), [1], host="vps")
                self.assertEqual(plan["tickets"], [])
                self.assertIn("Sprawdzenie w chmurze", plan["skipped"][0]["reason"])

    def test_ticket_for_local_environment_has_no_cloud_check(self) -> None:
        self.enable()
        gh = FakeGh([_issue(1, labels=["needs-local"], body=CLOUD_BODY)])
        ticket = self.plan(gh, [1], host="vps", local_env="env-1")["tickets"][0]
        self.assertEqual(ticket["env"], "env-1")
        self.assertNotIn("cloud_check", ticket)

    def test_invalid_key_value_fails_plan(self) -> None:
        self.enable("maybe")
        with self.assertRaisesRegex(ValueError, "cloud_check"):
            self.plan(FakeGh([_issue(1)]), [1], host="vps")

    def test_brief_gives_ready_command(self) -> None:
        ctx = self.cloud_night()
        task = night.brief(ctx, 1, "implement", workspace=self.ws)["task"]
        line = next(line for line in task.splitlines() if line.startswith("Sprawdzenie w chmurze"))
        self.assertIn("`.ai/issue-run-reference.md` §10", line)
        command = line.split("po pushu: ", 1)[1]
        words = shlex.split(command.split(" > ")[0])
        self.assertEqual(words, ["kit-ai", "cloud", "run", "--ref", "HEAD", "--", *CLOUD_COMMANDS])
        self.assertIn(f"> {ctx}/cloud-1.log 2>&1; echo \"EXIT=$?\" >> {ctx}/cloud-1.log", command)
        self.assertNotIn("Sprawdzenie w chmurze", night.brief(ctx, 2, "implement", workspace=self.ws)["task"])

    def test_gates_need_green_cloud_log_for_current_head(self) -> None:
        ctx = self.cloud_night()
        head, old = "a" * 40, "b" * 40
        green = "Commit {}: 3/3 poleceń przeszło\nEXIT=0\n"
        log = ctx / "cloud-1.log"

        def gates(number: int = 1) -> dict:
            with (
                mock.patch.object(night, "changed_files", return_value=["README.md"]),
                mock.patch.object(night, "_head_sha", return_value=head),
            ):
                return night.gates_for(self.ws, "dev", ctx=ctx, number=number)

        self.assertFalse(gates()["auto_merge"])
        self.assertIn("chmur", gates()["auto_merge_reason"])
        for text in (
            green.format(old),
            green.format(head).replace("EXIT=0", "EXIT=1"),
            green.format(head).replace("EXIT=0", "EXIT=2"),
            green.format(head).replace("3/3", "1/1"),
            green.format(head).replace("EXIT=0\n", ""),
            "EXIT=0\n",
        ):
            with self.subTest(text=text):
                log.write_text(text, encoding="utf-8")
                self.assertFalse(gates()["auto_merge"])
        log.write_text(green.format(head), encoding="utf-8")
        self.assertTrue(gates()["auto_merge"])
        self.assertTrue(gates(2)["auto_merge"])

    def test_subheading_and_heading_suffix_keep_section(self) -> None:
        body = (
            "## Sprawdzenie w chmurze (VPS)\n### Baza\n```bash\none\n```\n### E2E\n```\ntwo\n```\n"
            "## Kontekst\n```bash\npoza\n```\n"
        )
        self.assertEqual(night.cloud_commands(body), ["one", "two"])
        self.assertEqual(night.cloud_commands("## **Sprawdzenie w chmurze**\n```sh\none\n```\n"), ["one"])
        self.assertIsNone(night.cloud_commands("## Sprawdzenie w chmurzeX\n```sh\none\n```\n"))

    def test_only_shell_blocks_outside_comments_are_commands(self) -> None:
        head = "## Sprawdzenie w chmurze\n"
        for extra in (
            "```yaml\nkey: 1\n```\n",
            "<!-- wzór:\n```bash\necho wzór\n```\n-->\n",
            "<!-- jedna linia -->\n",
            "```npm ci```\n",
            "Wzór `<!--` w tekście\n",
        ):
            with self.subTest(extra=extra):
                self.assertEqual(night.cloud_commands(f"{head}{extra}```shell\necho '<!--'\n```\n"), ["echo '<!--'"])
        self.assertIsNone(night.cloud_commands(f"<!--\n{head}```bash\nx\n```\n-->\n"))

    def test_gates_separate_pending_from_failed_and_return_head(self) -> None:
        ctx = self.cloud_night()
        head, old = "a" * 40, "b" * 40
        log = ctx / "cloud-1.log"
        pending = (
            None,
            f"Commit: {head}\nCzekam na wynik\n",
            f"Commit: {old}\n\nCommit {old}: 3/3 poleceń przeszło\nEXIT=0\n",
            f"Commit: {old}\n\nCommit {old}: 1/3 poleceń przeszło\nEXIT=1\n",
        )
        failed = (
            f"Commit: {head}\n\nCommit {head}: 1/3 poleceń przeszło\nEXIT=1\n",
            f"Commit: {head}\nkit-ai cloud: przekroczony czas\nEXIT=2\n",
            "kit-ai cloud: commita nie ma na origin\nEXIT=3\n",
        )
        for texts, expected, other in ((pending, "w toku", "nieudane"), (failed, "nieudane", "w toku")):
            for text in texts:
                with (
                    self.subTest(text=text),
                    mock.patch.object(night, "changed_files", return_value=["README.md"]),
                    mock.patch.object(night, "_head_sha", return_value=head),
                ):
                    if text is not None:
                        log.write_text(text, encoding="utf-8")
                    result = night.gates_for(self.ws, "dev", ctx=ctx, number=1)
                    self.assertFalse(result["auto_merge"])
                    self.assertIn(expected, result["auto_merge_reason"])
                    self.assertNotIn(other, result["auto_merge_reason"])
                    self.assertEqual(result["head_sha"], head)

    def test_gates_name_both_missing_review_and_cloud(self) -> None:
        ctx = self.cloud_night()
        with (
            mock.patch.object(night, "changed_files", return_value=[".github/workflows/ci.yml"]),
            mock.patch.object(night, "_head_sha", return_value="a" * 40),
        ):
            reason = night.gates_for(self.ws, "dev", ctx=ctx, number=1)["auto_merge_reason"]
        self.assertIn("brak review: review-security", reason)
        self.assertIn("chmur", reason)


class ProtectedReviewTest(NightTestCase):
    def test_plan_keeps_security_review_on_heavy_for_review_mode(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"])])
        ticket = self.plan(gh, [1])["tickets"][0]
        self.assertEqual(ticket["protected_review"]["agent"], "review-security")
        self.assertEqual(ticket["protected_review"]["target"]["model"], "claude-opus-5-5")
        light = self.plan(gh, [1], review="claude.light")["tickets"][0]
        self.assertEqual(light["protected_review"]["target"]["model"], "claude-opus-5-5")
        profile = self.ws / ".ai" / "project.profile.yaml"
        profile.write_text(PROFILE + "merge:\n  protected_mode: human\n", encoding="utf-8")
        self.assertNotIn("protected_review", self.plan(gh, [1])["tickets"][0])

    def test_security_review_brief_and_report_list_protected_files(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 1, ["worktree=/wt/1", "pr=https://x/pull/9"])
        with self.assertRaisesRegex(ValueError, "review-security"):
            night.brief(ctx, 1, "review", workspace=self.ws, agent="review-security")
        night.set_fields(ctx, 1, ["protected=.github/workflows/ci.yml"])
        out = night.brief(ctx, 1, "review", workspace=self.ws, agent="review-security")
        self.assertEqual(out["agent"], "review-security")
        self.assertEqual(out["target"]["model"], "claude-opus-5-5")
        self.assertIn("review-security", night.read_state(ctx)["tickets"]["1"]["reviewed"])
        report = night.render_report(ctx)
        self.assertIn("Ścieżki chronione (review): #1 https://x/pull/9 — .github/workflows/ci.yml", report)

    def test_gates_with_ctx_record_protected_and_wait_for_review(self) -> None:
        ctx = Path(self.start()["ctx"])
        night.set_fields(ctx, 1, ["worktree=/wt/1"])
        files = [".github/workflows/ci.yml"]
        with (
            mock.patch.object(night, "changed_files", return_value=files),
            mock.patch.object(night, "_head_sha", return_value="a" * 40),
        ):
            first = night.gates_for(self.ws, "dev", ctx=ctx, number=1)
            self.assertEqual((first["auto_merge"], first["auto_merge_reason"]), (False, "brak review: review-security"))
            self.assertEqual(night.read_state(ctx)["tickets"]["1"]["protected"], ".github/workflows/ci.yml")
            night.brief(ctx, 1, "review", workspace=self.ws, agent="review-security")
            self.assertTrue(night.gates_for(self.ws, "dev", ctx=ctx, number=1)["auto_merge"])
            self.assertTrue(night.gates_for(self.ws, "dev")["auto_merge"])

    def test_report_names_human_mode(self) -> None:
        profile = self.ws / ".ai" / "project.profile.yaml"
        profile.write_text(PROFILE + "merge:\n  protected_mode: human\n", encoding="utf-8")
        ctx = Path(self.start()["ctx"])
        self.assertIn("Ścieżki chronione (human): brak", night.render_report(ctx))


AGY_PROFILE = (
    PROFILE
    + """  antigravity:
    standard:
      providerInstanceId: antigravity
      model: gemini-helium
      options: [{ id: thought_level, value: high }]
"""
)
# S na modelu Gemini, M na modelu spoza Gemini: Antigravity liczy ich limity osobno.
AGY_TWO_FAMILIES = (
    AGY_PROFILE
    + """    heavy:
      providerInstanceId: antigravity
      model: claude-neon
sizes:
  M: { implement: heavy }
"""
)
# Prawdziwe komunikaty Antigravity z T3 (#840).
AGY_LIMIT: dict[str, Any] = {
    "class": "usage_limit",
    "message": "You have reached your Antigravity quota for this period.",
    "code": "RESOURCE_EXHAUSTED",
    "retryable": True,
    "resetAt": "2026-12-16T19:33:28.000Z",
}
AGY_LIMIT_TEXT = (
    "Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 4h5m19s."
)
AGY_START = datetime(2026, 12, 16, 15, 28, 9, tzinfo=UTC)


class AgyTest(NightTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.profile(AGY_PROFILE)

    def profile(self, text: str) -> None:
        (self.ws / ".ai" / "project.profile.yaml").write_text(text, encoding="utf-8")

    def agy_night(self, now: datetime = AGY_START, **kwargs) -> Path:
        return Path(self.start(clock=lambda: now, **{"with_client": "agy", **kwargs})["ctx"])

    def brief(self, ctx: Path, number: int, role: str = "implement", now: datetime = AGY_START) -> dict:
        return night.brief(ctx, number, role, workspace=self.ws, clock=lambda: now)

    def ticket(self, ctx: Path, number: int) -> dict:
        return night.read_state(ctx)["tickets"][str(number)]

    def test_with_puts_client_before_the_usual_chain_for_every_size(self) -> None:
        gh = FakeGh([_issue(n, labels=[f"size: {size}"]) for n, size in ((1, "S"), (2, "M"), (3, "L"), (4, "S"))])
        usual = self.plan(gh, [1, 2, 3, 4], impl=["4=claude.heavy"])
        plan = self.plan(gh, [1, 2, 3, 4], impl=["4=claude.heavy"], with_client="agy")
        for before, after in zip(usual["tickets"][:3], plan["tickets"][:3], strict=True):
            entry, old = after.pop("implement"), before.pop("implement")
            self.assertEqual((entry["ref"], entry["source"]), ("antigravity.standard", "--with antigravity"))
            self.assertEqual(entry["target"]["model"], "gemini-helium")
            self.assertEqual(entry["fallback"], [old["target"], *old["fallback"]])
            self.assertEqual(after, before)
        # Ticket z --impl bez zmian.
        self.assertEqual(plan["tickets"][3], usual["tickets"][3])
        self.assertEqual(plan["warnings"], [])

    def test_agy_alias_gives_the_same_plan(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"])])
        plans = [self.plan(gh, [1], with_client=name) for name in ("agy", "antigravity", " AGY ")]
        self.assertEqual(plans[0], plans[1])
        self.assertEqual(plans[0], plans[2])

    def test_global_impl_wins_over_with(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"])])
        self.assertEqual(
            self.plan(gh, [1], impl="claude.heavy", with_client="agy"), self.plan(gh, [1], impl="claude.heavy")
        )

    def test_missing_tier_keeps_usual_chain_with_one_line(self) -> None:
        # Profil ma tylko targets.opencode.heavy: S na standard zostaje na Claude, M idzie do opencode.
        self.profile(CHAIN_PROFILE + "sizes:\n  M: { implement: heavy }\n  L: { implement: ultra }\n")
        gh = FakeGh([_issue(n, labels=[f"size: {size}"]) for n, size in ((1, "S"), (2, "M"), (3, "L"))])
        usual = self.plan(gh, [1, 2, 3])
        plan = self.plan(gh, [1, 2, 3], with_client="opencode")
        line = "#1: brak targets.opencode.standard, zwykły łańcuch"
        self.assertEqual(plan["warnings"], [line])
        self.assertEqual(plan["tickets"][0], usual["tickets"][0])
        medium = plan["tickets"][1]["implement"]
        self.assertEqual((medium["ref"], medium["source"]), ("opencode.heavy", "--with opencode"))
        self.assertEqual(
            [item["model"] for item in (medium["target"], *medium["fallback"])],
            ["opencode/a", "nvidia/b", "tokenrouter/c", "claude-opus-5-5", "claude-haiku-5-5"],
        )
        # Zastępstwo tierów (ultra → heavy) działa też z flagą.
        self.assertEqual(plan["tickets"][2]["implement"]["ref"], "opencode.heavy")
        ctx = self.agy_night(with_client="opencode")
        report = night.render_report(ctx, projects_root=self.root / "none")
        self.assertEqual(report.count(line), 1)

    def test_unknown_client_is_plan_error(self) -> None:
        gh = FakeGh([_issue(1, labels=["size: S"])])
        for name in ("opncode", "codex", ""):
            with self.subTest(name), self.assertRaisesRegex(ValueError, r"--with .*brak targets\..*antigravity, claude"):
                self.plan(gh, [1], with_client=name)

    def test_unavailable_antigravity_falls_back_to_claude(self) -> None:
        ctx = self.agy_night()
        verdict = night.limit(ctx, 1, reason="unavailable", clock=lambda: AGY_START)
        self.assertEqual((verdict["verdict"], verdict["target"]["providerInstanceId"]), ("fallback", "claudeAgent"))
        self.assertFalse(night.limits_path().exists())

    def test_reset_from_real_messages(self) -> None:
        expected = datetime(2026, 12, 16, 19, 33, 28, tzinfo=UTC)
        for raw in (AGY_LIMIT["resetAt"], AGY_LIMIT_TEXT, "4h5m19s"):
            with self.subTest(raw=raw):
                self.assertEqual(night._parse_reset(raw, AGY_START), expected)
        for raw in ("jutro", "4h5", "Resets in", "99999999999999d", "36500d", "9999-12-31T23:59:59Z"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "--reset"):
                night._parse_reset(raw, AGY_START)

    def test_limit_skips_provider_in_this_and_next_night_until_reset(self) -> None:
        ctx = self.agy_night()
        self.assertEqual(self.brief(ctx, 1)["target"]["model"], "gemini-helium")
        verdict = night.limit(ctx, 1, reset=AGY_LIMIT["resetAt"], clock=lambda: AGY_START)
        self.assertEqual((verdict["verdict"], verdict["target"]["providerInstanceId"]), ("fallback", "claudeAgent"))
        saved = json.loads(night.limits_path().read_text(encoding="utf-8"))
        self.assertEqual(saved["antigravity/gemini"]["until"], "2026-12-16T19:33:28Z")
        # Ticket 2 startuje od Claude bez próby, jako zwykła pierwsza sesja.
        out = self.brief(ctx, 2)
        self.assertEqual((out["target"]["providerInstanceId"], out["isolation"]), ("claudeAgent", "worktree"))
        report = night.render_report(ctx, projects_root=self.root / "none")
        self.assertEqual(report.count("antigravity/gemini pominięty: limit do 19:33Z"), 1)
        self.assertIn("--with antigravity", report)
        night.set_fields(ctx, None, ["finished=now"])
        # Następna noc przed resetem omija Antigravity, po resecie wraca do niego sama.
        soon, later = AGY_START + timedelta(hours=1), datetime(2026, 12, 16, 19, 34, tzinfo=UTC)
        second = self.agy_night(soon)
        self.assertEqual(self.brief(second, 1, now=soon)["target"]["providerInstanceId"], "claudeAgent")
        self.assertEqual(self.brief(second, 2, now=later)["target"]["providerInstanceId"], "antigravity")
        # Ticket przejęty przez Claude zostaje u Claude.
        self.assertEqual(self.brief(second, 1, "resume", now=later)["target"]["providerInstanceId"], "claudeAgent")

    def test_provider_error_moves_on_without_touching_limit_memory(self) -> None:
        ctx = self.agy_night()
        self.assertEqual(night.limit(ctx, 1, reason="provider", clock=lambda: AGY_START)["verdict"], "fallback")
        self.assertFalse(night.limits_path().exists())
        self.assertEqual(self.brief(ctx, 2)["target"]["providerInstanceId"], "antigravity")

    def test_limit_without_reset_lasts_thirty_minutes(self) -> None:
        ctx = self.agy_night()
        night.limit(ctx, 1, clock=lambda: AGY_START)
        self.assertEqual(night.active_limits(AGY_START), {"antigravity/gemini": AGY_START + timedelta(minutes=30)})
        self.assertEqual(night.active_limits(AGY_START + timedelta(minutes=30)), {})

    def test_whole_chain_on_limit_pauses_until_earliest_reset(self) -> None:
        ctx = self.agy_night()
        night.set_fields(ctx, 1, ["status=working", "worktree=/wt/1"])
        night.limit(ctx, 1, reset="1h", clock=lambda: AGY_START)
        verdict = night.limit(ctx, 1, reset="4h", clock=lambda: AGY_START)
        self.assertEqual(verdict["verdict"], "paused")
        after = AGY_START + timedelta(hours=1, minutes=6)
        # Pierwszy wraca Antigravity, więc ticket dostaje nową sesję w tym samym worktree.
        self.assertEqual(night.tick(ctx, clock=lambda: after), ["resume #1 (working) nowa sesja"])
        out = self.brief(ctx, 1, "resume", now=after)
        self.assertEqual((out["target"]["providerInstanceId"], out["isolation"]), ("antigravity", "shared"))
        self.assertNotIn("new_session", self.ticket(ctx, 1))

    def test_fallback_after_pause_gets_new_request_id(self) -> None:
        ctx = self.agy_night()
        night.set_fields(ctx, 1, ["status=working", "worktree=/wt/1"])
        night.limit(ctx, 1, reset="1h", clock=lambda: AGY_START)
        first = self.brief(ctx, 1, "fallback")["clientRequestId"]
        night.limit(ctx, 1, reset="2h", clock=lambda: AGY_START)
        back = AGY_START + timedelta(hours=1, minutes=6)
        night.tick(ctx, clock=lambda: back)
        self.assertEqual(self.brief(ctx, 1, "resume", now=back)["target"]["providerInstanceId"], "antigravity")
        later = AGY_START + timedelta(hours=3)
        night.limit(ctx, 1, reset="4h", clock=lambda: later)
        again = self.brief(ctx, 1, "fallback", now=later)
        self.assertEqual(again["target"]["providerInstanceId"], "claudeAgent")
        self.assertNotEqual(again["clientRequestId"], first)

    def test_pause_honours_longer_limit_known_from_other_night(self) -> None:
        ctx = self.agy_night(with_client=None)
        night.remember_limit("claudeAgent", AGY_START + timedelta(hours=4), "test", AGY_START)
        verdict = night.limit(ctx, 1, clock=lambda: AGY_START)
        self.assertEqual((verdict["verdict"], verdict["until"]), ("paused", "2026-12-16T19:33:09Z"))

    def test_limit_returns_to_earlier_provider_only_when_its_limit_has_passed(self) -> None:
        later = AGY_START + timedelta(hours=2)
        for reason, target in (("limit", "antigravity"), ("provider", "claudeAgent")):
            with self.subTest(reason=reason):
                os.environ["XDG_CACHE_HOME"] = str(self.root / f"xdg-back-{reason}")
                ctx = self.agy_night(root=self.root / f"back-{reason}")
                night.set_fields(ctx, 1, ["status=working", "worktree=/wt/1"])
                night.limit(ctx, 1, reason=reason, reset="1h", clock=lambda: AGY_START)
                self.assertEqual(night.limit(ctx, 1, reset="5h", clock=lambda: later)["verdict"], "paused")
                ends = later if reason == "limit" else later + timedelta(hours=5, minutes=5)
                self.assertEqual(self.ticket(ctx, 1)["until"], night._iso(ends))
                night.tick(ctx, clock=lambda now=ends: now)
                self.assertEqual(self.brief(ctx, 1, "resume", now=ends)["target"]["providerInstanceId"], target)

    def test_brief_pauses_ticket_that_has_no_free_provider(self) -> None:
        ctx = self.agy_night()
        for key, hours in (("antigravity/gemini", 3), ("claudeAgent", 2)):
            night.remember_limit(key, AGY_START + timedelta(hours=hours), "test", AGY_START)
        night.set_fields(ctx, 1, ["status=working"])
        self.assertEqual(self.brief(ctx, 1)["verdict"], "paused")
        after = AGY_START + timedelta(hours=2, minutes=6)
        self.assertEqual(night.tick(ctx, clock=lambda: after), ["resume #1 (working) nowa sesja"])
        out = self.brief(ctx, 1, "resume", now=after)
        self.assertEqual((out["target"]["providerInstanceId"], out["isolation"]), ("claudeAgent", "worktree"))
        self.assertNotIn("kontynuuj z brancha", out["task"])

    def test_provider_error_with_limited_rest_of_chain_pauses(self) -> None:
        ctx = self.agy_night()
        night.remember_limit("claudeAgent", AGY_START + timedelta(hours=1), "test", AGY_START)
        self.assertEqual(night.limit(ctx, 1, reason="provider", clock=lambda: AGY_START)["verdict"], "paused")
        self.assertEqual(self.ticket(ctx, 1)["implement_fallback"], 1)

    def test_review_on_limited_provider_pauses(self) -> None:
        ctx = self.agy_night()
        night.set_fields(ctx, 1, ["status=review", "worktree=/wt/1"])
        night.remember_limit("claudeAgent", AGY_START + timedelta(hours=1), "test", AGY_START)
        self.assertEqual(self.brief(ctx, 1, "review")["verdict"], "paused")
        self.assertTrue(night.tick(ctx, clock=lambda: AGY_START + timedelta(hours=2))[0].startswith("resume #1 (review)"))

    def test_opencode_vendors_have_separate_limits(self) -> None:
        self.assertEqual(night._limit_key({"providerInstanceId": "opencode2", "model": "nvidia/b"}), "opencode2/nvidia")
        self.assertEqual(
            night._limit_key({"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6"}), "claudeAgent"
        )

    def test_antigravity_model_families_have_separate_limits(self) -> None:
        self.profile(AGY_TWO_FAMILIES)
        for number, model, other, key in (
            (1, "gemini-helium", "claude-neon", "antigravity/gemini"),
            (2, "claude-neon", "gemini-helium", "antigravity/3p"),
        ):
            with self.subTest(key=key):
                os.environ["XDG_CACHE_HOME"] = str(self.root / f"xdg-family-{number}")
                ctx = self.agy_night(root=self.root / f"family-{number}")
                self.assertEqual(self.brief(ctx, number)["target"]["model"], model)
                night.limit(ctx, number, reset="1h", clock=lambda: AGY_START)
                self.assertEqual(list(night.active_limits(AGY_START)), [key])
                self.assertEqual(self.brief(ctx, 3 - number)["target"]["model"], other)

    def test_broken_or_missing_memory_means_no_limits(self) -> None:
        self.assertEqual(night.active_limits(AGY_START), {})
        path = night.limits_path()
        path.parent.mkdir(parents=True)
        for text in ("{", "[]", '{"antigravity": null}', '{"antigravity": {"until": 5}}', '{"a": {"until": "x"}}', '{"a": {"until": "9999-12-31T23:59:59Z"}}', "[" * 200_000):
            with self.subTest(text=text[:50]):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(night.active_limits(AGY_START), {})
        night.remember_limit("antigravity", AGY_START + timedelta(hours=1), "test", AGY_START)
        self.assertEqual(list(night.active_limits(AGY_START)), ["antigravity"])

    def test_parallel_nights_do_not_lose_limits(self) -> None:
        code = (
            "import sys; from datetime import UTC, datetime, timedelta; from guides import issue_run as n; "
            "now = datetime(2026, 12, 16, tzinfo=UTC); "
            "[n.remember_limit(f'{sys.argv[1]}-{i}', now + timedelta(hours=1), 't', now) for i in range(10)]"
        )
        procs = [subprocess.Popen([sys.executable, "-c", code, name]) for name in ("a", "b", "c")]
        self.assertEqual([proc.wait(timeout=60) for proc in procs], [0, 0, 0])
        self.assertEqual(len(night.active_limits(datetime(2026, 12, 16, tzinfo=UTC))), 30)

    def test_cli_passes_with_and_rejects_agy(self) -> None:
        from guides import cli

        for command, target in (("plan", "build_plan"), ("start", "start_night")):
            for flags, expected in (([], None), (["--with", "opencode"], "opencode")):
                with (
                    self.subTest(command=command, flags=flags),
                    mock.patch.object(cli, target, return_value={}) as call,
                    mock.patch("builtins.print"),
                ):
                    cli.main(["run", command, "#1", *flags, "--path", str(self.ws)])
                self.assertEqual(call.call_args.kwargs["with_client"], expected)
            with self.subTest(command=command), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                cli.main(["run", command, "#1", "--agy", "--path", str(self.ws)])


def _t3_usage(*accounts: Mapping[str, tuple[float, str | None]], driver: str = "antigravity") -> str:
    """Raport ``t3 usage limits`` (kształt z ``apps/server/src/cli/usage.ts`` w T3); okno: ``id → (usedPercent, resetsAt)``."""
    return json.dumps(
        {
            "readAt": "2026-12-16T15:28:00.000Z",
            "cached": True,
            "accounts": [
                {
                    "id": f"account-{index}",
                    "driver": driver,
                    "displayName": "Antigravity",
                    "email": None,
                    "plan": None,
                    "sourceLabel": None,
                    "limits": {
                        "checkedAt": "2026-12-16T15:27:00.000Z",
                        "windows": [
                            {
                                "id": key,
                                "kind": "session" if key.endswith("5h") else "weekly",
                                "label": key,
                                "usedPercent": used,
                                "remainingPercent": round(100 - used),
                                **({"resetsAt": reset} if reset else {}),
                            }
                            for key, (used, reset) in windows.items()
                        ],
                    },
                }
                for index, windows in enumerate(accounts)
            ],
            "quotaSources": [],
            "notices": [],
        }
    )


class AgyStartCheckTest(NightTestCase):
    """Limit Antigravity z ``t3 usage limits`` przy starcie nocy z ``--with agy`` w T3 (#840)."""

    RESET = "2026-12-16T19:33:28.000Z"
    LATER = "2026-12-18T06:54:52.000Z"

    def setUp(self) -> None:
        super().setUp()
        (self.ws / ".ai" / "project.profile.yaml").write_text(AGY_PROFILE, encoding="utf-8")
        os.environ["T3CODE_THREAD_ID"] = "t-1"

    def fake_t3(self, output: str, code: int = 0, sleep: float = 0) -> None:
        """Podstawia CLI T3: zapisuje argumenty do ``calls`` i wypisuje ``output``."""
        script = self.root / "fake_t3.py"
        script.write_text(
            "import sys, time\n"
            f"open({str(self.root / 'calls')!r}, 'a').write(' '.join(sys.argv[1:]) + '\\n')\n"
            f"time.sleep({sleep})\n"
            f"sys.stdout.buffer.write({output.encode()!r})\n"
            "sys.stdout.flush()\n"
            f"sys.exit({code})\n",
            encoding="utf-8",
        )
        if sys.platform == "win32":
            launcher, text = self.root / "t3.cmd", f'@"{sys.executable}" "{script}" %*\n'
        else:
            launcher, text = self.root / "t3", f'#!/bin/sh\n"{sys.executable}" "{script}" "$@"\n'
        launcher.write_text(text, encoding="utf-8")
        launcher.chmod(0o755)
        os.environ["T3CODE_CLI_PATH"] = str(launcher)

    def calls(self) -> list[str]:
        path = self.root / "calls"
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def begin(self, name: str = "cache", with_client: str | None = "agy") -> dict[str, datetime]:
        """Nowa noc z czystą pamięcią limitów; zwraca limity zapisane na starcie."""
        os.environ["XDG_CACHE_HOME"] = str(self.root / f"xdg-{name}")
        self.ctx = Path(self.start(root=self.root / name, clock=lambda: AGY_START, with_client=with_client, lean=False)["ctx"])
        return night.active_limits(AGY_START)

    def test_exhausted_limit_sends_first_ticket_to_claude(self) -> None:
        self.fake_t3(_t3_usage({"gemini-5h": (100, self.RESET), "gemini-weekly": (57, self.LATER)}))
        self.assertEqual(self.begin(), {"antigravity/gemini": datetime(2026, 12, 16, 19, 33, 28, tzinfo=UTC)})
        self.assertEqual(self.calls(), ["usage limits"])
        out = night.brief(self.ctx, 1, "implement", workspace=self.ws, clock=lambda: AGY_START)
        self.assertEqual(out["target"]["providerInstanceId"], "claudeAgent")
        # Wznowienie nocy nie pyta drugi raz.
        self.start(root=self.root / "cache", clock=lambda: AGY_START, with_client="agy")
        self.assertEqual(len(self.calls()), 1)

    def test_only_windows_that_block_the_model_count(self) -> None:
        early = datetime(2026, 12, 16, 19, 33, 28, tzinfo=UTC)
        late = datetime(2026, 12, 18, 6, 54, 52, tzinfo=UTC)
        full, half = {"gemini-5h": (100, self.RESET)}, {"gemini-5h": (50, self.RESET)}
        cases: dict[str, tuple[str, dict[str, datetime]]] = {
            "almost": (_t3_usage({"gemini-5h": (99.7, self.RESET)}), {}),
            "other-family": (_t3_usage({"3p-5h": (100, self.RESET), "gemini-5h": (0, None)}), {}),
            "both-windows": (_t3_usage({**full, "gemini-weekly": (100, self.LATER)}), {"antigravity/gemini": late}),
            "already-reset": (_t3_usage({"gemini-5h": (100, "2026-12-16T15:00:00.000Z")}), {}),
            "no-reset": (_t3_usage({"gemini-5h": (100, None)}), {}),
            "one-of-two-accounts": (_t3_usage(full, half), {}),
            "two-accounts": (_t3_usage({"gemini-5h": (100, self.LATER)}, full), {"antigravity/gemini": early}),
            "other-provider": (_t3_usage(full, driver="codex"), {}),
        }
        for name, (output, expected) in cases.items():
            with self.subTest(name):
                self.fake_t3(output)
                self.assertEqual(self.begin(name), expected)

    def test_exhausted_family_does_not_block_ticket_on_other_family(self) -> None:
        (self.ws / ".ai" / "project.profile.yaml").write_text(AGY_TWO_FAMILIES, encoding="utf-8")
        early = datetime(2026, 12, 16, 19, 33, 28, tzinfo=UTC)
        for prefix, key, models in (
            ("gemini", "antigravity/gemini", ["claude-haiku-5-5", "claude-neon"]),
            ("3p", "antigravity/3p", ["gemini-helium", "claude-opus-5-5"]),
        ):
            with self.subTest(prefix):
                self.fake_t3(_t3_usage({f"{prefix}-5h": (100, self.RESET)}))
                self.assertEqual(self.begin(prefix), {key: early})
                briefs = [night.brief(self.ctx, n, "implement", workspace=self.ws, clock=lambda: AGY_START) for n in (1, 2)]
                self.assertEqual([out["target"]["model"] for out in briefs], models)

    def test_runs_only_in_t3_with_agy(self) -> None:
        (self.ws / ".ai" / "project.profile.yaml").write_text(
            AGY_PROFILE + "  opencode:\n    standard:\n      providerInstanceId: opencode\n      model: opencode/a\n",
            encoding="utf-8",
        )
        self.fake_t3(_t3_usage({"gemini-5h": (100, self.RESET)}))
        self.assertEqual(self.begin("no-flag", with_client=None), {})
        self.assertEqual(self.begin("other-client", with_client="opencode"), {})
        del os.environ["T3CODE_THREAD_ID"]
        self.assertEqual(self.begin("no-t3"), {})
        self.assertEqual(self.calls(), [])

    def test_no_ticket_on_antigravity_skips_check(self) -> None:
        (self.ws / ".ai" / "project.profile.yaml").write_text(
            PROFILE + "  antigravity:\n    light:\n      providerInstanceId: antigravity\n      model: gemini-helium\n",
            encoding="utf-8",
        )
        self.fake_t3(_t3_usage({"gemini-5h": (100, self.RESET)}))
        self.assertEqual(self.begin(), {})
        self.assertEqual(night.read_state(self.ctx)["tickets"]["1"]["implement"]["source"], "profil")
        self.assertEqual(self.calls(), [])

    def test_failed_check_does_not_break_start(self) -> None:
        full = _t3_usage({"gemini-5h": (100, self.RESET)})
        window = '{"accounts": [{"driver": "antigravity", "limits": {"windows": [%s]}}]}'
        cases = {
            "old-version": ('Unexpected positional argument: "limits"', 1),
            "error-with-report": (full, 1),
            "empty": ("", 0),
            "text": ("not json", 0),
            "list": ("[]", 0),
            "null-accounts": ('{"accounts": null}', 0),
            "bad-account": ('{"accounts": [5, {"driver": "antigravity", "limits": null}]}', 0),
            "bad-window": (window % '5, {"id": "gemini-5h", "usedPercent": "x"}', 0),
            "bad-reset": (_t3_usage({"gemini-5h": (100, "jutro")}), 0),
            "far-reset": (_t3_usage({"gemini-5h": (100, "2099-01-01T00:00:00.000Z")}), 0),
        }
        for name, (output, code) in cases.items():
            with self.subTest(name):
                self.fake_t3(output, code)
                self.assertEqual(self.begin(name), {})
        self.assertEqual(len(self.calls()), len(cases))
        with self.subTest("missing-cli"):
            os.environ["T3CODE_CLI_PATH"] = str(self.root / "no-t3")
            self.assertEqual(self.begin("missing-cli"), {})

    def test_hanging_cli_is_abandoned_after_timeout(self) -> None:
        self.fake_t3(_t3_usage({"gemini-5h": (100, self.RESET)}), sleep=6)
        began = time.monotonic()
        with mock.patch.object(night, "USAGE_TIMEOUT", 1):
            self.assertEqual(self.begin(), {})
        self.assertLess(time.monotonic() - began, 5)


def _scoped(number: int, *paths: str) -> dict:
    """Issue ze ścieżkami w ``## Zakres``; bez ścieżek plan fal daje osobną falę."""
    return _issue(number, labels=["size: S"], body="## Zakres\n\n" + "\n".join(f"- `{path}`" for path in paths))


class ParallelTest(NightTestCase):
    """Fale równoległe ``issue-run --parallel`` (#788)."""

    def setUp(self) -> None:
        super().setUp()
        os.environ["T3CODE_THREAD_ID"] = "t-1"
        # Fale: 1: #1 #2 #3, 2: #4 (zależy od #1) i #5 (wspólny plik z #2).
        self.gh = FakeGh(
            [_scoped(n, f"src/{path}.py") for n, path in ((1, "a"), (2, "b"), (3, "c"), (4, "d"), (5, "b"))],
            {4: [(1, "open")]},
        )

    def night(self, gh: FakeGh | None = None, numbers: tuple[int, ...] = (1, 2, 3, 4, 5), parallel: bool = True, **kwargs) -> Path:
        # Bez sufitu: `next` porównuje go z prawdziwym zegarem.
        kwargs.setdefault("hours", None)
        result = night.start_night(
            self.ws,
            list(numbers),
            root=self.root / "cache",
            clock=lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC),
            header_fn=lambda _ws: "",
            plan_fn=lambda _ws, nums, **kw: self.plan(gh or self.gh, nums, **kw),
            lean=False,
            parallel=parallel,
            **kwargs,
        )
        return Path(result["ctx"])

    def status(self, ctx: Path, **statuses: str) -> None:
        for key, value in statuses.items():
            night.set_fields(ctx, int(key[1:]), [f"status={value}"])

    def test_waves_follow_issue_waves_order(self) -> None:
        from guides.issue_stats import build_wave_plan

        state = night.read_state(self.night())
        issues = [IssueInfo(i["number"], "", [], i["body"]) for i in self.gh.issues.values()]
        issues[3].linked_deps = {1}
        expected = build_wave_plan(issues, host="local", workspace=self.ws, numbers=[1, 2, 3, 4, 5])
        self.assertEqual(state["parallel"], {"limit": 2, "waves": [wave.numbers for wave in expected.waves]})
        self.assertEqual(state["parallel"]["waves"], [[1, 2, 3], [4, 5]])
        self.assertEqual(state["tickets"]["4"]["blocked_by"], [1])

    def test_excluded_from_waves_are_skipped_with_reason(self) -> None:
        gh = FakeGh([_scoped(1, "src/a.py"), _scoped(2, "src/b.py"), _scoped(3, "src/c.py")], {2: [(3, "open")], 3: [(2, "open")]})
        state = night.read_state(self.night(gh, (1, 2, 3)))
        self.assertEqual(state["parallel"]["waves"], [[1]])
        self.assertEqual({item["number"] for item in state["skipped"]}, {2, 3})
        for item in state["skipped"]:
            self.assertIn("cykl", item["reason"].lower())
        self.assertEqual(list(state["tickets"]), ["1"])

    def test_dependency_named_only_in_body_splits_waves_and_skips(self) -> None:
        first, second = _scoped(1, "src/a.py"), _scoped(2, "src/b.py")
        second["body"] += "\n\nblocked by #1\n"
        ctx = self.night(FakeGh([first, second]), (1, 2))
        self.assertEqual(night.read_state(ctx)["parallel"]["waves"], [[1], [2]])
        self.status(ctx, n1="needs-human")
        self.assertEqual(night.next_step(ctx)["skipped"], {2: "czeka na #1"})

    def test_next_respects_session_limit_and_merge_order(self) -> None:
        ctx = self.night()
        self.assertEqual(night.next_step(ctx)["start"], [1, 2])
        self.status(ctx, n1="working", n2="working")
        self.assertEqual(night.next_step(ctx)["start"], [])
        self.status(ctx, n2="pr")
        view = night.next_step(ctx)
        self.assertEqual((view["start"], view["merge"], view["queue"]), ([3], None, [2]))
        self.status(ctx, n1="pr")
        self.assertEqual(night.next_step(ctx)["merge"], 1)
        self.status(ctx, n1="needs-human")
        self.assertEqual(night.next_step(ctx)["merge"], 2)

    def test_next_wave_waits_for_empty_queue(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="merged", n2="merged", n3="pr")
        view = night.next_step(ctx)
        self.assertEqual((view["wave"], view["start"], view["merge"]), (1, [], 3))
        self.status(ctx, n3="merged")
        view = night.next_step(ctx)
        self.assertEqual((view["wave"], view["start"]), (2, [4, 5]))
        self.status(ctx, n4="merged", n5="merged")
        self.assertTrue(night.next_step(ctx)["done"])

    def test_needs_human_blocker_skips_dependent_only(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="needs-human", n2="working", n3="pending")
        view = night.next_step(ctx)
        self.assertEqual((view["wave"], view["start"], view["skipped"]), (1, [3], {4: "czeka na #1"}))
        ticket = night.read_state(ctx)["tickets"]["4"]
        self.assertEqual((ticket["status"], ticket["note"]), ("skipped", "czeka na #1"))
        self.status(ctx, n2="merged", n3="merged")
        self.assertEqual(night.next_step(ctx)["start"], [5])

    def test_no_merge_pr_releases_queue_and_skips_dependents(self) -> None:
        ctx = self.night()
        self.status(ctx, n2="merged", n3="merged")
        night.set_fields(ctx, 1, ["status=pr", "no_merge=1"])
        view = night.next_step(ctx)
        self.assertEqual((view["wave"], view["merge"], view["start"], list(view["skipped"])), (2, None, [5], [4]))

    def test_restart_restores_wave_and_queue(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="working", n2="pr", n3="pr")
        before = night.next_step(ctx)
        self.assertEqual(self.night(parallel=False), ctx)
        self.assertEqual(night.wave_view(night.read_state(ctx)), before)
        self.assertEqual((before["wave"], before["queue"]), (1, [2, 3]))

    def test_pause_stops_starts_and_counts_once_per_wave(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="working", n2="working")
        for number in (1, 2):
            night.limit(ctx, number, reset="2026-12-20T23:00:00Z", clock=lambda: datetime(2026, 12, 20, 22, 10, tzinfo=UTC))
        state = night.read_state(ctx)
        self.assertEqual([state["tickets"][n]["status"] for n in "12"], ["paused", "paused"])
        self.assertEqual(state["pauses"], 1)
        view = night.next_step(ctx)
        self.assertEqual((view["paused"], view["start"]), (True, []))

    def test_overlapping_pauses_still_reach_the_night_limit(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="working", n2="working")
        now = datetime(2026, 12, 20, 22, 0, tzinfo=UTC)
        verdicts = []
        for turn in range(8):
            number = turn % 2 + 1
            self.status(ctx, **{f"n{number}": "working"})
            at = now + timedelta(minutes=20 * turn)
            verdicts.append(night.limit(ctx, number, clock=lambda at=at: at)["verdict"])
        self.assertEqual(verdicts, ["paused"] * 6 + ["halt"] * 2)

    def test_paused_ticket_does_not_hold_ready_pr(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="paused", n2="pr", n3="working")
        view = night.next_step(ctx)
        self.assertEqual((view["wave"], view["merge"], view["start"]), (1, 2, []))

    def test_deadline_stops_starts(self) -> None:
        state = night.read_state(self.night(hours=8))
        before, after = (datetime(2026, 12, 21, hour, 0, tzinfo=UTC) for hour in (5, 7))
        self.assertEqual(night.wave_view(state, now=before)["start"], [1, 2])
        view = night.wave_view(state, now=after)
        self.assertEqual(view["start"], [])
        self.assertIn("sufit nocy", view["stopped"])

    def test_no_merge_can_be_taken_back(self) -> None:
        ctx = self.night()
        night.set_fields(ctx, 1, ["status=pr", "no_merge=1"])
        night.set_fields(ctx, 1, ["no_merge=0"])
        self.assertEqual(night.next_step(ctx)["merge"], 1)

    def test_issue_with_merged_pr_is_excluded(self) -> None:
        self.gh.merged = {3}
        state = night.read_state(self.night())
        self.assertEqual(state["parallel"]["waves"], [[1, 2], [4, 5]])
        self.assertEqual([item["number"] for item in state["skipped"]], [3])

    def test_resume_outside_t3_turns_serial(self) -> None:
        ctx = self.night()
        del os.environ["T3CODE_THREAD_ID"]
        self.assertEqual(self.night(), ctx)
        self.assertIsNone(night.read_state(ctx)["parallel"])

    def test_stuck_is_counted_per_wave_ticket(self) -> None:
        ctx = self.night()
        self.status(ctx, n1="working", n2="working")
        for _ in range(night.STUCK_TICKS):
            night.tick(ctx, clock=lambda: datetime(2026, 12, 20, 22, 10, tzinfo=UTC))
        verdicts = night.tick(ctx, clock=lambda: datetime(2026, 12, 20, 22, 10, tzinfo=UTC))
        self.assertEqual([verdict.split(" (")[0] for verdict in verdicts], ["stuck #1", "stuck #2"])
        self.assertIn("kit-ai run next", night.brief(ctx, None, "tick", workspace=self.ws)["prompt"])

    def test_default_is_serial(self) -> None:
        ctx = self.night(parallel=False)
        self.assertNotIn("parallel", night.read_state(ctx))
        self.assertIn("Tryb: szeregowy\n", night.render_report(ctx, projects_root=self.root))
        self.assertNotIn("run next", night.brief(ctx, None, "tick", workspace=self.ws)["prompt"])
        with self.assertRaisesRegex(ValueError, "noc szeregowa"):
            night.next_step(ctx)

    def test_outside_t3_degrades_to_serial_with_report_line(self) -> None:
        del os.environ["T3CODE_THREAD_ID"]
        ctx = self.night()
        self.assertIsNone(night.read_state(ctx)["parallel"])
        self.assertIn(
            "Tryb: --parallel niedostępny poza T3 — szeregowo\n", night.render_report(ctx, projects_root=self.root)
        )

    def test_report_lists_waves(self) -> None:
        report = night.render_report(self.night(), projects_root=self.root)
        self.assertIn("Tryb: --parallel (fale: 1: #1 #2 #3; 2: #4 #5) · Sesje naraz: 2\n", report)

    def test_profile_enables_and_caps_sessions(self) -> None:
        profile = self.ws / ".ai" / "project.profile.yaml"
        profile.write_text(PROFILE + "parallel: 3\n", encoding="utf-8")
        for suffix, sessions, expected in (("a", None, 3), ("b", 2, 2), ("c", 9, 3)):
            with self.subTest(sessions=sessions):
                ctx = self.night(parallel=False, sessions=sessions, suffix=suffix)
                self.assertEqual(night.read_state(ctx)["parallel"]["limit"], expected)
                night.set_fields(ctx, None, ["finished=now"])

    def test_invalid_session_limits_are_rejected(self) -> None:
        for raw in (0, True, "dwa"):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "parallel:"):
                night.parallel_ceiling({"parallel": raw})
        with self.assertRaisesRegex(ValueError, "--sessions"):
            self.night(sessions=0)

    def test_cli_next_show_and_flags(self) -> None:
        from guides import cli

        ctx = self.night()
        for command in ("next", "show"):
            with self.subTest(command=command), mock.patch("builtins.print") as printed:
                cli.main(["run", command, "--ctx", str(ctx)])
            data = json.loads(printed.call_args.args[0])
            self.assertEqual((data if command == "next" else data["next"])["start"], [1, 2])
        self.assertNotIn("next", night.read_state(ctx))
        with mock.patch.object(cli, "start_night", return_value={}) as call, mock.patch("builtins.print"):
            cli.main(["run", "start", "--parallel", "#1", "#2", "--sessions", "3", "--path", str(self.ws)])
        self.assertEqual((call.call_args.kwargs["parallel"], call.call_args.kwargs["sessions"]), (True, 3))


class CloudRestPathTest(NightTestCase):
    """Ścieżka REST dla chmury Claude w ``issue_run`` (#906)."""

    def test_fetch_plan_issues_uses_rest_in_cloud_and_filters_prs(self) -> None:
        calls: list[list[str]] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv)
            if argv[1] == "api" and "labels=ready-for-agent" in argv[2]:
                return json.dumps([
                    {"number": 1, "title": "Real issue", "labels": [{"name": "ready-for-agent"}], "body": "x", "state": "open"},
                    {"number": 2, "title": "PR item", "labels": [{"name": "ready-for-agent"}], "body": "", "state": "open", "pull_request": {}},
                ])
            if argv[1] == "api" and argv[2] == "repos/{owner}/{repo}/issues/1":
                return json.dumps({"number": 1, "title": "One", "labels": [], "body": "b", "state": "closed"})
            raise AssertionError(f"unexpected gh call: {argv}")

        with mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False):
            queue = night.fetch_plan_issues(self.ws, None, gh_run)
            single = night.fetch_plan_issues(self.ws, [1], gh_run)
        self.assertEqual([i.number for i in queue], [1])
        self.assertEqual(queue[0].state, "open")
        self.assertEqual(single[0].state, "closed")
        self.assertTrue(all(call[1] == "api" for call in calls))

    def test_build_plan_uses_rest_for_sub_issues_and_merged_prs_in_cloud(self) -> None:
        calls: list[list[str]] = []

        def gh_run(argv: list[str], cwd: Path) -> str:
            calls.append(argv)
            if argv[1] == "api" and argv[2] == "repos/{owner}/{repo}/issues/1":
                return json.dumps({"number": 1, "title": "Parent", "labels": [{"name": "ready-for-agent"}], "body": "", "state": "open"})
            if argv[1] == "api" and argv[2] == "repos/{owner}/{repo}/issues/2":
                return json.dumps({"number": 2, "title": "Child", "labels": [{"name": "ready-for-agent"}], "body": "", "state": "open"})
            if argv[1] == "api" and "issues/1/sub_issues" in argv[2]:
                return json.dumps([{"number": 2, "state": "open"}])
            if argv[1] == "api" and "issues/2/sub_issues" in argv[2]:
                return json.dumps([])
            if argv[1] == "api" and "dependencies/blocked_by" in argv[2]:
                return json.dumps([])
            if argv[1] == "api" and "pulls?state=closed" in argv[2]:
                return json.dumps([])
            raise AssertionError(f"unexpected gh call: {argv}")

        with mock.patch.dict(os.environ, {"GH_TOKEN": "proxy-injected"}, clear=False):
            plan = self.plan(gh_run, [1, 2])
        self.assertEqual([t["number"] for t in plan["tickets"]], [2])
        self.assertFalse(any(call[1:3] == ["api", "graphql"] for call in calls))


    def test_tokens_pending_uses_rest_state_in_cloud(self) -> None:
        def gh_run(argv: list[str], cwd: Path) -> str:
            if argv[1] == "api" and argv[2] == "repos/{owner}/{repo}/issues/9":
                return json.dumps({"state": "closed", "pull_request": {"merged_at": "2026-01-01T00:00:00Z"}})
            if argv[1] == "api" and argv[2] == "repos/{owner}/{repo}/issues/10":
                return json.dumps({"state": "open"})
            raise AssertionError(f"unexpected gh call: {argv}")

        spec = "## Nowe / zmienione tokeny\n- #9\n- #10\n"
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_REMOTE": "true"}, clear=False):
            pending = night._tokens_pending(spec, self.ws, gh_run)
        self.assertEqual(pending, 10)


class ToolModeTest(NightTestCase):
    def _write_profile(self, extra: str) -> None:
        (self.ws / ".ai" / "project.profile.yaml").write_text(PROFILE + extra, encoding="utf-8")

    def _start_with_issues(self, issues: list[dict], **kwargs: Any) -> dict:
        gh = FakeGh(issues)
        nums = [item["number"] for item in issues]
        return night.start_night(
            self.ws,
            nums,
            root=self.root / "cache",
            clock=lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC),
            header_fn=lambda _ws: "# Kontekst nocy",
            plan_fn=lambda ws, n, **kw: night.build_plan(
                ws, n, host="local", gh_run=gh, design_spec=lambda *_: None, **kw
            ),
            **kwargs,
        )

    def test_asks_once_with_issue_numbers_when_ask_and_skips_when_not_needed(self) -> None:
        from guides.tools import ToolProbe

        self._write_profile("tools:\n  blender: { run: ask }\n  godot: { run: ask }\n")
        prompts: list[str] = []

        def fake_input(prompt: str) -> str:
            prompts.append(prompt)
            return "cloud"

        started = self._start_with_issues(
            [
                _issue(1, "Render icon", body="Use Blender"),
                _issue(2, "Export scene", body="Run Godot headless"),
                _issue(3, "Update readme", body="Docs only"),
            ],
            interactive=True,
            input_fn=fake_input,
            probe_fn=lambda tid: ToolProbe(tid, "missing", None, f"{tid.upper()}_PATH"),
        )
        self.assertEqual(len(prompts), 1)
        self.assertIn("#1", prompts[0])
        self.assertIn("blender", prompts[0])
        self.assertIn("#2", prompts[0])
        self.assertIn("godot", prompts[0])
        tools = started["state"]["plan"]["tools"]
        self.assertEqual(tools["blender"]["mode"], "cloud")
        self.assertEqual(tools["godot"]["mode"], "cloud")

        prompts.clear()
        started_no_tools = self._start_with_issues(
            [_issue(4, "Docs", body="Plain text")],
            suffix="notools",
            interactive=True,
            input_fn=fake_input,
        )
        self.assertEqual(prompts, [])
        self.assertNotIn("tools", started_no_tools["state"]["plan"])

    def test_flag_and_profile_disable_prompt_and_flag_wins(self) -> None:
        self._write_profile("tools:\n  blender: { run: local }\n  godot: { run: ask }\n")
        issues = [
            _issue(1, "Mesh", body="Blender export"),
            _issue(2, "Level", body="Godot import"),
        ]

        def fail_input(_prompt: str) -> str:
            raise AssertionError("nie powinno pytać")

        started_flag = self._start_with_issues(
            issues,
            suffix="flag",
            tool_mode="cloud",
            interactive=True,
            input_fn=fail_input,
        )
        self.assertEqual(started_flag["state"]["plan"]["tools"]["blender"]["mode"], "cloud")
        self.assertEqual(started_flag["state"]["plan"]["tools"]["godot"]["mode"], "cloud")
        self.assertEqual(started_flag["state"]["plan"]["tools"]["blender"]["source"], "flaga --cloud")

        self._write_profile("tools:\n  blender: { run: local }\n  godot: { run: cloud }\n")
        started_profile = self._start_with_issues(
            [
                _issue(3, "Mesh", body="Blender export"),
                _issue(4, "Level", body="Godot import"),
            ],
            suffix="profile",
            interactive=True,
            input_fn=fail_input,
        )
        self.assertEqual(started_profile["state"]["plan"]["tools"]["blender"]["mode"], "local")
        self.assertEqual(started_profile["state"]["plan"]["tools"]["godot"]["mode"], "cloud")

    def test_ask_tools_answers_only_asked_without_overriding_profile(self) -> None:
        self._write_profile("tools:\n  godot: { run: local }\n  blender: { run: ask }\n")
        started = self._start_with_issues(
            [
                _issue(1, "Scene", body="Godot build"),
                _issue(2, "Mesh", body="Blender export"),
            ],
            suffix="asktools",
            ask_tools="cloud",
            interactive=False,
            input_fn=lambda _p: self.fail("nie powinno pytać przy --ask-tools"),
        )
        tools = started["state"]["plan"]["tools"]
        self.assertEqual(tools["godot"]["mode"], "local")
        self.assertEqual(tools["godot"]["source"], "profil")
        self.assertEqual(tools["blender"]["mode"], "cloud")
        self.assertEqual(tools["blender"]["source"], "pytanie")
        resumed = self._start_with_issues(
            [
                _issue(1, "Scene", body="Godot build"),
                _issue(2, "Mesh", body="Blender export"),
            ],
            suffix="asktools",
            ask_tools="local",
            interactive=False,
        )
        self.assertTrue(resumed["resumed"])
        self.assertTrue(any("--ask-tools" in w for w in resumed["warnings"]))
        self.assertEqual(resumed["state"]["plan"]["tools"]["blender"]["mode"], "cloud")

    def test_game_section_without_tools_acts_as_ask_and_non_interactive_auto_resolves(self) -> None:
        from guides.tools import ToolProbe

        self._write_profile("game:\n  engine: godot\n  editors: [blender]\n")
        issues = [_issue(1, "Crate", body="Blender"), _issue(2, "Scene", body="Godot")]

        def fake_probe(tool_id: str) -> ToolProbe:
            if tool_id == "blender":
                return ToolProbe("blender", "ok", "/usr/bin/blender", "BLENDER_PATH", version="Blender 5.3")
            return ToolProbe("godot", "missing", None, "GODOT_PATH", warning="missing")

        started = self._start_with_issues(
            issues,
            interactive=False,
            input_fn=lambda _p: self.fail("bez użytkownika nie wolno pytać"),
            probe_fn=fake_probe,
        )
        tools = started["state"]["plan"]["tools"]
        self.assertEqual(tools["blender"]["mode"], "local")
        self.assertEqual(tools["godot"]["mode"], "cloud")

    def test_choice_persists_in_brief_and_after_resume_with_cloud_push_reminder(self) -> None:
        self._write_profile("tools:\n  godot: { run: cloud }\n")
        started = self._start_with_issues([_issue(1, "Export", body="Godot build")], interactive=False)
        ctx = Path(started["ctx"])
        impl_brief = night.brief(ctx, 1, "implement", workspace=self.ws)
        self.assertIn("Narzędzia: godot=cloud (profil)", impl_brief["task"])
        self.assertIn("wypchnij pliki na GitHub", impl_brief["task"])

        resumed = self._start_with_issues(
            [_issue(1, "Export", body="Godot build")],
            tool_mode="local",
            interactive=False,
        )
        self.assertTrue(resumed["resumed"])
        self.assertEqual(resumed["state"]["plan"]["tools"]["godot"]["mode"], "cloud")
        self.assertTrue(any("--cloud/--local" in w for w in resumed["warnings"]))
        resume_brief = night.brief(ctx, 1, "resume", workspace=self.ws)
        self.assertIn("Narzędzia: godot=cloud (profil)", resume_brief["task"])
        self.assertIn("wypchnij pliki na GitHub", resume_brief["task"])

    def test_default_interactive_none_skips_prompt_without_both_ttys(self) -> None:
        from guides.tools import ToolProbe

        self._write_profile("tools:\n  godot: { run: ask }\n")
        for idx, (stdin_tty, stderr_tty) in enumerate(((False, False), (True, False)), start=1):
            with (
                self.subTest(stdin_tty=stdin_tty, stderr_tty=stderr_tty),
                mock.patch.object(sys.stdin, "isatty", return_value=stdin_tty),
                mock.patch.object(sys.stderr, "isatty", return_value=stderr_tty),
            ):
                started = self._start_with_issues(
                    [_issue(idx, "Scene", body="Test w Godocie")],
                    suffix=f"notty-{idx}",
                    input_fn=lambda _p: self.fail("bez TTY nie wolno pytać"),
                    probe_fn=lambda tid: ToolProbe(
                        tid, "missing", None, "GODOT_PATH", warning="tools.godot: brak programu"
                    ),
                )
            self.assertEqual(started["state"]["plan"]["tools"]["godot"]["mode"], "cloud")
            self.assertIn("tools.godot: brak programu", started["state"]["plan"]["warnings"])

    def test_ask_tool_mode_writes_prompt_and_hint_to_stderr(self) -> None:
        import builtins
        import contextlib
        import io

        from guides.tools import ToolProbe

        answers = iter(["maybe", "local"])
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            mock.patch("builtins.input", side_effect=lambda _p="": next(answers)),
        ):
            resolved, warnings, overrides = night._ask_tool_mode(
                {"blender": [1, 3]},
                input_fn=builtins.input,
                probe_fn=lambda tid: ToolProbe(tid, "missing", None, "BLENDER_PATH"),
            )
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("#1, #3 (blender)", stderr.getvalue())
        self.assertIn("local (lokalnie) albo cloud (w chmurze)", stderr.getvalue())
        self.assertEqual(resolved["blender"]["mode"], "local")
        self.assertEqual(warnings, [])
        self.assertEqual(overrides, {})

    def test_local_env_skips_probe_and_overrides_mixed_env_ticket(self) -> None:
        from guides.tools import ToolProbe

        self._write_profile("tools:\n  godot: { run: ask }\n")
        # Czyste --local-env: wszystkie issue z narzędziem mają env → brak sondowania.
        gh_all = FakeGh([_issue(1, "Scene", labels=["needs-local"], body="Godot build")])
        started_all = night.start_night(
            self.ws,
            [1],
            suffix="envall",
            root=self.root / "cache",
            clock=lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC),
            header_fn=lambda _ws: "# Kontekst nocy",
            plan_fn=lambda ws, n, **kw: night.build_plan(
                ws, n, host="vps", local_env="env-1", gh_run=gh_all, design_spec=lambda *_: None, **kw
            ),
            interactive=False,
            probe_fn=lambda _tid: self.fail("nie wolno sondować hosta orkiestratora dla --local-env"),
        )
        self.assertEqual(started_all["state"]["plan"]["tools"]["godot"]["mode"], "local")
        self.assertEqual(started_all["state"]["plan"]["tools"]["godot"]["source"], "local-env")

        # Mieszana lista: #2 ma env, #3 nie → #3 dostaje cloud (brak na hoście), #2 zostaje local w briefie.
        gh_mix = FakeGh(
            [
                _issue(2, "Local scene", labels=["needs-local"], body="Godot build"),
                _issue(3, "Cloud scene", body="Godot export"),
            ]
        )
        started_mix = night.start_night(
            self.ws,
            [2, 3],
            suffix="envmix",
            root=self.root / "cache",
            clock=lambda: datetime(2026, 12, 20, 22, 0, tzinfo=UTC),
            header_fn=lambda _ws: "# Kontekst nocy",
            plan_fn=lambda ws, n, **kw: night.build_plan(
                ws, n, host="vps", local_env="env-1", gh_run=gh_mix, design_spec=lambda *_: None, **kw
            ),
            interactive=False,
            probe_fn=lambda tid: ToolProbe(tid, "missing", None, "GODOT_PATH", warning="tools.godot: brak"),
        )
        ctx = Path(started_mix["ctx"])
        self.assertEqual(started_mix["state"]["plan"]["tools"]["godot"]["mode"], "cloud")
        self.assertIn("tools.godot: brak", started_mix["state"]["plan"]["warnings"])
        env_brief = night.brief(ctx, 2, "implement", workspace=self.ws)
        host_brief = night.brief(ctx, 3, "implement", workspace=self.ws)
        self.assertIn("Narzędzia: godot=local (local-env)", env_brief["task"])
        self.assertNotIn("wypchnij pliki na GitHub", env_brief["task"])
        self.assertIn("Narzędzia: godot=cloud (auto (brak lokalnie))", host_brief["task"])
        self.assertIn("wypchnij pliki na GitHub", host_brief["task"])


if __name__ == "__main__":
    unittest.main()
