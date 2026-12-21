# Karta transportu T3 Code dla /issue-run

Instalowana jako `.ai/issue-run-t3.md`. Zastępuje transport `/issue-run` i
`/wave-run` w T3 Code (delegacja, review, PR, merge, tick), nie zmienia kroków procedury.
Stan nocy trzyma `kit-ai run` (`state.json` w `<CTX>`), nie ta karta.

## 0. Narzędzia T3 i obserwacja PR

- T3 w użyciu = zmienna `T3CODE_THREAD_ID` ustawiona i ten plik istnieje (każdy provider).
- Każde narzędzie T3 (`delegate_task`, `task_status`, `task_cancel`, `t3_thread_send`, `link_pull_request`,
  `watch_pull_request`, `unwatch_pull_request`, `schedule_task`, `delete_scheduled_task`,
  `t3_pending_request`, `t3_thread_organize`, `orchestrator_capabilities`): najpierw natywnie; brak w sesji
  → fallback `acp-mcp-call` przez `T3_ACP_MCP_NODE`; obie ścieżki zawodzą → needs-human. Bez `sleep`,
  `gh pr checks --watch` i pętli odpytywania.
- PR obserwuje **wątek główny** (orkiestrator albo sesja interaktywna, która otworzyła PR): po
  `link_pull_request` woła `watch_pull_request` przed końcem tury. **Dziecko delegowane nigdy nie woła
  `watch_pull_request` i nie merguje.**

## 1. Sesja ticketu

Przed pierwszym `delegate_task` checkout orkiestratora stoi na `origin/<BASE>` (procedura, Start nocy krok 4),
bo `isolation: worktree` bierze jego `HEAD`.

`delegate_task`:
- `isolation: "worktree"`, `mode: "async"`, `role: "general"`;
- `title`: branch z planu (`<typ>/<N>-<slug>`); T3 wyprowadza z niego nazwę brancha worktree;
- `clientRequestId`: `<nazwa katalogu CTX>-<N>` (ponowienie nie tworzy drugiego dziecka);
  po limicie providera: `<nazwa katalogu CTX>-<N>-zapas-<i>` (`i` = `index` z `kit-ai run limit`); nowa sesja
  po pauzie: `<nazwa katalogu CTX>-<N>-wznowienie-<pauzy ticketu>`;
- `target`: `implement.target` z planu: `providerInstanceId`, `model`, `options` jako obiekt
  `{<id>: <value>}` (lista `{id, value}` z Profilu);
- `task`: „Wykonaj procedurę `issue-run-ticket`” + zlecenie z procedury (`delegate_task` nie ma `cwd`;
  ścieżki podajesz w treści) + zgoda na dalszą delegację.

Z wyniku zapisz `kit-ai run set --ctx <CTX> #N task=<taskId> thread=<childThreadId>`. Wynik nie ma ścieżki
worktree: od razu `t3_thread_read(threadId: <childThreadId>, limit: 1)` → `worktree=<thread.worktreePath>`;
pusta → zapis przy następnym ticku albo z hand-backu (do tego czasu tick liczy postęp ze stanu ticketu).
Pole `link` wyniku to link do wątku w komentarzu needs-human.

## 1a. Review

`delegate_task` z `role: "review"`, `mode: "wait"` (`timeoutMs` ≤ 45000; przekroczenie nie anuluje
review — kończysz turę i czekasz), `isolation: "shared"`, `target` = `review.target` z planu. `task`: worktree
i branch ticketu, `git diff origin/<BASE>...HEAD`, skille review z procedury, tabela
`Severity | Location | Finding | Fix` + wiersze Spec, „nie edytuj plików”, `Język wyjścia: <language>`.
Findingi do sesji ticketu: `t3_thread_send(threadId: <thread>, message: <tabela>)`.

## 2. Targety i limity

- Raz na noc `orchestrator_capabilities`: `providerInstanceId` i `model` z planu muszą tam być (brak →
  needs-human tego ticketu, bez cichej zamiany). Wykonawca `opencode`: najpierw instancja `opencode2`, gdy
  wyłączona albo nieobecna — `opencode`.
- Limit (429 / quota / „session limit”) sesji albo review → `kit-ai run limit` wg procedury: `fallback` = nowe
  `delegate_task` na `target` z wyniku z sufiksem `-zapas-<i>`; `paused` = żadnego `delegate_task` na tym kliencie
  do `resume #N` z ticku; `halt` = koniec nocy. Wznowienie: `t3_thread_send(threadId: <thread>, message: „limit minął,
  kontynuuj”)`; `task_status` pokazuje zakończone dziecko → nowe `delegate_task` „kontynuuj z brancha `<branch>`”.

## 4. Czekanie i PR

- Po każdej delegacji kończysz turę. Budzi Cię: koniec delegata, `watch_pull_request` (checks, komentarz,
  review), tick nocy (§4b). Bez odpytywania `task_status` w pętli.
- `t3_pending_request(action: "list")` po każdej delegacji i przy ticku: automatycznie zatwierdzasz tylko
  zaufanie do worktree utworzonego przez tę noc (ścieżka = `worktree` ticketu). Każdy inny dialog → needs-human.
- Hand-back z URL PR: `link_pull_request` (pełny URL), `watch_pull_request`, `kit-ai run set … status=pr pr=<URL>`.
  T3 sprawdza obserwowany PR co ~2 min i budzi wątek przy padniętych checkach, zielonych wymaganych checkach,
  nowych komentarzach i review, konflikcie, merge albo zamknięciu. Obserwacja wygasa po 10 wybudzeniach samymi
  komentarzami albo 8 błędach odczytu — tick (§4b) przy `status=pr` bez wybudzenia sprawdza PR i woła
  `watch_pull_request` ponownie.
- Czerwone CI: log (`gh run view <id> --log-failed`, ostatnie ~80 linii) do sesji ticketu przez
  `t3_thread_send`; `rounds+=1`. Brak checks przy hoście `vps` → needs-human, bez merge.
- Karty `.ai/integration-*.md`: uwagi bota review z karty traktujesz jak findingi review (§1a).

## 4a. Merge po zielonym CI (tylko wątek główny)

1. Bramki z procedury (`kit-ai gates --format json` w worktree ticketu: `auto_merge`, Spec bez `niespełnione`,
   brak „bez merge” w celu). Nie przechodzi → needs-human albo PR otwarty; bez merge.
2. Odczytaj PR tuż przed merge (`gh pr view <PR> --json headRefOid,mergeable,statusCheckRollup`) i merguj ten head:
   `gh pr merge <PR> --merge --match-head-commit <headRefOid>` (T3 też odrzuca merge, gdy head przesunął się od odczytu).
3. Komentarz `## Final report (issue-run) — #<N>` na PR, `gh issue close <N>` z linkiem.
4. Sprzątanie (§5).

## 4b. Tick nocy

Na starcie nocy jeden cykliczny `schedule_task`: `schedule: {type: "interval", everyMs: 3600000}`,
`bindToCurrentThread: true`, `clientRequestId: <nazwa katalogu CTX>-tick` (ponowienie z tym samym kluczem
zwraca istniejące zadanie), `title: "issue-run tick <nazwa katalogu CTX>"`, `prompt`:
„Tick nocy: uruchom `kit-ai run tick --ctx <CTX>` i postępuj wg `/issue-run`: `ok` → jedna
linia, bez narzędzi; `resume #N (<stan>)` → wznów ticket (§2); `stuck #N` → szturchnij sesję; `cancel #N` →
`task_cancel` i needs-human; `halt` → koniec nocy; `koniec` → usuń ten tick.” Zapisz `kit-ai run set --ctx <CTX> tick=<scheduledTaskId>`.
Ticket `working` bez `worktree`: przy ticku najpierw `t3_thread_read` dziecka i `worktree=<worktreePath>`, gdy już jest.

Tick nie wznawia orkiestratora po Stop ani błędzie: tick zakolejkowany w przerwanej turze czeka, kolejne
kończą się `failed`, a wątek rusza dopiero po wiadomości z zewnątrz (próba #780). Dlatego drugi
`schedule_task` = watchdog: `everyMs: 1800000`, `bindToCurrentThread: false`, `freshSession: true`,
`clientRequestId: <nazwa katalogu CTX>-watchdog`, `prompt`: „Watchdog nocy: `t3_thread_read(threadId:
<T3CODE_THREAD_ID orkiestratora>, limit: 1)`, potem `kit-ai run watchdog --ctx <CTX> --status <thread.status>`:
`ok` → jedna linia; `resume (…)` → `t3_thread_send(threadId: <orkiestrator>, mode: "auto", message: „Wznów noc:
`kit-ai run show --ctx <CTX>` i kontynuuj wg /issue-run”)`; `halt`/`koniec` →
`delete_scheduled_task` ticku i tego watchdoga.” Zapisz `watchdog=<scheduledTaskId>`. Koniec nocy:
`delete_scheduled_task` ticku i watchdoga, dopiero potem ewentualne `settle` wątku orkiestratora
(archiwizacja wątku z żywym zadaniem psuje jego biegi).

Host T3 musi działać przez całą noc (bez uśpienia i wyłączenia): zadania i wybudzenia biegną tylko na
żywym serwerze T3. Zatrzymanie (Stop) wątku orkiestratora zatrzymuje też jego dzieci.

## 5. Sprzątanie po MERGED

1. `unwatch_pull_request` dla PR (także po needs-human i przed końcem nocy dla każdego obserwowanego PR).
2. `node .ai/worktree.mjs remove <worktree>`; odmowa → wpis w raporcie.
3. `git branch -d <branch>`; odmowa → wpis w raporcie, nigdy `-D`.
4. `t3_thread_organize(action: "archive", threadId: <thread>)`.
