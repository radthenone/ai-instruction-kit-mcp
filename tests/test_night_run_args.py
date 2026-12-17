"""Night-run bez wymogu `/goal`, z wykonawcą `/headless` i skillami review z argumentów (#214)."""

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


class TestNightRunArgs(unittest.TestCase):
    def setUp(self) -> None:
        import sys
        sys.path.insert(0, str(KIT_ROOT / "scripts"))
        from command_prefix import resolve
        self.text = resolve(TEMPLATE.read_text(encoding="utf-8"))
        self.ticket = resolve(TICKET_TEMPLATE.read_text(encoding="utf-8"))
        self.description = next(ln for ln in self.text.splitlines() if ln.startswith("description:"))

    def test_goal_not_required(self) -> None:
        self.assertNotIn("pod /goal", self.description)
        self.assertIn("`/goal` opcjonalny", self.text)
        self.assertIn("Wznawianie nocy = watchdog `.ai/night-run-watchdog.sh`", self.text)

    def test_args_syntax(self) -> None:
        self.assertIn(
            '/night-run [--parallel] #N1 #N2 [implementacja: <wykonawca> <model>, <model>; <wykonawca> <model>] [/headless <wykonawca> [--model …] [--timeout …] [--heartbeat …] "<treść>"] [/review-* …]',
            self.text,
        )
        self.assertIn("flagi wrappera przekazujesz bez zmian", self.text)

    def test_exec_validated_at_start(self) -> None:
        self.assertIn("`EXEC` sprawdzasz raz na starcie nocy", self.text)
        self.assertIn("nieznany wykonawca → needs-human na starcie nocy", self.text)

    def test_headless_replaces_steps_2_3(self) -> None:
        self.assertIn('2–3. (z `/headless`) `/headless <wykonawca> [flagi] "<treść>"` z flagami i treścią bez zmian', self.ticket)
        self.assertIn("Sam nie piszesz kodu", self.ticket)
        self.assertIn("Dalej kroki 4–5", self.ticket)
        self.assertIn("dosłownie, poza wyborem wariantu kroków 2–3", self.ticket)
        self.assertIn("klient bez `/headless`", self.text)

    def test_review_skills_from_args(self) -> None:
        self.assertIn("Skille review z argumentów", self.text)
        self.assertIn("Komendy kitu uruchamiasz według klienta", self.text)
        self.assertNotIn("przez Skill", self.text)
        self.assertIn("nieznany skill review → needs-human na starcie nocy", self.text)
        self.assertIn("Bez argumentów — **subagent review**", self.text)
        self.assertIn("Przed review — w obu wariantach — nadpisz `## Stan` (krok `review`", self.text)
        chain = self.text.split("## Łańcuch na ticket", 1)[1]
        self.assertLess(chain.index("2. **Review.**"), chain.index("Dalej kroki 6–8 w `night-run-ticket`"))

    def test_code_review_gets_issue_number(self) -> None:
        """/code-review ma oś Spec — orkiestrator dokleja numer ticketu do wywołania."""
        self.assertIn("`/code-review <N>`", self.text)
        self.assertIn("oś Spec czyta issue", self.text)

    def test_review_skills_output_language(self) -> None:
        """Krok 2 i raport night-run wymuszają język Profilu dla skilli review (#326)."""
        chain = self.text.split("## Łańcuch na ticket", 1)[1]
        step2 = chain.split("2. **Review.**", 1)[1].split("3. **Wznów subagenta ticketu**", 1)[0]
        self.assertIn("Język wyjścia: <language>", step2)
        self.assertIn("get_language", step2)
        self.assertIn("## Standardy", step2)
        self.assertIn("## Spec", step2)
        self.assertIn("TWARDE", step2)
        self.assertIn("OCENA", step2)
        severity_rule = (
            "nagłówek tabeli `Severity | Location | Finding | Fix`\n"
            "   i wartości Severity"
        )
        self.assertIn(severity_rule, step2)

        # Reguła w NIGHT-RUN REPORT i prompcie ticketu
        report_sec = self.text.split("## NIGHT-RUN REPORT", 1)[1]
        self.assertIn("## Standardy", report_sec)
        self.assertIn(
            "nagłówek tabeli `Severity | Location | Finding | Fix` i wartości Severity bez zmian",
            report_sec,
        )
        prompt_sec = self.ticket.split("## Prompt ticketu", 1)[1].split("\n## ", 1)[0]
        self.assertIn("findingi review w języku Profilu", prompt_sec)

    def test_cost_note_for_headless_and_inline_review(self) -> None:
        self.assertIn("koszt bez wykonawcy headless i review w sesji głównej", (KIT_ROOT / "templates/shared/night-run/reference.md").read_text(encoding="utf-8"))

    def test_report_lists_executor_and_review(self) -> None:
        self.assertIn("| Ticket | Stan | Wykonawca | Review | Model | Dowód |", self.text)

    def test_target_override_syntax_and_precedence(self) -> None:
        """#597: składnia <krok|skill>: target <klient>.<tier> i jej pierwszeństwo przed tierem."""
        self.assertIn("<krok|skill>: target <klient>.<tier>", self.text)
        self.assertIn("Forma `target` ma pierwszeństwo przed tierem", self.text)
        self.assertIn("implementacja: target antigravity.light", self.text)
        self.assertIn("git-start: target claude.light", self.text)
        self.assertIn("/kit-ai:review-edge: target claude.heavy", self.text)

    def test_command_model_and_target_conflict_is_needs_human(self) -> None:
        """#597: <komenda>: model <nazwa> i <komenda>: target … dla tej samej komendy naraz -> needs-human na starcie nocy."""
        self.assertIn("konflikt obu form: `needs-human` na starcie nocy", self.text)
        self.assertIn("`<komenda>: model <nazwa>` i `<komenda>: target …` dla tej samej komendy naraz", self.text)

    def test_unknown_target_ref_or_missing_in_capabilities_is_needs_human(self) -> None:
        """#597: nieznany klient/tier, skill spoza listy skilli, target nieobecny w orchestrator_capabilities, model bez aliasu -> needs-human na starcie nocy."""
        self.assertIn("nieznany klient/tier z Profilu", self.text)
        self.assertIn("skill spoza listy skilli klienta", self.text)
        self.assertIn("target nieobecny w `orchestrator_capabilities`", self.text)
        self.assertIn("model w Claude bez aliasu → `needs-human` na starcie nocy", self.text)

    def test_implementation_skill_in_args_and_executor_order_field(self) -> None:
        """#598: skill implementacji w argumentach i pole Wykonawca w zleceniu ticketu."""
        self.assertIn("Skill implementacji w argumentach", self.text)
        self.assertIn("<skill>: target <klient>.<tier>", self.text)
        self.assertIn("pole `Wykonawca` w zleceniu ticketu przyjmuje skill", self.text)
        self.assertIn("Wykonawca: implementacja: <wykonawca> <model>, <model>; <wykonawca> <model> | /headless <EXEC> [FLAGI] \"<TREŚĆ>\" --ctx <CTX_DIR> | <skill> [target <klient>.<tier>] | brak", self.text)

    def test_implementation_skill_validation_at_start(self) -> None:
        """#598: walidacja startowa skilla implementacji (lista skilli klienta z targetu wg mapowania T3, disable-model-invocation -> needs-human)."""
        self.assertIn("skill musi być na liście skilli klienta z targetu (nie hosta), pod nazwą wg mapowania komend w T3", self.text)
        self.assertIn("nieznany skill implementacji", self.text)
        self.assertIn("Skill z `disable-model-invocation` (np. `/implement`) wskazany w celu → `needs-human` na starcie nocy", self.text)

    def test_process_skill_ban_lifted_for_explicit_implementation_skill(self) -> None:
        """#598: zdjęcie zakazu skilli procesowych dla skilla implementacji wskazanego w celu i ścieżka 1 bez wskazania."""
        self.assertIn("Zakaz skilli procesowych nie obejmuje skilla implementacji wskazanego jawnie w celu", self.ticket)
        self.assertIn("bez wskazania zostaje ścieżka 1 (test-first w sesji ticketu)", self.ticket)

    def test_parallel_flag_uses_waves_json_and_inherits_targets(self) -> None:
        """#709: --parallel bierze fale z kit-ai issue waves --format json i dziedziczy targets/agents oraz nadpisania."""
        self.assertIn("`--parallel`", self.text)
        self.assertIn("`kit-ai issue waves #N1 #N2 --format json`", self.text)
        self.assertIn("`waves[].numbers`", self.text)
        self.assertIn("Dziedziczy `targets:` / `agents:`", self.text)
        self.assertIn("nadpisania `implementacja:`, `review:`, `<krok>: target ...` bez zmian", self.text)
        order = self.text.split("### 5. Kolejność", 1)[1].split("### 6.", 1)[0]
        self.assertIn("`kit-ai issue waves --format json`", order)
        self.assertIn("`excluded` planu fal", order)

    def test_parallel_degrades_outside_t3_and_keeps_safeguards(self) -> None:
        """#709: poza T3 --parallel degraduje do szeregowego z wpisem w raporcie; bezpieczniki i zwykły tryb bez zmian."""
        self.assertIn("Poza T3 Code (brak karty w użyciu) `--parallel` bezpiecznie degraduje do trybu szeregowego", self.text)
        self.assertIn("Tryb: --parallel niedostępny poza T3 Code — tryb szeregowy", self.text)
        self.assertIn(
            "Tryb: <szeregowy | --parallel (fale: <indeks>: #<N>, #<M>) | --parallel niedostępny poza T3 Code — tryb szeregowy>",
            self.text,
        )
        self.assertNotIn("#<M>>", self.text)
        self.assertIn("pule 5+6, bezpieczniki pętli, `Clean Slate`, `needs-human`", self.text)
        self.assertIn("Bez `--parallel` zachowanie zwykłego `night-run` bez zmian", self.text)

    def test_reload_refreshed_client_copies(self) -> None:
        for rel in COPIES:
            with self.subTest(copy=rel):
                copy = (KIT_ROOT / rel).read_text(encoding="utf-8")
                self.assertIn("Skille review z argumentów", copy)
                self.assertIn("`/goal` opcjonalny", copy)
                self.assertIn("Język wyjścia: <language>", copy)


if __name__ == "__main__":
    unittest.main()
