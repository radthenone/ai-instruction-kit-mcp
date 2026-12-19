"""Testy kontraktu karty transportu T3 Code dla night-run (#474).

Kryteria ukończenia:
- Karta templates/shared/night-run/t3.md instalowana jako .ai/night-run-t3.md.
- Jedno zdanie bramki w templates/shared/agents/night-run.md: sesja ma delegate_task
  i plik karty istnieje -> karta zastępuje transport, nie kroki procedury.
- Treść karty w t3.md:
  * sesja ticketu: delegate_task z isolation: worktree, mode: async, clientRequestId
    złożonym z nazwy katalogu CTX i numeru ticketu; task wskazuje procedurę
    night-run-ticket, podaje parametry zlecenia i wprost zezwala na dalszą delegację;
  * wykonawca implementacji: delegate_task z sesji ticketu, isolation: shared, mode: async;
  * taskId zapisany w ## Stan; po przerwaniu sesji wznowienie przez task_status,
    a ponowienie z tym samym clientRequestId nie tworzy drugiego dziecka;
  * watchdog i cron pominięte;
  * po MERGED orkiestrator woła link_pull_request, node .ai/worktree.mjs remove <katalog>
    i git branch -d na branchu nadanym przez T3; odmowa -d -> wpis w raporcie, bez -D;
  * raport: czas z wątków, tokeny delegatów „n/d”, model „niepotwierdzony”,
    gdy executedModel jest null.
- Testy instalacji i usuwania przez bootstrap.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import sys
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from _shell import resolve_bash  # noqa: E402
from guides.bootstrap import run_bootstrap  # noqa: E402

KIT_ROOT = Path(__file__).resolve().parents[1]
if str(KIT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(KIT_ROOT / "scripts"))
from command_prefix import resolve  # noqa: E402

CARD_TEMPLATE = KIT_ROOT / "templates" / "shared" / "night-run" / "t3.md"
AGENT_TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "night-run.md"
TICKET_TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "night-run-ticket.md"
GIT_END_TEMPLATE = KIT_ROOT / "templates" / "shared" / "agents" / "git-end.md"


class TestNightRunT3CardContract(unittest.TestCase):
    def setUp(self) -> None:
        self.agent_text = resolve(AGENT_TEMPLATE.read_text(encoding="utf-8"))
        if CARD_TEMPLATE.is_file():
            self.card_text = resolve(CARD_TEMPLATE.read_text(encoding="utf-8"))
        else:
            self.card_text = ""
        self.ticket_text = resolve(TICKET_TEMPLATE.read_text(encoding="utf-8"))
        self.git_end_text = resolve(GIT_END_TEMPLATE.read_text(encoding="utf-8"))

    def test_card_template_file_exists(self) -> None:
        self.assertTrue(CARD_TEMPLATE.is_file(), f"Brak pliku {CARD_TEMPLATE}")
        self.assertGreater(len(self.card_text.strip()), 0)

    def test_gate_in_night_run_agent(self) -> None:
        """Jedno zdanie bramki w night-run.md."""
        self.assertIn(".ai/night-run-t3.md", self.agent_text)
        self.assertIn("karta zastępuje transport, nie kroki procedury", self.agent_text)
        self.assertIn("T3CODE_THREAD_ID", self.agent_text)
        self.assertIn("nie po liście narzędzi `t3_*` ani po `T3_ACP_MCP_NODE`", self.agent_text)

    def test_t3_tool_invocation_rule_and_acp_fallback(self) -> None:
        """Reguła wywołań narzędzi T3 Code: natywne -> acp-mcp-call -> needs-human oraz wymagane identyfikatory."""
        for token in (
            "acp-mcp-call",
            "T3_ACP_MCP_NODE",
            "T3_ACP_MCP_ENTRYPOINT",
            "needs-human",
            "schedule_task",
        ):
            self.assertIn(token, self.card_text)

        idx_native = self.card_text.index("**Narzędzie natywne:**")
        idx_fallback = self.card_text.index("**Fallback `acp-mcp-call`")
        idx_fail_closed = self.card_text.index("**Fail-closed (`needs-human`):**")
        self.assertLess(idx_native, idx_fallback)
        self.assertLess(idx_fallback, idx_fail_closed)

    def test_watch_pull_request_fallback_rule_in_card(self) -> None:
        """Karta zabrania raportowania watch_pull_request niedostępne bez próby acp-mcp-call."""
        self.assertIn("watch_pull_request", self.card_text)
        self.assertIn("acp-mcp-call", self.card_text)
        self.assertTrue(
            "zakaz raportowania" in self.card_text.lower()
            or "bez próby" in self.card_text.lower()
        )
        self.assertIn("watch_pull_request niedostępne", self.card_text)

    def test_ticket_agent_t3_path_delegates_checks_to_main_thread(self) -> None:
        """W T3 Code subagent ticketu linkuje PR, nie woła watch_pull_request ani gh pr checks --watch i oddaje hand-back."""
        self.assertIn("link_pull_request", self.ticket_text)
        self.assertIn("checks: przejęte przez wątek główny T3", self.ticket_text)
        self.assertIn("watch_pull_request", self.ticket_text)
        self.assertTrue(
            "nie woła `watch_pull_request`" in self.ticket_text
            or "nie woła watch_pull_request" in self.ticket_text
        )

    def test_git_end_t3_path_omits_watch_and_delegates_checks(self) -> None:
        """W T3 Code git-end po link_pull_request nie uruchamia gh pr checks --watch i przekazuje checks do wątku głównego."""
        self.assertIn("link_pull_request", self.git_end_text)
        self.assertIn("checks: przejęte przez wątek główny T3", self.git_end_text)
        self.assertIn("watch_pull_request", self.git_end_text)

    def test_git_end_prompt_t3_path(self) -> None:
        """Test synchronizacji: wygenerowany .github/prompts/git-end.prompt.md zawiera ścieżkę T3 Code."""
        prompt_path = KIT_ROOT / ".github" / "prompts" / "git-end.prompt.md"
        self.assertTrue(prompt_path.is_file(), f"Brak pliku {prompt_path}")
        text = prompt_path.read_text(encoding="utf-8")
        self.assertIn("link_pull_request", text)
        self.assertIn("checks: przejęte przez wątek główny T3", text)

    def test_t3_environment_detection_in_child_paths(self) -> None:
        """Wykrycie T3 jest środowiskowe: w T3 dziecko kończy po PR; bez znacznika i bez ścieżki (b)."""
        self.assertIn("karta T3 w użyciu", self.git_end_text)
        self.assertIn("T3CODE_THREAD_ID", self.git_end_text)
        self.assertNotIn("transport: t3", self.git_end_text)
        self.assertNotIn("transport: t3", self.ticket_text)
        self.assertNotIn("(b) samodzielnie", self.git_end_text)

    def test_git_end_negative_watch_and_standard_path_outside_t3(self) -> None:
        """Git-end: w T3 nie woła watch_pull_request; poza T3 zostaje gh pr checks <PR> --watch."""
        self.assertIn("Nie wołasz `watch_pull_request`", self.git_end_text)
        self.assertIn("gh pr checks <PR> --watch", self.git_end_text)

    def test_t3_condition_shared_by_gate_ticket_and_git_end(self) -> None:
        """Jeden warunek karty T3: zmienna T3CODE_THREAD_ID i plik karty w bramce night-run, sesji ticketu i git-end."""
        self.assertIn("T3CODE_THREAD_ID", self.agent_text)
        self.assertIn("T3CODE_THREAD_ID", self.git_end_text)
        self.assertIn(".ai/night-run-t3.md", self.agent_text)
        self.assertIn(".ai/night-run-t3.md", self.git_end_text)
        self.assertIn("karta T3 w użyciu", self.ticket_text)
        self.assertIn("niezależnie od providera", self.git_end_text)
        self.assertIn("niezależnie od providera", self.ticket_text)
        self.assertIn("niezależnie od providera", self.card_text)

    def test_git_end_names_t3_tools_explicitly(self) -> None:
        """L-3: git-end wypisuje nazwy narzędzi T3 wprost."""
        for tool in (
            "delegate_task",
            "watch_pull_request",
            "link_pull_request",
            "unwatch_pull_request",
            "write_pull_request_guides",
            "t3_pending_request",
            "t3_thread_organize",
            "task_status",
        ):
            self.assertIn(tool, self.git_end_text)

    def test_red_ci_and_missing_checks_rules_in_t3_paths(self) -> None:
        """M-B: czerwone CI wraca jako runda naprawcza z puli 6; brak checks przy Host: vps → needs-human bez merge."""
        for text in (self.card_text, self.ticket_text, self.git_end_text):
            self.assertIn("runda naprawcza", text)
            self.assertIn("Host: vps", text)
            self.assertIn("needs-human, bez merge", text)

    def test_spec_rows_come_from_ticket_handback_in_card(self) -> None:
        """L-1: wiersze Spec z hand-backu ticketu, nie z review orkiestratora."""
        self.assertIn("wiersze Spec z hand-backu ticketu", self.card_text)
        self.assertIn("nie z review orkiestratora", self.card_text)

    def test_coderabbit_triggers_only_with_integration(self) -> None:
        """Q2/L-2: triggery CodeRabbit tylko przy integrations: coderabbit."""
        self.assertIn("tylko przy `integrations: coderabbit`", self.card_text)
        self.assertIn("tylko przy `integrations: coderabbit`", self.git_end_text)

    def test_pool_five_and_ceiling_eleven_and_twelve(self) -> None:
        """Q2: pula przed pushem 5 rund, sufit 11 (5 + 6), 12 z clean-slate."""
        self.assertIn("Przed pushem: 5 rund", self.ticket_text)
        self.assertIn("domyślnie 11 delegacji na ticket (5 + 6)", self.ticket_text)
        self.assertIn("12 delegacji na ticket (5 + 6 + 1 Clean Slate)", self.ticket_text)
        self.assertIn("sufit wynosi 11 delegacji na ticket (5 + 6)", self.card_text)

    def test_merge_and_final_report_by_main_thread_in_card(self) -> None:
        """Karta: wątek główny po zielonym CI robi Sprawdzenie przed merge, merge i Final report."""
        self.assertIn("## 4a.", self.card_text)
        self.assertIn("Sprawdzenie przed merge", self.card_text)
        self.assertIn("pull_request_merge", self.card_text)
        self.assertIn("## Final report (night-run)", self.card_text)

    def test_ticket_session_delegation_in_card(self) -> None:
        """Sesja ticketu: delegate_task, worktree, async, clientRequestId, task."""
        self.assertIn("delegate_task", self.card_text)
        self.assertIn("isolation: worktree", self.card_text)
        self.assertIn("mode: async", self.card_text)
        self.assertIn("clientRequestId", self.card_text)
        # clientRequestId złożony z nazwy katalogu CTX i numeru ticketu
        self.assertIn("CTX", self.card_text)
        self.assertIn("ticket", self.card_text)
        # task wskazuje procedurę night-run-ticket, parametry zlecenia, zezwala na dalszą delegację
        self.assertIn("night-run-ticket", self.card_text)
        self.assertIn("parametry zlecenia", self.card_text)
        self.assertTrue(
            "zezwala na dalszą delegację" in self.card_text
            or "zezwolenie na dalszą delegację" in self.card_text
        )

    def test_implementation_executor_delegation_in_card(self) -> None:
        """Wykonawca implementacji: delegate_task z sesji ticketu, isolation: shared, mode: async."""
        self.assertIn("isolation: shared", self.card_text)
        # wykonawca z sesji ticketu
        self.assertTrue(
            "sesji ticketu" in self.card_text
            or "sesja ticketu" in self.card_text
        )

    def test_state_and_resumption_in_card(self) -> None:
        """taskId w ## Stan; wznowienie przez task_status, ponowienie z tym samym clientRequestId."""
        self.assertIn("taskId", self.card_text)
        self.assertIn("## Stan", self.card_text)
        self.assertIn("task_status", self.card_text)
        # Wznowienie archiwizuje wątek, więc childThreadId musi przetrwać w ## Stan.
        self.assertIn(
            "`ticket: #<N> taskId: <taskId> childThreadId: <childThreadId>`",
            self.card_text,
        )
        # Clean Slate zapisuje nowe oba identyfikatory, inaczej archiwizacja trafi w stary wątek.
        self.assertIn("zapisuje nowy `taskId` i nowy `childThreadId` w `## Stan` w miejsce starych", self.card_text)
        self.assertTrue(
            "nie tworzy drugiego dziecka" in self.card_text
            or "nie tworzy nowego dziecka" in self.card_text
        )

    def test_watchdog_and_cron_skipped_in_card(self) -> None:
        """Watchdog i cron pominięte."""
        self.assertTrue(
            "watchdog i cron pominięte" in self.card_text.lower()
            or "watchdog i cron: pominięte" in self.card_text.lower()
            or "pominięcie watchdoga i crona" in self.card_text.lower()
        )

    def test_merged_cleanup_in_card(self) -> None:
        """Po MERGED: link_pull_request, worktree.mjs remove, git branch -d bez -D."""
        self.assertIn("link_pull_request", self.card_text)
        self.assertIn(".ai/worktree.mjs remove", self.card_text)
        self.assertIn("git branch -d", self.card_text)
        self.assertTrue(
            "odmowa -d" in self.card_text.lower()
            or "odmowa `-d`" in self.card_text.lower()
        )
        self.assertTrue(
            "bez -D" in self.card_text
            or "bez `-D`" in self.card_text
        )

    def test_pr_guide_written_after_pr_creation(self) -> None:
        """Po utworzeniu PR orkiestrator woła write_pull_request_guides (#503)."""
        self.assertIn(
            'write_pull_request_guides(pullRequests: [{url: "<URL PR>"}])',
            self.card_text,
        )
        pr_create = self.card_text.index("gh pr create")
        merged = self.card_text.index("sprzątanie po MERGED")
        guide = self.card_text.index("write_pull_request_guides")
        self.assertLess(pr_create, guide)
        self.assertLess(guide, merged)
        guide_line = next(
            line
            for line in self.card_text.splitlines()
            if "write_pull_request_guides" in line
        )
        self.assertIn("po otrzymaniu hand-backu z URL PR", guide_line)

    def test_thread_archived_after_merged_cleanup(self) -> None:
        """Po MERGED, worktree i branchu: t3_thread_organize archive (#503)."""
        call = "t3_thread_organize(action: 'archive', threadId: childThreadId)"
        self.assertIn(call, self.card_text)
        merged = self.card_text.index("sprzątanie po MERGED")
        remove = self.card_text.index(".ai/worktree.mjs remove", merged)
        branch = self.card_text.index("git branch -d", merged)
        archive = self.card_text.index(call)
        self.assertLess(remove, archive)
        self.assertLess(branch, archive)
        # Krok 2 ma regułę dla worktree usuniętego wcześniej.
        step2 = self.card_text[remove:branch]
        self.assertIn("Ścieżka nie istnieje", step2)
        # Po „Ścieżka nie istnieje” sprawdzana jest rejestracja worktree.
        self.assertIn("git worktree list", step2)
        self.assertIn("git worktree prune", step2)
        self.assertLess(step2.index("Ścieżka nie istnieje"), step2.index("git worktree prune"))
        # prune tylko przy jedynym wpisie prunable: nie czyści rejestracji cudzych worktree.
        self.assertIn("jedynym wpisem oznaczonym `prunable` jest wpis ticketu", step2)
        self.assertIn("wpis ticketu wskazuje istniejący katalog", step2)
        self.assertIn("gdy wpisu ticketu nie ma w `git worktree list`", step2)

    def test_branch_naming_contract_in_card(self) -> None:
        """#498: title zadania i branch w konwencji <typ>/<N>-<slug>, rename przy rozbieżności."""
        self.assertIn('title: "<typ>/<N>-<slug>"', self.card_text)
        self.assertIn("git branch --show-current", self.card_text)
        self.assertIn("git branch -m <typ>/<N>-<slug>", self.card_text)
        self.assertIn("przed pierwszym commitem i push", self.card_text)
        self.assertIn("git switch -c <typ>/<N>-<slug>", self.card_text)

    def test_branch_base_checked_before_rename(self) -> None:
        """PR #505: przed rename/ponownym użyciem brancha T3 sprawdzana jest baza; brak → needs-human."""
        from command_prefix import resolve
        ticket_text = resolve(TICKET_TEMPLATE.read_text(encoding="utf-8"))
        for text in (self.card_text, ticket_text):
            self.assertIn("git fetch origin", text)
            self.assertIn("git merge-base --is-ancestor origin/<BASE> HEAD", text)
            self.assertIn("baza się nie zgadza → needs-human", text)
        # Sesja ticketu sprawdza bazę sama; orkiestrator ma osobny akapit przed delegate_task (#630).
        child = self.card_text[self.card_text.index("Sesja ticketu zaraz po starcie") :]
        self.assertIn("git fetch origin", child)
        self.assertIn("git merge-base --is-ancestor origin/<BASE> HEAD", child)

    def test_clean_worktree_fast_forwarded_before_base_check(self) -> None:
        """PR #505: czyste worktree za origin/<BASE> idzie fast-forward; rozbieżna historia → needs-human."""
        ticket_text = TICKET_TEMPLATE.read_text(encoding="utf-8")
        # Orkiestrator sprawdza bazę przed pierwszym delegate_task (#630); porządek liczymy od sesji ticketu.
        card_child = self.card_text[self.card_text.index("Sesja ticketu zaraz po starcie") :]
        for text in (card_child, ticket_text):
            ff = text.index("git merge --ff-only origin/<BASE>")
            self.assertLess(text.index("git merge-base --is-ancestor HEAD origin/<BASE>"), ff)
            self.assertLess(text.index("git status --porcelain"), ff)
            self.assertLess(ff, text.index("git merge-base --is-ancestor origin/<BASE> HEAD"))
            self.assertIn("rozbieżna historia albo brudne worktree", text)

    def test_escalation_card_links_t3_thread(self) -> None:
        """Karta eskalacji needs-human zawiera link do wątku T3 Code (#501)."""
        self.assertIn("Karta eskalacji", self.card_text)
        self.assertIn("Wątek T3:", self.card_text)
        self.assertIn("pola `link` z wyniku `delegate_task`", self.card_text)

    def test_merged_cleanup_deletes_convention_branch(self) -> None:
        """#498: po MERGED orkiestrator usuwa lokalny branch <typ>/<N>-<slug>."""
        self.assertIn("git branch -d <typ>/<N>-<slug>", self.card_text)

    def test_ticket_agent_verifies_branch_in_t3(self) -> None:
        """#498: krok 1 night-run-ticket weryfikuje nazwę brancha w T3 Code."""
        ticket_text = TICKET_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("W T3 Code (worktree z `delegate_task`", ticket_text)
        self.assertIn("git branch -m <typ>/<N>-<slug>", ticket_text)
        self.assertIn("nigdy `-M`", ticket_text)

    def test_task_carries_exact_branch_name(self) -> None:
        """PR #505: task podaje nazwę brancha równą title; sesja jej nie wyprowadza."""
        self.assertIn("nazwa brancha `<typ>/<N>-<slug>` (ta sama wartość co `title`", self.card_text)
        ticket_text = TICKET_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("nazwę brancha z `task` bez zmian", ticket_text)

    def test_git_start_reuses_active_issue_branch(self) -> None:
        """PR #505: /git-start nie tworzy nowego brancha, gdy aktywny to już <typ>/<N>-… issue."""
        git_start = (KIT_ROOT / "templates" / "shared" / "agents" / "git-start.md").read_text(encoding="utf-8")
        self.assertIn("Aktywny branch issue", git_start)
        self.assertIn("bez `startedFrom`", git_start)
        self.assertIn("`/git-start` użyje aktywnego brancha", self.card_text)
        ticket_text = self.ticket_text
        self.assertIn("przed `/git-start #<N>`", ticket_text)

    def test_pr_labels_and_clean_title_in_card(self) -> None:
        """#499: karta odnotowuje przekazanie etykiet issue do PR i tytuł bez (night-run)."""
        self.assertIn("--label", self.card_text)
        self.assertIn("etykiety procesowe", self.card_text)
        self.assertIn("wszystkie etykiety issue", self.card_text)
        self.assertNotIn("sekcji „Etykiety” w `git-end`", self.card_text)
        self.assertIn("bez prefiksu `(night-run)`", self.card_text)

    def test_pending_requests_auto_approve_only_own_worktree_trust(self) -> None:
        """#504: auto-zatwierdzenie tylko zaufania do worktree tej nocy; inne dialogi → needs-human."""
        self.assertIn("t3_pending_request(action: 'list')", self.card_text)
        self.assertIn("wyłącznie pytanie o zaufanie do worktree utworzonego przez tę noc", self.card_text)
        self.assertIn("pod katalogiem worktree T3 tego uruchomienia", self.card_text)
        self.assertIn(
            "Każdy inny oczekujący dialog (także uprawnienia narzędzi) nie jest zatwierdzany automatycznie",
            self.card_text,
        )
        self.assertIn("ticket → needs-human z opisem dialogu w raporcie", self.card_text)
        self.assertIn("po każdym `delegate_task` i przy każdym wybudzeniu", self.card_text)
        self.assertIn("brak pewności dopasowania → needs-human", self.card_text)

    def test_provider_rotation_only_with_fallback_parameter(self) -> None:
        """#504: rotacja providera przy limicie tylko z parametrem zapas; bez niego needs-human."""
        self.assertIn("bez cichej zmiany providera", self.card_text)
        self.assertIn("`zapas: <wykonawca> <model>`", self.card_text)
        self.assertIn("`antigravity` ↔ `claudeAgent`", self.card_text)
        self.assertIn("tylko na podstawie parametru", self.card_text)
        self.assertIn("Bez parametru `zapas` limit → needs-human", self.card_text)
        self.assertIn("`clientRequestId` o sufiksie `-zapas`", self.card_text)
        self.assertIn("nowy `taskId` sesji zastępuje stary w `## Stan`", self.card_text)
        self.assertIn(
            "Ponowienie po limicie wykonawcy wykonuje sesja ticketu na zapasie; "
            "wpis `## Stan` pozostaje bez zmian",
            self.card_text,
        )
        self.assertIn("Pola `night-run.clean-slate` z Profilu mają pierwszeństwo przed zapasem", self.card_text)
        self.assertIn("albo bez modelu → needs-human", self.card_text)
        # PR #511 (CodeRabbit): użyty zapas trafia do `## Stan`, Clean Slate bierze z niego brakujące pola
        self.assertIn("zapisuje w `## Stan` użytego wykonawcę i model (`zapas: <wykonawca> <model>`)", self.card_text)
        section = self.card_text.split("## 7.", 1)[1]
        self.assertIn("brak pola = wartość z wpisu `zapas: <wykonawca> <model>` w `## Stan`", section)
        self.assertIn("pola podane w Profilu mają pierwszeństwo", section)

    def test_zapas_rule_compares_provider_and_model_pair(self) -> None:
        """#729: zapas odrzucany tylko przy tej samej parze providerInstanceId + model, nie przy samym providerze."""
        self.assertIn("parą `providerInstanceId` + `model`", self.card_text)
        self.assertNotIn("`zapas` z tym samym providerem", self.card_text)

    def test_clean_slate_does_not_inherit_model_across_providers(self) -> None:
        """PR #511 (CodeRabbit): nadpisany provider bez modelu nie dziedziczy modelu innego providera."""
        section = self.card_text.split("## 7.", 1)[1]
        self.assertIn("nie dziedziczy modelu z innego providera", section)
        self.assertIn("model z konfiguracji wybranego providera (`orchestrator_capabilities`)", section)
        self.assertIn("pomija `target.model` (sekcja 2)", section)
        self.assertIn("Profil nie nadpisuje providera: po rotacji provider zapasu zostaje (a model zapasu zostaje tylko wtedy, gdy profil nie podaje `model`); bez rotacji provider i model pozostają jak w sekcji 1", section)

    def test_no_pause_or_polling_when_both_providers_exhausted(self) -> None:
        """#504: wyczerpanie obu providerów → needs-human, bez pauzy i odpytywania o reset."""
        self.assertIn("wyczerpanie obu providerów) → needs-human", self.card_text)
        self.assertIn(
            "bez pauzy, `sleep`, `ScheduleWakeup` ani odpytywania o reset limitu", self.card_text
        )
        self.assertIn("wznowienie robi człowiek", self.card_text)
    def test_model_target_matrix_in_card(self) -> None:
        """#500: sekcja 2 mapuje `<wykonawca> <model>` na obiekt target T3 Code."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertIn("target", section)
        for key in ("providerInstanceId", "model", "options"):
            self.assertIn(key, section)
        for executor, provider in (
            ("claude", "claudeAgent"),
            ("codex", "codex"),
            ("antigravity", "antigravity"),
        ):
            self.assertIn(f"| `{executor}` | `{provider}` |", section)
        # #718: opencode domyślnie opencode2 (priorytet), opencode jako zapas.
        self.assertIn("| `opencode` | `opencode2` (priorytet), `opencode`", section)
        self.assertIn("thought_level", section)
        self.assertIn("reasoningEffort", section)
        self.assertIn("effort", section)
        self.assertIn("review", section)
        example = next(line for line in section.splitlines() if line.startswith("Przykład: `review:"))
        self.assertNotIn("options", example)
        self.assertIn("targets.<wykonawca>.<tier>", section)
        self.assertNotIn("t3.targets", self.card_text)
        self.assertIn("targets.<klient sesji ticketu>.takeover", self.card_text)
        self.assertIn(".ai/project.profile.yaml", section)

    def test_profile_target_and_options_rules_do_not_conflict(self) -> None:
        """CodeRabbit: options z profilu i z parametru nocy opisane jedną zasadą, bez sprzeczności."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertNotIn("options tylko gdy parametr nocy je podaje", section)
        self.assertNotIn("a parametr zlecenia nie podaje konkretnego modelu lub opcji", section)
        example = next(line for line in section.splitlines() if line.startswith("Przykład: `review:"))
        self.assertIn("bez wpisu w profilu", example)
        self.assertIn("options: z wpisu profilu albo z parametru nocy", section)
        self.assertIn("pole podane jawnie w parametrze nocy nadpisuje wpis", section)

    def test_antigravity_effort_option_id_is_thought_level(self) -> None:
        """CodeRabbit: jeden identyfikator opcji wysiłku Antigravity w całej karcie."""
        self.assertNotIn("thinking_level", self.card_text)
        self.assertIn('`id: "thought_level"` (Antigravity)', self.card_text)

    def test_default_instance_rule_covers_profile_entries(self) -> None:
        """CodeRabbit: reguła domyślnej instancji obejmuje też providerInstanceId z wpisu profilu."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertIn("`providerInstanceId` z wpisu profilu, a bez wpisu z tabeli", section)

    def test_disabled_default_provider_instance_is_needs_human(self) -> None:
        """#500/#718: dla pozostałych providerów wyłączona instancja → needs-human, bez zamiany na inną instancję."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertIn("dla pozostałych wykonawców (`claudeAgent`, `codex`, `antigravity`) fail-closed bez zmian", section)
        self.assertIn("ta instancja jest wyłączona albo jej nie ma → needs-human", section)
        self.assertIn("nie wybieraj innej instancji tego samego `driverKind`", section)
        self.assertNotIn("użyj jej i wpisz wybraną instancję do raportu", section)

    def test_opencode2_has_priority_over_opencode_in_card(self) -> None:
        """#718: opencode2 i opencode to jeden wykonawca opencode, opencode2 ma priorytet."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertIn("instancje `opencode2` i `opencode` są jednym wykonawcą `opencode`", section)
        self.assertIn("najpierw sprawdzasz `opencode2`", section)
        self.assertLess(
            section.index("najpierw sprawdzasz `opencode2`"),
            section.index("a gdy ona jest wyłączona lub jej nie ma — `opencode`"),
        )
        self.assertIn("używasz pierwszej dostępnej instancji z tej pary (aktywna instancja)", section)

    def test_opencode_interchangeable_from_invocation_and_profile(self) -> None:
        """#718: para opencode2/opencode działa z parametrów wywołania, targets.opencode.* i bez wpisu."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertIn("niezależnie od parametrów wywołania", section)
        self.assertIn("wpisu `targets.opencode.*`", section)
        self.assertIn('`providerInstanceId: "opencode"`', section)
        self.assertIn('`providerInstanceId: "opencode2"`', section)
        self.assertIn("albo brak wpisu", section)

    def test_opencode_needs_human_only_when_both_instances_unavailable(self) -> None:
        """#718: needs-human dla opencode dopiero gdy obie instancje niedostępne albo model poza aktywną."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertIn("`needs-human` / blokada startu dopiero, gdy obie instancje `opencode2` i `opencode` są wyłączone albo nieobecne", section)
        self.assertIn("wybrany model nie jest dostępny na aktywnej instancji", section)

    def test_reactive_pr_watch_in_card(self) -> None:
        """#500: nasłuch PR przez link/watch/unwatch_pull_request zamiast pętli gh pr checks --watch."""
        for tool in ("link_pull_request", "watch_pull_request", "unwatch_pull_request"):
            self.assertIn(tool, self.card_text)
        self.assertIn("zamiast pętli `gh pr checks --watch`", self.card_text)

    def test_coderabbit_graphql_threads_in_card(self) -> None:
        """#500: sekcja 5 ma zapytanie reviewThreads, mutację resolveReviewThread i treść review dla head."""
        section = self.card_text.split("## 5.", 1)[1].split("## 6.", 1)[0]
        self.assertIn("reviewThreads", section)
        self.assertIn("resolveReviewThread(input:{threadId:$id})", section)
        self.assertIn("CodeRabbit", section)
        # PR #507: treść review CodeRabbit dla bieżącego head commita (uwagi poza diffem)
        # PR #507 (CodeRabbit): wszystkie strony review, wybór ostatniego wpisu ze wszystkich stron
        self.assertIn("gh api --paginate --slurp repos/<owner>/<repo>/pulls/<N>/reviews", section)
        self.assertIn(
            'flatten | map(select(.user.login == "coderabbitai[bot]" and .commit_id == "<head>")) | last',
            section,
        )
        self.assertIn("Outside diff range", section)
        self.assertIn("skrócony podgląd", section)
        # PR #507 (CodeRabbit): błąd gh api albo pusty wynik to needs-human, null to oczekiwanie na review head
        self.assertIn("set -o pipefail", section)
        self.assertIn("błąd odczytu review", section)
        self.assertIn("`null`", section)
        self.assertIn("poczekaj na review bieżącego head", section)
        # PR #507 (CodeRabbit): odczyt wcześniejszych review bez commit_id oraz limit czasu null z git-end
        self.assertIn('map(select(.user.login == "coderabbitai[bot]"))', section)
        self.assertIn("limit czasu (maks. 10–15 min)", section)
        self.assertIn("git-end", section)

    def test_repair_push_reviews_entire_section_with_problem_classes_in_card(self) -> None:
        """#512: w sekcji 5 karty T3 przed pushem poprawki agent przegląda całą zmienianą sekcję pod kątem listy klas."""
        section = self.card_text.split("## 5.", 1)[1].split("## 6.", 1)[0]
        self.assertIn("przed pushem poprawki", section.lower())
        self.assertIn("przegląda całą zmienianą sekcję", section)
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
                self.assertIn(cls_name, section)

    def test_null_review_decision_follows_git_end_by_round(self) -> None:
        """#542, #546: limit mierzy orkiestrator, po nim decyzja wg git-end; runda 1 odnotowuje brak review, R ≥ 1 (w tym R = 6) → needs-human."""
        card = " ".join(self.card_text.split())
        self.assertIn("Limit mierzy orkiestrator od odpowiedzi `Review triggered.` (bez triggera: od wejścia w czekanie)", card)
        self.assertIn("Po upływie limitu nie czekasz dalej i podejmujesz decyzję od razu", card)
        self.assertIn("runda 1 (R = 0): bez otwartych wątków bota odnotuj brak review bota w raporcie i przejdź dalej", card)
        self.assertIn("kolejne rundy (R ≥ 1, w tym R = 6)", card)
        self.assertIn("`needs-human` (bez merge, także bez otwartych wątków) dopiero po upływie limitu czasu, nie od razu", card)
        self.assertIn("Bez zdarzenia po upływie limitu decyzja zapada przy najbliższym wybudzeniu (sekcja 4)", card)

    def test_timer_mechanism_for_review_timeout(self) -> None:
        """#546: orkiestrator uzbraja jednorazowy timer na czas oczekiwania na review, gdy checki są gotowe."""
        card = " ".join(self.card_text.split())
        self.assertIn("uzbraja jednorazowy timer na limit czasu oczekiwania na review", card)
        self.assertIn("schedule", card)
        self.assertIn("wcześniejsze wybudzenie z `watch_pull_request` anuluje timer", card)

    def test_provider_limit_rotates_down_fallback_chain(self) -> None:
        """#546: limit providera rotuje o jeden krok w dół łańcucha targets bez pytania."""
        card = " ".join(self.card_text.split())
        self.assertIn("jeden krok w dół łańcucha zapasowych modeli z Profilu", card)
        self.assertIn("bez pytania i bez needs-human", card)

    def test_executor_wip_handling_in_card(self) -> None:
        """#546: wykonawca z WIP bez commita: sesja testuje, commituje przy zielonych, jedna próba przy czerwonych."""
        card = " ".join(self.card_text.split())
        self.assertIn("wykonawca bez commita i bez hand-backu, z WIP w worktree", card)
        self.assertIn("przy zielonych testach sesja commituje zmiany", card)
        self.assertIn("przy czerwonych testach daje wykonawcy dokładnie jedną ponowną próbę", card)

    def test_report_fields_in_card(self) -> None:
        """Raport: czas z wątków, tokeny delegatów n/d, model niepotwierdzony gdy executedModel jest null."""
        self.assertIn("czas z wątków", self.card_text)
        self.assertTrue(
            "tokeny delegatów „n/d”" in self.card_text
            or 'tokeny delegatów "n/d"' in self.card_text
            or "tokeny delegatów: „n/d”" in self.card_text
            or "tokeny delegatów: n/d" in self.card_text
        )
        self.assertIn("executedModel", self.card_text)
        self.assertIn("niepotwierdzony", self.card_text)

    def test_background_work_timeout_and_safety_net_in_card(self) -> None:
        """Pkt 0: jawny timeout dla pracy w tle; jednorazowy schedule_task 60 min przy delegacji i hand-backu."""
        card = " ".join(self.card_text.split())
        self.assertIn("## 0a. Siatka bezpieczeństwa", card)
        self.assertIn("Orkiestrator w T3 nie uruchamia testów ani bramek", card)
        self.assertIn("Każda komenda w tle (orkiestrator, sesja ticketu, wykonawca) ma jawny `timeout`", card)
        self.assertIn("Przy każdym `delegate_task` i przy każdym hand-backu", card)
        self.assertIn("jednorazowy `schedule_task` na 60 min", card)
        self.assertIn("`git log` brancha ticketu", card)

    def test_wake_rearm_progress_steer_and_cancel_in_card(self) -> None:
        """#629: wybudzenie uzbraja kolejne 60 min przy working; licznik brak-postepu w wybudzeniach: steer przy k=1, task_cancel przy k=2; błąd odczytu odcisku nie anuluje; odcisk obejmuje treść plików nieśledzonych i ERR; postep: i brak-postepu: zachowane w ## Stan."""
        card = " ".join(self.card_text.split())
        self.assertIn("`working` albo `waiting_for_children`", card)
        self.assertIn("`<katalog CTX>-wake-<N>-<ts>`", card)
        self.assertIn("`date -u +%s`", card)
        self.assertIn("`git log` brancha ticketu", card)
        self.assertIn("zmiana WIP w worktree ticketu", card)
        self.assertIn("rev-parse HEAD", card)
        self.assertIn("status --porcelain", card)
        self.assertIn("diff HEAD", card)
        self.assertIn("ls-files -o --exclude-standard -z", card)
        self.assertIn("xargs -0 -r sha256sum", card)
        self.assertIn("|| ODCISK=ERR", card)
        self.assertIn("`postep: #<N> <odcisk> <ISO UTC>`", card)
        self.assertIn("`brak-postepu: #<N> <k>`", card)
        self.assertIn("`brak-postepu: #<N> 0`", card)
        self.assertIn("`k` = 1 → `t3_thread_send` (`threadId: <childThreadId>`, `mode: steer`)", card)
        self.assertIn("`k` ≥ 2", card)
        self.assertIn("`task_cancel` (`taskId`) i needs-human (przypadek A, karta eskalacji z polem `Wątek T3:`)", card)
        self.assertIn("Błąd odczytu", card)
        self.assertIn("nie zmieniasz `postep:` ani `brak-postepu:`", card)
        self.assertIn("uzbrajasz wybudzenie bez `t3_thread_send` i bez `task_cancel`", card)
        self.assertNotIn("mniej niż 120 min", card)
        self.assertNotIn("120 min lub więcej", card)
        self.assertIn("`coderabbit-rundy:`, `postep:`, `brak-postepu:`, `blad-odcisku:`, `orchestrator-thread:`", card)

    def test_steer_failure_and_read_error_limit_in_card(self) -> None:
        """#629 runda 2: steer nieudany na obu ścieżkach → needs-human bez zmiany k; trwały błąd odczytu w blad-odcisku (m ≥ 2 → needs-human bez task_cancel); linia blad-odcisku: zachowywana."""
        card = " ".join(self.card_text.split())
        self.assertIn("Steer nieudany na obu ścieżkach z §0 (natywna i fallback `acp-mcp-call`) → needs-human od razu", card)
        self.assertIn("bez zmiany `k` i bez `task_cancel`", card)
        self.assertIn("Gdy zawiodła tylko jedna ścieżka, druga działa → steer udany", card)
        self.assertNotIn("Błąd `t3_thread_send` → nie zapisujesz `k`", card)
        self.assertIn("`blad-odcisku: #<N> <m>`", card)
        self.assertIn("`m` = 1 → uzbrajasz wybudzenie bez `t3_thread_send` i bez `task_cancel`", card)
        self.assertIn("`m` ≥ 2 → needs-human bez `task_cancel`", card)
        self.assertIn("`blad-odcisku: #<N> 0`", card)
        self.assertIn("`coderabbit-rundy:`, `postep:`, `brak-postepu:`, `blad-odcisku:`, `orchestrator-thread:`", card)

    def test_review_is_orchestrator_delegate_task_in_card(self) -> None:
        """Pkt 1: review = delegate_task orkiestratora (role review, mode wait, isolation shared); sesja ticketu nie robi review."""
        section = self.card_text.split("## 1a.", 1)[1].split("## 2.", 1)[0]
        for token in (
            "Review robi wyłącznie orkiestrator; sesja ticketu nie robi review.",
            "`delegate_task`",
            "`role: review`",
            "`mode: wait`",
            "`isolation: shared`",
            "worktree ticketu",
            "Język wyjścia: <language>",
            "Severity | Location | Finding | Fix",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

    def test_default_review_chain_fallback_in_card_1a(self) -> None:
        """#720: brak skilli review w argumentach -> domyślny łańcuch z night-run: bugbot zawsze; +delegate i security/stack/edge na wykonywalnych; tylko bugbot na tekstowych; maks. 3, bez /code-review i --fix; przepisanie severity delegate i fail-closed bez ocr."""
        section = " ".join(self.card_text.split("## 1a.", 1)[1].split("## 2.", 1)[0].split())
        for token in (
            "brak skilli review w argumentach",
            "domyślny łańcuch review",
            "`/review-bugbot` zawsze",
            "`*.py`, `*.mjs`, `*.js`, `*.ts`, `*.sh`",
            "`/open-code-review-delegate` (`--from origin/$BASE`, bez `--analysis`, bez poprawek)",
            "`/review-security` > review stacku (gdy Tier ≠ `none`) > `/review-edge`",
            "dla samych plików tekstowych (`*.md`, docs, szablony procedur) tylko `/review-bugbot`",
            "maks. 3 review",
            "bez `/code-review` i `--fix`",
            "`critical` i `high` → High, `medium` → Medium, `low` → Low",
            "niepewny, chyba że potwierdzony w kodzie",
            "Brak wyniku albo błąd `/open-code-review-delegate` (np. brak `ocr`): review niezaliczone, needs-human",
            "bez `/git-end` na ścieżce przed PR, a w `/wave-run` zakaz merge bez jawnej decyzji użytkownika",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)

    def test_resume_ticket_session_via_t3_thread_send_in_card(self) -> None:
        """Pkt 1: wznowienie sesji ticketu z tabelą findingów przez t3_thread_send na childThreadId, zamiast SendMessage."""
        section = self.card_text.split("## 1a.", 1)[1].split("## 2.", 1)[0]
        self.assertIn(
            "`t3_thread_send` (`threadId: <childThreadId>`, `message: <tabela findingów>`) zamiast `SendMessage`",
            section,
        )

    def test_section2_has_no_review_sentence_in_card(self) -> None:
        """Pkt 2: zdanie o review przeniesione do sekcji 1a; §2 go nie zawiera."""
        section = self.card_text.split("## 2.", 1)[1].split("## 3.", 1)[0]
        self.assertNotIn("role: review", section)
        self.assertNotIn("a review idzie", section)

    def test_takeover_via_delegate_task_targets_client_in_card_and_agent(self) -> None:
        """Pkt 3: przejęcie = delegate_task z targets.<klient sesji ticketu>.takeover w checkoucie sesji; ujednolicone z night-run.md."""
        section = self.card_text.split("## 3a.", 1)[1].split("## 4.", 1)[0]
        for token in (
            "`delegate_task`",
            "`targets.<klient sesji ticketu>.takeover`",
            "`isolation: shared`",
            "`Agent`",
        ):
            with self.subTest(token=token):
                self.assertIn(token, section)
        self.assertNotIn("targets.<wykonawca>.takeover", self.card_text)
        chain = self.agent_text.index("## Łańcuch na ticket")
        self.assertIn("targets.<klient sesji ticketu>.takeover", self.agent_text[chain:])
        self.assertNotIn("targets.claude.takeover", self.agent_text)

    def test_task_status_only_on_resumption_and_no_polling_loop_in_card(self) -> None:
        """Pkt 4: task_status przy wznowieniu po restarcie lub przerwaniu oraz przy wybudzeniu z §0a; t3_pending_request po delegacji i wybudzeniu; zakaz pętli."""
        card = " ".join(self.card_text.split())
        self.assertIn("`task_status` przy wznowieniu po restarcie albo przerwaniu sesji orkiestratora oraz przy każdym wybudzeniu z §0a", card)
        self.assertNotIn("przy każdym `task_status`", card)
        self.assertIn("po każdym `delegate_task` i przy każdym wybudzeniu", card)
        self.assertIn("Zakaz odpytywania w pętli", card)

    def test_ticket_session_target_from_tier(self) -> None:
        """#597: sesja ticketu w §1 dostaje target z targets.<host>.<tier night-run-ticket> (domyślnie standard), nadpisywany z celu."""
        section = self.card_text.split("## 1.", 1)[1].split("## 1a.", 1)[0]
        self.assertIn("targets.<host>.<tier night-run-ticket>", section)
        self.assertIn("agents:", section)
        self.assertIn("Profilu", section)
        self.assertIn("night-run-ticket: target <klient>.<tier>", section)

    def test_antigravity_codex_kit_commands_dispatch_rules(self) -> None:
        """#597: Antigravity/Codex: komendy kita dostają tier z agents: -> targets.<host>.<tier>; różny target -> delegate_task; sama różnica options -> inline."""
        self.assertIn("Klienci bez plików agentów (Antigravity, Codex)", self.card_text)
        self.assertIn("targets.<host>.<tier>", self.card_text)
        self.assertIn("delegate_task", self.card_text)
        self.assertIn("isolation: shared", self.card_text)
        self.assertIn("mode: wait", self.card_text)
        self.assertIn("options sesji", self.card_text)

    def test_claude_opencode_kit_commands_and_overrides(self) -> None:
        """#597: Claude/OpenCode: natywny agent bez nadpisania; delegate_task przy innym providerze; ten sam provider inny model: Claude -> Agent z model (alias), OpenCode -> delegate_task."""
        self.assertIn("Claude i OpenCode", self.card_text)
        self.assertIn("natywny agent z frontmatterem (bez `delegate_task` z tieru)", self.card_text)
        self.assertIn("`delegate_task` tylko przy nadpisaniu z celu na innego providera", self.card_text)
        self.assertIn("natywny `Agent` z parametrem `model`", self.card_text)
        self.assertIn("brak aliasu → `needs-human`", self.card_text)

    def test_step_and_skill_target_override_syntax_and_precedence(self) -> None:
        """#597: składnia <krok|skill>: target <klient>.<tier> i pierwszeństwo przed tierem."""
        self.assertIn("<krok|skill>: target <klient>.<tier>", self.card_text)
        self.assertIn("Nadpisanie ma pierwszeństwo przed tierem", self.card_text)

    def test_start_validation_needs_human_rules(self) -> None:
        """#597: needs-human na starcie: nieznany ref, nieznany skill, target spoza orchestrator_capabilities, model bez aliasu Claude, konflikt form."""
        self.assertIn("Nieznany klient lub tier", self.card_text)
        self.assertIn("skill spoza listy skilli klienta", self.card_text)
        self.assertIn("target nieobecny w `orchestrator_capabilities`", self.card_text)
        self.assertIn("<komenda>: model <nazwa>", self.card_text)
        self.assertIn("<komenda>: target …", self.card_text)
        self.assertIn("dla tej samej komendy naraz → `needs-human` na starcie nocy", self.card_text)


def _write_profile(workspace: Path, integrations: str) -> None:
    """Zapisz Profil z szablonu kita, z podaną wartością `integrations:`."""
    template = (KIT_ROOT / "templates" / "project.profile.yaml").read_text(encoding="utf-8")
    profile = workspace / ".ai" / "project.profile.yaml"
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text(template.replace("integrations: []", f"integrations: {integrations}"), encoding="utf-8")


class TestNightRunT3CardInstall(unittest.TestCase):
    def setUp(self) -> None:
        if not resolve_bash():
            self.skipTest("brak bash")

    def test_not_installed_without_t3code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            self.assertFalse((workspace / ".ai" / "night-run-t3.md").exists())

    def test_kept_when_profile_is_broken(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _write_profile(workspace, "[t3code]")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            target = workspace / ".ai" / "night-run-t3.md"
            self.assertTrue(target.is_file())
            (workspace / ".ai" / "project.profile.yaml").write_text("integrations: [t3code\n", encoding="utf-8")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            self.assertTrue(target.is_file(), "Profil z błędem składni nie może kasować karty")

    def test_removed_when_t3code_leaves_profile(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _write_profile(workspace, "[t3code]")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            target = workspace / ".ai" / "night-run-t3.md"
            self.assertTrue(target.is_file())
            _write_profile(workspace, "[]")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            self.assertFalse(target.exists(), f"Plik {target} nie został usunięty po zdjęciu t3code")

    def test_installed_and_removed_by_bootstrap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp) / "app"
            workspace.mkdir()
            _write_profile(workspace, "[t3code]")
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            target = workspace / ".ai" / "night-run-t3.md"
            self.assertTrue(target.is_file(), f"Brak pliku {target} po instalacji")
            if CARD_TEMPLATE.is_file():
                self.assertEqual(target.read_text(encoding="utf-8"), resolve(CARD_TEMPLATE.read_text(encoding="utf-8")))

            # Usunięcie przy --skip-agents
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex", skip_agents=True)
            self.assertFalse(target.exists(), f"Plik {target} nie został usunięty przy skip-agents")

            # Przywrócenie i usunięcie przez --remove
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex")
            self.assertTrue(target.is_file())
            run_bootstrap(target=workspace, kit_root=KIT_ROOT, clients="claude,codex", remove=True)
            self.assertFalse(target.exists(), f"Plik {target} nie został usunięty przy remove")


class TestNightRunT3WatchdogSchedule(unittest.TestCase):
    """Cykliczny watchdog wątku orkiestratora (#602): zakładanie, wznawianie, wygaśnięcie i sprzątanie."""

    def setUp(self) -> None:
        self.card_text = resolve(CARD_TEMPLATE.read_text(encoding="utf-8"))
        self.agent_text = resolve(AGENT_TEMPLATE.read_text(encoding="utf-8"))

    def _card_section(self, heading: str) -> str:
        """Zwraca wycinek karty od nagłówka `heading` do następnego nagłówka `## ` albo do końca pliku."""
        start = self.card_text.find(heading)
        self.assertNotEqual(start, -1, f"Brak nagłówka {heading!r} w karcie")
        end = self.card_text.find("\n## ", start + 1)
        return self.card_text[start:] if end == -1 else self.card_text[start:end]

    def _watchdog_section(self) -> str:
        """Zwraca sekcję 4b karty (watchdog wątku orkiestratora)."""
        return self._card_section("## 4b. Watchdog wątku orkiestratora")

    def test_cyclic_watchdog_created_at_night_start(self) -> None:
        """Założenie: interval 30 min, bez wiązania z wątkiem (świeża sesja), bez modelu; wątek i id w ## Stan."""
        section = self._watchdog_section()
        for token in (
            "'interval'",
            "everyMs: 1800000",
            "bindToCurrentThread: false",
            "freshSession: true",
            "-watchdog-<n>",
            "bez pola modelu",
            "watchdog-t3-start:",
            "orchestrator-thread:",
            "list_scheduled_tasks",
        ):
            self.assertIn(token, section)
        self.assertNotIn("bindToCurrentThread: true", section)
        self.assertIn("orchestrator-thread:", self.agent_text)

    def test_watchdog_wakes_on_failed_interrupted_or_stall_only(self) -> None:
        """Wznowienie tylko przy stanie failed, interrupted albo zawieszeniu; zawieszenie wymaga czterech warunków naraz."""
        section = self._watchdog_section()
        for token in ("stan=failed", "stan=interrupted", "stan=zawieszenie", "wszystkie cztery warunki (a)–(d)"):
            self.assertIn(token, section)
        for guard in ("(a)", "(b)", "(c)", "(d)"):
            self.assertIn(guard, section)
        for token in ("task_status", "runAt", "pr-watch:", "75 min", "stat -c %Y", "t3_thread_read", "t3_thread_send", "mode: 'auto'"):
            self.assertIn(token, section)
        self.assertNotIn("wątek nie pracuje przy niezamkniętej nocy", section)
        # Pola potwierdzone sygnaturą narzędzi T3 w sesji (#706); wykrywanie zawieszenia jako całość nadal do potwierdzenia testem ręcznym.
        self.assertIn("`thread.status`", section)
        self.assertIn("`status: 'running'`", section)
        self.assertNotIn("pole i wartość w odpowiedzi niezweryfikowane", section)
        self.assertIn("pr-watch: <URL PR>", self.card_text)

    def test_waiting_for_delegate_or_pr_is_not_stall(self) -> None:
        """Koniec tury w czekaniu na delegata albo PR nie jest zawieszeniem; bezczynność nie jest wznowieniem."""
        section = self._watchdog_section()
        self.assertIn("Koniec tury w trakcie czekania na delegata albo PR nie jest zawieszeniem", section)
        self.assertIn("Bezczynność, także oczekiwanie na delegata, nie jest wznowieniem", section)

    def test_watchdog_stops_resuming_after_three_failed_attempts(self) -> None:
        """Po trzech nieudanych wznowieniach z rzędu watchdog tylko loguje; licznik nieudane=<k> w logu."""
        section = self._watchdog_section()
        for token in (
            "nieudane=<k>",
            "tylko-log",
            "`k` ≥ 3",
            "watchdog-t3.log",
            "z ostatniego wpisu z własnym `n=<n>`",
            "n=<n> decyzja=",
        ):
            self.assertIn(token, section)

    def test_watchdog_expires_on_night_end_or_after_twelve_hours(self) -> None:
        """Wygaśnięcie: krok koniec, okno koniec z ## Stan albo 12 h od watchdog-t3-start (24 biegi po 30 min)."""
        section = self._watchdog_section()
        for token in ("krok: koniec", "okno-koniec", "watchdog-t3-start", "12 h", "delete_scheduled_task", "watchdog-t3.log"):
            self.assertIn(token, section)
        # Domyślny sufit 8h ma być zapisywany na starcie i egzekwowany halt-em w promptcie watchdoga (#706 review).
        self.assertIn("`noc-start:` + 8h", self.card_text)
        self.assertIn("halt: minął sufit nocy", section)

    def test_watchdog_deleted_before_recreate_on_resume_and_clean_slate(self) -> None:
        """Wznowienie i Clean Slate: najpierw usunięcie poprzedniego zadania, potem założenie z kolejnym n."""
        section = self._watchdog_section()
        self.assertIn("przy wznowieniu nocy po restarcie lub przerwaniu sesji i przed Clean Slate", section)
        self.assertIn("n=<n>", section)
        self.assertIn("zastąpione", section)
        self.assertIn(", usunięty", section)
        self.assertIn("Wznowienie wywołane przez watchdog (wiadomość „wznów noc”) nie usuwa i nie zakłada zadania", section)

    def test_watchdog_line_has_one_format_in_card_and_agent(self) -> None:
        """Jeden format linii watchdog-t3: w karcie i w szablonie nocy; watchdog-t3-start i pr-watch w Stan."""
        line = "watchdog-t3: <id> (n=<n>, założony <ISO UTC>, interwał 30 min)"
        self.assertIn(line, self.card_text)
        self.assertIn(line, self.agent_text)
        self.assertIn("watchdog-t3-start: <ISO UTC>", self.agent_text)
        self.assertIn("pr-watch: <URL PR>", self.agent_text)

    def test_missing_line_is_no_op_and_self_delete_only_when_stale(self) -> None:
        """Brak linii watchdog-t3: to bez-zmian; zadanie usuwa się tylko przy n mniejszym od n w linii (wyścig)."""
        section = self._watchdog_section()
        for token in (
            "brak linii `watchdog-t3:` → decyzja `bez-zmian`",
            "`n` w linii mniejsze od `n=<n>`",
            "w tej samej turze",
            "z `n` mniejszym od `n` w linii `watchdog-t3:`",
        ):
            self.assertIn(token, section)

    def test_stan_overwrite_keeps_watchdog_lines_in_both_files(self) -> None:
        """Nadpisanie ## Stan zachowuje linie watchdoga, pr-watch i orchestrator-thread w karcie i w szablonie nocy."""
        phrase = "`orchestrator-thread:`, `watchdog-t3-start:`, `watchdog-t3:`, `okno-koniec:`, `noc-start:` i `pr-watch:`"
        self.assertIn(phrase, self.card_text)
        self.assertIn(phrase, self.agent_text)

    def test_orphan_exits_without_log_and_counter_is_per_task(self) -> None:
        """Osierocone zadanie kończy bieg bez zapisu do logu; licznik liczy tylko wpisy z własnym n; ograniczenia opisane."""
        section = self._watchdog_section()
        for token in (
            "kończysz bieg bez zapisu do logu i bez zmiany licznika",
            "nie wygasa po `koniec` ani po 12 h",
            "z ostatniego wpisu z własnym `n=<n>`",
            "n=<n> decyzja=",
            "brak pewności, że zadanie powstało — bez zapisanej linii `watchdog-t3:` nie ma `scheduledTaskId`",
            "zweryfikowane na żywym T3: drugie `schedule_task` z tym samym kluczem zwróciło ten sam `scheduledTaskId`",
        ):
            self.assertIn(token, section)

    def test_watchdog_deleted_on_every_exit_path(self) -> None:
        """Sprzątanie: delete_scheduled_task w NIGHT-RUN REPORT oraz przed Clean Slate (wycinek §7 karty)."""
        self.assertIn("delete_scheduled_task", self.agent_text)
        clean_slate = self._card_section("## 7. Clean Slate")
        self.assertIn("delete_scheduled_task", clean_slate)
        self.assertIn("przed Clean Slate", clean_slate)
        self.assertIn("po kroku 5", clean_slate)
        exit_list = "sukces, `koniec:`, halt albo needs-human całej nocy"
        self.assertIn(exit_list, self._watchdog_section())
        self.assertIn(exit_list, self.agent_text)

    def test_watchdog_cleanup_archives_bound_thread_after_delete(self) -> None:
        """Sprzątanie i zastąpienie watchdoga: najpierw odczyt boundThreadId, potem delete, na końcu archive (#632)."""
        def assert_order(block: str, label: str) -> None:
            idx_list = block.find("list_scheduled_tasks")
            idx_bound = block.find("boundThreadId")
            idx_del = block.find("delete_scheduled_task")
            idx_org = block.find("t3_thread_organize")
            idx_arch = block.find("action: 'archive'")
            self.assertNotEqual(idx_list, -1, f"Brak list_scheduled_tasks w {label}")
            self.assertNotEqual(idx_bound, -1, f"Brak boundThreadId w {label}")
            self.assertNotEqual(idx_del, -1, f"Brak delete_scheduled_task w {label}")
            self.assertNotEqual(idx_org, -1, f"Brak t3_thread_organize w {label}")
            self.assertNotEqual(idx_arch, -1, f"Brak action: 'archive' w {label}")
            self.assertLess(idx_list, idx_del, f"list_scheduled_tasks musi być przed delete_scheduled_task w {label}")
            self.assertLess(idx_bound, idx_del, f"boundThreadId musi być przed delete_scheduled_task w {label}")
            self.assertLess(idx_del, idx_org, f"delete_scheduled_task musi być przed t3_thread_organize w {label}")
            self.assertLess(idx_del, idx_arch, f"delete_scheduled_task musi być przed action: 'archive' w {label}")

        section_4b = self._watchdog_section()
        replace_start = section_4b.find("- **Usunięcie poprzedniego zadania")
        replace_end = section_4b.find("- **Prompt watchdoga**")
        self.assertNotEqual(replace_start, -1)
        self.assertNotEqual(replace_end, -1)
        assert_order(section_4b[replace_start:replace_end], "§4b Usunięcie poprzedniego zadania")

        cleanup_start = section_4b.find("- **Sprzątanie (obowiązkowe):**")
        cleanup_end = section_4b.find("- **Clean Slate:**")
        self.assertNotEqual(cleanup_start, -1)
        self.assertNotEqual(cleanup_end, -1)
        assert_order(section_4b[cleanup_start:cleanup_end], "§4b Sprzątanie")

        clean_slate = self._card_section("## 7. Clean Slate")
        cs_start = clean_slate.find("Watchdog wątku orkiestratora (§4b) usuwasz przed Clean Slate")
        self.assertNotEqual(cs_start, -1)
        cs_end = clean_slate.find("\n\n", cs_start)
        cs_block = clean_slate[cs_start:] if cs_end == -1 else clean_slate[cs_start:cs_end]
        assert_order(cs_block, "§7 Clean Slate")

        report_start = self.agent_text.find("## NIGHT-RUN REPORT")
        self.assertNotEqual(report_start, -1)
        report_end = self.agent_text.find("Przed wysłaniem raportu:", report_start)
        self.assertNotEqual(report_end, -1)
        assert_order(self.agent_text[report_start:report_end], "agents/night-run.md NIGHT-RUN REPORT")


    def test_parallel_waves_section_contract(self) -> None:
        """#709 §8: N równoległych delegate_task worktree/async na falę; dziecko PR przez git-end bez watch/merge."""
        section = self._card_section("## 8. Fale równoległe (`--parallel`)")
        for token in (
            "N równoległych `delegate_task(isolation: \"worktree\", mode: \"async\")`",
            "każdy w osobnym worktree",
            "dziedziczy `targets:` / `agents:`",
            "`implementacja:`, `review:`, `<krok>: target ...`",
            "tworzy PR wyłącznie przez `/git-end`",
            "dziecko **nie** woła `watch_pull_request` ani `gh pr merge`",
            "pule 5+6, bezpieczniki pętli, Clean Slate (§7), needs-human, NIGHT-RUN REPORT",
            "bez flagi transport jak w §1–§7, bez zmian",
        ):
            self.assertIn(token, section)

    def test_parallel_serial_merge_queue_order_and_resync(self) -> None:
        """#709 runda 1 §8 pkt 3: kolejka merge szeregowo: link -> watch bieżącego PR wg §4 (bez czekania na zewnętrzny merge) -> re-sync origin/<BASE> -> wybudzenie + bramka Spec §4a -> gh pr merge --merge -> gh issue close -> unwatch wg §5; następna fala po kolejce."""
        section = self._card_section("## 8. Fale równoległe (`--parallel`)")
        queue = section.split("**Szeregowa kolejka merge", 1)[1]
        self.assertNotIn('watch_pull_request(until: "merged")', section)
        self.assertIn(
            "obserwuje bieżący PR z kolejki wg §4 (bez czekania na zewnętrzny merge przed własnym `gh pr merge`)",
            queue,
        )
        self.assertIn("po wybudzeniu z zielonymi checks i bramką Spec wg §4a", queue)
        idx_link = queue.index("`link_pull_requests`")
        idx_watch = queue.index("`watch_pull_request` wg §4 — obserwuje bieżący PR z kolejki")
        idx_resync = queue.index("re-sync z `origin/<BASE>`")
        idx_spec = queue.index("bramką Spec wg §4a")
        idx_merge = queue.index("`gh pr merge --merge`")
        idx_close = queue.index("`gh issue close <N>`")
        idx_unwatch = queue.index("`unwatch_pull_request` wg §5")
        self.assertLess(idx_link, idx_watch)
        self.assertLess(idx_watch, idx_resync)
        self.assertLess(idx_resync, idx_spec)
        self.assertLess(idx_spec, idx_merge)
        self.assertLess(idx_merge, idx_close)
        self.assertLess(idx_close, idx_unwatch)
        self.assertIn("przy konflikcie (`CONFLICTING`) albo rozjeździe", queue)
        self.assertIn("po poprzednim merge", queue)
        nxt = section.split("**Następna fala**", 1)[1]
        self.assertIn("dopiero po opróżnieniu kolejki merge bieżącej fali", nxt)

    def test_parallel_next_wave_skips_tickets_blocked_by_needs_human(self) -> None:
        """#709 runda 1 §8 pkt 4: przed falą N+1 ticket z blockerem needs-human (nie MERGED) dostaje skipped: blocked; PR needs-human -> unwatch, zostaje otwarty bez merge."""
        section = self._card_section("## 8. Fale równoległe (`--parallel`)")
        nxt = section.split("**Następna fala**", 1)[1]
        self.assertIn("Przed startem fali N+1", nxt)
        self.assertIn(
            "każdy ticket z fali N+1, którego blocker z fali N zakończył się `needs-human` (nie jest `MERGED`), dostaje `skipped: blocked`",
            nxt,
        )
        self.assertIn(
            "dla PR zakończonego `needs-human` wywołaj `unwatch_pull_request` (PR zostaje otwarty bez merge)",
            nxt,
        )

    def test_parallel_state_lines_in_stan(self) -> None:
        """#709 runda 1 §8 pkt 5: stan w ## Stan — fala:, per ticket ticket:/postep:/brak-postepu:, cała merge-kolejka: (lista par) + pr-watch: bieżącego PR; §4b(2c) czeka też przy merge-kolejka:."""
        section = self._card_section("## 8. Fale równoległe (`--parallel`)")
        for token in (
            "`fala: <indeks>/<liczba fal> #<N> #<M> ...`",
            "`ticket: #<N> taskId: <taskId> childThreadId: <childThreadId>`",
            "`postep: #<N> <odcisk> <ISO UTC>`",
            "`brak-postepu: #<N> <k>`",
            "`merge-kolejka: #<N> <URL PR>, #<M> <URL PR>, ...`",
            "lista par `#<N> <URL PR>` kolejnych PR-ów z fali, nie tylko bieżący PR",
            "`pr-watch: <URL PR>` dla aktualnie obserwowanego PR",
        ):
            self.assertIn(token, section)
        self.assertNotIn("`merge-kolejka: #<N> <URL PR> (pozycja <k>)`", section)
        self.assertIn("`fala:` i `merge-kolejka:`", self.card_text)
        self.assertIn("`kit-ai issue waves --format json`", self.agent_text)
        watchdog = self._watchdog_section()
        self.assertIn("oczekiwanie trwa też przy aktywnej linii `merge-kolejka:`", watchdog)
        self.assertIn("`## Stan` nie ma linii `pr-watch:` ani aktywnej linii `merge-kolejka:`", watchdog)


if __name__ == "__main__":
    unittest.main()
