# `wave-run` — fala issue równolegle za dnia, w T3 Code

`/kit-ai:wave-run` to lekki, dzienny tryb równoległej realizacji fali issue w T3 Code pod Twoim nadzorem: plan fal z `kit-ai issue waves` pokazujesz do potwierdzenia, po jednym `delegate_task` (`isolation: worktree`) na ticket fali, a wątek główny prowadzi szeregową kolejkę merge na bazie. Wątpliwości rozwiązujesz pytaniem w wątku, nie komentarzem `needs-human` bez człowieka. Procedurę ticketu (`night-run-ticket`: `git-start` → test-first → PR) i transport T3 (`delegate_task`, obserwacja PR, merge, sprzątanie) przejmuje bez zmian ten sam, co w nocy — karta `.ai/night-run-t3.md`. Tu jest tylko to, jak falę wywołujesz i sterujesz nią.

!!! warning "Tylko T3 Code i tylko na wyraźne żądanie"
    `wave-run` działa wyłącznie, gdy cel albo Ty wprost nazywasz `/kit-ai:wave-run`. Wykrycie T3 idzie wyłącznie po zmiennej `T3CODE_THREAD_ID` (i pliku karty `.ai/night-run-t3.md`). Poza T3 Code zatrzymuje się na pierwszym kroku i zwraca: „`/kit-ai:wave-run` działa tylko w T3 Code. Poza T3 użyj `/kit-ai:night-run` albo pracy pojedynczej nad jednym issue.” Nic wtedy nie deleguje i nie tworzy planu fal. Bez tego wywołania agent sam po `wave-run` nie sięga.

## Wywołanie

```text
/kit-ai:wave-run [#N1 #N2 …] [--auto] [implementacja: <wykonawca> <model>, <model>; <wykonawca> <model>] [review: <wykonawca> <model>] [<krok|skill>: target <klient>.<tier>]
```

| Argument | Znaczenie |
|---|---|
| bez numerów | plan fal backlogu `ready-for-agent` (jak `--parallel` w nocy) |
| `#N1 #N2 …` | plan ograniczony do wskazanych issue; kolejność fal i tickety w falach (`waves[].numbers`) przejmuje z planu bez przeliczania |
| `--auto` | pokaż tabelę fal i startuj od razu, bez pytania i bez oczekiwania na odpowiedź |
| nadpisania modelu/targetu/effortu | ta sama składnia co w [`night-run`](night-run.md), pierwszeństwo przed tierem (niżej) |

Baza fali (`BASE`) to ta sama reguła co w nocy: linia `base:` z `.ai/project.md`, inaczej aktywne `dev`. Tickety z `excluded` planu fal nie startują i trafiają do tabeli końcowej z powodem planu.

## Plan fal do potwierdzenia

Krok 0 pobiera deterministyczny plan:

```bash
kit-ai issue waves #150 #151 --format json   # bez numerów — plan backlogu
```

Orkiestrator pokazuje tabelę fal (`Fala | # | Tytuł | Host | Uwaga`), a potem — chyba że podano `--auto` — pyta dosłownie:

```text
[t] start / [a] anuluj
```

- `[t] start` → startuje fala.
- `[a] anuluj` → koniec bez delegacji; pokazuje tylko plan i powód anulowania.
- Z `--auto` pytania nie ma: tabela zostaje w wątku, a fala rusza od razu.

Plan fal powstaje w [`issue-stats`](nauka-subagenty-narzedzia.md#issue-stats-i-pr-stats) (sekcja 5) albo samodzielnie komendą `kit-ai issue waves` — planner grupuje tickety w fale równoległe (brak `blocked_by` i brak przecięć ścieżek z `## Zakres`) i szeregowe (kolizja plikowa albo zależność wymusza osobną falę), klasyfikuje je jako VPS-ready albo local-only i podaje gotowe komendy dla trzech trybów. Sam planu nie liczysz ręcznie.

## Jak idzie fala

1. **Kontekst przebiegu (raz).** `CTX_DIR=$HOME/.cache/wave-run-<repo>-<data>/`, `<CTX>=$HOME/.cache/wave-run-<repo>-<data>/context.md` (nagłówek przez `kit-ai night-ctx`). Po merge każdego ticketu hand-back trafia do `$CTX_DIR/handoff-<N>.md`, a w `<CTX>` zostaje indeks `#N → handoff-<N>.md` — fakty dla następcy, nie streszczenie pracy.
2. **Fala równolegle.** Dla bieżącej fali orkiestrator uruchamia równolegle po jednym `delegate_task(isolation: "worktree", mode: "async")` na ticket (osobny branch `<typ>/<N>-<slug>`, target z `targets:`/`agents:` albo nadpisania). Wątek główny trzyma tylko jedną linię stanu per ticket (`#N: <stan> <PR>`). Niezależne tickety fali nie czekają na siebie; niejasność specyfikacji, rozjazd z planem albo konflikt nadpisań pytasz w tym wątku i czekasz na odpowiedź dla tego ticketu — pozostałe niezależne tickety fali idą dalej.
3. **Review.** Robi wyłącznie wątek główny wg karty T3 §1a (skille/procedury z argumentów i nadpisań `review:`, wynik w tabeli `Severity | Location | Finding | Fix`); findingi wracają do dziecka ticketu przez `t3_thread_send`, nie do kolejki merge.
4. **Kolejka merge (szeregowa, wątek główny).** Po hand-backach fali PR-y fali idą jeden naraz, w kolejności z planu: `link_pull_request` z pełnym URL każdego PR, potem dla bieżącego PR z kolejki `watch_pull_request`; merge dopiero po wybudzeniu z zielonymi checks i po bramce Spec (`gh pr merge --merge` albo `pull_request_merge`). Przed merge każdego kolejnego PR re-sync z `origin/<BASE>`; czerwone CI i uwagi z review wracają do dziecka ticketu jako runda naprawcza. Dziecko tworzy PR wyłącznie przez `/kit-ai:git-end` i **nie** woła `watch_pull_request` ani merge (delegated children never watch). Po merge: Final report, zamknięcie issue, `unwatch_pull_request`, sprzątanie worktree/brancha i archiwizacja wątku dziecka.
5. **Następna fala.** Falę N+1 startujesz dopiero po opróżnieniu kolejki merge fali N. Kolejkę zwalniają wyłącznie PR-terminalne: `MERGED` oraz `needs-human` (PR otwarty bez merge, po `unwatch_pull_request`). Przy żywym PR oczekującym na checks/merge następnej fali nie startujesz. Ticket fali N+1 zależny od blockera nie-`MERGED` (w tym od `needs-human`) oznaczasz `skipped: blocked`.

Na końcu jedna zwięzła tabela końcowa, linia per ticket (także pominięte i `excluded`):

| # | PR | Wynik | Uwagi |
|---|---|---|---|
| #N | URL albo `—` | MERGED / needs-human / skipped: blocked / excluded: powód | jedno zdanie |

Bez `sleep`, pętli odpytywania ani `gh pr checks --watch`: po delegacji orkiestrator kończy turę i budzi się na hand-back, wybudzenie PR albo Twoją odpowiedź. Celowo bez ciężkiego narzutu nocnego: nie używa `watchdog.sh`, `CronCreate`, `/kit-ai:headless` ani Clean Slate.

## `wave-run` a `night-run --parallel`

Oba tryby jadą falami równoległymi w T3 Code (równoległe worktree, szeregowa kolejka merge w wątku głównym) i dziedziczą `targets:`/`agents:` z Profilu. Różnią się nadzorem i ciężarem:

| | `wave-run` | `night-run --parallel` |
|---|---|---|
| Kiedy | za dnia, z Tobą obecnym w wątku | noc (albo dzień) autonomiczna, bez pytań |
| Start fali | plan do potwierdzenia `[t] start / [a] anuluj`, chyba że `--auto` | bez potwierdzenia; idzie z listy/`/goal` |
| Wątpliwości | pytanie do Ciebie w wątku, ten ticket czeka, reszta fali idzie | komentarz `needs-human`, noc idzie dalej |
| Narzut | bez `watchdog.sh`, `CronCreate`, `/kit-ai:headless`, Clean Slate | pełna procedura nocy: watchdog, `/goal`, Clean Slate, raport końcowy |
| Poza T3 Code | stop z komunikatem, nic nie deleguje | degradacja do trybu szeregowego z wpisem w raporcie |
| Koniec | tabela końcowa per ticket | jeden `NIGHT-RUN REPORT` na noc |

Wybierz `wave-run`, gdy chcesz fale równoległe, ale decyzję przy niejasności zostawiasz sobie. Wybierz `night-run --parallel`, gdy fala ma iść sama. Bez flagi `--parallel` noc idzie szeregowo jak dawniej — szczegóły w [`night-run`](night-run.md).

## Modele, effort i targety — domyślnie z Profilu

Bez wskazania w argumentach każdy krok dziedziczy target z Profilu: `targets.<host>.<tier>` dla tiera danej procedury z bloku `agents:`. Przed pierwszym `delegate_task` orkiestrator sprawdza przez `orchestrator_capabilities`, czy targety i modele istnieją; niedostępny target/model pokazuje Tobie i nie podstawia cicho innego. Forma `target` ma pierwszeństwo przed tierem; `<komenda>: model <nazwa>` i `<komenda>: target …` naraz dla tej samej komendy to konflikt — orkiestrator zatrzymuje start i pyta, nie zgaduje.

### Przykłady copy-paste

Domyślne z `targets:`/`agents:` (model i effort z Profilu, bez nadpisań):

```text
/kit-ai:wave-run #150 #151
/kit-ai:wave-run #150 #151 --auto
```

Z planu `issue-stats`/`kit-ai issue waves` bierzesz gotową komendę fali 1 i tylko ją wklejasz — numery i kolejność fal już masz policzone. Nadpisanie 1 etapu (tylko ten etap, reszta z Profilu):

```text
/kit-ai:wave-run #150 #151 implementacja: target antigravity.light
/kit-ai:wave-run #150 #151 implementacja: opencode <model-id> @high
/kit-ai:wave-run #150 #151 git-start: model haiku
```

Pierwszy przykład podmienia target całego kroku implementacji, drugi model i effort (`@high` kit tłumaczy na opcję transportu: `effort`/`variant`/`thought_level`/`reasoningEffort`), trzeci tylko model komendy `git-start`. Nadpisanie wielu etapów naraz:

```text
/kit-ai:wave-run #150 #151 implementacja: target antigravity.light /kit-ai:review-edge: target claude.heavy git-start: model haiku
```

Tu implementacja idzie targetem `antigravity.light`, review-edge targetem `claude.heavy`, a `git-start` modelem `haiku` — każdy etap niezależnie, reszta kroków z `targets:`/`agents:`. Skille review i ich targety działają jak w [`night-run`](night-run.md); argument `review: <wykonawca> <model>` podmienia wykonawcę review dla całej fali.

## Przykłady

Fala z łańcuchem zapasowym: model z celu idzie pierwszy, kolejne modele są zapasem po limicie (zob. [Modele agentów](../konfiguracja/modele-agentow.md)).

```text
# fala na opencode z dwoma modelami, review w Claude
/kit-ai:wave-run #N #M implementacja: opencode nvidia/moonshotai/kimi-k3.1-pro@max, nvidia/qwen/qwen4-35b-a3b@high; claude claude-sonnet-5-5@medium review: claude claude-opus-5-5@high

# implementacja z tieru Profilu, review z celu
/kit-ai:wave-run --auto /kit-ai:review-bugbot: target opencode.standard
```

## Zobacz też

- [`night-run`](night-run.md) — wszystkie warianty wywołań nocy, w tym dedykowana sekcja `--parallel`.
- [`issue-stats`](nauka-subagenty-narzedzia.md#issue-stats-i-pr-stats) — skąd bierze się plan fal (`kit-ai issue waves`, VPS vs local, kolejność krok po kroku).
- [Praca nocna i headless](praca-nocna-i-headless.md) — skrócony opis procedury nocy.
- [Przegląd komend](przeglad.md) — mapa komend kita.
- [Ściąga samouczka](../samouczek/sciaga.md) — cel → komendy po kolei.
