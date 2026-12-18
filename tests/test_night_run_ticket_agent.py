"""Testy agenta night-run-ticket i procedury night-run (#316).

Procedura night-run (szablon i wszystkie wyrenderowane kopie) uruchamia subagenta
ticketu typem night-run-ticket (zamiast general-purpose). Agent jest instalowany
dla klienta claude i ma klasyfikację 'procedure'.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
from command_prefix import resolve  # noqa: E402

TEMPLATE = ROOT / "templates" / "shared" / "agents" / "night-run.md"
TICKET_AGENT_TEMPLATE = ROOT / "templates" / "shared" / "agents" / "night-run-ticket.md"
T3_CARD_TEMPLATE = ROOT / "templates" / "shared" / "night-run" / "t3.md"

COPIES = (
    ".claude/agents/night-run.md",
    ".claude/skills/kit-ai/skills/night-run/SKILL.md",
    ".codex/skills/night-run/SKILL.md",
    ".github/prompts/night-run.prompt.md",
    ".opencode/commands/kit-ai/night-run.md",
)


class NightRunTicketAgentTest(unittest.TestCase):
    def test_night_run_ticket_agent_template_exists_with_procedure_classification(self) -> None:
        self.assertTrue(TICKET_AGENT_TEMPLATE.is_file(), "templates/shared/agents/night-run-ticket.md musi istnieć")
        text = resolve(TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("name: night-run-ticket", text)
        self.assertIn("classification: procedure", text)

    def test_night_run_ticket_agent_installed_for_claude(self) -> None:
        installed = ROOT / ".claude" / "agents" / "night-run-ticket.md"
        self.assertTrue(installed.is_file(), ".claude/agents/night-run-ticket.md musi istnieć")

    def test_night_run_template_spawns_ticket_subagent_with_night_run_ticket_type(self) -> None:
        text = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("night-run-ticket", text)

    def test_all_rendered_client_copies_spawn_night_run_ticket(self) -> None:
        for rel in COPIES:
            with self.subTest(copy=rel):
                copy = (ROOT / rel).read_text(encoding="utf-8")
                self.assertIn("night-run-ticket", copy)

    def test_separation_of_ticket_prompt_and_order_fields(self) -> None:
        """Kroki ticketu mieszkają w night-run-ticket.md, a night-run.md zawiera tylko pola zlecenia (#473)."""
        night_run = resolve(TEMPLATE.read_text(encoding="utf-8"))
        ticket = resolve(TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8"))

        markers = (
            "`/git-start #<N>`",
            "--- po wznowieniu ---",
            "**Sprawdzenie przed merge",
            "Hand-back (bez streszczania pracy)",
        )
        for marker in markers:
            with self.subTest(marker=marker):
                self.assertIn(marker, ticket, f"Marker '{marker}' powinien znajdować się w night-run-ticket.md")
                self.assertNotIn(marker, night_run, f"Marker '{marker}' NIE powinien znajdować się w night-run.md")

        order_fields = (
            "Ticket #N",
            "BASE",
            "CTX",
            "Handoffy blokujących:",
            "Wykonawca:",
            "LIMIT",
            "PRZEJĘCIE:",
            "Nadpisania:",
            "Polecenia z celu dla ticketu:",
            "Język wyjścia:",
        )
        for field in order_fields:
            with self.subTest(order_field=field):
                self.assertIn(field, night_run, f"Pole zlecenia '{field}' powinno znajdować się w night-run.md")

    def test_pr_forwards_issue_labels_and_clean_title(self) -> None:
        """Krok 6: etykiety issue bez procesowych idą flagami --label; tytuł PR bez (night-run) (#499)."""
        ticket = TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("gh issue view <N> --json labels", ticket)
        for label in ("ready-for-agent", "ready-for-human", "needs-info", "needs-triage", "wontfix"):
            with self.subTest(label=label):
                self.assertIn(f"`{label}`", ticket)
        self.assertIn('--label "<etykieta>"', ticket)
        self.assertIn("wszystkie etykiety issue", ticket)
        self.assertNotIn("sekcji „Etykiety” w `git-end`", ticket)
        self.assertNotIn("`type: *`, kategoria, `scope: *`", ticket)
        self.assertIn("gh label list --limit 1000 --json name", ticket)
        self.assertIn("potwierdzono brak", ticket)
        self.assertIn("""--label '"backend,api"'""", ticket)
        self.assertIn("podwajasz", ticket)
        self.assertIn("`gh pr create`", ticket)
        self.assertIn("bez prefiksu `(night-run)`", ticket)

    def test_repair_push_reviews_entire_section_with_problem_classes(self) -> None:
        """Przed pushem poprawki agent przegląda całą zmienianą sekcję pod kątem listy klas (#512)."""
        ticket = TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8")
        paragraph = ticket.split("**Wątki review bota (CodeRabbit):**", 1)[1].split("**Sufit napraw", 1)[0]
        self.assertIn("przed pushem poprawki", paragraph.lower())
        self.assertIn("przegląda całą zmienianą sekcję", paragraph)
        classes = (
            "idempotencja i wznowienie po przerwaniu",
            "kolejność zapisu stanu",
            "polecenia o zakresie globalnym (np. `git worktree prune`)",
            "nadpisywanie plików ignorowanych",
            "brak katalogu, rekordu lub pusty wynik",
            "spójność z `git-end`",
        )
        for cls_name in classes:
            with self.subTest(cls_name=cls_name):
                self.assertIn(cls_name, paragraph)

    def test_process_skill_ban_lifted_for_explicit_implementation_skill_and_path_1(self) -> None:
        """#598: zdjęcie zakazu skilli procesowych dla skilla implementacji wskazanego w celu i ścieżka 1 bez wskazania."""
        ticket = resolve(TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("Zakaz skilli procesowych nie obejmuje skilla implementacji wskazanego jawnie w celu", ticket)
        self.assertIn("bez wskazania zostaje ścieżka 1 (test-first w sesji ticketu)", ticket)

    def test_implementation_skill_executor_contract(self) -> None:
        """#598: skill implementacji jako wykonawca w krokach 2-3 (pula 5 rund, review przez ten sam skill i target, hand-back jak dla implementacja:)."""
        ticket = resolve(TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("Ścieżka ze skillem implementacji", ticket)
        self.assertIn("Skill implementacji wskazany jawnie w celu (np. `/tdd: target claude.standard` albo sam `/tdd`) działa w kroku 2–3 jako wykonawca", ticket)
        self.assertIn("pula 5 rund (przed pushem)", ticket)
        self.assertIn("poprawki z review w kroku 6 przez ten sam skill i target", ticket)
        self.assertIn("hand-back jak dla `implementacja:`", ticket)

    def test_seams_confirmation_and_needs_human_conditions(self) -> None:
        """#598: zlecenie z seams jest potwierdzeniem; confirm them with the user nie wywołuje needs-human; needs-human tylko poza kryteriami lub przy pytaniu."""
        ticket = resolve(TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("Zlecenie skilla podaje seams wyprowadzone z `Kryterium ukończenia` / `Kryteria akceptacji` (+ AGENT-BRIEF, jeśli jest) i JEST ich potwierdzeniem", ticket)
        self.assertIn("stały tekst skilla („confirm them with the user”) nie jest powodem needs-human", ticket)
        self.assertIn("Needs-human zgłaszasz tylko wtedy, gdy potrzebny seam nie wynika z `Kryterium ukończenia` / AGENT-BRIEF albo gdy skill każe użyć narzędzia pytającego", ticket)

    def test_seams_in_hand_back_and_pr_body(self) -> None:
        """#598: seams w hand-backu i w treści opisu PR (treść dla git-end)."""
        ticket = resolve(TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8"))
        self.assertIn("Wyprowadzone seams umieszczasz w hand-backu i w opisie PR (treść dla `/git-end`)", ticket)
        self.assertIn("wyprowadzone seams (przy wykonawcy ze skilla implementacji)", ticket)

    def test_problem_class_list_matches_t3_card(self) -> None:
        """Lista klas problemów w procedurze ticketu i w karcie T3 jest identyczna (#512)."""

        def class_list(text: str) -> str:
            start = text.index("idempotencja i wznowienie po przerwaniu")
            end = text.index("spójność z `git-end`", start)
            return text[start:end]

        ticket = TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8")
        card = T3_CARD_TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(class_list(ticket), class_list(card))

    def test_ticket_agent_enforces_command_timeouts(self) -> None:
        """Komendy testowe, `kit-ai reload` i długie skrypty mają `timeout`; zwis nie blokuje sesji (#605)."""
        ticket = TICKET_AGENT_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("\n- Limit czasu:", ticket, "Reguła limitu czasu musi być w Regułach ticketu")
        rule = ticket.split("\n- Limit czasu:", 1)[1].split("\n- ", 1)[0]
        phrases = ("`timeout 120", "`timeout 300", "`kit-ai reload`", "NotificationTimeoutSeconds", "`run_command`")
        for phrase in phrases:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, rule)


if __name__ == "__main__":
    unittest.main()
