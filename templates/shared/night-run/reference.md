# Referencje procedury @KIT_CMD_PREFIX@night-run

Szczegółowe materiały pomocnicze wydzielone z procedury `@KIT_CMD_PREFIX@night-run`, wspólne dla wszystkich klientów (instalowane jako `.ai/night-run-reference.md`). Przeczytaj odpowiednią sekcję wtedy, gdy potrzebujesz pełnego skryptu, szablonu komentarza albo szczegółów technicznych kroku.

## 1. Skrypt ustalania gałęzi bazowej (`### 1. Gałąź bazowa`)

```bash
git fetch --all --prune
DEFAULT=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name)
BASE=$(sed -n 's/^base:[[:space:]]*\([^[:space:]]*\).*/\1/p' .ai/project.md 2>/dev/null | head -1)
if [ -z "$BASE" ]; then
  BASE=$DEFAULT
  if git rev-parse -q --verify origin/dev >/dev/null \
     && ! { git merge-base --is-ancestor origin/dev "origin/$DEFAULT" \
            && [ "$(git rev-parse origin/dev)" != "$(git rev-parse "origin/$DEFAULT")" ]; }; then
    BASE=dev
  fi
fi
LAST=$(gh pr list --state merged --limit 5 --json baseRefName -q '.[].baseRefName' \
  | sort | uniq -c | sort -rn | awk 'NR==1{print $2}')
[ -n "$LAST" ] && [ "$LAST" != "$BASE" ] && echo "uwaga: baza $BASE, ostatnie scalone PR-y szły do $LAST"
```

## 2. Testy — piramida po zależności, nie po warstwie

Poziomy: **unit** (bez bazy) · **integration-db** (`django_db`: ORM, endpointy, webhooki) · **integration** (żywe usługi, marker `integration`) · **e2e** (Playwright lub runner z repo).

- Zewnętrzne API płatności i podobne zawsze atrapą.
- **Nowe e2e** tylko gdy issue tego wymaga **i** runner jest w repo; inaczej „test przepływu na API”, tak nazwany w raporcie. Na VPS piszesz, ale nie uruchamiasz (guard) — „nieuruchomione lokalnie (VPS), weryfikuje CI” w raporcie i PR.
- Liczby **z komend**: `pytest <pliki> -m <marker> --co -q`; brak markerów → per plik + „brak markerów”. Do opisu PR i `Final report`.

## 3. VPS (tylko przy `Host: vps` w nagłówku CTX)

- Krok odrzucony przez guard (`server-guard:`) → w CTX „tylko CI”, lokalnie idzie reszta.
- Nowa zależność: aktualizujesz **tylko lockfile** formą dozwoloną przez guard — `uv lock --no-build`, `uv add|remove <pkg> --no-sync --no-build`, `npm install --package-lock-only --ignore-scripts`, `pnpm install --lockfile-only --ignore-scripts`, `bun install` / `i` / `add` / `remove` z `--lockfile-only --ignore-scripts`. Każda inna forma to deny; nie obchodzisz go instalacją. Yarn nie ma trybu lock-only — nowa zależność yarn idzie przez `needs-local`.
- Gdy aktualizacja samego locka pada, bo paczka wymaga builda (uv „no build”, odpowiednik npm/pnpm/bun) → traktujesz to jak blokujący deny z #315: `needs-local` i komentarz z nazwą paczki i powodem. Nie próbujesz `uv sync` / pełnej instalacji.
- Brak CI = brak merge (krok 6 w `night-run-ticket`); nowe e2e: sekcja „Testy”.

## 4. Clean Slate — kroki resetu (orkiestrator)

1. Przed resetem orkiestrator zapisuje w `## Stan` CTX etap `ticket: #<N> clean-slate: w toku` (co gwarantuje, że wznowienie po restarcie nie uzna Clean Slate za powtórnie dostępny). Warunek bezpieczeństwa w worktree ticketu, po `git fetch origin`:
   - dla podejścia przed pierwszym pushem (z puli 5 rund): `git status --porcelain` pusty (brak niezacommitowanych zmian roboczych); niespełniony warunek → needs-human bez resetu (przypadek A);
   - dla podejścia po pushu (z puli 6 rund lub po otwarciu PR): `git status --porcelain` pusty oraz `git log origin/<branch>..HEAD` pusty (wszystkie commity wypchnięte); niespełniony warunek, błąd fetch albo komendy → needs-human bez resetu (przypadek A).
2. Reset: `git switch --no-overwrite-ignore --detach origin/<BASE>` (bez tej opcji git nadpisuje pliki ignorowane kolidujące z plikami śledzonymi w bazie); odmowa przełączenia (kolizja z plikiem ignorowanym) → needs-human bez resetu (przypadek A). Stary branch zostaje (jako historia poprzedniego podejścia); jeśli istniał już otwarty PR, zamykasz go `gh pr close <PR> --comment "Zastąpiony przez Clean Slate"`. Nowy branch: `<typ>/<N>-<slug>-clean-slate`.
3. Świeży subagent ticketu od kroku 1, z modelem z `night-run.clean-slate` w Profilu (wpis `target` z #515: `providerInstanceId`, `model`, `options` lub ref `target`). Brak sekcji = model jak dotąd. W `## Stan` CTX trwale zapisujesz linię `clean-slate: #<N> użyty` (co po wznowieniu i restarcie gwarantuje, że Clean Slate nie zostanie uruchomiony ponownie dla tego ticketu), do parametrów zlecenia dopisujesz linię „Clean Slate: użyty”, notatkę: „Poprzednie podejście zawiodło z powodu błędu X. Zacznij od czystej karty i unikaj ścieżki Y” (X i Y z hand-backu) oraz linię `coderabbit-rundy: #<N> <R>` z `## Stan`. Nowy subagent ma własny sufit rund, limit 6 obejmuje cały ticket; drugiego Clean Slate nie ma, więc wyczerpany sufit → needs-human. Twardy sufit kosztu z `clean-slate: on` to 12 delegacji na ticket (5 + 6 + 1 Clean Slate).

## 5. Format raportu needs-human (komentarz na issue)

```markdown
needs-human: <jedno zdanie, co stoi>

Q1. <pytanie>
- Opcje: a) … b) …
- Moja rekomendacja: … bo …
- Konsekwencja wyboru: …

Q2. …

Sprawdzone: <pliki, ADR, testy, komendy z wynikiem>
Wpływ: blokuje #X, #Y · nie blokuje #Z
Stan kodu: branch <nazwa> wypchnięty / porzucony
Wywołanie headless: <wiersz JSON z ostatniej linii wyjścia wrappera; bez wywołania → n/d>
```

## 6. Karta eskalacji

Przy wyczerpanym sufcie rund albo circuit breakerze komentarz na issue to karta, nie zrzut logów:

```markdown
needs-human: <jedno zdanie, co stoi>

Co zaimplementowano: <zmiany i commity na branchu>
Na czym utknął: <dokładny błąd albo test>
Hipoteza: <prawdopodobna przyczyna, np. brak mocka, brak migracji>
PR: <link do pull requesta ticketu>
Wątek T3: <link wątku sesji ticketu; poza T3 Code → n/d>
```

<!-- clients: claude -->
## 7. Watchdog, cron i tick (tylko Claude Code)

- **Watchdog w tle (`.ai/night-run-watchdog.sh`, instalowany przy kliencie claude):** Wymaga `kit-ai` w PATH (weryfikacja `kit-ai host`; na VPS bez `uvx`). Bash `run_in_background` z **jawnym `timeout: 7200000`** i pełną ścieżką repo: `bash "$(git rev-parse --show-toplevel)/.ai/night-run-watchdog.sh" "$CTX" 60 110` (domyślnie próg anomalii 60 min, życie 110 min; cel `watchdog: próg N, życie M` (min) zamienia te liczby, życie ≤ 110). Bez `timeout` Bash w tle dostaje domyślne 30 min (1 800 000 ms) i ginie przed końcem życia — watchdog przestaje pilnować w kroku dłuższym niż 30 min. Zależność: życie ≤ 110 min < `timeout` (7 200 000 ms = 2 h, maksimum Bash w tle). Skrypt śpi i **nie budzi orkiestratora**, dopóki idzie praca: postępem jest zapis w katalogu CTX albo w transkrypcie subagenta z `subagent: <id>`.
- **Wyjścia watchdoga:**
  - `exit 1 anomalia` — brak postępu > 60 min (subagent failed/bez hand-backu też → tik);
  - `exit 0 halt` — nagłówek CTX bez znacznika generatora, brak `kit-ai` w PATH (na VPS bez `uvx kit-ai`) albo `host=` ≠ `kit-ai host` → halt C z powodem z linii `halt:`;
  - `exit 0 życie` — minęło 110 min → odnów;
  - `exit 0 koniec nocy` — w `## Stan` jest `krok: koniec`;
  - `exit 0 wznowienie po pauzie limitu` — wykrył komunikat limitu (429 / „session limit”) w transkrypcie subagenta, zapisał otwartą pauzę do `## Stan` i spał do godziny resetu z komunikatu + 5 min (bez godziny: co 30 min, przedłużane przy nowej linii limitu). Zamyka pauzę `do <ts>` sam watchdog. Pauza limitu **nie jest** anomalią.
- **Tick watchdoga i crona:** najpierw zaległe powiadomienia, potem status subagenta z `## Stan` (`ListAgents`):
  - sufit nocy (domyślny, cel: `koniec: HH:MM`, `pauzy: N`, `bez-limitu: on`): teraz ≥ `okno-koniec:` (przy starcie nocy zapisujesz `okno-koniec:` = `noc-start:` + 8h, chyba że cel podał `koniec:`; przy `bez-limitu: on` warunek nie obowiązuje) albo liczba linii `pauza limitu od` w `## Stan` ≥ limit pauz (domyślnie 3, cel `pauzy: N`) → halt C (przypadek C), bez odnowienia watchdoga;
  - watchdog `halt` → przypadek C z powodem z `halt:`, bez odnowienia watchdoga;
  - watchdog `życie` albo tik crona, a subagent działa → odnów watchdoga (`TaskStop` + start z `timeout: 7200000` + `watchdog:` w `## Stan`); cron bez zmian: jedna linia „ok”, koniec tiku;
  - wznowienie po pauzie → zamknij pauzę w `## Stan`, potem jak w przypadku D i odpal watchdoga;
  - hand-back „pauza wykonawcy do `<ISO>`” → jak w przypadku D (pauza w `## Stan`, odnów watchdoga); po wznowieniu ponowny `@KIT_CMD_PREFIX@headless` dla tego ticketu (krok 2–3 w `night-run-ticket`), pauza nie liczy się do wznowień ticketu;
  - failed albo zakończony bez hand-backu → `SendMessage` na jego id; gdy się nie da → nowy subagent ticketu „kontynuuj z brancha `<branch>`: sprawdź `git log` / PR, dokończ od kroku X” (fallback obowiązkowy — `SendMessage` po 429 może nie zadziałać);
  - działa, ale bez zmian w gicie i PR dłużej niż próg anomalii watchdoga (`git log -1 --format=%ct` na branchu + ostatni check) → `TaskStop`, potem wznowienie jak wyżej;
  - nic nie działa, a noc nieskończona (także przerwana tura orkiestratora) → łańcuch od kroku z `## Stan` (przypadek D);
  - restart hosta / `kill` sesji: CTX i `## Stan` przetrwały w `~/.cache` — wznów sesję (`claude --continue`) albo nowy `@KIT_CMD_PREFIX@night-run`: czyta `## Stan`, `CronList` przed `CronCreate`, odpala watchdoga, gdy go nie ma.

## 8. Pomiar kosztu ticketu (tylko Claude Code)

Po tickecie mierzysz koszt sesji pojedynczym poleceniem `kit-ai retro scan`:

```bash
kit-ai retro scan --session <sesja>
```

Wynik podaje koszt tokenów Sesji (tury, wejście, cache, wyjście, maks. kontekst) i zapisuje metryki w `${XDG_CACHE_HOME:-~/.cache}/kit-ai/retro/<repo>/<sesja>.jsonl` jako jedyne źródło kosztu Sesji (#409).
Model per krok: `meta.json` subagenta (`$HOME/.claude/projects/<projekt>/<sesja>/subagents/agent-<id>.meta.json`) i transkrypt (`message.model`) → kolumna `Model` w NIGHT-RUN REPORT; fallback jako `<komenda>: skill (sesja)`.
Czas = wall-clock. Inny klient → „brak transkryptu”. Z `@KIT_CMD_PREFIX@headless` albo review z argumentów dopisz „koszt bez wykonawcy headless i review w sesji głównej”.

**Orkiestrator:** to samo wywołanie `kit-ai retro scan --session <sesja_orkiestratora>` na sesji głównej; do raportu idą jego tury i `cache_read`.

## 9. Follow-up „zaprojektuj layout” (tylko Claude Code)

Sesję designu robi człowiek w Claude Code (Claude Design, `/design-sync`; przebieg w `docs/agents/design-handoff.md`). Gdy zmergowany ticket **bez** `design: *` dodał plik w `routes-web` / `routes-mobile` → po merge'u zakładasz issue:

- tytuł: `refactor: design layout for <ekran>` (`refactor` ↔ `type: refactor` ↔ branch `refactor/N-…`);
- body: link do PR, route, komponenty sekcji z diffa, odnośnik do formatu speca w bundlu (`stack:frontend:ui-structure`), linia „Sesja designu: Claude Code”;
- etykiety (tylko istniejące w `gh label list --limit 200`): `design: layout`, `ready-for-human`, `type: refactor`, `scope: frontend:web` albo `scope: frontend:mobile`.

Brak `routes-*`, etykiety `design: layout` albo `--dry-run` → tylko wiersz w „Nowe ekrany”; tam kolumna `Follow-up` z numerem issue.
<!-- /clients -->
