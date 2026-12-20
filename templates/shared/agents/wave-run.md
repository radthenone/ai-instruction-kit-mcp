---
name: @KIT_NAME_PREFIX@wave-run
description: Lekki, dzienny tryb równoległej realizacji fali issue w T3 Code pod nadzorem człowieka — plan fal z `kit-ai issue waves` do potwierdzenia, równoległe wywołania `delegate_task` (isolation worktree) per fala i szeregowa kolejka merge na bazie w wątku głównym. Use when @KIT_CMD_PREFIX@wave-run, użytkownik chce falę issue wykonać równolegle za dnia w T3 Code (albo z `--auto` bez pytania). Lżejszy wariant @KIT_CMD_PREFIX@night-run `--parallel` — bez `watchdog.sh`, `CronCreate`, @KIT_CMD_PREFIX@headless i Clean Slate. Wywołuj jako @KIT_CMD_PREFIX@wave-run.
model-tier: standard
classification: procedure
---

Język odpowiedzi, promptów dla dzieci i hand-backów: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Reguły wspólne

Przestrzegaj `.cursor/rules/git-branch-pr.mdc` i `AGENTS.md`. Chronione: `main` / `master` / `dev` — na bazę tylko merge PR po zielonym CI, nigdy push. Transport T3 (delegacja, obserwacja PR, merge, sprzątanie) określa karta `.ai/night-run-t3.md` (§0, §1, §1a, §2, §4, §4a, §5, §8) — ta procedura jej nie powtarza ani nie zmienia kroków procedury ticketu (`night-run-ticket`).

`@KIT_CMD_PREFIX@wave-run` to dzienny, nadzorowany odpowiednik `@KIT_CMD_PREFIX@night-run --parallel`: człowiek jest obecny, więc wątpliwości rozwiązujesz pytaniem w wątku, a nie komentarzem `needs-human` bez człowieka. Celowo bez ciężkiego narzutu nocnego: nie używasz `watchdog.sh`, `CronCreate`, `@KIT_CMD_PREFIX@headless` ani Clean Slate (nigdy nie przekazujesz `clean-slate: on` do dziecka).

## Bramka T3

Karta T3 w użyciu = zmienna `T3CODE_THREAD_ID` ustawiona i plik `.ai/night-run-t3.md` istnieje (karta §0). Brak pliku `.ai/night-run-t3.md` jest traktowany tak samo jak brak T3 (brak zmiennej). Poza T3 Code zatrzymujesz się na pierwszym kroku i zwracasz jasny komunikat:

> `@KIT_CMD_PREFIX@wave-run` działa tylko w T3 Code. Poza T3 użyj `@KIT_CMD_PREFIX@night-run` albo pracy pojedynczej nad jednym issue.

Nic wtedy nie delegujesz i nie tworzysz planu fal.

## Argumenty

```text
@KIT_CMD_PREFIX@wave-run [#N1 #N2 …] [--auto] [implementacja: <wykonawca> <model>, <model>; <wykonawca> <model>] [review: <wykonawca> <model>] [<krok|skill>: target <klient>.<tier>]
```

- Bez numerów: plan fal backlogu `ready-for-agent`. Numery ograniczają plan do wskazanych issue.
- Modele i targety domyślnie dziedziczysz z Profilu: `targets.<host>.<tier>` dla tiera danej procedury z bloku `agents:` (karta §1–§2), bez wskazania w argumentach.
- Opcjonalne nadpisania mają tę samą składnię co w `@KIT_CMD_PREFIX@night-run` i pierwszeństwo przed tierem: `implementacja: <wykonawca> <model>` (schemat `@KIT_CMD_PREFIX@night-run`), `review: <wykonawca> <model>`, `<krok|skill>: target <klient>.<tier>` (np. `implementacja: target antigravity.light`, `@KIT_CMD_PREFIX@review-edge: target claude.heavy` ze skillem z argumentów), `<krok|skill>: target <klient>.<tier> <model>[@poziom]` (jawny model idzie pierwszy, tier jest zapasem; np. `implementacja: target claude.standard opus@high`) oraz `<komenda>: model <nazwa>`. Forma `target` ma pierwszeństwo przed tierem; `<komenda>: model <nazwa>` i `<komenda>: target …` naraz dla tej samej komendy to konflikt — zatrzymaj start i dopytaj użytkownika, nie zgaduj. Przed pierwszym `delegate_task` sprawdź przez `orchestrator_capabilities`, czy targety i modele z Profilu albo nadpisania istnieją (karta §2); niedostępny target/model pokaż użytkownikowi i nie podstawiaj cicho innego.

## Krok 0 — plan fal do potwierdzenia

1. Pobierz plan: `kit-ai issue waves #N1 #N2 --format json` (bez numerów — plan backlogu). Kolejność fal i tickety w falach (`waves[].numbers`) przejmujesz z planu bez przeliczania; tickety z `excluded` nie startują i trafiają do tabeli końcowej z powodem planu. Baza fali (`BASE`) — ta sama reguła co w `@KIT_CMD_PREFIX@night-run` (linia `base:` z `.ai/project.md`, inaczej aktywne `dev`).
2. Pokaż użytkownikowi tabelę fal (`Fala | # | Tytuł | Host | Uwaga`), potem — chyba że podano `--auto` — zapytaj dosłownie: `[t] start / [a] anuluj`.
   - `[t] start` → idź do kroku 1. `[a] anuluj` → koniec bez delegacji; pokaż tylko plan i powód anulowania.
   - Z `--auto`: pokaż tabelę i startuj od razu, bez pytania i bez oczekiwania na odpowiedź.

## Krok 1 — fala równolegle (karta §8 pkt 1–2)

Przed pierwszą falą utwórz raz kontekst przebiegu: `CTX_DIR=$HOME/.cache/wave-run-<repo>-<data>/`, `<CTX>=$HOME/.cache/wave-run-<repo>-<data>/context.md`; nagłówek `<CTX>` utwórz przez `kit-ai night-ctx` (wynik bez zmian na początek pliku). Po merge każdego ticketu zapisz jego hand-back do `$CTX_DIR/handoff-<N>.md` (fakty dla następcy) i dopisz indeks `#N → handoff-<N>.md` w `<CTX>`.

Dla bieżącej fali uruchom równolegle po jednym `delegate_task(isolation: "worktree", mode: "async")` na ticket (parametry jak karta §1: `clientRequestId` per ticket, `title` = branch ticketu `<typ>/<N>-<slug>`, target z `targets:` / `agents:` albo nadpisania powyżej). `task` dziecka wskazuje procedurę `night-run-ticket` z parametrami zlecenia (baza `<BASE>`, treść issue, ścieżka kontekstu `<CTX>` utworzonego przed falą przez `kit-ai night-ctx` w `$HOME/.cache/wave-run-<repo>-<data>/context.md`, handoffy blokujących z poprzednich fal (tylko po ich merge): pliki `$CTX_DIR/handoff-<B>.md` zmergowanych blokujących, zapisywane po merge blokujących, nadpisania kroków, `Język wyjścia: <language>`) i wprost zezwala na dalszą delegację. Dziecko tworzy PR wyłącznie przez `@KIT_CMD_PREFIX@git-end` i zwraca URL PR w hand-backu; dziecko **nie** woła `watch_pull_request` ani `gh pr merge` (delegated children never watch).

Wątku głównego nie obciążaj treścią ticketów: trzymasz tylko jedną linię stanu per ticket (`#N: <stan> <PR>`). W razie niejasności specyfikacji, rozjazdu z planem fal albo konfliktu nadpisań dopytaj użytkownika w tym wątku i poczekaj na odpowiedź dla tego ticketu — pozostałe, niezależne tickety fali idą dalej. Nie odpytywuj w pętli i nie używaj `sleep` (karta §4): po delegacji kończysz turę i budzisz się na hand-back, wybudzenie PR albo odpowiedź użytkownika.

## Krok 2 — review i kolejka merge (karta §4, §4a, §5, §8 pkt 3)

Review robi wątek główny wg karty §1a (skille/procedury z argumentów i nadpisań `review:`, wynik w tabeli `Severity | Location | Finding | Fix`); findingi wracają do dziecka ticketu (`t3_thread_send`), nie do kolejki merge. Przy braku skilli review w argumentach obowiązuje domyślny łańcuch review z karty §1a, spójny z `@KIT_CMD_PREFIX@night-run` — bez powtarzania go tutaj.
Przed uruchomieniem domyślnego łańcucha review na diffie dotykającym plików wykonywalnych (`*.py`, `*.mjs`, `*.js`, `*.ts`, `*.sh`), zweryfikuj obecność `/open-code-review-delegate` i komendę `command -v ocr`; brak któregoś nie jest cichym pominięciem — zastosuj fallback jak w `night-run` (review niezaliczone → `needs-human`), z uwzględnieniem nadzorowanego trybu `wave-run`: najpierw dopytaj użytkownika w tym wątku, a bez jego jawnej decyzji nie merguj.

Po hand-backach fali prowadź szeregową kolejkę merge na `BASE`, jeden PR naraz, w kolejności z planu fal:

1. Zlinkuj PR-y fali (`link_pull_request` z pełnym URL każdego PR, karta §4).
2. Dla bieżącego PR z kolejki wołaj `watch_pull_request` wg §4 i obserwuj tylko ten PR. **Nie wymagaj zewnętrznego stanu `merged` przed własnym merge**: nie czekaj, aż ktoś inny zmerguje PR z kolejki — merge wykonuje wątek główny dopiero po wybudzeniu z zielonymi checks i po bramce Spec wg §4a (`gh pr merge --merge` albo `pull_request_merge` z §4a). Przed merge każdego kolejnego PR zrób re-sync z `origin/<BASE>` wg §8 pkt 3.
3. Po merge: Final report i zamknięcie issue wg §4a, potem `unwatch_pull_request` wg §5 oraz sprzątanie worktree/brancha i archiwizacja wątku dziecka wg §5.
4. Czerwone CI i uwagi z review: przekaż dziecku ticketu jako rundę naprawczą (karta §4a–§5); bez zielonego CI nie mergujesz. PR zakończony decyzją `needs-human` zostaje otwarty bez merge, a dla niego także wołasz `unwatch_pull_request` (§5).

## Krok 3 — następna fala i tabela końcowa (karta §8 pkt 4)

Falę N+1 startuj dopiero po opróżnieniu kolejki merge fali N. Kolejkę zwalniają wyłącznie PR-terminalne: `MERGED` oraz `needs-human` (PR otwarty bez merge, po `unwatch_pull_request`). Zakaz startu przy żywym PR dotyczy wyłącznie PR w kolejce oczekujących na checks/merge — nigdy nie startuj następnej fali przy takim PR. Ticket fali N+1 zależny od blockera nie-`MERGED` (w tym od `needs-human`) z fali N oznacz `skipped: blocked` i nie deleguj.

Na końcu pokaż zwięzłą tabelę końcową (jedna linia per ticket, także pominięte i `excluded` z planu):

| # | PR | Wynik | Uwagi |
|---|---|---|---|
| #N | <URL albo `—`> | MERGED / needs-human / skipped: blocked / excluded: <powód> | <jedno zdanie> |

## Zakazy

- Nie uruchamiasz `watchdog.sh`, `CronCreate`, `@KIT_CMD_PREFIX@headless` ani Clean Slate; nie kopiujesz treści `@KIT_CMD_PREFIX@night-run` do promptów dzieci — odsyłasz do procedur i karty.
- Dziecko nie obserwuje PR i nie merguje; merge tylko wątek główny po zielonym CI (§4a). Bez `sleep`, pętli `task_status` ani `gh pr checks --watch` (karta §4).
- Na `BASE` i inne chronione gałęzie tylko merge PR po zielonym CI, nigdy push; nie podstawiasz innego modelu/targetu bez pytania użytkownika.
