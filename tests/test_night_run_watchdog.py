"""Night-run budzi orkiestratora tylko przy pracy do zrobienia (#229).

Watchdog w tle + rzadki cron jako fallback, ``CronList`` przed ``CronCreate``,
zero narzędzi na powiadomienie o pracy w tle, ``## Stan`` równolegle z Agent i pomiar
tur orkiestratora w raporcie. Sprawdza szablon i kopie u klientów po reloadzie.
"""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "night-run.md"
TICKET_TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "night-run-ticket.md"
COPIES = (
    ".claude/agents/night-run.md",
    ".claude/skills/kit-ai/skills/night-run/SKILL.md",
    ".codex/skills/night-run/SKILL.md",
    ".github/prompts/night-run.prompt.md",
    ".opencode/commands/kit-ai/night-run.md",
)
CLAUDE_ONLY = "tylko Claude Code"


class TestNightRunWatchdog(unittest.TestCase):
    def setUp(self) -> None:
        import sys
        sys.path.insert(0, str(KIT_ROOT / "scripts"))
        from command_prefix import resolve

        self.text = resolve(TEMPLATE.read_text(encoding="utf-8"))
        self.ticket = resolve(TICKET_TEMPLATE.read_text(encoding="utf-8"))

    def _section(self, start: str, end: str) -> str:
        return self.text.split(start, 1)[1].split(end, 1)[0]

    def test_watchdog_runs_in_background_and_wakes_only_on_anomaly(self) -> None:
        self.assertNotIn("### 7. Heartbeat", self.text)
        self.assertNotIn("13,33,53", self.text)
        self.assertIn("### 7. Watchdog i cron", self.text)
        watchdog = self._section("### 7. Watchdog i cron", "## Łańcuch na ticket")
        self.assertIn("run_in_background", watchdog)
        self.assertIn("night-run-watchdog.sh", watchdog)
        self.assertIn("exit 1 `anomalia`", watchdog)
        self.assertIn("subagent: <id>", watchdog)
        self.assertIn("nie budzi orkiestratora", watchdog)
        self.assertIn("Pauza limitu **nie jest** anomalią", watchdog)

    def test_cron_stays_as_fallback(self) -> None:
        watchdog = self._section("### 7. Watchdog i cron", "## Łańcuch na ticket")
        self.assertIn("Cron co 4 h", watchdog)
        self.assertIn("siatka", watchdog)
        self.assertIn("57 */4 * * *", watchdog)

    def test_cron_list_before_cron_create_on_resume(self) -> None:
        watchdog = self._section("### 7. Watchdog i cron", "## Łańcuch na ticket")
        self.assertIn("`CronList` przed `CronCreate`", watchdog)
        self.assertLess(watchdog.index("`CronList`"), watchdog.index("`CronCreate`"))
        self.assertIn("także przy wznowieniu sesji", watchdog)

    def test_notification_costs_no_tool_calls(self) -> None:
        self.assertIn("is waiting on its own background work", self.text)
        self.assertIn("nie wywołuje żadnych narzędzi", self.text)
        self.assertIn("odpowiada jedną linią", self.text)
        notification = self.text.split("**Powiadomienie", 1)[1].split("\n\n", 1)[0]
        self.assertIn(CLAUDE_ONLY, notification)

    def test_subagent_keeps_turn_while_headless_runs(self) -> None:
        self.assertIn("Nie kończysz tury, dopóki `/headless` działa w tle", self.ticket)

    def test_watchdog_relaunched_once_and_skips_429(self) -> None:
        watchdog = self._section("### 7. Watchdog i cron", "## Łańcuch na ticket")
        self.assertIn("Jeden watchdog naraz", watchdog)
        self.assertIn("pauza limitu od", watchdog)
        ref = (KIT_ROOT / "templates/shared/night-run/reference.md").read_text(encoding="utf-8")
        tick = ref.split("## 7. Watchdog, cron i tick", 1)[1]
        self.assertIn("odpala watchdoga", tick)

    def test_watchdog_bash_sets_explicit_timeout_above_lifetime(self) -> None:
        watchdog = self._section("### 7. Watchdog i cron", "## Łańcuch na ticket")
        flat = " ".join(watchdog.split())
        self.assertIn("`timeout: 7200000`", flat)
        self.assertIn("30 min", flat)
        self.assertIn("życie ≤ 110 min < `timeout`", flat)
        renewal = flat.split("**Odnowienie w tej samej turze co start:**", 1)[1]
        self.assertIn("`timeout: 7200000`", renewal.split("- **", 1)[0])
        ref = (KIT_ROOT / "templates/shared/night-run/reference.md").read_text(encoding="utf-8")
        tick = " ".join(ref.split("## 7. Watchdog, cron i tick", 1)[1].split())
        self.assertIn("`timeout: 7200000`", tick.split("## 8. Pomiar kosztu", 1)[0])

    def test_subagent_waits_with_foreground_bash(self) -> None:
        self.assertIn("pierwszoplanowym Bash z limitem czasu", self.ticket)

    def test_state_written_in_same_tool_call_as_agent(self) -> None:
        chain = self._section("## Łańcuch na ticket", "## Zlecenie ticketu")
        step1 = chain.split("1. **Subagent ticketu**", 1)[1].split("2. **Review.**", 1)[0]
        self.assertIn("w tym samym wywołaniu narzędzi co uruchomienie", " ".join(step1.split()))
        self.assertNotIn(CLAUDE_ONLY, step1)

    def test_report_counts_orchestrator_turns_and_cache_read(self) -> None:
        report = self.text.split("## NIGHT-RUN REPORT", 1)[1]
        self.assertIn("Orkiestrator (tylko Claude Code): <tury> tur / <cache_read> cache_read", report)
        ref = (KIT_ROOT / "templates/shared/night-run/reference.md").read_text(encoding="utf-8")
        measurement = ref.split("## 8. Pomiar kosztu ticketu", 1)[1]
        self.assertIn("kit-ai retro scan --session", measurement)
        self.assertIn("na sesji głównej", measurement)

    def test_claude_only_rules_are_labelled(self) -> None:
        watchdog = self._section("### 7. Watchdog i cron", "## Łańcuch na ticket")
        self.assertIn(CLAUDE_ONLY, watchdog.splitlines()[0])
        measurement_heading = next(
            ln for ln in self.text.splitlines() if ln.startswith("## Tick watchdoga i crona oraz Pomiar kosztu")
        )
        self.assertIn(CLAUDE_ONLY, measurement_heading)

    def test_reload_refreshed_client_copies(self) -> None:
        import sys
        sys.path.insert(0, str(KIT_ROOT / "scripts"))
        from command_prefix import filter_client_blocks, read_values, resolve, skill_prefix_for

        def body(text: str) -> str:
            lines = text.split("\n---\n", 1)[1].strip().splitlines()
            return "\n".join(ln for ln in lines if not ln.startswith("<!-- "))

        raw_template = TEMPLATE.read_text(encoding="utf-8")
        manifest = KIT_ROOT / "manifest.yaml"
        for rel in COPIES:
            with self.subTest(copy=rel):
                client_raw = rel.strip(".").split("/")[0]
                client = "vscode" if client_raw == "github" else client_raw
                sigil, ns, pfx = read_values(manifest, client)
                expected = body(filter_client_blocks(resolve(raw_template, sigil=sigil, namespace=ns, name_prefix=pfx, skill_prefix=skill_prefix_for(client, sigil, ns)), client))
                copy = (KIT_ROOT / rel).read_text(encoding="utf-8")
                self.assertIn(expected, body(copy))


if __name__ == "__main__":
    unittest.main()
