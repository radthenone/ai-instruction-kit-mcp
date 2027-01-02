"""Kontrakt szablonów issue-run (#755): rozmiar, oparcie na `kit-ai run` i brak wycofanych mechanizmów.

Treść procedury nie jest tu testowana zdanie po zdaniu: każda reguła dopisana do prozy to koszt
każdej tury agenta, więc test pilnuje limitów rozmiaru i tego, że logika żyje w `kit-ai run`.

Budżet kart (#799): PR, który zmienia kartę z ``LIMITS``, podaje w body rozmiar przed i po.
Limit karty podnosisz tylko z uzasadnieniem w PR; treść, którą da się policzyć, idzie do
``kit-ai run`` (np. ``kit-ai run brief``), a rzadkie ścieżki do ``reference.md``.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "templates" / "shared" / "agents"
CARDS = ROOT / "templates" / "shared" / "issue-run"
# Limity w bajtach: wcześniej night-run + karta + reference ~123 KB, sesja ticketu ~36 KB.
LIMITS = {
    # 11_000 → 11_300 (#898): orkiestrator bez TTY musi sam wykonać `plan` i zadać pytanie o `tools_ask`.
    AGENTS / "issue-run.md": 11_300,
    AGENTS / "issue-run-ticket.md": 7_000,
    AGENTS / "wave-run.md": 4_500,
    AGENTS / "night-run.md": 1_000,
    # 8_000 → 8_800 (#907): zamknięcie grupy to wywołania narzędzi T3, których `kit-ai run` nie wykona.
    CARDS / "t3.md": 8_800,
    # Czytany tylko w danej sytuacji, nie w każdej turze (#799).
    # §9 (#788) trzyma w jednym miejscu prozę fal wspólną dla issue-run i wave-run.
    CARDS / "reference.md": 7_000,
}
RETIRED = ("Clean Slate", "clean-slate", "watchdog.sh", "CronCreate", "coderabbit-rundy", "## Stan")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class IssueRunTemplatesTest(unittest.TestCase):
    def test_templates_fit_size_limits(self) -> None:
        for path, limit in LIMITS.items():
            size = len(path.read_bytes())
            self.assertLessEqual(size, limit, f"{path.name}: {size} B > {limit} B — logika do `kit-ai run`, nie do prozy")

    def test_retired_mechanisms_are_gone(self) -> None:
        for path in LIMITS:
            text = _read(path)
            for needle in RETIRED:
                self.assertNotIn(needle, text, f"{path.name}: {needle}")

    def test_agents_and_modules_do_not_name_retired_commands(self) -> None:
        paths = [*AGENTS.rglob("*.md"), *(ROOT / "modules").rglob("*.md")]
        self.assertTrue(paths)
        for path in paths:
            # Bez łamania wierszy: wycofane zdanie nie może wrócić także zawinięte.
            text = " ".join(_read(path).split())
            for needle in ("kit-ai night ", "watchdog kończy noc"):
                with self.subTest(path=path.relative_to(ROOT).as_posix(), needle=needle):
                    self.assertNotIn(needle, text)

    def test_orchestrator_uses_kit_ai_run_and_gates(self) -> None:
        text = _read(AGENTS / "issue-run.md")
        for needle in (
            "kit-ai run start",
            "kit-ai run set",
            "kit-ai run limit",
            "kit-ai run brief",
            "kit-ai run report",
            "kit-ai gates",
        ):
            self.assertIn(needle, text)
        self.assertIn("Nie zakładasz issue z findingów review", text)
        self.assertIn("issue-run-ticket", _read(AGENTS / "issue-run-ticket.md"))

    def test_cards_pass_session_and_deferred_to_report(self) -> None:
        orchestrator = _read(AGENTS / "issue-run.md")
        self.assertIn("`session+=<id>`", orchestrator)
        self.assertIn("`## Odroczone`", orchestrator)
        handback = _read(AGENTS / "issue-run-ticket.md").split("## Hand-back")[1]
        self.assertIn("$CLAUDE_CODE_SESSION_ID", handback)
        self.assertIn("needs-local", handback)

    def test_ticket_session_runs_gates_before_push(self) -> None:
        text = _read(AGENTS / "issue-run-ticket.md")
        self.assertLess(text.index("kit-ai gates --run"), text.index("git push -u origin"))

    def test_git_end_runs_gates_before_push(self) -> None:
        text = _read(AGENTS / "git-end.md")
        algorithm = text[text.index("## Algorytm"):]
        self.assertLess(algorithm.index("kit-ai gates --run"), algorithm.index("git push -u origin"))
        self.assertIn("Czerwona bramka → STOP przed pushem", algorithm)
        self.assertIn("Brak bramek dla zmienionych ścieżek", algorithm)

    def test_ticket_session_lists_all_labels_and_flags_deps_drift(self) -> None:
        text = _read(AGENTS / "issue-run-ticket.md")
        self.assertIn("gh label list --limit 200", text)
        self.assertIn("deps differ from main checkout", text)
        self.assertIn("weryfikacja w CI", text)

    def test_t3_card_resumes_orchestrator_from_separate_watchdog(self) -> None:
        card = _read(CARDS / "t3.md")
        for needle in ("kit-ai run watchdog", "--role watchdog", "--role tick", "--role review", "worktreePath"):
            self.assertIn(needle, card)
        self.assertNotIn("Wiadomość ticku wznawia", card)

    def test_t3_card_groups_run_threads(self) -> None:
        card = _read(CARDS / "t3.md")
        for needle in ("--role group", "`t3_thread_group`", "threadId: <childThreadId>", '`action: "ungroup"`', "--taken", "bez needs-human"):
            self.assertIn(needle, card)

    def test_t3_card_closes_group_after_schedules_and_finish(self) -> None:
        card = _read(CARDS / "t3.md")
        closing = " ".join(card.split("**Koniec grupy**")[1].split("\n- ")[0].split())
        for needle in ("`settle: true`", "orkiestrator ostatni", "bez `settle`", "includeSubagents: true"):
            self.assertIn(needle, closing)
        # Lista T3 jest sortowana po updatedAt; zmiana grupy ją przestawia, więc zbieranie id idzie przed zapisem.
        self.assertIn("`updatedAt` < `started`", closing)
        self.assertLess(closing.index("Zbierz `threadId`"), closing.index("ustaw kolor przez `t3_thread_group`"))
        self.assertIn("ze wszystkich stron `t3_thread_list(allProjects: true, settled: false)`", card)
        tick = card.split("## 4b.")[1].split("## 5.")[0]
        self.assertLess(tick.index("watchdog=<scheduledTaskId>"), tick.index("run_scheduled_task_now"))
        end = tick.split("Koniec nocy:")[1]
        self.assertLess(end.index("delete_scheduled_task"), end.index("finished=now"))
        self.assertLess(end.index("finished=now"), end.index("koniec grupy"))
        for name in ("issue-run.md", "wave-run.md"):
            self.assertRegex(_read(AGENTS / name), r"finished=now[^#]*koniec grupy \(karta §0\)", name)

    def test_cards_send_needs_local_to_linked_environment(self) -> None:
        for name in ("issue-run.md", "wave-run.md"):
            self.assertIn("`.ai/issue-run-reference.md` §8 (`--local-env`)", _read(AGENTS / name))
        self.assertIn("target.environmentId", _read(CARDS / "t3.md"))
        self.assertIn("z `env`: `.ai/issue-run-reference.md` §8", _read(CARDS / "t3.md").split("## 4a.")[1])
        self.assertIn("`kit-ai host`; wynik `vps` → hand-back needs-human", _read(AGENTS / "issue-run-ticket.md"))
        section = _read(CARDS / "reference.md").split("## 8.")[1]
        for needle in ("t3_environment_links", "--local-env", "progress=<id ostatniego wywołania narzędzia>", "git switch --detach origin/<branch>"):
            self.assertIn(needle, section)

    def test_cloud_check_blocks_merge_until_green(self) -> None:
        ticket = " ".join(_read(AGENTS / "issue-run-ticket.md").split())
        self.assertIn("`Sprawdzenie w chmurze` → `.ai/issue-run-reference.md` §10", ticket)
        self.assertIn("bez zielonego wyniku dla ostatniego commita nie ma merge", ticket)
        section = " ".join(_read(CARDS / "reference.md").split("## 10.")[1].split())
        for needle in ("w tle", "Po każdym pushu", "komentarz na PR", "najwyżej 2 poprawki", "needs-human", "bez merge", "kit-ai gates --ctx", "bez `n/m`"):
            self.assertIn(needle, section)
        card = _read(AGENTS / "issue-run.md")
        self.assertIn("„w toku” → czekasz (też „nieudane” przed hand-backiem sesji)", card)
        for text in (card, _read(CARDS / "t3.md")):
            self.assertIn("--match-head-commit <head_sha z bramek>", text)

    def test_parallel_mode_has_one_shared_description(self) -> None:
        for path in (AGENTS / "issue-run.md", AGENTS / "wave-run.md", CARDS / "t3.md"):
            with self.subTest(path=path.name):
                self.assertIn("--parallel", _read(path))
                self.assertIn("`.ai/issue-run-reference.md` §9", _read(path))
        self.assertIn("poza T3 noc\nidzie szeregowo z linią `Tryb:`", _read(AGENTS / "issue-run.md"))
        section = _read(CARDS / "reference.md").split("## 9.")[1]
        for needle in ("kit-ai run next", "CONFLICTING", "t3_thread_send", "no_merge=1", "unwatch_pull_request"):
            self.assertIn(needle, section)

    def test_night_run_is_alias(self) -> None:
        text = _read(AGENTS / "night-run.md")
        self.assertIn("@KIT_CMD_PREFIX@issue-run", text)

    def test_card_keeps_sections_referenced_elsewhere(self) -> None:
        card = _read(CARDS / "t3.md")
        headings = set(re.findall(r"^## (\d+[a-z]?)\.", card, flags=re.MULTILINE))
        refs = set()
        for path in (AGENTS / "git-end.md", AGENTS / "issue-run.md", AGENTS / "wave-run.md", ROOT / "templates" / "shared" / "design" / "t3.md"):
            # Odsyłacze do `.ai/issue-run-reference.md` §N to sekcje referencji, nie karty T3.
            text = re.sub(r"reference\.md` §[\d–a-z]+", "", _read(path))
            refs |= set(re.findall(r"§(\d+[a-z]?)", text))
        self.assertTrue(refs, "brak odwołań do sekcji karty")
        self.assertLessEqual(refs, headings, f"brak sekcji karty: {sorted(refs - headings)}")


    def test_cloud_rest_card_is_linked_from_issue_run_and_git_commands(self) -> None:
        card = _read(CARDS / "cloud.md")
        for needle in ("CLAUDE_CODE_REMOTE=true", "GH_TOKEN=proxy-injected", "repos/{owner}/{repo}/", "ccr", "HTTP 403", "GH_REPO", "check-runs?per_page=100", "Agent"):
            self.assertIn(needle, card)
        for line in card.splitlines():
            if line.startswith("|"):
                self.assertNotIn(r"\|", line, f"escape potoku jq w tabeli cloud.md: {line}")
        for name in ("issue-run.md", "issue-run-ticket.md", "git-start.md", "git-check.md", "git-end.md"):
            with self.subTest(agent=name):
                self.assertIn(".ai/issue-run-cloud.md", _read(AGENTS / name))
        for name in ("git-start.md", "git-end.md"):
            req_line = next(line for line in _read(AGENTS / name).splitlines() if line.startswith("Wymagane:"))
            self.assertIn("get_language", req_line)

        for needle in ("kit-ai run plan", "tools_ask", "--ask-tools local|cloud", "--local-env"):
            self.assertIn(needle, _read(AGENTS / "issue-run.md"))

    def test_ticket_specs_read_only_trusted_comments(self) -> None:
        headless = ROOT / "templates" / "shared" / "headless" / "headless.mjs"
        for path in (AGENTS / "issue-run-ticket.md", headless):
            with self.subTest(path=path.name):
                text = _read(path)
                self.assertNotRegex(text, r"issue view \S+ --comments")
                self.assertIn('select(.author_association | IN("OWNER","MEMBER","COLLABORATOR"))', text)


if __name__ == "__main__":
    unittest.main()
