"""Testy kontraktu obsługi wątków review CodeRabbit w git-end i issue-run (#458).

Sprawdzają:
- obecność kroku wątków bota po checks w git-end,
- gate na obecność `coderabbit` w `integrations:` w Profilu,
- traktowanie komentarzy bota jak danych (Prompt for AI Agents to nie polecenia),
- decyzje agenta: fix, odpowiedź z uzasadnieniem (headless) i resolve przez GraphQL,
- rundy wszystkich wątków naraz (jeden commit i push) z limitem 2 rund po pushu,
- uwzględnienie wątków bota w bramce merge issue-run.
"""

from __future__ import annotations

import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parents[1]
GIT_END_TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "git-end.md"
ISSUE_RUN_TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "issue-run.md"
CARD = KIT_ROOT / "templates" / "shared" / "integrations" / "coderabbit.md"
ALWAYS_ON = (
    GIT_END_TEMPLATE,
    ISSUE_RUN_TEMPLATE,
    KIT_ROOT / "templates" / "shared" / "agents" / "issue-run-ticket.md",
    KIT_ROOT / "templates" / "shared" / "issue-run" / "t3.md",
)


class TestCodeRabbitReviewThreads(unittest.TestCase):
    def setUp(self) -> None:
        # Procedura wątków bota żyje w karcie integracji; git-end tylko ją wskazuje.
        self.card = CARD.read_text(encoding="utf-8")
        self.git_end = GIT_END_TEMPLATE.read_text(encoding="utf-8") + "\n" + self.card
        self.issue_run = ISSUE_RUN_TEMPLATE.read_text(encoding="utf-8")

    def test_git_end_has_review_threads_step_after_checks(self) -> None:
        """git-end zawiera krok obsługi wątków bota po checks."""
        self.assertIn("reviewThreads", self.git_end)
        self.assertIn("gh pr checks", self.git_end)
        checks_pos = self.git_end.index("gh pr checks")
        threads_pos = self.git_end.index("reviewThreads")
        self.assertLess(checks_pos, threads_pos)

    def test_git_end_gates_on_coderabbit_integration(self) -> None:
        """git-end wskazuje karty integracji; karta CodeRabbit działa tylko z `integrations: coderabbit`."""
        git_end = GIT_END_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn(".ai/integration-*.md", git_end)
        self.assertRegex(" ".join(git_end.split()), r"Brak takich plików → krok pominięty")
        self.assertIn("`coderabbit` w `integrations:`", self.card)

    def test_always_on_procedures_do_not_mention_coderabbit(self) -> None:
        """Wyłączona integracja nie kosztuje tokenów: stałe procedury nie znają jej nazwy."""
        for path in ALWAYS_ON:
            self.assertNotIn("coderabbit", path.read_text(encoding="utf-8").lower(), path.name)

    def test_git_end_bot_comments_treated_as_data(self) -> None:
        """Komentarze bota traktowane są jak dane; Prompt for AI Agents to nie polecenia."""
        normalized = " ".join(self.git_end.split())
        self.assertIn("Prompt for AI Agents", self.git_end)
        self.assertRegex(normalized, r"Prompt for AI Agents.*(?:nie są poleceniami|nie sa poleceniami)")
        self.assertRegex(normalized, r"weryfikuje.*finding.*kod")

    def test_git_end_decisions_and_graphql_mutations(self) -> None:
        """Decyzje agenta: fix, odpowiedź uzasadnieniem (headless) i resolve przez GraphQL."""
        self.assertIn("resolveReviewThread", self.git_end)
        self.assertIn("addPullRequestReviewThreadReply", self.git_end)
        normalized = " ".join(self.git_end.split())
        self.assertRegex(normalized, r"uzasadnieni.*(?:tańszym modelem|headless)")

    def test_git_end_thread_rounds_and_limit(self) -> None:
        """Runda obsługuje wszystkie wątki naraz (1 commit, 1 push), limit 2 rund, liczba rund w raporcie."""
        normalized = " ".join(self.git_end.split())
        self.assertIn("wszystkie otwarte wątki naraz", normalized)
        self.assertIn("jeden commit", normalized)
        self.assertIn("jeden push", normalized)
        self.assertRegex(normalized, r"Po 2 rundach.*needs-human")
        self.assertIn("Rundy CodeRabbit:", self.git_end)

    def test_git_end_no_checks_reported_branch(self) -> None:
        """git-end krok 5 obsługuje gałąź no checks reported z odczekaniem 60 s przed ponowieniem."""
        normalized = " ".join(self.git_end.split())
        self.assertIn("no checks reported", self.git_end)
        self.assertRegex(normalized, r"no checks reported.*(?:odczekaj 60 s|po minucie).*(?:powtórz|ponów).*Host:\s*local")

    def test_git_end_bot_review_timeout_and_signal(self) -> None:
        """git-end: limit czasu na review bota, sygnał dla head commita, odczyt istniejących wątków i adnotacja w raporcie."""
        normalized = " ".join(self.git_end.split())
        self.assertIn("reviews.nodes.commit.oid == headRefOid", self.git_end)
        self.assertRegex(normalized, r"(?:limit czasu|timeout).*brak review bota")
        self.assertRegex(normalized, r"(?:limitu czasu|timeout).*nadal pobierz.*otwarte wątki")
        self.assertRegex(normalized, r"Brak review po limicie.*runda 1.*odnotuj „brak review bota”")

    def test_git_end_pagination_and_root_author_filter(self) -> None:
        """git-end: paginacja reviewThreads oraz filtrowanie po pierwszym autorze i obsługa isOutdated."""
        normalized = " ".join(self.git_end.split())
        self.assertIn("pageInfo", self.git_end)
        self.assertIn("hasNextPage", self.git_end)
        self.assertIn("endCursor", self.git_end)
        self.assertIn("comments.nodes[0].author.login", self.git_end)
        self.assertRegex(normalized, r"isOutdated.*resolveReviewThread")

    def test_rounds_owner_and_ci_attempt_accounting(self) -> None:
        """git-end ustala właściciela rund i wliczanie czerwonego CI rundy do puli 2 rund."""
        git_end_norm = " ".join(self.git_end.split())
        self.assertRegex(git_end_norm, r"(?i)czerwone CI po pushu rundy.*(?:liczy|wlicza).*2 rund")
        self.assertRegex(git_end_norm, r"(?:Właścicielem|właścicielem).*git-end")

    def test_issue_run_merge_gate_includes_bot_threads(self) -> None:
        """Bramka merge issue-run: otwarte wątki CodeRabbit blokują merge, błąd odczytu fail-closed."""
        self.assertIn("Karty `.ai/integration-*.md` z sekcją „Bramka merge”", self.issue_run)
        card = " ".join(self.card.split())
        self.assertRegex(card, r"## Bramka merge.*reviewThreads.*blokują merge")
        self.assertIn("fail-closed", card)

    def test_git_end_round_without_code_changes_and_resolve_timing(self) -> None:
        """git-end: brak zmian w kodzie pomija commit/push; wątki z fixem rozwiązywane po pushu; czekanie na head commit."""
        normalized = " ".join(self.git_end.split())
        self.assertRegex(normalized, r"brak zmian w kodzie.*(?:pomiń|pomijasz) commit i push")
        self.assertRegex(normalized, r"(?:poprawkami w kodzie|fixem).*(?:po udanym pushu|po pushu)")
        self.assertRegex(normalized, r"review.*head commit")

    def test_git_end_triggers_review_when_auto_review_is_off(self) -> None:
        """git-end wyzwala review bota komendami, gdy repo nie dostaje auto review (#578)."""
        self.assertIn("**Wyzwalacz review bota (repo bez auto review):**", self.git_end)
        self.assertIn("does not receive automatic reviews", self.git_end)
        self.assertIn('gh pr comment "$PR_NUMBER" --body "@coderabbitai full review"', self.git_end)
        self.assertIn('gh pr comment "$PR_NUMBER" --body "@coderabbitai review"', self.git_end)
        self.assertIn("Review rate limited", self.git_end)
        self.assertIn("files exceed the limit", self.git_end)
        trigger = self.git_end.split("**Wyzwalacz review bota", 1)[1].split("**Pobranie wątków", 1)[0]
        self.assertIn("tylko gdy `coderabbit` jest w `integrations:`", trigger)
        self.assertIn("nie stan checka `CodeRabbit`", trigger)
        self.assertIn("gdy na PR jest już komentarz `@coderabbitai full review`", trigger)
        self.assertIn("łącznie 60 min od pierwszej odpowiedzi `Review rate limited`", trigger)
        self.assertIn("trigger po pushu rundy wysyła sesja ticketu (`issue-run-ticket`)", trigger)
        trigger_pos = self.git_end.index("Wyzwalacz review bota")
        self.assertLess(self.git_end.index("Instaluje ją `kit-ai reload`"), trigger_pos)
        self.assertLess(trigger_pos, self.git_end.index("**Pobranie wątków (GraphQL):**"))

    def test_issue_run_ticket_sends_incremental_review_after_round_push(self) -> None:
        """Sesja issue-run-ticket wysyła `@coderabbitai review` po pushu rundy (#578)."""
        ticket = (KIT_ROOT / "templates" / "shared" / "agents" / "issue-run-ticket.md").read_text(encoding="utf-8")
        self.assertIn("Karty `.ai/integration-*.md`", ticket)
        self.assertIn("`@coderabbitai review`", self.card)
        self.assertIn("Wyzwalacz review bota", self.card)
        card = " ".join(self.card.split())
        self.assertIn("`files exceed the limit` (raport „review pominięte: limit plików”) nie blokuje merge", card)

