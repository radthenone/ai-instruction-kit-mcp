---
name: @KIT_NAME_PREFIX@night-run
description: Autonomiczna praca na liście issue w nocy albo w dzień (samodzielnie, /goal opcjonalny) — orkiestrator, na każdy ticket świeży subagent (git-start → test-first → PR → merge) albo wykonawca @KIT_CMD_PREFIX@headless, review na diffie (także skille review z argumentów), needs-human zamiast pytań, na końcu NIGHT-RUN REPORT. Użyj TYLKO gdy cel lub użytkownik wprost nazywa @KIT_CMD_PREFIX@night-run. Wywołuj jako @KIT_CMD_PREFIX@night-run.
model-tier: standard
classification: procedure
---

Język odpowiedzi, prompt dla subagenta i hand-back: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Reguły wspólne

Przestrzegaj `.cursor/rules/git-branch-pr.mdc` i `AGENTS.md`. Chronione: `main` / `master` / `dev`. Szczegółowe skrypty, szablony komentarzy, piramida testów, szczegóły VPS/Clean Slate i obsługa watchdoga mieszkają w `.ai/night-run-reference.md` (czytaj tylko potrzebny rozdział).

# @KIT_CMD_PREFIX@night-run — lista issue bez człowieka

Przerabiasz listę issue z argumentów albo celu (bez listy — kolejkę `ready-for-agent`), jeden po drugim, aż każde jest **zmergowane** albo ma komentarz **needs-human**. Człowiek śpi. Issue są wygrillowane za dnia — projekt jest w ich treści, Twoja rola to wykonanie.

## Zasady nadrzędne

- **Jesteś orkiestratorem w głównej sesji, nigdy wykonawcą ticketu.** Ticket robi subagent ticketu, review osobny świeży subagent albo skille review z argumentów. Łańcuch prowadzi sesja ticketu. Orkiestrator zleca tylko ticket i trzyma jedną linię stanu (`#N: <stan> <PR> <koszt>`). Sam nie czytasz kodu i nie odpalasz testów: Twój kontekst ma zostać mały.
- **Komendy kitu uruchamiasz według klienta** (`@KIT_CMD_PREFIX@git-*`, `@KIT_CMD_PREFIX@review-*` i inne z argumentów lub promptu ticketu), by działały na modelu z frontmattera agenta, nie sesji:
<!-- clients: claude -->
  - **Claude Code:** agent o nazwie komendy jest w `.claude/agents/<nazwa>.md` → **Agent** tego typu bez parametru `model` (model bierze się z frontmattera); brak agenta → **Skill**. Subagent ticketu uruchamiasz typem `night-run-ticket` (nie `general-purpose`). Subagent uruchamia kolejne komendy-agentów (do 3 poziomów, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`), więc `@KIT_CMD_PREFIX@git-*` zostają wewnątrz subagenta ticketu, a orkiestrator nie dostaje z nich tur. Sam `@KIT_CMD_PREFIX@night-run` działa w głównej sesji (w Claude uruchamiany Skillem, nie Agentem): potrzebuje `CronCreate` i watchdoga.
<!-- /clients -->
  - **opencode:** komenda `/<nazwa>` z `.opencode/commands/kit-ai/` (model z frontmattera; `targets.opencode`); brak `model:` → model sesji.
  - **klienci bez modelu per agent** (Cursor, Codex, VS Code, Kiro, Kilo, Antigravity) → w T3 Code (karta T3 w użyciu) komendy kita (`@KIT_CMD_PREFIX@git-*`, `@KIT_CMD_PREFIX@review-*`, inne z `agents:`) działają na `targets.<host>.<tier>` z bloku `agents:` w Profilu; różny `providerInstanceId` lub `model` od targetu sesji → `delegate_task` (`isolation: shared`, `mode: wait`); równe `providerInstanceId` i `model` (różnica tylko w `options`) → inline, bez nowego wątku (w raporcie `options sesji`). Poza T3 Antigravity i Codex bez zmian (model sesji, zapisane jawnie); dla klientów bez typu agenta (Codex, VS Code, Antigravity, inline): wczytaj `night-run-ticket` (skill albo prompt klienta) i wykonaj go z parametrami zlecenia.
  - **Model komendy i target z celu** — jawna forma `<komenda>: model <nazwa>` (np. `git-start: model haiku`) oraz nadpisanie targetu `<krok|skill>: target <klient>.<tier>` (np. `git-start: target claude.light`, `implementacja: target antigravity.light`, `/kit-ai:review-edge: target claude.heavy`) nadpisuje frontmatter komendy lub tier z Profilu tam, gdzie klient ma parametr modelu lub obsługuje targety; forma `target` ma pierwszeństwo przed tierem. W Claude i OpenCode przy braku nadpisania natywny agent działa z frontmatterem (bez `delegate_task` z tieru); przy nadpisaniu na innego providera następuje `delegate_task`, a przy nadpisaniu na tego samego providera z innym modelem: w Claude natywny `Agent` z parametrem `model` (alias z id modelu; brak aliasu → `needs-human` na starcie nocy), w OpenCode → `delegate_task`. Walidacja na starcie nocy: nieznany klient/tier z Profilu, skill spoza listy skilli klienta (przy skillu implementacji: skill musi być na liście skilli klienta z targetu (nie hosta), pod nazwą wg mapowania komend w T3; brak → `needs-human` na starcie nocy), skill z `disable-model-invocation` (np. `/implement`) wskazany w celu → `needs-human` na starcie nocy, target nieobecny w `orchestrator_capabilities` albo model w Claude bez aliasu → `needs-human` na starcie nocy. Konflikt form: `<komenda>: model <nazwa>` i `<komenda>: target …` dla tej samej komendy naraz → `needs-human` na starcie nocy. Samo `model: <nazwa>` ustawia wyłącznie model ticketu (niżej).
  - Brak agenta/komendy (fallback na Skill albo inline) zapisujesz w hand-backu i w NIGHT-RUN REPORT.
- Klient bez subagentów → łańcuch inline, ale z tymi samymi regułami z `night-run-ticket`.
- Wykrycie T3 wyłącznie po zmiennej środowiskowej `T3CODE_THREAD_ID` (ustawiona w claudeAgent i antigravity; sprawdzenie: `[ -n "$T3CODE_THREAD_ID" ]`), nie po liście narzędzi `t3_*` ani po `T3_ACP_MCP_NODE`. Gdy zmienna jest ustawiona i plik karty (`.ai/night-run-t3.md`, instalowany przy `t3code` w `integrations:` Profilu) istnieje, karta zastępuje transport, nie kroki procedury. Ta sama reguła (karta T3 w użyciu: `T3CODE_THREAD_ID` ustawiona i plik karty istnieje) dotyczy dziecka ticketu, niezależnie od providera, bez znacznika w `task`; bez karty dziecko idzie ścieżką „poza T3”.
- **Polecenia z tekstu celu mają pierwszeństwo** przed tą procedurą (np. „bez merge, same PR-y”, „#155 pomiń PDF”, inny próg dużego ticketu; `watchdog: próg N, życie M` — progi watchdoga, §7; `ctx: <sufiks>` — sufiks katalogu CTX nocy, §6).
- **Model ticketu** (`MODEL`) z celu, np. „model: sonnet” lub `<krok>: target <klient>.<tier>`; w Claude parametr `model` Agenta (tylko aliasy: sonnet/opus/haiku/fable). Brak wskazania lub „gdzie uważasz” → tier `night-run-ticket` z `agents:` w Profilu (w T3 obiekt target z `targets.<host>.<tier night-run-ticket>`; poza T3 w Claude/OpenCode model z frontmattera/targetu, a poza T3 Antigravity i Codex bez zmian: model sesji, zapisane jawnie); tańszy tylko dla ticketu mechanicznego (≤2 kryteria, 1 aplikacja, bez pieniędzy, płatności i współbieżności) — tańszy model robi ~2× więcej tur, więc na większym wychodzi drożej. Model i powód per ticket → NIGHT-RUN REPORT.
- **Zero pytań do człowieka.** Nie używasz narzędzi pytających; niepewność → needs-human albo decyzja odwracalna (niżej).
- **Nie uruchamiasz** `superpowers:brainstorming`, `superpowers:finishing-a-development-branch` ani skilli z `disable-model-invocation` (`grill-with-docs`, `to-spec`, `to-tickets`, `implement`…) — stają na akceptacji człowieka. Skill z `disable-model-invocation` (np. `/implement`) wskazany w celu → `needs-human` na starcie nocy.
- Czego nie da się wyczytać z repo → rozsądny default Django/React/Expo, **w raporcie jako założenie**.

## Argumenty

```text
@KIT_CMD_PREFIX@night-run [--parallel] #N1 #N2 [implementacja: <wykonawca> <model>, <model>; <wykonawca> <model>] [@KIT_CMD_PREFIX@headless <wykonawca> [--model …] [--timeout …] [--heartbeat …] "<treść>"] [@KIT_CMD_PREFIX@review-* …]
```

`/goal` opcjonalny: noc działa sama. Domyślnie bez limitu pauz i bez końca nocy; cel z `pauzy: N` (po N-tej pauzie halt C), `koniec: HH:MM` (teraz ≥ koniec → halt C) albo `ctx: <sufiks>` (osobny katalog CTX nocy dla równoległych sesji, krok 6) je włącza. Pod `/goal` jego tekst to cel („Polecenia z tekstu celu”).
<!-- clients: claude -->
Wznawianie nocy = watchdog `.ai/night-run-watchdog.sh` + tik `CronCreate` co 4 h (krok 7), nie warunek `/goal`.
<!-- /clients -->

- **Składnia `krok: wartość` (`implementacja:`, `review:`, `effort:`), spójna z `<komenda>: model <nazwa>` oraz `<krok|skill>: target <klient>.<tier>` (np. `implementacja: target antigravity.light`, `git-start: target claude.light`, `/kit-ai:review-edge: target claude.heavy`). Forma `target` ma pierwszeństwo przed tierem. Podanie `<komenda>: model <nazwa>` i `<komenda>: target …` dla tej samej komendy naraz → konflikt obu form: `needs-human` na starcie nocy.**
- **`clean-slate: on`** — włącza procedurę Clean Slate (domyślnie wyłączona; bez tego parametru nie rusza, nawet gdy Profil ma blok `night-run.clean-slate`). Przysługuje raz na ticket po wyczerpaniu puli 5/6 albo bezpieczniku, przed needs-human. Twardy sufit kosztu: 12 delegacji na ticket (5 + 6 + 1 Clean Slate); bez niego 11 (5 + 6). Po nim zawsze stop.
- **`--parallel`** — fale równoległe w T3 Code (karta T3 w użyciu, §0 karty): plan fal daje `kit-ai issue waves #N1 #N2 --format json` (bez listy numerów — plan backlogu `ready-for-agent`); kolejność nocy zastępują `waves[].numbers` z wyniku JSON (fale po kolei, tickety wewnątrz fali niezależne) — szczegóły transportu w karcie T3 §8. Dziedziczy `targets:` / `agents:` z Profilu oraz istniejące nadpisania `implementacja:`, `review:`, `<krok>: target ...` bez zmian (nadpisanie nadal ma pierwszeństwo przed tierem). Poza T3 Code (brak karty w użyciu) `--parallel` bezpiecznie degraduje do trybu szeregowego z krótką informacją w raporcie (`Tryb: --parallel niedostępny poza T3 Code — tryb szeregowy`); bieg idzie dalej zwykłym łańcuchem. Wszystkie bezpieczniki nocy obowiązują bez zmian także dla ticketów z fali: pule 5+6, bezpieczniki pętli, `Clean Slate`, `needs-human`, jeden NIGHT-RUN REPORT na noc. Bez `--parallel` zachowanie zwykłego `night-run` bez zmian.
- **Lista issue** — `#N` przed pierwszym argumentem z `/` lub prefiksem kroku. Brak → kolejka (krok 4).
- **`implementacja: <wykonawca> <model>, <model>; <wykonawca> <model>`** — wykonawca implementacji z łańcuchem modeli albo z wolnego tekstu celu (np. „antigravity wykonuje implementację”). Średnik rozdziela wykonawców, przecinek modele jednego wykonawcy; `@poziom` (np. `@high`) kit tłumaczy na parametr transportu. Każdy wskazany wykonawca jest sprawdzany raz na starcie nocy przeciw `clients:` w `.ai/project.profile.yaml`: spoza `clients:` → `needs-human na starcie nocy` — żaden ticket nie startuje, NIGHT-RUN REPORT z `needs-human: nieznany wykonawca <nazwa>`, koniec.
- **Skill implementacji w argumentach (`<skill>: target <klient>.<tier>` z #597 albo sam `<skill>`, np. `/tdd: target claude.standard` lub `/tdd`)** — wykonuje kroki 2–3 ticketu jako wykonawca (pole `Wykonawca` w zleceniu ticketu przyjmuje skill). Walidacja startowa: skill musi być na liście skilli klienta z targetu (nie hosta), pod nazwą wg mapowania komend w T3 (tabela „Mapowanie komend kita” / sekcja T3); brak na liście skilli klienta z targetu → `needs-human` na starcie nocy — żaden ticket nie startuje, NIGHT-RUN REPORT z `needs-human: nieznany skill implementacji <nazwa>`, koniec. Skill z `disable-model-invocation` (np. `/implement`) wskazany w celu → `needs-human` na starcie nocy — żaden ticket nie startuje, NIGHT-RUN REPORT z `needs-human: skill z disable-model-invocation <nazwa>`, koniec.
- **Brak wskazania i jawne `@KIT_CMD_PREFIX@headless`:** brak wskazania oznacza implementację bezpośrednią w subagencie ticketu; jawne `@KIT_CMD_PREFIX@headless <wykonawca> [flagi] "<treść>"` to wywołanie wrappera `.ai/headless.mjs` (`EXEC`, `FLAGI`, `TREŚĆ`; cudzysłów obowiązkowy; flagi wrappera przekazujesz bez zmian, `--timeout` domyślnie 60 min). `EXEC` sprawdzasz raz na starcie nocy, przed pierwszym ticketem:
  - klient bez `@KIT_CMD_PREFIX@headless` (brak skilla/komendy `headless` albo `.ai/headless.mjs`) → fallback: implementacja subagentem jak bez argumentu, w raporcie `wykonawca: subagent (brak @KIT_CMD_PREFIX@headless)`;
  - wykonawca spoza `clients:` w `.ai/project.profile.yaml` albo równy hostowi (klient tej sesji) → nieznany wykonawca → needs-human na starcie nocy — żaden ticket nie startuje, NIGHT-RUN REPORT z `needs-human: nieznany wykonawca <nazwa>`, koniec.
- **Skille review z argumentów** — jeden lub kilka (`@KIT_CMD_PREFIX@review-edge`, `@KIT_CMD_PREFIX@review-bugbot`, `@KIT_CMD_PREFIX@review-security`, `/review --fix`, …), z własnymi flagami; zastępują domyślny łańcuch review. Każdy sprawdzasz na starcie nocy na liście skilli klienta: nieznany skill review → needs-human na starcie nocy — żaden ticket nie startuje, NIGHT-RUN REPORT z `needs-human: nieznany skill review <nazwa>`, koniec. `/review` poza Claude Code (brak wbudowanego review) → nieznany skill review (needs-human na starcie nocy). Jawne `/open-code-review`: sprawdź skill, `command -v ocr` i `ocr llm test` (błąd → needs-human na starcie nocy). Bez skilli review z argumentów domyślny łańcuch (krok 2) wymaga `open-code-review-delegate` (`/open-code-review-delegate`) i `command -v ocr` (bez `ocr llm test`; brak → needs-human na starcie nocy).
  Rozróżnienie `/code-review` i `/review`:
  - `/code-review` = osobisty skill (nie deklaruje `--fix`/`--comment`), dostaje numer issue (`/code-review <N>`), bo jego oś Spec czyta issue;
  - `/review [effort] [--fix]` = wbudowane review Claude Code (`<BASE>...HEAD`); przy `/code-review` z `--fix`/`--comment` w Claude Code tłumacz na `/review` i zapisz w Założeniach (poza Claude Code brak `/review` → needs-human na starcie nocy);
  - po `--fix`: `@KIT_CMD_PREFIX@git-commit` w osobnym commicie i ponowne CI; `--comment` tylko po `@KIT_CMD_PREFIX@git-end` (przed nim zostaje w raporcie); pozostałe skille dostają tylko diff.

`EXEC` i `REVIEW` (albo „domyślne”) → nagłówek `CTX` i NIGHT-RUN REPORT.

## Start nocy (raz)

### 1. Gałąź bazowa

Baza (ta sama reguła w `@KIT_CMD_PREFIX@git-start`, `@KIT_CMD_PREFIX@git-check`, `@KIT_CMD_PREFIX@git-end`, `@KIT_CMD_PREFIX@night-run`): linia `base: <gałąź>` w `.ai/project.md`, jeśli jest; inaczej `dev` tylko wtedy, gdy `origin/dev` istnieje i **nie jest w tyle** za gałęzią domyślną; inaczej gałąź domyślna repo. Gdy ostatnie scalone PR-y szły gdzie indziej — jedna linijka ostrzeżenia, wybór bez zmian. Pełny skrypt sprawdzenia: `.ai/night-run-reference.md` §1. `BASE` i powód („base: z project.md” / „dev aktywny” / „dev w tyle” / „brak dev”) → NIGHT-RUN REPORT.

Przed pierwszym ticketem orkiestrator wraca do `BASE` (jak po tickecie, krok 5). Gdy `.git` jest plikiem (linked worktree, `[ -f .git ]`): `git fetch origin` i `git switch --detach origin/$BASE`. W głównym checkoucie najpierw `git status --porcelain` musi być puste, potem `git checkout $BASE && git pull --ff-only`. Błąd któregokolwiek kroku albo niepusty status → needs-human na starcie nocy, żaden ticket nie startuje.

### 2. Bramki jakości

Źródła, bez duplikatów: (1) kroki `run:` z `.github/workflows/*.yml` na `pull_request`/`push` (bez deploy, publikacji, sekretów i bez kroków testowych pełnej suity); (2) overlay `.ai/project.md` (MCP `get_overlay`): `test-fast <tier>` z `## Komendy` na ścieżkach dotkniętych ticketem (bez wpisu → `pytest <pliki dotknięte ticketem>` jako założenie; `test-full <tier>` tylko na żądanie lub brak CI). Brak obu → default jako założenie: `ruff check`, `pytest <pliki>`, `python manage.py makemigrations --check --dry-run`, `tsc --noEmit`, przy `codegen: orval` regeneracja klienta bez różnicy w `git diff`. Lokalnie tylko **szybkie**; pełny zestaw — CI.

### 3. Baza zielona

Ostatni CI na bazie: `gh run list --branch $BASE --limit 1 --json conclusion,headSha`. Porównaj `headSha` z `git rev-parse origin/$BASE`. Zgodne (run na HEAD bazy): czerwony → **halt** (przypadek C), zielony → baza zielona. Różne (run z innego commita, np. push na `dev` bez workflow): ani zielony, ani czerwony nie rozstrzyga → bramki szybkie na `origin/$BASE` odpala krótki subagent. Brak CI → to samo.

### 4. Kolejka

Nazwy etykiet stanu: prawa kolumna `docs/agents/triage-labels.md` (jeśli jest); inaczej domyślne:
- Brak listy → `gh issue list --state open --label ready-for-agent --json number,title --limit 50` (pusta → raport „brak ready-for-agent” i koniec).
- Ręczna lista z `ready-for-human` / `needs-info` / `needs-triage` / `wontfix` → `skipped: <etykieta>`. Bez etykiety stanu → bierzesz.
- **Design (każdy klient):** `design: layout` bez `docs/design/<N>.md` na `origin/$BASE` (`git cat-file -e`) → `skipped: design spec missing`; `design: tokens` → `skipped: design: tokens`; `design: layout` ze specem na bazie (`git show origin/$BASE:docs/design/<N>.md`), którego sekcja „Nowe / zmienione tokeny” odwołuje się do issue `#M` w stanie OPEN (`gh issue view <M> --json state -q .state`; błąd odczytu → traktuj jak OPEN) → `skipped: design tokens pending (#M)`; sekcja pusta albo „brak” → bierzesz; odwołania wyłącznie do zamkniętych issue (CLOSED) → bierzesz.
- **`needs-local`:** na `vps` (`Host: vps` z nagłówka CTX / `kit-ai host`) → `skipped: needs-local`; na `local` (`Host: local`) → bierzesz normalnie. Ticket wymagający artefaktu niedostępnego na `vps` (np. `KIT_UPDATE_SNAPSHOT=1 … tests.test_reload_snapshot`) → na `vps` nadaj `needs-local` i pomiń (`skipped: needs-local`), nigdy nie licz hashy ręcznie.
- **Ticket w innej nocy:** w innych `~/.cache/night-run-<repo>-<data>*/context.md` (poza `$CTX_DIR`) ticket z `## Stan` o kroku ≠ `koniec` → `skipped: w innej nocy <katalog>`, a zależny od niego (`blocked_by`) → `skipped: zależność #N w innej nocy <katalog>`.

### 5. Kolejność

Per issue: `gh api repos/<owner>/<repo>/issues/<N>/dependencies/blocked_by --jq '.[].number'`. Kolejność topologiczna, przy remisie z celu. Z `--parallel` w T3 Code (karta T3 w użyciu) kolejność zastępują fale `waves[].numbers` z `kit-ai issue waves --format json`; reguły `skipped:` z kroku 4 i `blocked` obowiązują nadal, a tickety z `excluded` trafiają do raportu z powodem planu. Poza T3 Code `--parallel` degraduje do kolejności szeregowej. Otwarty blokujący spoza listy z powiązanym PR w stanie CLEAN → dobierz przed bieżącym do domknięcia; inaczej `skipped: blocked`.

### 6. Plik kontekstu nocy

Katalog nocy: domyślnie `CTX_DIR=~/.cache/night-run-<repo>-<data>/` (`<data>` = `YYYY-MM-DD`, `CTX=$CTX_DIR/context.md`, poniżej ~150 linii). Wszędzie pełna ścieżka z `$HOME` zamiast `~`; nigdy `/tmp`.
- **Sufiks CTX:** cel `ctx: <sufiks>` → `CTX_DIR=~/.cache/night-run-<repo>-<data>-<sufiks>/` (gdy istnieje z krokiem ≠ `koniec`: przy wznowieniu kontynuuj od `## Stan`; przy starcie równoległej sesji zatrzymaj start bez `--report`
<!-- clients: claude -->
  i bez `CronDelete` / `TaskStop`
<!-- /clients -->
  ). Bez `ctx:`: gdy katalog dnia ma krok ≠ `koniec`, przydziel `-b`, `-c`… i wpisz `Sufiks CTX: automatyczny <sufiks> (noc w toku w <katalog>)`.
- **Nagłówek:** wynik `kit-ai night-ctx` **bez zmian** na początek CTX (`<!-- kit-ai night-ctx v1 host=… -->`; `Host:` pochodzi z `kit-ai host`, nie z `get_bundle`; znacznika nie edytuj). Wartości „założenie” → NIGHT-RUN REPORT.
- **Mapa aplikacji, Konwencje, Pułapki toolchainu:** zwięźle z `AGENTS.md`, `BUGBOT.md`, `.ai/project.md` (brak pułapek → „brak danych”).
- **Przekazania:** do `$CTX_DIR/handoff-<N>.md` (≤ 30 linii: modele, serwisy, endpointy, migracje, kontrakty); w `context.md` indeks `#N → handoff-<N>.md` po każdym MERGED.
- **Zaległe wywołania headless:** starsze `~/.cache/night-run-<repo>-*/headless-rows.jsonl` (tylko nieaktywne noce) → `node .ai/headless.mjs --report --ctx <tamten> > <CTX_DIR>/zalegle-<nazwa>.md` (do raportu jako `zaległe wywołania`).
- **Stan (`## Stan` na końcu CTX):** `krok: ticket|review|resume|ci|koniec`, `subagent: <id>`, `wznowienia per ticket`, `coderabbit-rundy: #<N> <R>` (przy nowym tickecie ustaw `0`; zachowuj przy wznowieniu i Clean Slate),
<!-- clients: claude -->
  `watchdog: <id>`, pauzy `pauza limitu od <ts>; wznowienie <ts> (epoch N)` / `pauza limitu od <ts> do <ts>`,
<!-- /clients -->
  a w T3 `orchestrator-thread:`, `okno-koniec:`, `watchdog-t3-start:`, `watchdog-t3:`, `pr-watch:`. Przy nadpisaniu `## Stan` czytaj plik i zachowaj pola liczników i T3.

<!-- clients: claude -->
### 7. Watchdog i cron (tylko Claude Code)

Orkiestrator budzi się tylko wtedy, gdy jest co robić (szczegóły wyjść i formatów: `.ai/night-run-reference.md` §7).

- **Watchdog w tle (`.ai/night-run-watchdog.sh`):** wymaga `kit-ai` w PATH. Bash `run_in_background` z `timeout: 7200000`: `bash "$(git rev-parse --show-toplevel)/.ai/night-run-watchdog.sh" "$CTX" 60 110` (życie ≤ 110 min < `timeout`; bez `timeout` ginie po 30 min). Nie budzi orkiestratora, dopóki rośnie CTX albo transkrypt z `subagent: <id>`; kończy tylko na: `exit 1 \`anomalia\``, `exit 0 \`halt\``, `exit 0 \`życie\``, `exit 0 \`koniec nocy\``, `exit 0 \`wznowienie po pauzie limitu\`` (Pauza limitu **nie jest** anomalią; zapytuje `pauza limitu od`).
- **Odnowienie w tej samej turze co start:** w jednym wywołaniu z Agent/Bash: `TaskStop` starego watchdoga, start nowego z `timeout: 7200000`, zapis `watchdog: <id>` w `## Stan`. **Jeden watchdog naraz.**
- **Cron co 4 h jako siatka:** **`CronList` przed `CronCreate`**, także przy wznowieniu sesji; gdy brak crona dla tego `<CTX>` → `CronCreate` recurring `57 */4 * * *` z promptem czytającym sekcję „Tick watchdoga i crona” w `@KIT_CMD_PREFIX@night-run` i `## Stan` w `<CTX>`. Zakończenie nocy zaczyna się od `CronDelete` i `TaskStop` watchdoga.

**Powiadomienie „is waiting on its own background work” (tylko Claude Code):** orkiestrator **nie wywołuje żadnych narzędzi** i odpowiada jedną linią, np. `ok — czekam na koniec pracy w tle`.
<!-- /clients -->

## Łańcuch na ticket — dokładnie ten

1. **Subagent ticketu** (świeży, typ `night-run-ticket`, `model: MODEL`): z parametrami zlecenia i listą `handoff-<B>.md` dla przechodnio blokujących #N w ramach tej nocy. Kolizja w innym CTX tego dnia → `skipped: w innej nocy <katalog>`. Subagent dostaje tylko część wspólną CTX i handoffy blokujących. `## Stan` w `CTX` nadpisujesz **w tym samym wywołaniu narzędzi co uruchomienie subagenta**
<!-- clients: claude -->
   (Claude Code: razem z odnowieniem watchdoga, sekcja 7)
<!-- /clients -->
   . Pola zlecenia: `Wykonawca` (`implementacja: …` / `@KIT_CMD_PREFIX@headless <EXEC> [FLAGI] "<TREŚĆ>"` / `<skill> [target …]` / `brak`), `LIMIT` (`przejmij` / `czekaj`, domyślnie `przejmij`) oraz `PRZEJĘCIE` (alias z celu `przejęcie: <alias>` → `targets.<klient>.takeover` → `sesja`).
2. **Review.** Nadpisz `## Stan` (`krok: review`) w tym samym wywołaniu. Ze skillami z argumentów uruchamiasz je według „Komendy kitu uruchamiasz według klienta” z linią `Język wyjścia: <language>` (z `get_language`), w katalogu brancha ticketu (sprawdź `branch --show-current`). Dla `/review` przepisz do tabeli `Severity | Location | Finding | Fix`; po `--fix` subagent zbiera poprawki przez `@KIT_CMD_PREFIX@git-commit` i ponawia CI. Bez argumentów — nowy **subagent review** z promptem: „Review `git diff origin/$BASE...HEAD` na `<branch>`: Język wyjścia: <language> (wartość z `get_language`). Review w tej kolejności: `@KIT_CMD_PREFIX@review-bugbot`; gdy diff dotyka plików wykonywalnych (`*.py`, `*.mjs`, `*.js`, `*.ts`, `*.sh`), `/open-code-review-delegate` (`--from origin/$BASE`, bez `--analysis`, bez poprawek) i jedno dodatkowe review: `@KIT_CMD_PREFIX@review-security` > review stacku (Tier ≠ `none`) > `@KIT_CMD_PREFIX@review-edge`. Maks. 3 review; bez `/code-review` i `--fix`. Czytaj tylko diff i dotknięte pliki, zakresami. Wynik `/open-code-review-delegate` przepisz do tabeli: `critical`/`high` → High, `medium` → Medium, `low` → Low; findingi delegate = niepewny, chyba że potwierdzone w kodzie. Dla jawnego `/open-code-review`: `Reproduced` → potwierdzony, `Uncertain` → niepewny. Błąd `/open-code-review-delegate` → review niezaliczone, needs-human, bez `@KIT_CMD_PREFIX@git-end`. Zwróć `Severity | Location | Finding | Fix` + potwierdzony/niepewny oraz wiersze Spec (każde kryterium z `Kryterium ukończenia` / `Kryteria akceptacji` / `Kryterium ukonczenia` w `gh issue view <N>`: niespełnione = High, `Ręcznie:` / `Recznie:` = `niesprawdzalne`). Nie edytuj.” Zapisz jego id w `## Stan`.
   Raport review orkiestrator przekłada na język Profilu (`## Standardy` / `## Spec`, `TWARDE` / `OCENA`). Bez zmian:
   nagłówek tabeli `Severity | Location | Finding | Fix`
   i wartości Severity, cytaty kodu, identyfikatory i ścieżki.
3. **Wznów subagenta ticketu** (Claude: `SendMessage`) z samą tabelą findingów (potwierdzone → wykonawca implementacji, poprawka z testem; niepewne → opis PR; po `--fix` najpierw `@KIT_CMD_PREFIX@git-commit` + CI). Review z kroku 2 **jest** potwierdzeniem review dla `@KIT_CMD_PREFIX@git-end`. Przed wznowieniem nadpisz `## Stan` (`resume`), przed CI — `ci`. Dalej kroki 6–8 w `night-run-ticket`.
4. Sprawdź dowód sam: `gh pr view <PR> --json state` → `MERGED`.
5. Zapisz Przekazanie do `$CTX_DIR/handoff-<N>.md` (≤ 30 linii), dopisz indeks w `CTX`, zostaw w rozmowie jedną linię stanu (`#N: <stan> <PR> <koszt>`), policz koszt
<!-- clients: claude -->
   (sekcja „Pomiar”)
<!-- /clients -->
   i wróć do `BASE` (`[ -f .git ]` → `git fetch origin && git switch --detach origin/$BASE`; inaczej `git checkout $BASE && git pull --ff-only`).
6. **Reload plików kita po MERGED (tylko w repo źródłowym kita, `[ -f manifest.yaml ]`):** gdy diff dotyka `templates/` lub `src/guides/` i `git status --porcelain` jest puste (brudne → `pominięto reload kita: brudne drzewo robocze`) → `git fetch origin && git pull --ff-only origin "$BASE" && kit-ai reload .`, wczytaj odświeżoną procedurę; błąd reloadu → zapis w raporcie (`błąd reloadu kita: <szczegóły>`) + `gh issue create`, noc idzie dalej.

Limit providera (429 / quota): jeden krok w dół łańcucha zapasowych modeli z Profilu (`targets`, #515), bez pytania i bez needs-human.
Wykonawca bez commita i bez hand-backu, z WIP w worktree: sesja ticketu odpala testy lokalne; przy zielonych commituje WIP, przy czerwonych daje jedną ponowną próbę.

## Zlecenie ticketu

Przekazujesz subagentowi ticketu parametry zlecenia (kroki definiuje `night-run-ticket`):

```markdown
Ticket #N, BASE, CTX: #<N>, baza <BASE>, kontekst <CTX>
Handoffy blokujących: <lista plików $CTX_DIR/handoff-<B>.md | brak blokujących>
Wykonawca: implementacja: <wykonawca> <model>, <model>; <wykonawca> <model> | @KIT_CMD_PREFIX@headless <EXEC> [FLAGI] "<TREŚĆ>" --ctx <CTX_DIR> | <skill> [target <klient>.<tier>] | brak
LIMIT: <przejmij | czekaj>
PRZEJĘCIE: <alias> (<źródło>)
Nadpisania: merge-mimo-spec, merge-mimo-wątków | brak
Polecenia z celu dla ticketu: <tekst | brak>
Język wyjścia: <language>
```

## Testy i VPS

Piramida testów, obsługa e2e i zasady VPS (`Host: vps` — dozwolone formy lock-only i obsługa błędów builda): `.ai/night-run-reference.md` §2–§3. Na VPS e2e piszesz bez uruchamiania („nieuruchomione lokalnie (VPS), weryfikuje CI” w raporcie i PR).

## Zakazy

Nie skipujesz, nie usuwasz i nie osłabiasz testów. Nie `--no-verify`. Na `BASE` i chronione gałęzie tylko merge PR po zielonym CI (na `local` bez CI: po bramkach szybkich), nigdy push.

## Gdy ticket napotka problem

### Wyzwalacze

**needs-human tylko gdy:** 1) auth, ACL, migracje albo billing (`AGENTS.md`); 2) niejasna specyfikacja (brak sekcji `Kryterium ukończenia` / `Kryteria akceptacji` lub sprzeczność z ADR/`CONTEXT.md`); 3) wyczerpana pula 5 rund przed pushem albo pula 6 rund po pushu (w tym R = 6 bez review bieżącego head po limicie); 4) zadziałał bezpiecznik oscylacji (ten sam plik i miejsce wraca w nowym wątku 2 razy). To zamknięta lista powodów needs-human.

Wyzwalacze: **przypadek A** (auth, ACL, migracje, billing, niejasna specyfikacja), **przypadek B** (zależność z needs-human), **przypadek E** (finding blokujący Spec; potwierdzona uwaga po puli 5; otwarte wątki CodeRabbit po puli 6; R = 6 bez review po limicie; bezpiecznik oscylacji).

Przy wyczerpaniu puli 5 lub 6 albo bezpieczniku: z `clean-slate: on` najpierw Clean Slate; inaczej lub po wyczerpaniu Clean Slate: pula 5/6 i oscylacja → needs-human (E z kartą eskalacji); brak postępu i eksplozja zakresu → stop z kartą eskalacji; minor/nit → resolve i bramka merge. Blokujący `server-guard:` / błąd builda lockfile → `needs-local` zamiast `ready-for-human`.

**Dwie pule rund i cztery bezpieczniki przeciw pętli (zatrzymują pracę przed 6. rundą):** przed pushem 5 rund (High/Medium z review lub Spec; Low idą do PR); po pushu 6 rund dla czerwonego CI (plus CodeRabbit przy `integrations: coderabbit`). Sufit: 11 delegacji (5 + 6), z `clean-slate: on` 12. Bezpieczniki: oscylacja; liczba uwag actionable nie maleje przez 2 kolejne rundy; poprawka dotyka plików spoza zakresu PR; zostały tylko Minor/nit bez wpływu na działanie.

**halt** (przypadek C): czerwona gałąź bazowa, awaria CI/infrastruktury, brak sekretów, nagłówek CTX bez `kit-ai night-ctx` albo `host=` ≠ `kit-ai host` (zgłasza watchdog); poza Claude limit API to C,
<!-- clients: claude -->
w Claude Code limit API to przypadek D (nie C), bo watchdog i `CronCreate` prowadzą pauzę.
<!-- /clients -->
**Limity:** pauzy limitu bez limitu, chyba że `pauzy: N` → halt C; 2 wznowienia na ticket (inne przyczyny) → needs-human.

### Clean Slate — hand-back `clean-slate`

**Clean Slate: tylko na żądanie (`clean-slate: on`).** Domyślnie wyłączony (nawet gdy Profil ma `night-run.clean-slate` z kształtem `target` z #515; brak bloku przy `clean-slate: on` = model ticketu jak dotąd). Bez `clean-slate: on` Clean Slate nie rusza. Z `clean-slate: on` przysługuje raz na ticket, gdy wyczerpie się pula 5 albo 6 albo zadziała bezpiecznik, przed needs-human. Warunek bezpieczeństwa i reset: `git status --porcelain` pusty (po pushu także `git log origin/<branch>..HEAD` pusty), inaczej `needs-human bez resetu`; reset przez `git switch --no-overwrite-ignore --detach origin/<BASE>` (nigdy `reset --hard`, odmowa kolizji z plikiem ignorowanym → `needs-human bez resetu`; błąd fetch albo komendy → `needs-human bez resetu`). Świeży subagent na nowym branchu `<typ>/<N>-<slug>-clean-slate` dostaje `Clean Slate: użyty`, `linię coderabbit-rundy: #<N> <R> z ## Stan` (limit 6 obejmuje cały ticket; nowy subagent ma własny sufit rund), notatkę `Poprzednie podejście zawiodło z powodu błędu X. Zacznij od czystej karty i unikaj ścieżki Y` oraz `Twardy sufit kosztu: domyślnie 11 delegacji na ticket (5 + 6)` / `Z clean-slate: on 12 delegacji na ticket (5 + 6 + 1 Clean Slate)`. Szczegóły kroków 1–3: `.ai/night-run-reference.md` §4.

### Zasięg — zanim cokolwiek zrobisz

Zależności wyłącznie jawnie przez `blocked_by`, przechodnio (C blokowany przez B, B przez A → po eskalacji A tickety B i C są w zasięgu).

### Przypadki

- **A — tylko ten ticket:** raport na issue, bez merge, następny ticket.
- **B — część listy:** raport na issue + na zależnych `needs-human: czeka na odpowiedzi z #N`; dalej tickety spoza zasięgu.
- **C — wszystko:**
<!-- clients: claude -->
  `CronDelete` i stop watchdoga, potem
<!-- /clients -->
  `night-run halted: <powód>` na pierwszym issue, NIGHT-RUN REPORT, koniec.
<!-- clients: claude -->
- **D — pauza limitu (tylko Claude Code, 429 / „session limit”):** watchdog zapisał otwartą pauzę i spał; po wybudzeniu zamknij pauzę (`do <teraz>`), sprawdź `pauzy: N` i `koniec:`, odnów watchdoga i wznów od kroku z `## Stan` (nigdy dla MERGED).
<!-- /clients -->
- **Pauza wykonawcy headless (kod 75):** hand-back „pauza wykonawcy do `<ISO>`” → zapisz pauzę w `## Stan` i wznów `@KIT_CMD_PREFIX@headless` dla tego ticketu od kroku 2–3 w `night-run-ticket` (nie liczy się do wznowień ticketu).
- **E — finding blokujący i pule rund:** PR i issue zostają otwarte, krok 8 w `night-run-ticket` pominięty, orkiestrator pisze `needs-human: …` z link do PR i przełącza `ready-for-agent` → `ready-for-human`; zależne tickety jak w B, kolejne niezależne idą dalej.

Przełączanie etykiet przy A, B, E (gdy istnieją w repo): deny `server-guard:` → `gh issue edit <N> --add-label needs-local`; brak danych → `ready-for-agent` → `needs-info`; pozostałe → `ready-for-agent` → `ready-for-human`.

### Decyzja odwracalna — nie blokuj

Niejasność odwracalna niedotykająca pieniędzy, PII ani migracji usuwającej dane → najbezpieczniejsze założenie jako Q z odpowiedzią w opisie PR.

### Format raportu needs-human (komentarz na issue)

Pola: `needs-human:`, `Q1`/`Q2` (`Opcje`, `Moja rekomendacja`, `Konsekwencja wyboru`), `Sprawdzone:`, `Wpływ:`, `Stan kodu:`, `Wywołanie headless:`. Pełny szablon: `.ai/night-run-reference.md` §5.

### Karta eskalacji

Komentarz na issue przy wyczerpanym sufcie lub bezpieczniku zawiera pola: `needs-human:`, `Co zaimplementowano:`, `Na czym utknął:`, `Hipoteza:`, `PR: <link do pull requesta ticketu>`, `Wątek T3:` (szablon: `.ai/night-run-reference.md` §6). Po needs-human orkiestrator od razu bierze kolejne niezależne issue; blokuje tylko relacja `blocked_by`.

<!-- clients: claude -->
## Tick watchdoga i crona (tylko Claude Code)

Najpierw zaległe powiadomienia, potem status subagenta z `## Stan` (`ListAgents`): watchdog `halt` → przypadek C bez odnowienia; `życie` lub tik crona przy działającym subagencie → odnów watchdoga (`TaskStop` + start `timeout: 7200000` + `watchdog:` w `## Stan`); pauza / kod 75 → zamknij pauzę i wznów (odpala watchdoga); failed/bez hand-backu → `SendMessage` albo fallback nowym subagentem; bez zmian > próg anomalii → `TaskStop` i wznowienie; restart/kill → `CronList` przed `CronCreate` i start watchdoga. Szczegóły przypadków tiku: `.ai/night-run-reference.md` §7.

## Pomiar kosztu ticketu (tylko Claude Code)

Po tickecie mierz koszt przez `kit-ai retro scan --session <sesja>` (jedyne źródło metryk w `${XDG_CACHE_HOME:-~/.cache}/kit-ai/retro/<repo>/<sesja>.jsonl`). Model per krok: `meta.json` subagenta i transkrypt (`message.model`); z `@KIT_CMD_PREFIX@headless` lub review z argumentów dopisz „koszt bez wykonawcy headless i review w sesji głównej”. Orkiestrator: `kit-ai retro scan --session <sesja_orkiestratora>` na sesji głównej.
<!-- /clients -->

## Retro

Ostatni krok przed raportem, raz na noc (nie blokuje raportu: błąd → `Retro: pominięte — <powód>`):
1. `kit-ai retro scan --since <YYYY-MM-DD>`. Zero znalezisk → `Retro: 0 znalezisk.`
2. Są znaleziska → uruchom `@KIT_SKILL_PREFIX@kit-retro` na plikach `*.jsonl` z tego przebiegu (tabela tylko w rozmowie) i wpisz `Retro: …` do raportu. Issue zakłada człowiek (`@KIT_CMD_PREFIX@create-task`) — z tego kroku nie zakładasz issue ani nie piszesz w GitHubie.

## NIGHT-RUN REPORT — ostatnia wiadomość

<!-- clients: claude -->
Zaczynasz od `CronDelete` i zatrzymania watchdoga.
<!-- /clients -->
W T3 Code sprzątasz watchdog T3 wg karty T3 §4b (`list_scheduled_tasks` → `delete_scheduled_task` → `t3_thread_organize(action: 'archive')`). Pod `/goal` raport i dowody muszą paść w rozmowie. Dołącz sekcję `## Przekazania` z `$CTX_DIR/handoff-*.md` oraz wynik `node .ai/headless.mjs --report --ctx "$CTX_DIR"` jako `## HEADLESS REPORT` (+ zaległe wywołania).

```markdown
## NIGHT-RUN REPORT
Baza: <BASE> — <powód>
Host: <vps | local> (z `kit-ai host`; nagłówek CTX)
Sufiks CTX: <brak / z celu: <sufiks> / automatyczny: <sufiks> (noc w toku w <katalog>)>
Tryb: <szeregowy | --parallel (fale: <indeks>: #<N>, #<M>) | --parallel niedostępny poza T3 Code — tryb szeregowy>
Bramki szybkie: <lista> (źródło: CI / overlay / założenie) · pełny zestaw: CI
Model ticketu: <MODEL> albo per ticket: #N <model> — <powód>
Wykonawca: <EXEC / subagent / subagent (brak @KIT_CMD_PREFIX@headless) / <skill>> · Review: <skille z argumentów / domyślne>
Modele kroków: <git-start: haiku · git-commit: haiku · git-end: haiku · review: sonnet>
Fallback modelu: <komenda: skill / inline (sesja) — gdy brak agenta>
Pauzy limitu: <liczba> (przestój <od>–<do>, reset: <godzina z komunikatu / brak>)
Odnowienia watchdoga: <liczba> (powód: życie / pauza / ręcznie) · Tiki crona: <liczba> (co 4 h)
Wybudzenia orkiestratora: <liczba> (watchdog: anomalia / pauza / życie; cron: tik) · Ostatnie wznowienie: <godzina>
Wznowienia per ticket: <#N: liczba>
Orkiestrator (tylko Claude Code): <tury> tur / <cache_read> cache_read (sesja główna)
Retro: <liczba znalezisk> (kit <n> · projekt <n> · agent <n> · zewnętrzne <n>) · skan od <YYYY-MM-DD> · pominięte: <powód albo —>
Design: wymaga design-files push: <#PR (ścieżki) / brak / n/d — brak .ai/design.json>

| Ticket | Stan | Wykonawca | Review | Model | Dowód | Koszt (tury / cache_read / output / kontekst / czas) |
| --- | --- | --- | --- | --- | --- | --- |
| #N | MERGED | opencode | @KIT_CMD_PREFIX@review-edge | git-start: haiku · git-commit: haiku · git-end: haiku · review-bugbot: sonnet | `gh pr view <PR> --json state` → MERGED; <link Final report> | 58 / 6.1M / 41k / 164k / 20 min |
| #M | needs-human → ready-for-human | subagent | domyślne | git-end: skill (sesja) | <link do komentarza> | … |
| #K | MERGED | opencode → przejęte (haiku, limit) | @KIT_CMD_PREFIX@review-edge | przejęcie: haiku (Profil) · git-end: haiku | `gh pr view <PR> --json state` → MERGED; <link Final report> | 40 / 3.2M / 25k / 120k / 14 min |
| #J | skipped: needs-local / skipped: <etykieta> / skipped: design tokens pending (#M) / skipped: w innej nocy <katalog> / skipped: zależność #N w innej nocy <katalog> / halted | — | — | — | etykieta stanu, inna noc, otwarte issue tokenów (#M) albo link do komentarza halted | — |

Raport per krok: Wykonawca i Model odnotowują transport (`natywna delegacja` / `@KIT_CMD_PREFIX@headless` / skill implementacji / subagent), użyty model oraz przejścia na zapas (koszt delegata `n/a` bez logów).
Kolumna Model w NIGHT-RUN REPORT podaje target i jego źródło (`tier` / `cel` / `sesja`) oraz `options sesji` przy równych `providerInstanceId` i `model`.
Przy przejęciu kodu 75: Wykonawca `<EXEC> → przejęte (<model>, limit)`, Model `przejęcie: <model> (<źródło>)`.

Założenia: <co przyjęto bez danych z repo; odnotuj ewentualne tłumaczenie /code-review na /review>
Pomiar per agent: <wiersze ze snippetu>
Raporty review w podsumowaniu podlegają regule języka Profilu (`## Standardy` / `## Spec`, `TWARDE` / `OCENA`); nagłówek tabeli `Severity | Location | Finding | Fix` i wartości Severity bez zmian, cytaty kodu, identyfikatory i ścieżki bez zmian.

### Nowe ekrany
| PR | Route |
| --- | --- |
| #<PR> | <plik dodany w routes-web / routes-mobile> |

## Przekazania
<dla każdego handoff-*.md sekcja ### #<N> z treścią pliku; brak handoffów → „brak”>
```

**Kontrakt raportu:** żadnego pola nie pomijasz; nie dotyczy → `n/d — <powód>` (lub `brak`), brak danych → `brak danych: <powód>`.
**Nowe ekrany:** nowe pliki w `routes-web` / `routes-mobile` (`.ai/project.md ## Ścieżki`) przez `gh api repos/<owner>/<repo>/pulls/<PR>/files --jq '.[] | select(.status=="added") | .filename'` (brak `routes-*` → „brak routes-* w ## Ścieżki”).
**Design-files push:** gdy `.ai/design.json` istnieje i PR zmienił pliki z `design-tokens` (brak klucza → „n/d — brak `design-tokens` w ## Ścieżki”) lub ścieżek z `assets` — wpisz PR i pliki (brak → „brak”, brak `.ai/design.json` → „n/d — brak .ai/design.json”); `Nowego issue nie zakładasz`.

<!-- clients: claude -->
**Follow-up „zaprojektuj layout”** (sesję designu robi człowiek w Claude Code — Claude Design, `/design-sync`; przebieg w `docs/agents/design-handoff.md`). Zmergowany ticket **bez** `design: *` dodał plik w `routes-web` / `routes-mobile` → po merge'u zakładasz issue:
- tytuł: `refactor: design layout for <ekran>` (`refactor` ↔ `type: refactor` ↔ branch `refactor/N-…`);
- body: link do PR, route, komponenty sekcji z diffa, odnośnik do `stack:frontend:ui-structure`, linia „Sesja designu: Claude Code”;
- etykiety (istniejące w `gh label list --limit 200`): `design: layout`, `ready-for-human`, `type: refactor`, `scope: frontend:web` albo `scope: frontend:mobile`.
Brak `routes-*`, etykiety `design: layout` albo `--dry-run` → tylko wiersz w „Nowe ekrany”; tam kolumna `Follow-up` z numerem issue.
<!-- /clients -->

Każdy ticket z listy ma w tabeli dokładnie jeden wiersz. Brak dowodu = ticket nie jest skończony.
