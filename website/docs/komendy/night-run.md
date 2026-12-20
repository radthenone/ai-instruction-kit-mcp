# `night-run` — wszystkie warianty wywołania

`/kit-ai:night-run` to autonomiczna praca na liście issue: orkiestrator w głównej sesji, na każdy ticket świeży subagent (`night-run-ticket`: `git-start` → test-first → PR → merge), review na diffie, a zamiast pytań do człowieka — komentarz `needs-human` i kolejny ticket z listy. Na końcu `NIGHT-RUN REPORT`. Na tej stronie są wszystkie realne warianty wywołań, flagi i modyfikatory celu. Krótki opis procedury jest w [Pracy nocnej i headless](praca-nocna-i-headless.md); tu chodzi tylko o to, jak noc wywołujesz i sterujesz nią.

!!! warning "Użyj tylko na wyraźne żądanie"
    Noc odpala się wyłącznie, gdy cel albo Ty wprost nazywasz `/kit-ai:night-run`. Bez tego agent sam po nią nie sięga.

## Wywołanie ręczne z listą vs kolejka

Lista issue podajesz przed pierwszym argumentem z `/` albo prefiksem kroku:

```text
/kit-ai:night-run #150 #151
```

Bez listy noc bierze kolejkę `ready-for-agent` (do 50 otwartych issue) i idzie po `blocked_by` w kolejności topologicznej. Issue z etykietą `ready-for-human`, `needs-info`, `needs-triage` albo `wontfix` pomija z wpisem `skipped: <etykieta>` w raporcie; bez etykiety stanu bierze je normalnie. Pusta kolejka kończy się wpisem „brak ready-for-agent” w raporcie.

Flaga `--dry-run` nie jest osobnym trybem planowania nocy: w bieżącej procedurze jej jedyny jawny efekt to brak follow-upu „zaprojektuj layout” dla zmergowanych ticketów z nowymi ekranami — zostaje tylko wiersz w sekcji „Nowe ekrany” raportu.

## Pod `/goal` i bez `/goal`

`/goal` jest opcjonalny: bez niego noc działa sama, a wznawia ją watchdog, nie warunek `/goal`. Pod `/goal` tekst celu to jednocześnie polecenia dla nocy (niżej: „Polecenia z tekstu celu”). Sędzia `/goal` widzi tylko transkrypt, więc warunek musi żądać dowodów w rozmowie:

```text
/goal Wykonaj #150–#157 wg /kit-ai:night-run. Koniec, gdy w transkrypcie jest
NIGHT-RUN REPORT, w którym każdy ticket ma: MERGED (wynik gh pr view --json state)
albo needs-human (link do komentarza), albo wpis "night-run halted".
```

## Tryby implementacji

Kroki 2–3 ticketu (implementacja i testy) możesz oddać czterema drogami. Bez wskazania implementację robi wbudowany subagent ticketu sam (test-first, commit po każdym zielonym kroku). Jawny `/kit-ai:headless` w argumentach to wywołanie wrappera `.ai/headless.mjs`; klient bez tego wywołania wraca do implementacji subagentem (w raporcie: `wykonawca: subagent (brak /kit-ai:headless)`).

### `headless` z flagami

Headless dostaje treść dosłownie z flagami bez zmian; cudzysłów treści jest obowiązkowy, a argument kończy jego zamknięcie. Orkiestrator dopisuje tylko `--ctx <katalog CTX nocy>`.

```text
/kit-ai:night-run #150 /kit-ai:headless opencode --model <id> --timeout 90 --heartbeat 10 "Zaimplementuj #150 i dopisz testy"
```

| Flaga | Znaczenie |
|---|---|
| `--model <id>` | model wykonawcy w jego formacie, np. `haiku` albo `anthropic/claude-haiku-5-5` |
| `--timeout <min>` | termin wrappera; domyślnie 60 min, przedłużany przy postępie do 120 min. Jawny `--timeout` to twardy limit bez przedłużania |
| `--heartbeat <min>` | co ile minut linia stanu w logu, domyślnie 10 |
| `--ctx <katalog>` | katalog nocy, dopisywany przez orkiestratora |

Wykonawca spoza `clients:` z Profilu albo równy hostowi (klient tej sesji) kończy start nocy wpisem `needs-human: nieznany wykonawca <nazwa>` — żaden ticket nie startuje. Wrapper, który padł, nie jest ponawiany tym samym wykonawcą; wyczerpany łańcuch idzie drogą przejęcia (niżej) albo `needs-human`.

### Łańcuch modeli: `implementacja:`

Składnia `implementacja: <wykonawca> <model>, <model>; <wykonawca> <model>` — średnik rozdziela wykonawców, przecinek modele jednego wykonawcy. Wykonawcę nazywa też wolny tekst celu, np. „antigravity wykonuje implementację”. Każdy wykonawca jest sprawdzany raz na starcie nocy przeciw `clients:` w Profilu; spoza listy → `needs-human` na starcie nocy.

```text
/kit-ai:night-run #150 #151 implementacja: opencode claude-haiku-5-5, claude-sonnet-5-5; antigravity <model>
```

Następny model z łańcucha rusza wyłącznie po porażce bieżącego: braku commita i hand-backu (z WIP w worktree sesja ticketu sama odpala testy; zielone → commituje, czerwone → jedna ponowna próba), limicie/quo­cie wykonawcy (429) albo przekroczonym czasie. Po skutecznej implementacji i commicie łańcuch się kończy. Transport zależy od klienta: natywna delegacja, gdy klient ją obsługuje, albo `/kit-ai:headless <wykonawca> --model <model>`, gdy nie obsługuje. Wyczerpany łańcuch kończy ticket jako `needs-human` (przypadek A), a noc idzie dalej.

### Skill implementacji

Zamiast wykonawcy możesz wskazać skill, który wykonuje kroki 2–3 ticketu — sam skill albo z targetem:

```text
/kit-ai:night-run #150 /tdd: target claude.standard
/kit-ai:night-run #150 /tdd
```

Walidacja na starcie nocy: skill musi być na liście skilli klienta z targetu (nie hosta), pod nazwą według mapowania komend klienta; brak → `needs-human: nieznany skill implementacji <nazwa>`. Skill z `disable-model-invocation` (np. `/implement`) wskazany w celu też kończy start nocy jako needs-human — taki skill może odpalić tylko człowiek ręcznie (patrz przykład ręczny niżej). Ten sam skill i target poprawiają findingi z review, a wyprowadzone z kryteriów ukończenia „seams” trafiają do hand-backu i opisu PR.

## Modele, effort i targety per krok

Sterowanie modelami ma trzy formy o różnym zakresie. **Polecenia z tekstu celu mają pierwszeństwo przed procedurą** i przed konfiguracją Profilu, a forma `target` ma pierwszeństwo przed tierem.

| Forma | Zakres | Przykład |
|---|---|---|
| `model: <nazwa>` | wyłącznie model ticketu (sesji `night-run-ticket`) | `model: sonnet` |
| `<komenda>: model <nazwa>` | nadpisuje frontmatter konkretnej komendy tam, gdzie klient ma parametr modelu | `git-start: model haiku` |
| `<krok\|skill>: target <klient>.<tier>` | nadpisuje target kroku, komendy albo skilla review | `git-start: target claude.light`, `/kit-ai:review-edge: target claude.heavy`, `implementacja: target antigravity.light` |
| `<krok\|skill>: target <klient>.<tier> <model>[@poziom]` | jak wyżej, z jawnym modelem; model idzie pierwszy, tier jest zapasem łańcucha | `implementacja: target claude.standard opus@high`, `git-start: target claude.light haiku` |

Zasady pierwszeństwa i walidacji:

- `<komenda>: model <nazwa>` i `<komenda>: target …` dla tej samej komendy naraz to konflikt obu form → `needs-human` na starcie nocy.
- Nieznany klient/tier z Profilu, skill spoza listy skilli klienta z targetu, target nieobecny w `orchestrator_capabilities` albo model w Claude bez aliasu (`sonnet`/`opus`/`haiku`/`fable`) → `needs-human` na starcie nocy.
- Bez wskazania model ticketu bierze tier `night-run-ticket` z bloku `agents:` w Profilu (w T3 Code obiekt target sesji; poza T3 w Claude/OpenCode frontmatter, u pozostałych klientów model sesji — zapisane jawnie w raporcie). Tańszy model tylko dla ticketu mechanicznego (≤2 kryteria, 1 aplikacja, bez pieniędzy i współbieżności), bo tańszy model robi ~2× więcej tur.
- Effort podajesz składnią kroku, np. `effort: high`, albo poziomem `@high` przy modelu; kit tłumaczy go na opcję danego transportu: `effort` (Claude), `variant` (OpenCode), `thought_level` (Antigravity), `reasoningEffort` (Codex). Wpis z pełnym `providerInstanceId` bez poziomu i bez `options` daje wartość domyślną providera. Wpis z `target` bez poziomu i bez `options` bierze `options` wpisu tieru, który jest zastępowany: nadpisanie samego `model` zostawia je (reszta wpisu zostaje), a poziom `@high` przy modelu albo jawne `options` w celu je zastępują.

W T3 Code parametry `implementacja: <wykonawca> <model>` i `review: <wykonawca> <model>` sesja ticketu tłumaczy na obiekt `target` osobno dla implementacji i review:

| `<wykonawca>` | `providerInstanceId` | Przykładowa opcja effortu |
|---|---|---|
| `claude` | `claudeAgent` | `{id: "effort", value: "medium"}` |
| `codex` | `codex` | `{id: "reasoningEffort", value: "medium"}` |
| `antigravity` | `antigravity` | `{id: "thought_level", value: "high"}` |
| `opencode` | `opencode` | `{id: "variant", value: "high"}` |

Jawnie podane pole (np. model) nadpisuje tylko to pole wpisu `targets.<wykonawca>.<tier>` z Profilu; parametr nocy z opcjami zastępuje całą listę `options` wpisu. Nazwy modeli i opcje sprawdza się w `orchestrator_capabilities` przed pierwszym `delegate_task`, nie z pamięci; brak wpisu → needs-human, bez cichej zamiany.

### Limit wykonawcy: przejęcie zamiast czekania

Gdy wykonawca padnie na limicie (kod `75` wrappera), orkiestrator rozstrzyga dwie wartości z tekstu celu: `limit: przejmij` (domyślne) albo `limit: czekaj`, oraz `przejęcie: <alias>` — alias modelu przejęcia (tylko ta noc; spoza `haiku`/`sonnet`/`opus`/`fable` → model sesji z wpisem w raporcie). Bez `przejęcie:` alias bierze Profil (`targets.<klient sesji ticketu>.takeover`, brak wpisu = kopia `standard`), a bez niego model sesji. Przejęcie to subagent z tą samą treścią zadania i raportem wrappera; effort dziedziczy po sesji. Przejęcie, które też pada, kończy ticket jako needs-human.

## Fale równoległe: `--parallel`

Flaga `--parallel` podmienia kolejność nocy na fale z planu `kit-ai issue waves`: orkiestrator pobiera plan (`kit-ai issue waves #N1 #N2 --format json`, bez listy numerów — plan backlogu `ready-for-agent`) i zamiast kolejności topologicznej idzie po `waves[].numbers` — fale po kolei, tickety wewnątrz fali niezależne. Transport fal określa karta T3 §8; wszystkie bezpieczniki nocy obowiązują per ticket bez zmian: pule 5+6, bezpieczniki pętli, Clean Slate, `needs-human`, jeden NIGHT-RUN REPORT na noc.

- **Start fali.** Dla bieżącej fali orkiestrator uruchamia równolegle po jednym `delegate_task(isolation: "worktree", mode: "async")` na ticket, każdy w osobnym worktree; `target` per ticket dziedziczy `targets:`/`agents:` z Profilu (`targets.<host>.<tier>` dla tiera procedury), a nadpisania z celu mają pierwszeństwo przed tierem. Niezależne tickety fali nie czekają na siebie; ticket z `needs-human` nie blokuje pozostałych ticketów fali spoza relacji `blocked_by`.
- **Dziecko delegowane.** Tworzy PR wyłącznie przez `/kit-ai:git-end` i zwraca URL PR w hand-backu; nie woła `watch_pull_request` ani merge (delegated children never watch).
- **Kolejka merge (szeregowa, wątek główny, jeden PR naraz).** Po hand-backach fali kolejka merge rusza w kolejności z planu fal: orkiestrator linkuje PR-y kolejki (`link_pull_request` z pełnym URL każdego PR), dla bieżącego PR woła `watch_pull_request` i obserwuje tylko ten PR. Przed merge każdego kolejnego PR robi re-sync z `origin/<BASE>` (przy konflikcie `t3_thread_send` do dziecka z poleceniem re-syncu + push, potem wraca do obserwacji na nowym head). Merge dopiero po wybudzeniu z zielonymi checks i po bramce Spec; potem Final report, zamknięcie issue, `unwatch_pull_request` i sprzątanie. Czerwone CI i uwagi CodeRabbit idą jak zwykle per ticket, do dziecka ticketu.
- **Następna fala** startuje dopiero po opróżnieniu kolejki merge bieżącej fali: każdy jej PR jest `MERGED` albo zamknięty decyzją `needs-human` (PR otwarty bez merge). Ticket fali N+1, którego blocker z fali N zakończył się `needs-human`, dostaje `skipped: blocked` i nie startuje. Przy żywym PR z fali N w kolejce następnej fali nie startujesz.
- **Stan.** W `## Stan` CTX jedna linia `fala: <indeks>/<liczba fal> #<N> …`, per aktywny ticket linie `ticket:`/`postep:`/`brak-postepu:`, dla PR w kolejce merge jedna linia `merge-kolejka: #<N> <URL PR>, …` z całą kolejką fali oraz `pr-watch: <URL PR>` dla aktualnie obserwowanego PR. Wznowienie po restarcie odtwarza falę i kolejkę merge z tych linii.
- **Poza T3 Code** (brak karty w użyciu: brak `T3CODE_THREAD_ID` albo pliku `.ai/night-run-t3.md`) `--parallel` bezpiecznie degraduje do trybu szeregowego z krótką informacją w raporcie: `Tryb: --parallel niedostępny poza T3 Code — tryb szeregowy`. Bieg idzie dalej zwykłym łańcuchem; tickety `excluded` z planu (np. local-only na hoście `vps`) trafiają do raportu z powodem planu. Bez flagi zachowanie zwykłego `night-run` bez zmian.

Lżejszy, dzienny odpowiednik tej flagi z potwierdzeniem fal na starcie to [`wave-run`](wave-run.md) (tylko T3 Code; poza T3 się zatrzymuje, zamiast degradować) — różnice nadzoru i narzutu są w tabeli na tamtej stronie. Plan fal dla obu trybów generuje [`issue-stats`](nauka-subagenty-narzedzia.md#issue-stats-i-pr-stats).

### Przykłady copy-paste

Domyślne z `targets:`/`agents:` (model i effort z Profilu per krok, bez nadpisań):

```text
/kit-ai:night-run --parallel #150 #151
```

Nadpisanie 1 etapu (tylko ten etap, reszta z Profilu):

```text
/kit-ai:night-run --parallel #150 #151 implementacja: target antigravity.light
/kit-ai:night-run --parallel #150 #151 implementacja: opencode <model-id> @high
/kit-ai:night-run --parallel #150 #151 git-start: model haiku
```

Nadpisanie wielu etapów naraz (każdy etap niezależnie, reszta z `targets:`/`agents:`):

```text
/kit-ai:night-run --parallel #150 #151 implementacja: target antigravity.light /kit-ai:review-edge: target claude.heavy git-start: model haiku
```

Zasady pierwszeństwa i walidacji nadpisań są te same co wyżej (forma `target` przed tierem, konflikt `model:`/`target:` dla tej samej komendy → `needs-human` na starcie nocy); flagę `--parallel` dokładaj przed listą numerów.

## Review z argumentów

Jeden lub kilka skilli review w argumentach nocy zastępuje domyślny łańcuch review i idzie w kolejności z argumentów, z własnymi flagami:

```text
/kit-ai:night-run #150 /kit-ai:review-edge /kit-ai:review-bugbot /kit-ai:review-security
```

| Skill | Co dostaje i jak go wykryć |
|---|---|
| `/kit-ai:review-edge`, `/kit-ai:review-bugbot`, `/kit-ai:review-security` | tylko diff; uruchamiane według klienta (np. `review-bugbot` na modelu z frontmattera) |
| `/review [effort] [--fix] [--comment]` | wbudowane review Claude Code; dostaje zakres `<BASE>...HEAD` |
| `/code-review` | osobisty skill, gdy istnieje; dostaje numer issue, bo oś Spec czyta issue. Rozpoznasz go po tym, że nie deklaruje flag `--fix`/`--comment` |
| `/open-code-review` | tryb natywny z własnym providerem LLM; start nocy sprawdza skill, CLI `ocr` i połączenie `ocr llm test` |
| `/open-code-review-delegate` | model hosta przez `ocr` (bez `ocr llm test`); domyślny review nocy przy plikach wykonywalnych |

Reguły flag:

- Każdy skill review jest sprawdzany raz na starcie nocy na liście skilli klienta; nieznany skill → `needs-human` na starcie nocy. `/review` poza Claude Code (brak wbudowanego review) liczy się jak nieznany skill.
- `/code-review --fix` albo `--comment` przy osobistym skillu `code-review` (bez tych flag) orkiestrator tłumaczy na `/review` z tymi flagami — tylko gdy klient ma wbudowane `/review` — i zapisuje tłumaczenie w raporcie.
- `--fix`: poprawki zbiera subagent ticketu przez `/kit-ai:git-commit` osobnym commitem na branchu ticketu i ponawia CI.
- `--comment` działa tylko po otwarciu PR (`/kit-ai:git-end`); przy review przed PR-em flagi nie przekazujesz — wynik zostaje w raporcie nocy.

Bez skilli review z argumentów domyślny łańcuch dobiera review po typach plików w diffie: zawsze `/kit-ai:review-bugbot`; przy plikach wykonywalnych (`*.py`, `*.mjs`, `*.js`, `*.ts`, `*.sh`) dokładaj `/open-code-review-delegate` i jedno dodatkowe review w kolejności `/kit-ai:review-security` > review stacku (Tier ≠ `none`) > `/kit-ai:review-edge`; sam tekst (`*.md`, docs, szablony) dostaje tylko bugbot. Maksimum 3 review na ticket, bez `/code-review` i bez `--fix`. Aby domyślny łańcuch ruszył, na starcie nocy muszą być skill `open-code-review-delegate` i CLI `ocr`; brak → needs-human na starcie nocy.

## Budżet i czas nocy

| Parametr celu | Znaczenie |
|---|---|
| `pauzy: N` | po N-tej pauzie limitu (429 / „session limit”) noc kończy się halt |
| `koniec: HH:MM` | po tej godzinie halt; w T3 Code zapisywana w `## Stan` jako `okno-koniec` |
| `watchdog: próg N, życie M` | progi watchdoga w minutach (Claude Code): anomalia po N min bez postępu, życie M min; domyślnie próg 60, życie 110, życie ≤ 110 |
| `ctx: <sufiks>` | osobny katalog CTX nocy (`~/.cache/night-run-<repo>-<data>-<sufiks>/`), np. `ctx: a` dla równoległych nocy |
| `clean-slate: on` | włącza Clean Slate dla nocy: raz na ticket, gdy wyczerpie się pula 5 albo 6 rund lub zadziała bezpiecznik pętli, świeży start zamiast needs-human |

Bez parametrów noc nie ma limitu pauz ani godziny końca. `clean-slate: on` jest domyślnie wyłączone — bez niego Clean Slate nie rusza, nawet gdy Profil ma blok `night-run.clean-slate` (ten wskazuje tylko model świeżego startu). Twardy sufit kosztu: 11 delegacji na ticket bez Clean Slate (pule 5 + 6 rund), 12 z `clean-slate: on` (5 + 6 + 1 Clean Slate). Po suficie zawsze stop.

Bez `ctx:` noc w toku tego dnia dostaje automatyczny sufiks `-b`, `-c`… (z linią w raporcie). Dwie noce w tym samym repo i dniu mają osobne katalogi CTX, watchdogi i crony i nie ruszają nawzajem swoich ticketów; ticket trwający w innej nocy jest pomijany (`skipped: w innej nocy <katalog>`).

## Polecenia z tekstu celu

Tekst celu ma pierwszeństwo przed procedurą, nie tylko listą i modelami. Dwa nadpisania bramki merge zapisywane są w polu `Nadpisania` zlecenia ticketu:

| Nadpisanie | Znaczenie |
|---|---|
| `bez merge, same PR-y` | PR-y bez merge po zielonym CI; decyzja o merge zostaje u Ciebie |
| `merge-mimo-spec` | merguj mimo niespełnionego wiersza Spec (tylko Spec; potwierdzone uwagi review High/Medium i wątki bota nadal blokują) |
| `merge-mimo-wątków` | merguj mimo otwartych wątków bota (tylko wątki; brak review bieżącego head nadal może blokować) |

Pozostałe przykłady z tekstu celu: `#155 pomiń PDF`, inny próg dużego ticketu, `limit:`, `przejęcie:` i parametry z tabel wyżej. Niepewność zamiast pytania: odwracalna (nazwa, kształt odpowiedzi, wartość domyślna) idzie jako najbezpieczniejsze założenie zapisane w PR; nieodwracalna albo dotykająca auth, ACL, migracji i pieniędzy kończy ticket jako needs-human.

## Host `vps` vs `local`

Host wykrywa `kit-ai host` — nagłówek CTX nocy niesie `Host:`. Różnice:

| | `vps` | `local` |
|---|---|---|
| `needs-local` | noc pomija (`skipped: needs-local`) | bierze normalnie |
| Komenda odrzucona przez guard | „tylko CI”, reszta lokalnie; nowa zależność tylko lockfile (`uv lock --no-build`, `npm install --package-lock-only --ignore-scripts` itd.) | bez ograniczeń guarda |
| Brak CI | brak merge: PR zostaje otwarty, hand-back needs-human | merge po bramkach szybkich, zapis w Final report |
| Testy | szybkie lokalnie (`test-fast`), pełny zestaw w CI; `uv run` zawsze z `--no-sync` | pełny zestaw lokalnie też dozwolony |

## Praca w T3 Code

W T3 Code (karta transportu `.ai/night-run-t3.md`, instalowana gdy Profil ma `t3code` w `integrations:`) wykrycie T3 idzie wyłącznie po zmiennej `T3CODE_THREAD_ID` — karta zastępuje transport, nie kroki procedury. Najważniejsze różnice względem Claude Code:

- Orkiestrator zleca sesję ticketu przez `delegate_task` (`isolation: worktree`, `mode: async`, target z `targets.<host>.<tier night-run-ticket>` albo nadpisany celem, np. `night-run-ticket: target <klient>.<tier>`). Przed pierwszym `delegate_task` orkiestrator sprawdza przez `orchestrator_capabilities`, czy targety i modele istnieją; brak → needs-human.
- Review robi wyłącznie orkiestrator przez `delegate_task` (`role: review`, `mode: wait`, `isolation: shared`); wznowienie sesji ticketu z tabelą findingów idzie `t3_thread_send`, nie `SendMessage`.
- Dziecko ticketu kończy na utworzeniu PR (`gh pr create` + `link_pull_request`), nie woła `watch_pull_request` i nie merguje: obserwację CI (`watch_pull_request`), bramkę Spec, merge i Final report robi wątek główny wg karty T3. Czerwone CI wraca do sesji ticketu jako runda naprawcza z puli 6.
- Zamiast watchdoga bash i crona jest cykliczny `schedule_task` co 30 min (osobny wątek nadzoru orkiestratora) oraz jednorazowe wybudzenia co 60 min przy każdym delegacie; pętli odpytywania, `sleep` ani `gh pr checks --watch` nie ma.
- Rotacja po limicie providera tylko na podstawie parametru `zapas: <wykonawca> <model>` albo łańcucha zapasowych modeli z Profilu (`targets`); bez żadnego z nich limit kończy ticket jako needs-human. Pola `night-run.clean-slate` z Profilu mają pierwszeństwo przed zapasem.

## Kompletny przykład: ręczny łańcuch bez `night-run`

Ten sam ticket możesz przeprowadzić ręcznie, krok po kroku, w swojej sesji. Różnica: Ty prowadzisz kolejność, a model i effort dopisujesz przy każdym wywołaniu albo delegacji — dokładnie tak, jak wyżej robią to (dla orkiestratora) formy `model:` i `target`. Jedna różnica jest nie do obejścia: `/implement` ma `disable-model-invocation`, więc noc go nie odpali, a Ty możesz — wpisz go osobiście.

Przykładowy przebieg dla issue `#150` (modele i effort przykładowe, dopasuj do klientów z Profilu):

1. **Branch.** Wpisz w swojej sesji (model sesji albo dopisek `git-start: model haiku` przy delegacji do lżejszego agenta):

   ```text
   /kit-ai:git-start #150
   ```

2. **Implementacja test-first** — osobiście Ty albo delegat (np. sonnet z effortem high; w T3 Code odpowiadający `target`):

   ```text
   /implement Zaimplementuj #150 według kryteriów z issue: najpierw czerwony test, potem kod do zielonego, commit po każdym zielonym kroku.
   ```

   Wariant procesowy: `/tdd` zamiast `/implement` (oba linkują do [narzędzi zewnętrznych](../start/narzedzia-zewnetrzne.md)). Delegat z modelem równym hostowi idzie inline; z innym providerem — `delegate_task`.

3. **Bramki szybkie lokalnie**, na ścieżkach dotkniętych zmianą (z `timeout`, na `vps` z `uv run --no-sync`):

   ```bash
   timeout 120 uv run --no-sync python -m unittest tests.<moduł>   # albo test-fast <tier> z overlayu
   ```

4. **Commit** (niższy model wystarczy, gdy diff jest już zielony):

   ```text
   /kit-ai:git-commit
   ```

5. **Review na diffie** — minimum bugbot + stack pod typ zmian; przy auth/płatnościach dokładaj security (osobny, świeży kontekst review):

   ```text
   /kit-ai:review-bugbot
   /kit-ai:review-edge        # większa zmiana; przy backendzie/frontendzie review stacku zamiast albo obok
   ```

   Poprawki wracają do kroku 3 (test przy poprawce), potem krok 4 osobnym commitem.

6. **Push i PR** (np. `git-end: model haiku` przy delegacji):

   ```text
   /kit-ai:git-end
   ```

7. **CI i merge.** Poza T3 Code: `gh pr checks <PR> --watch` wzorcem pracy w tle (na `vps` brak CI = brak merge). W T3 Code PR podlinkuj przez `link_pull_request`, obserwację zostaw wątkowi głównemu (`watch_pull_request` — dziecko nigdy nie obserwuje), a po zielonych checkach i review bieżącego head zmerguj dopiero po bramce Spec: niespełniony wiersz High blokuje merge (wyjątki `merge-mimo-spec` / `merge-mimo-wątków` działają tylko z nocy — ręcznie to Twoja jawna decyzja w rozmowie):

   ```bash
   gh pr merge <PR> --merge
   ```

8. **Raport.** Jeden komentarz `## Final report (night-run) — #150` na PR (ręcznie: zwykły komentarz z testem, założeniami i tabelą Spec), na issue tylko link i zamknięcie.

Gdy któryś krok utknie na auth, ACL, migracji albo niejasnej specyfikacji, ręczny odpowiednik needs-human to normalna przerwa: nie zgaduj, tylko zostaw branch i PR otwarty z pytaniem na issue. Noc robi z tego automatyczny komentarz i idzie dalej; ręcznie decydujesz Ty.

## Przykłady

Łańcuch zapasowy bierze się z tieru `targets` w Profilu (zob. [Modele agentów](../konfiguracja/modele-agentow.md)). Jawny model z celu idzie pierwszy, a wpisy tieru są zapasem po limicie.

```text
# model z celu przed zapasem z tieru standard z Profilu
/kit-ai:night-run #N implementacja: target opencode.standard nvidia/moonshotai/kimi-k3.1-pro

# jawny łańcuch modeli na opencode, review w Claude
/kit-ai:night-run #N #M implementacja: opencode nvidia/moonshotai/kimi-k3.1-pro@max, nvidia/qwen/qwen4-35b-a3b@high; claude claude-sonnet-5-5@medium review: claude claude-opus-5-5@high

# każde review na innym kliencie
/kit-ai:night-run #N implementacja: opencode nvidia/moonshotai/kimi-k3.1-pro@max /kit-ai:review-bugbot: target opencode.standard /kit-ai:review-edge: target claude.heavy
```

Raport nocy pokazuje model, który faktycznie pracował, i liczbę kroków w dół łańcucha.

## Zobacz też

- [`wave-run`](wave-run.md) — lekki, dzienny odpowiednik `--parallel` z potwierdzeniem fal w T3 Code.
- [`issue-stats`](nauka-subagenty-narzedzia.md#issue-stats-i-pr-stats) — plan fal, VPS vs local i gotowe komendy uruchomienia.
- [Praca nocna i headless](praca-nocna-i-headless.md) — skrócony opis procedury i wrappera `headless`.
- [Przegląd komend](przeglad.md) — mapa komend kita.
- [Ściąga samouczka](../samouczek/sciaga.md) — cel → komendy po kolei.
