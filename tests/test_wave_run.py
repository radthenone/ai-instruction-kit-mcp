"""Testy kontraktu lekkiego agenta wave-run dla nadzorowanych fal w T3 Code (#710).

Kryteria ukończenia:
- `templates/shared/agents/wave-run.md` poniżej 220 linii, z jasnym `Use when`
  w `description`, `model-tier: standard` i klasyfikacją `procedure`.
- Tryb domyślny: plan fal z `kit-ai issue waves` i potwierdzenie
  `[t] start / [a] anuluj`; flaga `--auto` startuje bez pytania.
- Domyślnie modele z `targets:` + `agents:` z Profilu; opcjonalne nadpisania
  `implementacja:`, `review:` i `<krok>: target ...` jak w `night-run`.
- Poza T3 Code komunikat o użyciu `night-run` albo pracy pojedynczej.
- Równoległe `delegate_task(isolation: "worktree")` per fala; kolejka merge
  wg karty `.ai/night-run-t3.md` §4/§4a/§5/§8 — bez wymagania zewnętrznego
  `merged` przed własnym merge wątku głównego.
"""

from __future__ import annotations

import unittest
from pathlib import Path

import sys
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

KIT_ROOT = Path(__file__).resolve().parents[1]
if str(KIT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(KIT_ROOT / "scripts"))
from command_prefix import resolve  # noqa: E402

TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "wave-run.md"


class TestWaveRunContract(unittest.TestCase):
    def setUp(self) -> None:
        if not TEMPLATE.is_file():
            self.skipTest(f"Brak pliku {TEMPLATE}")
        self.raw = TEMPLATE.read_text(encoding="utf-8")
        self.text = resolve(self.raw)

    def test_template_exists_and_is_lightweight(self) -> None:
        """Plik wave-run istnieje i ma poniżej 220 linii."""
        self.assertTrue(TEMPLATE.is_file(), f"Brak pliku {TEMPLATE}")
        self.assertLess(len(self.raw.splitlines()), 220)

    def test_frontmatter_standard_procedure_with_use_when(self) -> None:
        """Frontmatter: placeholder nazwy, tier standard, klasyfikacja procedure, jasne Use when."""
        self.assertIn("name: @KIT_NAME_PREFIX@wave-run", self.raw)
        self.assertIn("model-tier: standard", self.raw)
        self.assertIn("classification: procedure", self.raw)
        description = next(ln for ln in self.raw.splitlines() if ln.startswith("description:"))
        self.assertIn("Use when /wave-run", description.replace("@KIT_CMD_PREFIX@wave-run", "/wave-run"))

    def test_wave_plan_confirmation_and_auto_flag(self) -> None:
        """Plan fal z `kit-ai issue waves`, potwierdzenie [t]/[a] i --auto bez pytania — potwierdzenie przed delegacją."""
        self.assertIn("kit-ai issue waves", self.text)
        self.assertIn("[t] start / [a] anuluj", self.text)
        self.assertIn("--auto", self.text)
        self.assertIn("bez pytania i bez oczekiwania", self.text)
        step1 = self.text.index("## Krok 1")
        self.assertLess(self.text.index("[t] start / [a] anuluj"), self.text.index("delegate_task(", step1))

    def test_model_overrides_share_night_run_syntax(self) -> None:
        """Domyślnie targets:/agents: z Profilu; nadpisania implementacja:/review:/<krok>: target ... z pierwszeństwem przed tierem."""
        for token in (
            "targets.<host>.<tier>",
            "agents:",
            "implementacja: <wykonawca> <model>",
            "review: <wykonawca> <model>",
            "<krok|skill>: target <klient>.<tier>",
            "pierwszeństwo przed tierem",
            "orchestrator_capabilities",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.text)

    def test_outside_t3_message_points_to_night_run_or_single_work(self) -> None:
        """Bramka T3 po `T3CODE_THREAD_ID` i karcie; poza T3 komunikat o night-run albo pracy pojedynczej, bez delegacji."""
        self.assertIn("T3CODE_THREAD_ID", self.text)
        self.assertIn(".ai/night-run-t3.md", self.text)
        self.assertIn("Poza T3 Code", self.text)
        self.assertIn("użyj `/night-run` albo pracy pojedynczej", self.text)
        self.assertIn("Nic wtedy nie delegujesz", self.text)
        self.assertIn("jest traktowany tak samo jak brak T3", self.text)
        self.assertIn("Brak pliku `.ai/night-run-t3.md`", self.text)

    def test_parallel_worktree_wave_and_supervised_questions(self) -> None:
        """Fala równoległa worktree wg karty §8; niejasności dopytuje w wątku, dziecko nie woła watch/merge."""
        self.assertIn('`delegate_task(isolation: "worktree", mode: "async")`', self.text)
        self.assertIn("§8 pkt 1", self.text)
        self.assertIn("dopytaj użytkownika w tym wątku", self.text)
        self.assertIn("dziecko **nie** woła `watch_pull_request` ani `gh pr merge`", self.text)
        self.assertIn("night-run-ticket", self.text)

    def test_child_receives_ctx_and_previous_wave_handoffs(self) -> None:
        """Dziecko dostaje `<CTX>` z `kit-ai night-ctx` przed falą oraz handoffy blokujących z poprzednich fal (po merge), nie z tej fali."""
        step1 = self.text.split("## Krok 1", 1)[1].split("## Krok 2", 1)[0]
        for token in (
            "<CTX>",
            "kit-ai night-ctx",
            "$HOME/.cache/wave-run-<repo>-<data>/context.md",
            "$CTX_DIR/handoff-<B>.md",
            "handoffy blokujących z poprzednich fal (tylko po ich merge",
            "zapisywane po merge blokujących",
            "utworzonego przed falą",
        ):
            with self.subTest(token=token):
                self.assertIn(token, step1)
        self.assertNotIn("handoffy blokujących z tej fali", self.text)
        self.assertLess(step1.index("kit-ai night-ctx"), step1.index("delegate_task("))

    def test_next_wave_gate_terminal_vs_live_pr(self) -> None:
        """Bramka fali N+1: terminalne `MERGED`/`needs-human` (po unwatch) zwalniają kolejkę; zakaz przy żywym PR dotyczy kolejki oczekującej; dependent od needs-human = skipped."""
        step3 = self.text.split("## Krok 3", 1)[1]
        for token in (
            "PR-terminalne",
            "`MERGED`",
            "`needs-human`",
            "otwarty bez merge, po `unwatch_pull_request`",
            "zwalniają wyłącznie",
            "wyłącznie PR w kolejce oczekujących na checks/merge",
            "w tym od `needs-human`",
            "skipped: blocked",
        ):
            with self.subTest(token=token):
                self.assertIn(token, step3)

    def test_merge_queue_uses_card_sections_without_external_merged(self) -> None:
        """Kolejka merge wg §4/§4a/§5/§8: watch bieżącego PR, merge wątku głównego po zielonych checks, potem unwatch; bez oczekiwania na zewnętrzne merged."""
        queue = self.text.split("## Krok 2", 1)[1]
        for token in (
            "link_pull_request",
            "watch_pull_request",
            "gh pr merge --merge",
            "pull_request_merge",
            "unwatch_pull_request",
            "§4",
            "§4a",
            "§5",
            "§8 pkt 3",
        ):
            with self.subTest(token=token):
                self.assertIn(token, queue)
        self.assertIn("Nie wymagaj zewnętrznego stanu `merged` przed własnym merge", queue)
        self.assertNotIn('until: "merged"', self.text)
        self.assertNotIn("watch_pull_request(until", self.text)
        self.assertLess(queue.index("watch_pull_request"), queue.index("gh pr merge"))
        self.assertLess(queue.index("gh pr merge"), queue.index("unwatch_pull_request"))

    def test_default_review_chain_fallback_and_ocr_preflight_in_step2(self) -> None:
        """#720: brak skilli review w argumentach -> domyślny łańcuch z karty §1a spójny z night-run; przy starcie z nim na plikach wykonywalnych weryfikacja /open-code-review-delegate i command -v ocr, fallback jak w night-run w trybie nadzorowanym."""
        step2 = self.text.split("## Krok 2", 1)[1].split("## Krok 3", 1)[0]
        flat = " ".join(step2.split())
        for token in (
            "braku skilli review w argumentach",
            "domyślny łańcuch review z karty §1a",
            "spójny z `/night-run`",
            "Przed uruchomieniem domyślnego łańcucha review na diffie dotykającym plików wykonywalnych (`*.py`, `*.mjs`, `*.js`, `*.ts`, `*.sh`)",
            "obecność `/open-code-review-delegate`",
            "`command -v ocr`",
            "fallback jak w `night-run` (review niezaliczone → `needs-human`)",
            "nadzorowanego trybu `wave-run`",
            "dopytaj użytkownika w tym wątku",
        ):
            with self.subTest(token=token):
                self.assertIn(token, flat)

    def test_no_heavy_night_run_overhead_and_final_table(self) -> None:
        """Lekki tryb: bez watchdog.sh/CronCreate/headless/Clean Slate; następna fala po kolejce; zwięzła tabela końcowa."""
        self.assertIn("nie używasz `watchdog.sh`, `CronCreate`", self.text)
        self.assertIn("/headless", self.text)
        self.assertIn("Clean Slate", self.text)
        self.assertIn("nigdy nie przekazujesz `clean-slate: on`", self.text)
        self.assertIn("skipped: blocked", self.text)
        self.assertIn("| # | PR | Wynik | Uwagi |", self.text)


if __name__ == "__main__":
    unittest.main()
