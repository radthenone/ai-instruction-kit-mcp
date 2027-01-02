# Karta transportu T3 Code dla /issue-run

Instalowana jako `.ai/issue-run-t3.md`. Zastępuje transport `/issue-run` i
`/wave-run` w T3 Code (delegacja, review, PR, merge, tick), nie zmienia kroków procedury.

## 0. Narzędzia T3 i obserwacja PR

- T3 w użyciu = zmienna `T3CODE_THREAD_ID` ustawiona i ten plik istnieje (każdy provider).
- Każde narzędzie T3 (`delegate_task`, `task_status`, `task_cancel`, `t3_thread_send`, `link_pull_request`,
  `watch_pull_request`, `unwatch_pull_request`, `schedule_task`, `run_scheduled_task_now`,
  `delete_scheduled_task`, `t3_thread_list`, `t3_pending_request`, `t3_thread_organize`, `t3_thread_group`, `orchestrator_capabilities`): najpierw natywnie; brak w sesji
  → fallback `acp-mcp-call` przez `T3_ACP_MCP_NODE`; obie ścieżki zawodzą → needs-human. Bez `sleep`,
  `gh pr checks --watch` i pętli odpytywania.
- Grupa wątków runu: raz po `kit-ai run start` weź `action` i `group` z `kit-ai run brief --ctx <CTX> --role group
  --taken <kolory>` (kolory ikon grup ze wszystkich stron `t3_thread_list(allProjects: true, settled: false)`, po przecinku) i wołaj z nimi
  `t3_thread_group`: na starcie bez `threadId` (wątek orkiestratora), po każdym `delegate_task` (ticket, review, fallback,
  resume) z `threadId: <childThreadId>`. Wątek w innej grupie → najpierw `action: "ungroup"`. Po wznowieniu te same pola
  na każdym wątku grupy. Błąd albo brak tego narzędzia pomijasz, bez needs-human.
- **Koniec grupy** (po `finished=now` albo halt): `kit-ai run brief --ctx <CTX> --role group` daje kolor wyniku i `settle`.
  Zbierz `threadId` z tym `group.id` z `t3_thread_list(allProjects: true, includeSubagents: true)`: sortuje po
  `updatedAt`, skończ na pierwszym `updatedAt` < `started` nocy (nie `createdAt`). Potem ustaw kolor przez
  `t3_thread_group` na każdym. `settle: true` → na każdym `t3_thread_organize(action: "settle")`, orkiestrator
  ostatni; `settle: false` → bez `settle`.
- PR obserwuje **wątek główny** (orkiestrator albo sesja interaktywna, która otworzyła PR): po
  `link_pull_request` woła `watch_pull_request` przed końcem tury. **Dziecko delegowane nigdy nie woła
  `watch_pull_request` i nie merguje.**
- Chudy zestaw MCP (#783): `kit-ai run start` w T3 dopisuje `.claude/issue-run-settings.json` do
  `.claude/settings.local.json` checkoutu orkiestratora i głównego (T3 kopiuje go do nowych worktree);
  `finished=now` go zdejmuje.

## 1. Sesja ticketu

Przed pierwszym `delegate_task` checkout orkiestratora stoi na `origin/<BASE>` (procedura, Start nocy krok 4),
bo `isolation: worktree` bierze jego `HEAD`.

`delegate_task` z `mode: "async"`, `role: "general"` i polami `title`, `clientRequestId`, `isolation`,
`target`, `task` z `kit-ai run brief` (rola wg procedury: `implement`, `fallback`, `resume`). `isolation: "shared"`
(zapas, wznowienie) = dziecko pracuje w worktree poprzedniej sesji wskazanym w `task`, z jej commitami i WIP.
`title` = branch z planu (T3 wyprowadza z niego branch worktree); ten sam `clientRequestId` przy ponowieniu nie
tworzy drugiego dziecka. `--parallel`: tickety z `start` naraz, `.ai/issue-run-reference.md` §9.

Ticket z polem `env` (`needs-local` z VPS): `brief` daje `target.environmentId`, reszta wg
`.ai/issue-run-reference.md` §8.

Dodaj dziecko do grupy (§0). Z wyniku zapisz `kit-ai run set --ctx <CTX> #N task=<taskId> thread=<childThreadId>`. Wynik nie ma ścieżki
worktree: od razu `t3_thread_read(threadId: <childThreadId>, limit: 1)` → `worktree=<thread.worktreePath>`;
pusta → zapis przy następnym ticku albo z hand-backu (do tego czasu tick liczy postęp ze stanu ticketu).

## 1a. Review

Na każdego agenta z `reviews` ticketu osobny `delegate_task` z `role: "review"`, `mode: "wait"` (`timeoutMs` ≤ 45000;
przekroczenie nie anuluje review — kończysz turę i czekasz; `childThreadId` do grupy, §0), `isolation: "shared"` i polami `target`, `task` z
`kit-ai run brief --ctx <CTX> #N --role review --agent <agent>`.
Findingi do sesji ticketu: `t3_thread_send(threadId: <thread>, message: <tabela>)`.

## 2. Targety i limity

- Raz na noc `orchestrator_capabilities`; przed sesją ticketu (i review) bieżący wpis łańcucha z `brief`
  (`providerInstanceId` + `model`) musi tam być: brak → `kit-ai run limit … --reason unavailable` i `brief` od nowa,
  aż do dostępnego wpisu albo `needs-human` (bez cichej zamiany spoza łańcucha). Wykonawca `opencode`: najpierw
  instancja `opencode2`, gdy wyłączona albo nieobecna — `opencode`.
- Porażka sesji albo review (limit, błąd providera, koniec dziecka bez hand-backu w `task_status`, `cancel #N`)
  → `kit-ai run limit … --reason <powód>` wg procedury. Błąd `usage_limit` → `--reason limit --reset <resetAt>`; sam tekst
  „… quota reached … Resets in 4h5m19s” → `--reset 4h5m19s`; inny błąd providera, zerwane połączenie → `--reason provider`.
- `fallback` = zamknięcie starej sesji (niżej), potem nowe `delegate_task` z `brief --role fallback`; `paused` = żadnego
  `delegate_task` na tym kliencie do `resume #N` z ticku; `halt` = koniec nocy. Wznowienie: `t3_thread_send(threadId: <thread>,
  message: „limit minął, kontynuuj”)`; dziecko zakończone w `task_status` albo `nowa sesja` w ticku → zamknięcie starej
  sesji (jeśli była) i nowe `delegate_task` z `brief --role resume`.
- **Zamknięcie starej sesji:** pusty `worktree` → `t3_thread_read` i `worktree=`; `task_cancel` starego `taskId`, także gdy
  run ma już `failed` (T3 może go sam wznowić); `task_status`: dopóki pracuje, nowa nie startuje. Do starego wątku nie
  piszesz. Jego spóźniony wynik nie zmienia stanu ticketu; znów pracuje → anuluj ponownie.

## 4. Czekanie i PR

- Po każdej delegacji kończysz turę. Budzi Cię: koniec delegata, `watch_pull_request` (checks, komentarz,
  review), tick nocy (§4b). Bez odpytywania `task_status` w pętli.
- `t3_pending_request(action: "list")` po każdej delegacji i przy ticku: automatycznie zatwierdzasz tylko
  zaufanie do worktree utworzonego przez tę noc (ścieżka = `worktree` ticketu). Każdy inny dialog → needs-human.
- Hand-back z URL PR: `link_pull_request` (pełny URL), `watch_pull_request`, `kit-ai run set … status=pr pr=<URL>`.
  Obserwacja wygasa (`.ai/issue-run-reference.md` §6): tick (§4b) przy `status=pr` bez wybudzenia sprawdza PR
  i woła `watch_pull_request` ponownie.
- Czerwone CI: log (`gh run view <id> --log-failed`, ostatnie ~80 linii) do sesji ticketu przez
  `t3_thread_send`; `rounds+=1`. Brak checks przy hoście `vps` → needs-human, bez merge.
- Karty `.ai/integration-*.md`: uwagi bota review z karty traktujesz jak findingi review (§1a).

## 4a. Merge po zielonym CI (tylko wątek główny)

1. Bramki z procedury (`kit-ai gates --ctx <CTX> --ticket N --format json` w worktree ticketu, z `env`: `.ai/issue-run-reference.md` §8: `auto_merge`, Spec bez `niespełnione`,
   brak „bez merge” w celu). Nie przechodzi → procedura, krok 5; bez merge.
2. Tuż przed merge `gh pr view <PR> --json mergeable,statusCheckRollup`, potem
   `gh pr merge <PR> --merge --match-head-commit <head_sha z bramek>`; inny head → `git pull --ff-only` i od 1.
3. Komentarz `## Final report (issue-run) — #<N>` na PR, `gh issue close <N>` z linkiem.
4. Sprzątanie (§5).

## 4b. Tick nocy

Na starcie nocy cykliczny `schedule_task` z polami z `kit-ai run brief --ctx <CTX> --role tick` (co 60 min,
w tym wątku; ponowienie z tym samym `clientRequestId` zwraca istniejące zadanie). Zapisz
`kit-ai run set --ctx <CTX> tick=<scheduledTaskId>`.
Ticket `working` bez `worktree`: przy ticku najpierw `t3_thread_read` dziecka i `worktree=<worktreePath>`, gdy już jest.

Tick nie wznawia orkiestratora po Stop ani błędzie: tick zakolejkowany w przerwanej turze czeka, kolejne
kończą się `failed`, a wątek rusza dopiero po wiadomości z zewnątrz. Dlatego drugi
`schedule_task` = watchdog z polami z `kit-ai run brief --ctx <CTX> --role watchdog` (co 30 min, osobny wątek,
świeża sesja; wznawia orkiestratora przez `kit-ai run watchdog`). Zapisz `watchdog=<scheduledTaskId>`
i od razu `run_scheduled_task_now(taskId: <scheduledTaskId>)`: jego wątek powstaje i dołącza do grupy na starcie.
Koniec nocy: `delete_scheduled_task` ticku i watchdoga, `finished=now`, potem koniec grupy (§0).

Zatrzymanie (Stop) wątku orkiestratora zatrzymuje też jego dzieci.

## 5. Sprzątanie po MERGED

1. `unwatch_pull_request` dla PR (także po needs-human i przed końcem nocy dla każdego obserwowanego PR).
2. `node .ai/worktree.mjs remove <worktree>`; odmowa → wpis w raporcie.
3. `git branch -d <branch>`; odmowa → wpis w raporcie, nigdy `-D`.
4. `t3_thread_organize(action: "archive", threadId: <thread>)`.
