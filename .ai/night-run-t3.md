# Karta transportu T3 Code dla /night-run

Karta transportu dla procedury `/night-run` w środowisku T3 Code (plik instalowany jako `.ai/night-run-t3.md`).
Zastępuje transport procedury `/night-run` (uruchamianie i nadzór zadań, sprzątanie, raportowanie), nie zmienia kroków procedury zlecenia ticketu (`night-run-ticket`).

## 0. Jednolita reguła wywołań narzędzi T3 Code (natywne i fallback ACP)

Wykrycie T3 (karta w użyciu): wyłącznie zmienna środowiskowa `T3CODE_THREAD_ID` (ustawiona w claudeAgent i antigravity). Nie wykrywaj po liście narzędzi `t3_*` ani po `T3_ACP_MCP_NODE`; `T3_ACP_MCP_NODE` jest wyłącznie mechanizmem fallbacku `acp-mcp-call` (pkt 2). Reguła dotyczy każdego providera.

Od startu do sprzątania (także po utworzeniu PR przez `gh pr create`) każde wywołanie narzędzia środowiska T3 Code (`delegate_task`, `task_status`, `task_cancel`, `t3_thread_send`, `link_pull_request`, `watch_pull_request`, `unwatch_pull_request`, `schedule_task`, `t3_pending_request`, `t3_thread_organize`, `write_pull_request_guides` (wołane po otrzymaniu hand-backu z URL PR), `orchestrator_capabilities`) obowiązuje jednolita hierarchia wywołań:
1. **Narzędzie natywne:** w pierwszej kolejności sprawdzasz i uruchamiasz narzędzie natywne dostępne w sesji.
2. **Fallback `acp-mcp-call` przez `T3_ACP_MCP_NODE`:** gdy narzędzia natywnego brak w sesji, obowiązuje OBOWIĄZKOWY fallback przez wywołanie `acp-mcp-call` za pośrednictwem środowiska Node ze zmiennej `T3_ACP_MCP_NODE` (oraz `T3_ACP_MCP_ENTRYPOINT`, gdy jest ustawione): nazwa narzędzia + argumenty w formacie JSON. Konkretny format wywołania helpera potwierdza środowisko T3 (w karcie przyjęte jako założenie, nie fakt zweryfikowany). Obowiązuje bezwzględny zakaz raportowania „`watch_pull_request niedostępne`” bez uprzedniej próby wywołania przez fallback `acp-mcp-call`.
3. **Fail-closed (`needs-human`):** gdy obie ścieżki (narzędzie natywne oraz fallback `acp-mcp-call`) zawiodą → natychmiastowy jawny stan `needs-human` (fail-closed); zakaz `sleep`, zakaz `gh pr checks --watch`, zakaz pętli odpytywania. Wyjątek timera: dla `schedule_task`, przy obu zawodnych ścieżkach, użyj timera środowiska; `needs-human` dopiero, gdy brak także timera.

**Obowiązkowy check i podział ról przy obserwacji PR:**
- Po `link_pull_request` wątek główny (orkiestrator night-run albo sesja interaktywna, która wywołała git-end; interaktywnie bez merge) woła `watch_pull_request` (natywnie lub przez fallback `acp-mcp-call`) obowiązkowo przed końcem tury.
- Dziecko ticketu (sesja delegowana) NIGDY nie woła `watch_pull_request` (delegated children never watch; niezależnie od providera): obserwację CI przejmuje wątek główny, także przy pracy single-ticket lub inline w T3.

## 0a. Siatka bezpieczeństwa

- Orkiestrator w T3 nie uruchamia testów ani bramek (powtórzenie zasady z `night-run.md`: orkiestrator nie odpala testów, bo jego kontekst ma zostać mały).
- Każda komenda w tle (orkiestrator, sesja ticketu, wykonawca) ma jawny `timeout`; komenda w tle bez `timeout` nie startuje.
- Przy każdym `delegate_task` i przy każdym hand-backu zakładasz jednorazowy `schedule_task` na 60 min (`schedule: {type: 'once', runAt: <teraz + 60 min>}`), który wybudza orkiestratora. Zaraz po `delegate_task` zapisujesz w `## Stan` linie `postep:` z odciskiem startowym i `brak-postepu: #<N> 0` (§3).
- Na starcie nocy zakładasz cykliczny watchdog wątku orkiestratora (§4b), sprzątasz go przy zakończeniu nocy i odtwarzasz po wznowieniu orkiestratora po restarcie albo przerwaniu sesji. Wznowienie wywołane przez watchdog nie zmienia zadania.
- Po wybudzeniu z takiego `schedule_task` czytasz `## Stan` i wołasz `task_status` delegata. Stan inny niż `working` albo `waiting_for_children` (hand-back, błąd, przerwanie) nie uzbraja wybudzenia; obsługujesz go wg §1, §1a, §3 i §3a. Przy `working` albo `waiting_for_children` liczysz odcisk postępu i porównujesz go z `postep:` i `brak-postepu:` (punkty niżej), potem uzbrajasz kolejny jednorazowy `schedule_task` na 60 min (`clientRequestId`: `<katalog CTX>-wake-<N>-<ts>`, gdzie `ts` to wynik `date -u +%s`, rosnący; prompt zawiera wpisane wprost `#<N>`, ścieżkę `<CTX>` i `ts`), chyba że kończysz ticket needs-human (punkty niżej: `k` ≥ 2, błąd steer, `m` ≥ 2).
- Postęp = nowy commit albo push na branchu ticketu (`git log` brancha ticketu), zmiana stanu PR albo zmiana WIP w worktree ticketu (w tym treść plików nieśledzonych). Odcisk: `ODCISK=$(set -o pipefail; { git -C "<worktree>" rev-parse HEAD && git -C "<worktree>" status --porcelain && git -C "<worktree>" diff HEAD && git -C "<worktree>" ls-files -o --exclude-standard -z | xargs -0 -r sha256sum && gh pr list --head "<typ>/<N>-<slug>" --state all --json number,state -q '.[] | "\(.number) \(.state)"'; } | sha256sum | cut -c1-12) || ODCISK=ERR`. `ERR` = błąd odczytu: nie wiadomo, czy jest postęp. Ścieżkę `<worktree>` bierzesz z wyniku `delegate_task`; po wznowieniu orkiestratora z `git worktree list --porcelain` (wpis z gałęzią `refs/heads/<typ>/<N>-<slug>`).
- Porównanie z `postep:` i `brak-postepu:` (k = liczba wybudzeń bez postępu z rzędu; brak linii = 0):
  - Błąd odczytu (`ODCISK=ERR`): ponawiasz odczyt raz; nadal `ERR` → nie zmieniasz `postep:` ani `brak-postepu:`; `m` = poprzednie `m` + 1 i zapisujesz `blad-odcisku: #<N> <m>` (brak linii = 0). `m` = 1 → uzbrajasz wybudzenie bez `t3_thread_send` i bez `task_cancel`. `m` ≥ 2 → needs-human bez `task_cancel`, bo stan dziecka jest nieznany (karta eskalacji z polem `Wątek T3:`). Błąd odnotowujesz w raporcie;
  - poprawny odcisk (inny niż w `postep:` albo równy) → zapisujesz `blad-odcisku: #<N> 0`, dalej jak niżej;
  - odcisk inny niż w `postep:` → postęp: zapisujesz `postep: #<N> <ODCISK> <ISO UTC>` (czas wykrycia) i `brak-postepu: #<N> 0`, uzbrajasz wybudzenie;
  - odcisk równy `postep:` → brak postępu w tym wybudzeniu; `k` = poprzednie `k` + 1:
    - `k` = 1 → `t3_thread_send` (`threadId: <childThreadId>`, `mode: steer`) z prośbą o krótki stan i kontynuację, np. „Podaj krótko stan i co zostało; kontynuuj i zapisuj WIP albo commit.”. Steer udany → zapisujesz `brak-postepu: #<N> 1` i uzbrajasz wybudzenie. Steer nieudany na obu ścieżkach z §0 (natywna i fallback `acp-mcp-call`) → needs-human od razu (karta eskalacji z polem `Wątek T3:`), bez zmiany `k` i bez `task_cancel`; kolejnego wybudzenia nie uzbrajasz. Gdy zawiodła tylko jedna ścieżka, druga działa → steer udany;
    - `k` ≥ 2 (drugi brak postępu z rzędu, czyli dwa okna 60 min) → `task_cancel` (`taskId`) i needs-human (przypadek A, karta eskalacji z polem `Wątek T3:`); zapisujesz `brak-postepu: #<N> <k>`; nie uzbrajasz kolejnego wybudzenia. Błąd `task_cancel` → needs-human.

## 1. Sesja ticketu (orkiestrator → dziecko ticketu)

Przed pierwszym `delegate_task` w nocy orkiestrator (po powrocie do bazy, Start nocy §1) w checkoucie, z którego zakłada worktree, wykonuje `git fetch origin` (błąd fetch → needs-human) i sprawdza: `git merge-base --is-ancestor origin/<BASE> HEAD` zwraca 0 i HEAD równa się `origin/<BASE>` (`isolation: worktree` bierze commit HEAD orkiestratora). Inaczej needs-human na starcie nocy, żaden ticket nie startuje, NIGHT-RUN REPORT, koniec.

Orkiestrator nocy uruchamia sesję dla każdego ticketu za pomocą narzędzia `delegate_task`:
- `isolation: worktree` — T3 tworzy izolowane worktree dla sesji ticketu z plikami kita i środowiskiem `.venv` (przygotowanymi przez hak `post-checkout`), a T3 nadaje temu worktree własny branch;
- `mode: async` — uruchomienie asynchroniczne;
- `clientRequestId` — klucz idempotencji złożony z nazwy katalogu CTX i numeru ticketu (np. `<nazwa katalogu CTX>-<numer ticketu>`); ponowienie z tym samym `clientRequestId` nie tworzy drugiego dziecka;
- `target` — z `targets.<host>.<tier night-run-ticket>` z bloku `agents:` w Profilu (gdzie `<host>` to klient sesji orkiestratora, a `<tier night-run-ticket>` to tier procedury `night-run-ticket`, domyślnie `standard`), chyba że cel nocy nadpisuje target sesji ticketu (`night-run-ticket: target <klient>.<tier>`);
- `task` — wskazuje procedurę `night-run-ticket`, podaje parametry zlecenia (baza `<BASE>`, ścieżka `<CTX>`, nazwa brancha `<typ>/<N>-<slug>` (ta sama wartość co `title`; sesja ticketu jej nie wyprowadza), handoffy blokujących, treść issue, reguły) i wprost zezwala na dalszą delegację (sesja ticketu ma pełne prawo delegować implementację i podzadania);
- `role: general`, `title: "<typ>/<N>-<slug>"` — tytuł to nazwa brancha z konwencji kita (`/git-start`, np. `feat/475-enforce-branch-naming`), z której T3 wyprowadza nazwę brancha worktree; nie wolny tekst.

Sesja ticketu zaraz po starcie (przed `/git-start #<N>`) najpierw sprawdza bazę: `git fetch origin` (błąd fetch → needs-human); niepusty `git status --porcelain` (brudne worktree) → needs-human; gdy `git merge-base --is-ancestor HEAD origin/<BASE>` zwraca 0 i `git status --porcelain` jest pusty, wykonuje `git merge --ff-only origin/<BASE>` (inny PR zmergował się po utworzeniu worktree); potem `git merge-base --is-ancestor origin/<BASE> HEAD`. Niezerowy kod wyjścia (rozbieżna historia albo brudne worktree; baza się nie zgadza → needs-human): bez zmiany nazwy, bez ponownego użycia brancha, ticket nie jest kontynuowany. Potem sprawdza `git branch --show-current`. Gdy T3 nadało inną nazwę niż `<typ>/<N>-<slug>` z `task`, natychmiast wykonuje `git branch -m <typ>/<N>-<slug>` (przed pierwszym commitem i push), żeby PR powstał pod nazwą z konwencji. Pusty wynik (odłączony HEAD) → `git switch -c <typ>/<N>-<slug>`. Branch o tej nazwie już istnieje (odmowa `-m`) → needs-human, nigdy `-M`. Potem `/git-start` użyje aktywnego brancha `<typ>/<N>-<slug>` zamiast tworzyć nowy.

PR sesji ticketu (`gh pr create`, krok 6 `night-run-ticket`) dostaje wszystkie etykiety issue flagami `--label`; etykiety procesowe stanu (`ready-for-agent`, `ready-for-human`, `needs-info`, `needs-triage`, `wontfix`) są odrzucane. Tytuł PR to czysty Conventional Commit po angielsku opisujący zmianę domenową, bez prefiksu `(night-run)`.

Sesja ticketu tworzy PR w kroku 6 i zwraca jego URL dopiero w hand-backu, więc orkiestrator woła `write_pull_request_guides(pullRequests: [{url: "<URL PR>"}])` po otrzymaniu hand-backu z URL PR, nie w trakcie review, żeby w zakładce PR Guide w T3 Code powstał przewodnik po zmianach PR.

Limit providera (429 / quota) w sesji ticketu albo wykonawcy → bez cichej zmiany providera. Rotacja jest dozwolona tylko wtedy, gdy parametry nocy podają zapasowego wykonawcę (`zapas: <wykonawca> <model>`): kolejne zadania dostają `target.providerInstanceId` i `target.model` z tego parametru; działa w obie strony (`antigravity` ↔ `claudeAgent`), ale tylko na podstawie parametru. Alternatywnie w procedurze night-run orkiestrator wykonuje jeden krok w dół łańcucha zapasowych modeli z Profilu (`targets`, #515), bez pytania i bez needs-human. Sesja ticketu, która dostała limit, startuje raz od nowa przez `delegate_task` na zapasie z `clientRequestId` o sufiksie `-zapas`; nowy `taskId` sesji zastępuje stary w `## Stan`. Po ponowieniu na zapasie orkiestrator zapisuje w `## Stan` użytego wykonawcę i model (`zapas: <wykonawca> <model>`). Ponowienie po limicie wykonawcy wykonuje sesja ticketu na zapasie; wpis `## Stan` pozostaje bez zmian (`taskId` sesji ticketu). Pola `night-run.clean-slate` z Profilu mają pierwszeństwo przed zapasem (sekcja 7). `zapas` z tym samym providerem co bieżący albo bez modelu → needs-human. Bez parametru `zapas` limit → needs-human (chyba że Profil podaje łańcuch zapasowych modeli). Limit także na zapasowym (wyczerpanie obu providerów) → needs-human, bez pauzy, `sleep`, `ScheduleWakeup` ani odpytywania o reset limitu; wznowienie robi człowiek.

## 1a. Review i wznowienie (orkiestrator)

- Review robi wyłącznie orkiestrator; sesja ticketu nie robi review.
- Review = `delegate_task` orkiestratora: `role: review`, `mode: wait`, `isolation: shared`; katalog pracy to worktree ticketu (`delegate_task` nie ma pola `cwd`, więc ścieżkę worktree i branch podajesz w `task`); target wg §2.
- `task`: skille review z argumentów, w kolejności z argumentów, z linią `Język wyjścia: <language>`; wynik w tabeli `Severity | Location | Finding | Fix`.
- `timeoutMs` (maks. 45 s) nie anuluje review; przy przekroczeniu nie odpytujesz w pętli (§4).
- Wznowienie sesji ticketu z tabelą findingów: `t3_thread_send` (`threadId: <childThreadId>`, `message: <tabela findingów>`) zamiast `SendMessage`.

## 2. Wykonawca implementacji (z sesji ticketu)

Gdy ticket wymaga delegowania wykonawcy implementacji (kroki 2–3 w `night-run-ticket`):
- delegowanie wykonuje sesja ticketu (z sesji ticketu), a nie główny orkiestrator nocy;
- wywołanie `delegate_task`:
  * `isolation: shared` — wykonawca pracuje w checkoucie sesji ticketu, na branchu roboczym sesji ticketu z `/git-start`;
  * `mode: async`;
  * `task` — specyfikacja zadania implementacyjnego, testy z timeoutem, log postępu w CTX oraz obowiązkowy hand-back.
- wykonawca bez commita i bez hand-backu, z WIP w worktree: gdy wykonawca zakończy zadanie bez commita i hand-backu, ale pozostawi niezacommitowane zmiany (WIP) w worktree, sesja ticketu odpala testy lokalne; przy zielonych testach sesja commituje zmiany (`git commit`), gdy weryfikacja ukończenia zadania potwierdzi zgodność z issue; przy czerwonych testach lub nieukończonym zadaniu (przy czerwonych testach daje wykonawcy dokładnie jedną ponowną próbę); po ponownej próbie sesja weryfikuje testy i ukończenie zadania (także gdy powstał commit): brak zielonych testów lub nieukończone zadanie → przejście do następnego modelu w łańcuchu; zielone testy, ukończone zadanie i niecommitowany WIP → sesja commituje zmiany (`git commit`);

### Mapowanie modeli na `target`

Parametry nocy `implementacja: <wykonawca> <model>; review: <wykonawca> <model>` sesja ticketu tłumaczy na obiekt `target` w `delegate_task` (osobno dla implementacji i dla review):

| `<wykonawca>` | `providerInstanceId` | `model` (przykład) | `options` (przykład) |
|---------------|----------------------|--------------------|----------------------|
| `claude` | `claudeAgent` | `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` | `[{id: "effort", value: "medium"}]` |
| `codex` | `codex` | model z listy providera | `[{id: "reasoningEffort", value: "medium"}]` |
| `antigravity` | `antigravity` | model z listy providera | `[{id: "thought_level", value: "high"}]` |
| `opencode` | `opencode` | `<provider>/<model>` z listy providera, np. `opencode/deepseek-v4.1-flash-free` | `[{id: "variant", value: "high"}]` |

Przykład: `review: claude claude-haiku-5-5` → `target: {providerInstanceId: "claudeAgent", model: "claude-haiku-5-5"}` (bez wpisu w profilu).
- konfiguracja w `.ai/project.profile.yaml`: jeśli profil projektu zawiera blok `targets.<wykonawca>.<tier>` (gdzie tier to `light`, `standard`, `heavy`), orkiestrator bierze pola wpisu (`providerInstanceId`, `model`, `options`) tak, jak je wpis podaje (domyślnie `standard` dla implementacji, `heavy` dla review); pole podane jawnie w parametrze nocy nadpisuje wpis (tylko to pole, np. `review: claude claude-haiku-5-5` zmienia `model`, reszta wpisu zostaje); przejęcie ticketu w T3 bierze `targets.<klient sesji ticketu>.takeover` (zasady w sekcji 3a); jawny parametr nocy ma zawsze pierwszeństwo przed konfiguracją w profilu;
- przed pierwszym `delegate_task` w sesji: `orchestrator_capabilities`; nazwy modeli i `options` z wpisu profilu albo parametru nocy sprawdzaj w jego wyniku, nie z pamięci; brak w wyniku → needs-human; `providerInstanceId` z wpisu profilu, a bez wpisu z tabeli (nazwa domyślna) — ta reguła dotyczy też wpisu profilu: gdy w wyniku `orchestrator_capabilities` ta instancja jest wyłączona albo jej nie ma → needs-human; nie wybieraj innej instancji tego samego `driverKind`, nawet gdy włączona jest dokładnie jedna (np. `opencode2`);
- options: z wpisu profilu albo z parametru nocy (np. `@poziom`, `#wariant` w nazwie modelu lub parametr `effort:` / `variant:`); parametr nocy zastępuje całą listę `options` wpisu, a bez parametru obowiązuje lista z wpisu; gdy provider wymaga opcji, a wpisu brak, użyj jego `default`; poziom wysiłku orkiestrator tłumaczy na właściwą opcję providera: `id: "effort"` (Claude), `id: "variant"` (OpenCode), `id: "thought_level"` (Antigravity), `id: "reasoningEffort"` (Codex); brak wskazanego poziomu i brak `options` we wpisie → pomiń `options` (provider używa wartości `default` z `orchestrator_capabilities`); brak `<model>` w parametrze i we wpisie → pomiń pole `model` (domyślny model providera);
- provider albo model niedostępny → needs-human, bez cichej zamiany na inny model i bez fallbacku na natywne narzędzia.

### Komendy kita na targetach z Profilu i nadpisania targetu w T3

W T3 Code sesja ticketu i komendy kita w night-run działają na `targets.<klient hosta>.<tier>` z bloku `agents:` w Profilu, także u klientów bez plików agentów (Antigravity, Codex), a cel nocy może nadpisać target kroku, komendy albo skilla review składnią `<krok|skill>: target <klient>.<tier>`:
- **Klienci bez plików agentów (Antigravity, Codex):** komendy kita (`/git-*`, `/review-*`, inne z `agents:`) dostają tier z `agents:` → `targets.<host>.<tier>` (np. `git-start` w `agents.light` w wątku antigravity → `targets.antigravity.light`). „Różny target” = różny `providerInstanceId` albo `model` od targetu sesji → `delegate_task` (`isolation: shared`, `mode: wait`); równe `providerInstanceId` i `model` (różnica tylko w `options`) → wykonanie inline, bez nowego wątku; w raporcie `options sesji`.
- **Claude i OpenCode:** natywny agent z frontmatterem (bez `delegate_task` z tieru); `delegate_task` tylko przy nadpisaniu z celu na innego providera (np. `git-start: target antigravity.light` w wątku Claude). Nadpisanie na tego samego providera z innym modelem: w Claude natywny `Agent` z parametrem `model` (alias wyprowadzony z id modelu; brak aliasu → `needs-human` na starcie nocy), w OpenCode → `delegate_task`.
- **Nadpisanie z celu:** składnia `<krok|skill>: target <klient>.<tier>` (np. `implementacja: target antigravity.light`, `git-start: target claude.light`, `/kit-ai:review-edge: target claude.heavy`, `/tdd: target claude.standard`). Nadpisanie ma pierwszeństwo przed tierem. Nieznany klient lub tier, skill spoza listy skilli klienta z targetu (nazwa wg mapowania komend w T3), skill z `disable-model-invocation` (np. `/implement`) albo target nieobecny w `orchestrator_capabilities` → `needs-human` na starcie nocy.
- **Konflikt form:** `<komenda>: model <nazwa>` i `<komenda>: target …` dla tej samej komendy naraz → `needs-human` na starcie nocy.

## 3. Stan i wznawianie

- Identyfikator zadania `taskId` i identyfikator wątku `childThreadId` zwrócone przez `delegate_task` zostają zapisane w `## Stan` w pliku CTX (`ticket: #<N> taskId: <taskId> childThreadId: <childThreadId>`);
- `task_status` przy wznowieniu po restarcie albo przerwaniu sesji orkiestratora oraz przy każdym wybudzeniu z §0a (odpytanie po zapisanym `taskId`); poza tym go nie wołasz; `childThreadId` wznowienie odczytuje z tego samego zapisu i przekazuje do kroku 5 sekcji 5 (`t3_thread_organize` z `threadId`);
- Linia `postep: #<N> <odcisk> <ISO UTC>` niesie odcisk ostatniego wykrytego postępu i czas jego wykrycia (§0a). Zapisujesz ją przy `delegate_task` (odcisk startowy) i przy każdym wykrytym postępie; przy braku postępu jej nie zmieniasz. Linia `brak-postepu: #<N> <k>` niesie liczbę wybudzeń bez postępu z rzędu (§0a); zapisujesz ją przy `delegate_task` (`0`), przy każdym wybudzeniu bez postępu i przy postępie (`0`). Linia `blad-odcisku: #<N> <m>` niesie liczbę kolejnych wybudzeń z błędem odczytu odcisku (§0a); zapisujesz ją przy każdym błędzie i przy poprawnym odcisku (`0`).
- ponowienie wywołania z tym samym `clientRequestId` nie tworzy drugiego dziecka.
- nadpisując `## Stan`, najpierw czytasz aktualny plik i zachowujesz linie `coderabbit-rundy:`, `postep:`, `brak-postepu:`, `blad-odcisku:`, `orchestrator-thread:`, `watchdog-t3-start:`, `watchdog-t3:`, `okno-koniec:` i `pr-watch:` (zasada z `night-run`); przy `--parallel` dodatkowo zachowujesz `fala:` i `merge-kolejka:` oraz linie per ticket z §8.

- Karta eskalacji needs-human (sekcja „Karta eskalacji” w `night-run`): pole `Wątek T3:` to wartość pola `link` z wyniku `delegate_task` sesji ticketu, wstawiona dosłownie.

## 3a. Przejęcie w T3

Przejęcie ticketu (wg `LIMIT: przejmij`, gdy wykonawca padł na limicie) robi `delegate_task` orkiestratora, nie narzędzie `Agent` z aliasem:
- `role: general`, `mode: async`, `isolation: shared`: praca w checkoucie sesji ticketu (ten sam worktree i branch, z WIP).
- `target`: `targets.<klient sesji ticketu>.takeover` (`providerInstanceId`, `model`, `options` z wpisu Profilu); klient to provider sesji ticketu w kluczu `targets` (np. `claude`); brak wpisu = kopia `standard` tego klienta; wykonawca, który padł, nie jest brany; klient bez `standard` i bez `takeover` → needs-human; jawny alias `przejęcie: <alias>` z tekstu celu nadpisuje tylko `model` (ID z `orchestrator_capabilities`; brak → needs-human).
- `clientRequestId`: `<nazwa katalogu CTX>-<numer ticketu>-takeover`; ponowienie z tym samym kluczem nie tworzy drugiego przejęcia.
- `task`: stan z `## Stan`, WIP w worktree, log postępu w CTX, obowiązkowy hand-back.
- Po `delegate_task` zapisujesz nowy `taskId` i `childThreadId` w `## Stan` (jak przy Clean Slate, sekcja 7); po hand-backu obowiązuje siatka z sekcji 0a.

## 4. Watchdog i cron

- watchdog i cron pominięte: w środowisku T3 nie uruchamia się skryptu `.ai/night-run-watchdog.sh` ani `CronCreate` (T3 samodzielnie zarządza cyklem życia zadań i wątków w tle). Jedynym watchdogiem w T3 jest cykliczny `schedule_task` z §4b.
- oczekujące prośby: orkiestrator sprawdza `t3_pending_request(action: 'list')` po każdym `delegate_task` i przy każdym wybudzeniu i automatycznie zatwierdza (`action: 'respond'`) wyłącznie pytanie o zaufanie do worktree utworzonego przez tę noc (ścieżka pod katalogiem worktree T3 tego uruchomienia, porównana ze ścieżką worktree sesji ticketu z wyniku `delegate_task`; brak pewności dopasowania → needs-human). Każdy inny oczekujący dialog (także uprawnienia narzędzi) nie jest zatwierdzany automatycznie: ticket → needs-human z opisem dialogu w raporcie.
- nasłuch PR reaktywny, zamiast pętli `gh pr checks --watch` (ani `sleep`, `Monitor`, `CronCreate` i watchdog): po hand-backu z URL PR orkiestrator woła `link_pull_request` z pełnym URL PR (idempotentnie, także gdy dziecko już linkowało), potem `watch_pull_request`; T3 wybudza orkiestratora po zakończeniu checków albo przy nowym komentarzu lub review, a orkiestrator kończy turę zamiast czekać; gdy checki zakończą się, a review bieżącego head commita jeszcze nie nadeszło (wynik `null`), orkiestrator uzbraja jednorazowy timer na limit czasu oczekiwania na review (10–15 min, np. narzędziem `schedule_task` lub timerem środowiska), aby po upływie limitu podjąć autonomiczną decyzję wg `git-end` (brak review po limicie), nawet gdy bot nie odezwie się wcale; ten sam mechanizm budzi orkiestratora na koniec pauzy po `Review rate limited` (sekcja 5); wcześniejsze wybudzenie z `watch_pull_request` anuluje timer (definitywnie, gdy review nadeszło; gdy po wybudzeniu review nadal ma wynik `null` dla tego samego head, orkiestrator uzbraja timer ponownie na czas pozostały do pierwotnego terminu, bez restartowania limitu od nowa; push nowego head otwiera nowe oczekiwanie z pełnym limitem 10–15 min);
- Zakaz odpytywania w pętli: orkiestrator nie odpytuje w pętli (`task_status`, `t3_pending_request`), nie używa `sleep` ani `Monitor`; po każdym uruchomieniu czeka na wybudzenie (zdarzenie delegacji, `watch_pull_request`, `schedule_task`) i kończy turę.
- `unwatch_pull_request` po `MERGED`, po decyzji needs-human dla PR i przed końcem nocy (NIGHT-RUN REPORT) — na każdym PR, który orkiestrator obserwuje.
- Po `watch_pull_request` zapisujesz w `## Stan` linię `pr-watch: <URL PR>`; po `unwatch_pull_request` usuwasz ją. Watchdog (§4b) traktuje obecność tej linii jako trwające oczekiwanie na PR.

## 4a. Merge i raport po zielonym CI (tylko orkiestrator night-run)

Gdy `watch_pull_request` wybudzi wątek główny z zielonymi checks, a review bieżącego head jest odczytane (§5), wątek główny kończy PR (wyłącznie orkiestrator night-run; interaktywny git-end w T3 nie merguje):
1. Bramka wg `night-run-ticket` »Sprawdzenie przed merge« (fail-closed na `reviewThreads` przez GraphQL, `Nadpisania` `merge-mimo-spec` i `merge-mimo-wątków`, brak review przy R ≥ 1); Spec sprawdza krok 2. Brak zgodności → nie merguj; wróć do §5 albo needs-human (przypadek E).
2. Sprawdzenie przed merge (ta sama procedura co w `night-run-ticket`, transport inny): nowy `delegate_task` (role `review`, `mode: wait`, `isolation: shared`, target jak review w §2) dostaje wiersze Spec z hand-backu ticketu (kryteria z `Kryterium ukończenia` i tabelę Spec z hand-backu), nie z review orkiestratora, oraz numer PR; czyta diff przez `gh pr diff <PR>` (tylko odczyt), bo checkout wątku głównego jest na bazie, nie na branchu PR. Wiersz `niespełnione` (High) → needs-human, bez merge; `niesprawdzalne` nie blokuje.
3. Merge: `pull_request_merge` (T3); w jego braku `gh pr merge <PR> --merge`.
4. Final report: komentarz na PR `## Final report (night-run) — #<N>` (`pull_request_respond` albo `gh pr comment`). Na issue tylko link do niego, potem `gh issue close <N>` (krok 8 `night-run-ticket`).
5. Po MERGED: sprzątanie wg §5 (`unwatch_pull_request`, worktree, branch).

**Czerwone CI i brak checks (przed merge):** czerwone CI → wątek główny przekazuje log CI sesji ticketu przez `t3_thread_send` na `childThreadId` jako runda naprawcza z puli 6 (po pushu, licznik `coderabbit-rundy` w `## Stan`); sesja ticketu zachowuje worktree i gałąź; po poprawce wraca do checks; bez zielonego CI nie merguje. Brak checks po wybudzeniu przy `Host: vps` → needs-human, bez merge.

## 4b. Watchdog wątku orkiestratora (cykliczny `schedule_task`)

Cykliczne zadanie wybudza orkiestratora, gdy główny wątek nocy zakończył się błędem (`failed`), został przerwany (`interrupted`) albo się zawiesił, np. po błędzie kwoty providera. Zakłada je, sprząta i odtwarza orkiestrator; nie należy do sesji ticketu. Nie zastępuje jednorazowego `schedule_task` na 60 min z §0a. Wykrywanie zawieszenia (warunki (a)–(d) w kroku 2 promptu, próg 75 min) i wybudzenie przez `t3_thread_send` są do potwierdzenia testem ręcznym na T3.

- **Start nocy (przed pierwszym `delegate_task`):** w `## Stan` CTX zapisujesz linię `orchestrator-thread: <T3CODE_THREAD_ID>` oraz, gdy cel podał `koniec:`, linię `okno-koniec: <ISO UTC>`. Przy pierwszym założeniu w nocy zapisujesz też linię `watchdog-t3-start: <ISO UTC>`; później jej nie zmieniasz. Potem zakładasz watchdog wg punktu „Założenie”.
- **Założenie:** `schedule_task` z:
  - `schedule: {type: 'interval', everyMs: 1800000}` (co 30 min; `schedule_task` nie przyjmuje składni cron);
  - `bindToCurrentThread: false` i `freshSession: true` (jeden wątek watchdoga na noc, każdy bieg w świeżej sesji);
  - `clientRequestId: <nazwa katalogu CTX>-watchdog-<n>`, gdzie `n` to numer założenia w tej nocy, od 1 (ponowienie z tym samym kluczem zwróciłoby usunięte zadanie; niezweryfikowane na T3: zwrócone `scheduledTaskId` może być istniejącym zadaniem z tym samym `clientRequestId`);
  - `title: "night-run watchdog <nazwa katalogu CTX> #<n>"`;
  - bez pola modelu: zadanie działa na domyślnym modelu sesji;
  - `prompt`: treść z punktu „Prompt watchdoga” z pełną ścieżką CTX, numerem `n=<n>` i tytułem z tego założenia wpisanymi wprost.

  Zaraz po założeniu zapisujesz linię `watchdog-t3:` (punkt „Zapis”), a dopiero potem wywołujesz `list_scheduled_tasks` z zwróconym `scheduledTaskId`: zadanie musi istnieć i być włączone (nazwy pól wyniku niezweryfikowane). Gdy nie, odnotuj to w raporcie i kontynuuj noc bez watchdoga.
- **Zapis (w tej samej turze, zaraz po założeniu):** `scheduledTaskId` zapisujesz w `## Stan` w jednym formacie: `watchdog-t3: <id> (n=<n>, założony <ISO UTC>, interwał 30 min)`. Nic innego nie robisz między założeniem a tym zapisem, żeby nowe zadanie nie widziało starego `n`.
- **Usunięcie poprzedniego zadania (przy wznowieniu nocy po restarcie lub przerwaniu sesji i przed Clean Slate):** gdy linia `watchdog-t3:` istnieje, wykonujesz obowiązkową kolejność: (1) `list_scheduled_tasks` po `scheduledTaskId` z tej linii i odczyt `boundThreadId` (gdy odczyt się nie uda lub brak `boundThreadId`, nie archiwizujesz wątku w kroku 3); (2) `delete_scheduled_task` z `scheduledTaskId` (błąd braku zadania odnotuj i kontynuuj); (3) jeśli w kroku 1 odczytano `boundThreadId`, `t3_thread_organize(action: 'archive', threadId: <boundThreadId>)` (archiwizacja przed `delete_scheduled_task` jest zakazana, bo może zerwać cykl watchdoga). Dopiero potem zakładasz nowe z `n` o jeden większym niż w linii. Po usunięciu dopisujesz do tej samej linii `, usunięty` przed zamknięciem nawiasu; `n` zostaje w linii. Wznowienie wywołane przez watchdog (wiadomość „wznów noc”) nie usuwa i nie zakłada zadania; zadanie zmienia się tylko przy wznowieniu orkiestratora po restarcie lub przerwaniu sesji.
- **Prompt watchdoga** (bieg w świeżej sesji: nie zakładaj, że pamiętasz poprzedni bieg; czytaj ten prompt, `## Stan` i log). Prompt zawiera wpisane przy założeniu `n=<n>`, ścieżkę `<CTX>` i tytuł `night-run watchdog <nazwa katalogu CTX> #<n>`.
  1. Przeczytaj `## Stan` w `<CTX>` i pobierz bieżący czas UTC. Porównaj `n` z linii `watchdog-t3:` z `n=<n>` tego promptu:
     - brak linii `watchdog-t3:` → decyzja `bez-zmian`; nic nie usuwasz i nie wysyłasz;
     - `n` w linii mniejsze od `n=<n>` → to osierocone zadanie albo linia nie została jeszcze zapisana po założeniu nowszego zadania: kończysz bieg bez zapisu do logu i bez zmiany licznika; nic nie usuwasz i nie wysyłasz;
     - `n` w linii większe od `n=<n>` → to zadanie jest zastąpione: znajdź je w `list_scheduled_tasks` po pełnym tytule `night-run watchdog <nazwa katalogu CTX> #<n>` (równość, nie prefiks; nazwy pól wyniku niezweryfikowane), usuń `delete_scheduled_task`, dopisz linię do logu (krok 5) i zakończ (decyzja `usunięto`);
     - `n` równe → bieżące zadanie. Gdy `krok: koniec`, albo bieżący czas ≥ `okno-koniec`, albo od `watchdog-t3-start` minęło 12 h → `delete_scheduled_task` z `scheduledTaskId` z linii `watchdog-t3:`, dopisz linię do logu (decyzja `usunięto`) i zakończ. Brak linii `okno-koniec:` albo `watchdog-t3-start:` oznacza pominięcie danego warunku.

     Usuwasz po pełnym tytule (równość, nie prefiks) tylko własne zadanie z `n` mniejszym od `n` w linii `watchdog-t3:`; przy większym `n` nic nie usuwasz.
  2. Ustal stan wątku orkiestratora: `t3_thread_read` wątku `<threadId>` z linii `orchestrator-thread:`. Gdy stan biegu to `failed` albo `interrupted` (nazwa pola stanu biegu w odpowiedzi `t3_thread_read` niezweryfikowana; stan opisany słownie), ustal `stan=failed` albo `stan=interrupted`. Gdy wątek ma bieg w toku, ustal `stan=ok`. Gdy nie ma biegu i naraz spełnione są cztery warunki zawieszenia, ustal `stan=zawieszenie`:
     - (a) wątek nie ma biegu w toku;
     - (b) dla każdego `taskId` z linii `ticket:` w `## Stan` `task_status` nie zwraca stanu `running` (pole i wartość w odpowiedzi niezweryfikowane; stan opisany słownie);
     - (c) `list_scheduled_tasks` nie pokazuje zadania typu `once` z `runAt` w przyszłości (nazwy pól wyniku niezweryfikowane) i `## Stan` nie ma linii `pr-watch:`; znane ograniczenie: warunek widzi też zadania `once` innych nocy, błąd idzie w bezpieczną stronę (brak wybudzenia);
     - (d) mtime pliku `<CTX>` (`stat -c %Y <CTX>`) jest starszy niż 75 min; gdy `stat` się nie uda, warunek (d) nie jest spełniony.

     W każdym innym przypadku ustal `stan=ok`. Zawieszenie to sytuacja, w której spełnione są naraz wszystkie cztery warunki (a)–(d). Koniec tury w trakcie czekania na delegata albo PR nie jest zawieszeniem: wtedy warunek (b) albo (c) nie jest spełniony.
  3. Licznik nieudanych wznowień: z ostatniego wpisu z własnym `n=<n>` w `<katalog CTX>/watchdog-t3.log` (wpisy z innym `n` pomijasz) bierzesz poprzednie `decyzja` i `nieudane=<k>`. Dla `stan=failed`, `stan=interrupted` albo `stan=zawieszenie`: gdy poprzednia `decyzja` to `wznowiono` albo `tylko-log`, `k` = poprzednie `k` + 1; inaczej `k` = 0. Dla `stan=ok`: `k` = 0.
  4. Wysyłka: gdy stan to `failed`, `interrupted` albo `zawieszenie` i `k` < 3, wyślij `t3_thread_send` do `<threadId>` z `mode: 'auto'` i treścią „wznów noc: przeczytaj `## Stan` w `<CTX>` i wznów od kroku z `## Stan`” (decyzja `wznowiono`). Gdy stan to `failed`, `interrupted` albo `zawieszenie` i `k` ≥ 3, nic nie wysyłaj (decyzja `tylko-log`). W każdym innym przypadku, także przy braku pewności co do stanu, nic nie wysyłaj (decyzja `bez-zmian`). Bezczynność, także oczekiwanie na delegata, nie jest wznowieniem.
  5. Każdy bieg poza osieroconym zadaniem z kroku 1 dopisuje jedną linię do `<katalog CTX>/watchdog-t3.log` (dopisz, nie nadpisuj): `<ISO UTC> n=<n> decyzja=<usunięto|wznowiono|bez-zmian|tylko-log> stan=<ok|failed|interrupted|zawieszenie> nieudane=<k>`. Przy wyjściu w kroku 1 decyzja to `usunięto` albo `bez-zmian` (zależnie od przyczyny), a stan i licznik to `stan=n/d nieudane=n/d`. Watchdog nie zapisuje `## Stan`.
- **Sprzątanie (obowiązkowe):** przy każdym zakończeniu nocy: sukces, `koniec:`, halt albo needs-human całej nocy. Robisz to na początku NIGHT-RUN REPORT w obowiązkowej kolejności: (1) `list_scheduled_tasks` po `scheduledTaskId` z linii `watchdog-t3:` i odczyt `boundThreadId` (gdy odczyt się nie uda lub brak `boundThreadId`, pomijasz archiwizację); (2) `delete_scheduled_task` z `scheduledTaskId`; (3) jeśli w kroku 1 odczytano `boundThreadId`, `t3_thread_organize(action: 'archive', threadId: <boundThreadId>)` (nigdy przed `delete_scheduled_task`). Po usunięciu dopisujesz `, usunięty` do linii `watchdog-t3:` w `## Stan`. Znane ograniczenie: osierocone zadanie (założone, ale bez zapisanej linii `watchdog-t3:`) nie jest sprzątane automatycznie: brak pewności, że zadanie powstało, i niezweryfikowane nazwy pól wyniku `list_scheduled_tasks`. Biega co 30 min i kończy bieg bez zapisu do logu: nie wygasa po `koniec` ani po 12 h, nie zmienia licznika, dopóki człowiek go nie usunie. Usuwa je człowiek po `scheduledTaskId` z wyniku `schedule_task` (w transkrypcji nocy); linia `watchdog-t3:` wskazuje wtedy poprzednie zadanie. Watchdog bez linii `watchdog-t3:` sam siebie nie usuwa.
- **Clean Slate:** patrz §7 — watchdog usuwasz przed Clean Slate, a zakładasz ponownie po kroku 5 z kolejnym `n`.

## 5. Uwagi CodeRabbit i sprzątanie po MERGED

Po wybudzeniu z `watch_pull_request` z nowymi uwagami CodeRabbit (autor `coderabbitai`) orkiestrator przekazuje je sesji ticketu (albo wykonawcy); po pushu poprawki zamyka tylko wątki zaadresowane tą poprawką, przez GraphQL:

```bash
gh api graphql --paginate -F pr=<N> -f owner=<owner> -f repo=<repo> -f query='
query($owner:String!,$repo:String!,$pr:Int!,$endCursor:String){repository(owner:$owner,name:$repo){pullRequest(number:$pr){
  reviewThreads(first:100,after:$endCursor){pageInfo{hasNextPage endCursor}
    nodes{id isResolved comments(first:1){nodes{author{login} path body}}}}}}}'
gh api graphql -f id=<threadId> -f query='
mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}'
```

- repo bez auto review (komentarz bota `does not receive automatic reviews`): po `gh pr create` sesja ticketu wysyła `@coderabbitai full review`, a po każdym pushu poprawki `@coderabbitai review`, wg „Wyzwalacz review bota” w `git-end` (tylko przy `integrations: coderabbit`); bez triggera `watch_pull_request` nie dostanie review;
- `reviewThreads` filtruj po `isResolved: false` i autorze `coderabbitai`; `id` wątku idzie do `resolveReviewThread(input:{threadId:$id})`;
- uwaga niezaadresowana albo odrzucona → wątek zostaje otwarty, z odpowiedzią w wątku (powód), nie zamykany po cichu;
- przed pushem poprawki odczytaj pełną treść wszystkich wcześniejszych review CodeRabbit ze wszystkich stron endpointu reviews (potok ze wszystkich stron jw., bez filtra `commit_id`: `set -o pipefail; gh api --paginate --slurp repos/<owner>/<repo>/pulls/<N>/reviews | jq 'flatten | map(select(.user.login == "coderabbitai[bot]"))'`) i uwagi wymagające działania przekaż sesji ticketu razem z uwagami z wątków;
- przed pushem poprawki w rundzie naprawczej sesja ticketu (albo wykonawca) przegląda całą zmienianą sekcję pod kątem listy znanych klas problemów (aby uwagi sąsiednich fragmentów nie wracały w kolejnych rundach): idempotencja i wznowienie po przerwaniu; kolejność zapisu stanu; polecenia o zakresie globalnym (np. `git worktree prune`); nadpisywanie plików ignorowanych; brak katalogu, rekordu lub pusty wynik; spójność z `git-end`;
- `reviewThreads` nie obejmuje uwag spoza diffu (sekcja „Outside diff range” w treści review) ani uwag ogólnych, a zdarzenie `watch_pull_request` niesie tylko skrócony podgląd komentarza; pełną treść review czytaj ze wszystkich stron (endpoint zwraca domyślnie 30 review na stronę, chronologicznie) przez `set -o pipefail; gh api --paginate --slurp repos/<owner>/<repo>/pulls/<N>/reviews | jq 'flatten | map(select(.user.login == "coderabbitai[bot]" and .commit_id == "<head>")) | last'` (pola `state` i `body`; w REST `user.login` autora `coderabbitai` to `coderabbitai[bot]`, `<head>` to bieżący head commit PR) — wybór ostatniego wpisu po wszystkich stronach, nie po pierwszej; uwagi wymagające działania z tej treści przekazuj sesji ticketu razem z uwagami z wątków;
- niezerowy kod wyjścia potoku (błąd `gh api`) albo pusty wynik → `needs-human` (błąd odczytu review), nigdy „brak uwag”;
- odpowiedź bota `Review rate limited` to pauza, nie brak review: limit 10–15 min nie biegnie i decyzji o braku review nie podejmujesz; orkiestrator uzbraja jednorazowe wybudzenie (tym samym mechanizmem co timer z sekcji 4) na wcześniejszy z terminów: reset z komunikatu bota albo 60 min od pierwszej odpowiedzi `Review rate limited`; po wybudzeniu, gdy reset nadszedł przed upływem 60 min, ta sama komenda idzie ponownie (wysyła ją ta sama strona, która wysłała pierwszą), a w przeciwnym razie stosujesz „Brak review po limicie” z `git-end`;
- wynik `null` → review bieżącego head nie jest jeszcze odczytane: poczekaj na review bieżącego head (wybudzenie przez `watch_pull_request`) i nie przechodź do merge, dopóki go nie odczytasz; limit czasu (maks. 10–15 min) i postępowanie po jego upływie określa `git-end` (także dopuszczalność merge). Limit mierzy orkiestrator od odpowiedzi `Review triggered.` (bez triggera: od wejścia w czekanie); pauza po `Review rate limited` się nie wlicza: w jej trakcie nie kończysz czekania i nie decydujesz o braku review, a po 60 min pauzy stosujesz „Brak review po limicie”. Po upływie limitu nie czekasz dalej i podejmujesz decyzję od razu wg `git-end`: runda 1 (R = 0): bez otwartych wątków bota odnotuj brak review bota w raporcie i przejdź dalej; kolejne rundy (R ≥ 1, w tym R = 6): w kolejnych rundach czekasz z tym samym limitem czasu co w rundzie 1, a `needs-human` (bez merge, także bez otwartych wątków) dopiero po upływie limitu czasu, nie od razu. Bez zdarzenia po upływie limitu decyzja zapada przy najbliższym wybudzeniu (sekcja 4); uwagi wymagające działania z wcześniejszych review nadal przekazuj sesji ticketu;
- bezpieczniki przeciw pętli: oscylacja (ten sam plik i miejsce wraca w nowym wątku 2 razy); brak postępu (liczba uwag actionable nie maleje przez 2 kolejne rundy); eksplozja zakresu (poprawka dotyka plików spoza zakresu PR); gdy po review zostały tylko Minor/nit bez wpływu na działanie: odpowiedź na wątku, resolve mutacją GraphQL (`resolveReviewThread`), PR gotowy do merge, bez nowej rundy naprawczej;

Gdy PR ticketu osiągnie stan `MERGED`:
1. Orkiestrator woła `unwatch_pull_request` dla PR (podpiętego wcześniej przez `link_pull_request`, sekcja 4);
2. Orkiestrator usuwa worktree sesji ticketu: `node .ai/worktree.mjs remove <katalog>`; gdy komenda zgłosi „Ścieżka nie istnieje”, orkiestrator sprawdza rejestrację worktree: `git worktree list` w głównym checkoucie repozytorium; gdy wpisu ticketu nie ma w `git worktree list`, przechodzi do kroku 3; gdy jedynym wpisem oznaczonym `prunable` jest wpis ticketu, uruchamia `git worktree prune` i dopiero potem przechodzi do kroku 3; gdy `prunable` jest także inny wpis, wpis ticketu wskazuje istniejący katalog albo `git worktree prune` się nie uda, sprzątanie zatrzymuje się i trafia do raportu, bez przejścia do kroku 3; inna odmowa zatrzymuje sprzątanie i trafia do raportu;
3. Orkiestrator usuwa lokalny branch ticketu: `git branch -d <typ>/<N>-<slug>` (branch nadany przez T3 po rename z sekcji 1);
4. odmowa -d (`git branch -d` zgłasza błąd / odmowę) -> wpis w raporcie, bez -D (zakaz `-D`, nigdy nie wymuszamy usunięcia przez `-D`).
5. Po krokach 2–4 (także po odmowie `-d` z kroku 4) orkiestrator archiwizuje wątek sesji ticketu: `t3_thread_organize(action: 'archive', threadId: childThreadId)` (`childThreadId` z wyniku `delegate_task` sesji ticketu); historia wątku zostaje w archiwum.

## 6. Pola raportu (NIGHT-RUN REPORT)

W końcowym raporcie nocy (NIGHT-RUN REPORT):
- Czas trwania: czas z wątków (na podstawie metadanych i znaczników czasu z zadań T3);
- Tokeny delegatów: tokeny delegatów „n/d”;
- Model: model „niepotwierdzony”, gdy `executedModel` jest `null` (np. dla wykonawców, w których T3 zwraca `executedModel: null`); kolumna Model podaje target i jego źródło (`tier` / `cel` / `sesja`), a przy równych `providerInstanceId` i `model` z różnicą tylko w `options` odnotowuje `options sesji`.

## 7. Clean Slate

Hand-back `clean-slate` (sekcja „Clean Slate” w `night-run`) → przysługuje wyłącznie przy `clean-slate: on` w argumencie celu (bez `clean-slate: on` Clean Slate nie rusza, sufit wynosi 11 delegacji na ticket (5 + 6); gdy spełniony jest warunek bezpieczeństwa z `night-run`, orkiestrator wykonuje kroki w tej kolejności; każdy zapis w `## Stan` to osobny krok:
1. zapisuje w `## Stan` etap `clean-slate: w toku` ze starym `taskId`, notatką o błędzie X i ścieżce Y oraz ścieżką worktree (`ticket: #<N> clean-slate: w toku, <stary taskId>, <ścieżka worktree>, notatka: <X, Y>`);
2. usuwa worktree ticketu (`node .ai/worktree.mjs remove <katalog>`);
3. zapisuje w `## Stan` etap `clean-slate: worktree usunięty`;
4. woła świeży `delegate_task` jak w sekcji 1, z różnicami:
   - nowy `clientRequestId`: `<nazwa katalogu CTX>-<numer ticketu>-clean-slate`;
   - `title`: `<typ>/<N>-<slug>-clean-slate`;
   - z `night-run.clean-slate` w Profilu (wpis `target` z #515, ref `target: <klient>.<tier>` z opcjonalnymi opcjami/modelem lub `{providerInstanceId, model, options}`): `providerInstanceId` / `provider` → `target.providerInstanceId`, `model` → `target.model`, `options` / `effort` → `target.options` (jako `{id: "effort", value: <effort>}` lub opcje z Profilu); brak sekcji = model ticketu jak dotąd; brak pola = wartość jak w sekcji 1; po rotacji brak pola = wartość z wpisu `zapas: <wykonawca> <model>` w `## Stan` (pola podane w Profilu mają pierwszeństwo);
   - Profil nadpisuje `provider`, a nie podaje `model` → nowe zadanie nie dziedziczy modelu z innego providera: bierze model z konfiguracji wybranego providera (`orchestrator_capabilities`) albo pomija `target.model` (sekcja 2); Profil nie nadpisuje providera: po rotacji provider zapasu zostaje (a model zapasu zostaje tylko wtedy, gdy profil nie podaje `model`); bez rotacji provider i model pozostają jak w sekcji 1;
   - `task` zawiera linię „Clean Slate: użyty”, notatkę zapisaną w kroku 1 oraz linię `coderabbit-rundy: #<N> <R>` z `## Stan`;
5. zapisuje nowy `taskId` i nowy `childThreadId` w `## Stan` w miejsce starych (`ticket: #<N> taskId: <taskId> childThreadId: <childThreadId>`).

Watchdog wątku orkiestratora (§4b) usuwasz przed Clean Slate, zanim wykonasz krok 1, bo wybudzenie w trakcie resetu zdublowałoby ticket — w kolejności z §4b: `list_scheduled_tasks` (odczyt `boundThreadId`; brak lub błąd odczytu = bez archiwizacji) → `delete_scheduled_task` → `t3_thread_organize(action: 'archive', threadId: <boundThreadId>)`, a w `## Stan` dopisujesz `, usunięty` do linii `watchdog-t3:`. Ponownie zakładasz go wg §4b z kolejnym `n` dopiero po kroku 5.

Wznowienie bierze etap, ścieżkę worktree i notatkę z `## Stan`, nie z pamięci sesji:
- etap `clean-slate: w toku` i worktree istnieje → dokończ usunięcie i przejdź do kroku 3;
- etap `clean-slate: w toku` i worktree już nie istnieje → przejdź do kroku 4;
- etap `clean-slate: worktree usunięty` bez nowego `taskId` → przejdź do kroku 4.

Krok 4 przy wznowieniu podaje ten sam `clientRequestId`, więc T3 wznawia zlecenie bez nowego `taskId`; nigdy drugi `delegate_task` z innym `clientRequestId` dla tego samego Clean Slate i nigdy drugi Clean Slate na ticket.
Nowy subagent po Clean Slate ma własny sufit rund, a limit 6 rund po pushu obejmuje cały ticket. Twardy sufit kosztu: domyślnie 11 delegacji na ticket (5 + 6); z `clean-slate: on` 12 delegacji na ticket (5 + 6 + 1 Clean Slate). Po suficie zawsze stop.

## 8. Fale równoległe (`--parallel`)

Obowiązuje wyłącznie przy fladze `--parallel` z argumentów `night-run` i karcie T3 w użyciu (§0); bez flagi transport jak w §1–§7, bez zmian. Plan fal (`waves[].numbers`, kolejność fal) daje `kit-ai issue waves --format json` w procedurze `night-run` (krok 5) — karta go nie przelicza. Wszystkie bezpieczniki `night-run` obowiązują per ticket bez zmian: pule 5+6, bezpieczniki pętli, Clean Slate (§7), needs-human, NIGHT-RUN REPORT.

1. **Start fali:** dla bieżącej fali orkiestrator uruchamia N równoległych `delegate_task(isolation: "worktree", mode: "async")` — po jednym na ticket fali, każdy w osobnym worktree (parametry jak §1: `clientRequestId` per ticket, `title` = branch ticketu, `task` = zlecenie ticketu z handoffami blokujących). `target` per ticket dziedziczy `targets:` / `agents:` z Profilu; nadpisania z celu (`implementacja:`, `review:`, `<krok>: target ...`) obowiązują jak w §2 i mają pierwszeństwo przed tierem. Niezależne tickety fali nie czekają na siebie; ticket z needs-human nie blokuje pozostałych ticketów fali spoza relacji `blocked_by`.
2. **Dziecko delegowane:** tworzy PR wyłącznie przez `/git-end` (krok 6 `night-run-ticket`) i zwraca URL PR w hand-backu; dziecko **nie** woła `watch_pull_request` ani `gh pr merge` (delegated children never watch; merge tylko wątek główny, §0 i pkt 3 niżej).
3. **Szeregowa kolejka merge (wątek główny, jeden PR naraz):** po hand-backach fali orkiestrator merguje PR-y kolejki pojedynczo, w kolejności z planu fal: `link_pull_requests` (`link_pull_request` z pełnym URL każdego PR, §4), bramka przed merge i sprawdzenie Spec wg §4a, `watch_pull_request(until: "merged")` na bieżącym PR kolejki. Przed merge każdego kolejnego PR (po poprzednim merge fala mogła rozjechać się z bazą): re-sync z `origin/<BASE>` — `git fetch origin` w worktree dziecka, a przy konflikcie (`CONFLICTING`) albo rozjeździe dziecka względem `origin/<BASE>` orkiestrator wysyła `t3_thread_send` do dziecka z poleceniem re-syncu (merge albo rebase z `origin/<BASE>` + push); po pushu wraca do `watch_pull_request` i bramki §4a na nowym head. Dopiero czysty PR: `gh pr merge --merge` (albo `pull_request_merge` z §4a), Final report wg §4a, `gh issue close <N>`, `unwatch_pull_request` i sprzątanie wg §5. Czerwone CI, uwagi CodeRabbit i rundy naprawcze (pule 5+6) idą jak w §4a–§5 — per ticket, do dziecka ticketu.
4. **Następna fala** startuje (pkt 1) dopiero po opróżnieniu kolejki merge bieżącej fali: każdy jej PR jest `MERGED` albo zamknięty decyzją needs-human (PR otwarty, bez merge). Nigdy nie startujesz fali N+1 przy żywym PR z fali N w kolejce.
5. **Stan równoległych ticketów w `## Stan` (plik CTX):** jedna linia `fala: <indeks>/<liczba fal> #<N> #<M> ...` oraz per aktywny ticket istniejące linie statusu kluczowane numerem: `ticket: #<N> taskId: <taskId> childThreadId: <childThreadId>`, `postep: #<N> <odcisk> <ISO UTC>`, `brak-postepu: #<N> <k>` (§0a, §3) i dla PR w kolejce merge jedna linia `merge-kolejka: #<N> <URL PR> (pozycja <k>)` zastępowana przy każdym przesunięciu kolejki (zamiast wielu linii `pr-watch:`). Wznowienie po restarcie czyta te linie i odtwarza falę oraz kolejkę merge od nich (§3, §4b pkt 2 liczy `taskId` każdego ticketu fali).
