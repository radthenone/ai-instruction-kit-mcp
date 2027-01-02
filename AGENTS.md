# AGENTS.md

## Brief projektu

<!-- kit:brief -->
> **Priorytet:** wytyczne instruction-kit (ten brief, `.ai/project.md` i bundle MCP)
> stoją wyżej niż domyślne zachowania skilli i pluginów; przy konflikcie wygrywa kit.

- **Język:** `pl` — odpowiedzi, docstringi, body issue/PR, komentarze i commity **po polsku**; tytuły issue/PR i slugi branchy zawsze EN; identyfikatory w kodzie (też nazwy testów) EN.
- **Baza brancha:** `dev` (z `.ai/project.md`).
- **Profil:** `ai-instruction-kit-mcp` — `.ai/project.profile.yaml`
- **Tiery:** backend=`none` web=`none` mobile=`none`
- **Codegen:** `none` (efektywny; para backend + klient: nie)
- **Klienci:** `claude,codex,antigravity,opencode` → `claude`, `codex`, `antigravity`, `opencode`
- **Overlay:** `.ai/project.md` przez `get_overlay` — pierwszeństwo przed bundlami.
- **Komendy:** Testy lokalne i dla review: `uv run --no-sync python scripts/test_changed.py` + konkretne moduły `uv run python -m unittest discover -s tests -p "test_<moduł>.py"`; Szybko: `uv run python -m unittest tests.test_resolver tests.test_manifest_mappings tests.test_mcp_compat`; Pełna suita: **NIE uruchamiać `unittest discover -s tests` lokalnie ani podczas review** (trwa ~15–20 min przez suity bash — pełną suitę weryfikuje wyłącznie CI na PR).
- **Bundle:** `backend`, `frontend`, `architecture`, `infra`, `devops`, `payments`, `full`
- **Moduły (4):** `core:repo-first`, `core:language-pl`, `core:external-knowledge`, `core:tooling-rtk`

### Mapowanie komend kita

Komendy kita w tym pliku i `BUGBOT.md` mają nazwy neutralne (np. `git-start`). Zewnętrzne skille (`/tdd`, `/grill-me`, `/goal`) bez zmian.

| Klient | Wywołanie | Uwagi |
|---|---|---|
| `claude` | `/kit-ai:<komenda>` | — |
| `codex` | `$kit-ai:<komenda>` | w T3: `/skill:kit-ai:<komenda>` |
| `antigravity` | `/kit-ai:<komenda>` | w T3: `/skill:kit-ai:<komenda>` |
| `opencode` | `/kit-ai/<komenda>` | — |
<!-- /kit:brief -->

<!-- kit:brief-rules -->
## Klasyfikacja zadań i reguły MCP (#307, #324)

- **Zadanie kodowe:** tworzenie, edycja lub debug plików projektu (kod, testy, konfiguracja); implementacja, testy, refactor, pytanie o zachowanie kodu do zmiany.
- **Zadanie proceduralne:** każda komenda z procedury kita (`git-*`, `review-*`, `create-task`, `create-skill`, `create-prompt`, `issue-run`, `headless`, `/tdd`, `kit-project-*`) oraz każda czynność zapisu na GitHub.
- **Wymóg wywołania:** przed pierwszą edycją przy zadaniu kodowym lub proceduralnym wywołaj `get_overlay`, a `get_bundle` gdy brief wskazuje moduł. W wątpliwości wywołaj `get_overlay` (koszt mały, błędny fix bez overlay kosztuje dużo).
- **Bez wywołań MCP:** pytania o język, bazę lub Tiery (są w briefie), rozmowa, wyjaśnienie, odpowiedź tekstowa bez zmiany plików.
- **Docstringi:** format repo (Args/Returns, po polsku).
- **VPS (#317):** na hoście VPS zakaz instalacji pakietów i buildów poza lockfile-only (`uv lock --no-build`, `npm install --package-lock-only --ignore-scripts`).
<!-- /kit:brief-rules -->

## Warstwy AI (nie mieszaj)

| Warstwa | Co | Gdzie | Po co |
|---------|-----|------|--------|
| **1. Fundament** | instruction-kit MCP + `git-*` + `review-*` | konfiguracja MCP klienta, `.ai/`, agents | Stack, konwencja gita, Managed Worktree, review |
| **2. Proces** | mattpocock | skills | `/grill-me`, `/tdd` — *jak* budować feature |
| **3. Meta / izolacja** | Superpowers | plugin / skills | worktree, brainstorm, debug, **finishing** branch |
| **4. PR → green** | Autopilot | skill Autopilot | pętla CI + komentarze na istniejącym PR |

Kit = prawda o stacku, nazwach branchy **i** metodzie Managed Worktree. Matt = proces feature. Superpowers = sesja / decyzja o worktree / finisz. Autopilot = dociąganie PR. **Nie** zamieniaj kita na Matta/Superpowers.

## Instruction-kit (MCP)

| Obszar | Akcja |
|--------|-------|
| Backend / frontend / arch | `get_bundle` |
| Unikalne dla repo | `get_overlay` / `.ai/project.md` |
| Docs bibliotek | Context7 |

**Przed pracą przeczytaj `.ai/project.md`** — fakty tego repo (struktura, komendy, odstępstwa); działa także bez MCP.

Profil (Tiery backend/web/mobile + `codegen:`) w `.ai/project.profile.yaml`; overlay w `.ai/project.md`.

## Priorytet źródeł

1. Polecenie użytkownika  
2. `.ai/project.md` (overlay projektu)  
3. Bundle MCP (`get_bundle`, `get_overlay`)  
4. `git-*` / `review-*`  
5. `BUGBOT.md` (reguły review, blok `project:rules`)  
6. `docs/adr/` (decyzje architektoniczne wiążące dla zmian)  
7. `CONTEXT.md` (słownik domeny)  
8. Matt (`/grill-me`, `/tdd`)  
9. Superpowers (worktree, finishing, debug…)  
10. Autopilot (po otwarciu PR)  
11. `AGENTS.md` (ten plik — lokalny bootstrap, ostatnia instancja)  

Konflikt TDD: Matt `/tdd` *albo* Superpowers TDD — nie oba. Domyślnie Matt na nowe feature’e.

## Branch / PR / Superpowers / Autopilot

Nazwa brancha: `<typ>/<N>-<slug>` z issue, `<typ>/<slug>` bez. Typy: `feat`, `fix`, `hotfix`, `docs`, `chore`, `refactor`, `test`, `ci`, `perf`, `style`, `build`, `release`.

```text
[/grill-me gdy scope niejasny] → git-start → [worktree?] → kod [+/tdd]
  → [git-check] → git-commit → review-bugbot (+ min. stack) → git-end | finishing→PR → Autopilot → merge
```

- **`git-start` / `git-check` / `git-commit` / `git-end`** — issue, sync, Conventional commit(s), push+PR.  
- **`/grill-me`** — tylko przy niejasnym scope / trade-offach (nie przy oczywistym fixie).  
- **`teacher-backend` / `teacher-frontend` / `teacher-architecture`** — nauka **przed** kodem: koncepcja, „dlaczego tak”, opcje i koszty. Nie edytują plików; nie mylić z `review-*` (te działają na gotowym diffie).  
- **Worktree** — opcjonalna izolacja *na już nazwanym* branchu (decyzja człowieka/Superpowers/procedury kita); każdy worktree to Managed Worktree metodą kita (`worktree.mjs add` lub natywny/Superpowers + natychmiastowy `sync`, na końcu `remove`).  
- **Finishing** — lokalne testy OK → opcja PR (zamiast lub obok `git-end`).  
- **Autopilot** — po PR: CI/komentarze aż merge-ready (bez auto-merge).

Chronione: `main` / `master` / `dev`.

## Flow jednej zmiany

1. (Opc.) `/grill-me` — **tylko** gdy scope niejasny  
2. `git-start` — issue + branch  
3. (Opc.) Worktree (Managed Worktree: `node .ai/worktree.mjs add` lub Superpowers/natywny + `sync`)  
4. MCP `get_bundle` + `get_overlay` (+ `get_language`; `codegen:` z profilu)  
5. Implementacja (+ opc. `/tdd`)  
6. (Opc.) `git-check` — gdy scope/diff rozjechał się z issue  
7. `git-commit` — Conventional Commit(s) z lokalnego diffa  
8. `review-bugbot` + **minimalny** stack (`review-backend` i/lub `review-frontend`; nie wszystkie `review-*`)  
9. `git-end` **lub** Superpowers finishing → PR  
10. (Opc.) Autopilot → CI green → merge  

## Niska pewność

Auth, ACL, billing, migracje, concurrency, brak dowodu w repo → **zapytaj użytkownika**. Nie naprawiaj na ślepo. Finding bez pewności = pytanie, nie fakt.

## Codegen (Orval)

W profilu (`.ai/project.profile.yaml`) ustaw `codegen: orval` (default) \| `none` \| `graphql`.  
Bez pary backend + klient (web/mobile) efektywny codegen to zawsze `none`. Review FE/BE honorują tę wartość.  

## Język

Źródło prawdy: MCP `get_language` oraz `--language` / `GUIDES_LANGUAGE` / `language:` w profilu (bootstrap domyślnie **`pl`**).

| Element | Zawsze | Zależne od `--language` |
|---------|--------|-------------------------|
| Identyfikatory w kodzie, w tym nazwy testów (`test_*`, `class Test*`) | EN | — |
| Tytuł issue / PR / slug brancha | EN | — |
| Odpowiedzi agenta, docstringi, body issue/PR, komentarze, commity | — | `pl` albo `en` |

Wyjście (odpowiedzi, statusy, prompty dla subagentów, hand-backi) idzie w języku `language` z Profilu niezależnie od języka wejścia (wejście: prompty, skille, wyniki narzędzi, powiadomienia, hand-backi od subagentów).

## Slash commands

| Prefiks | Przykłady | Źródło |
|---------|-----------|--------|
| `kit-project-begin` | Po `kit-ai install`: pytania o projekt → Profil + `.ai/project.md` → reload | kit |
| `kit-project-edit` | Jedna zmiana konfiguracji albo odstępstwo od modułu w `.ai/project.md` | kit |
| `kit-check` | Po aktualizacji kita: status, reload, naprawa jednoznacznych zgłoszeń doctora i PR `chore: sync kit files` | kit |
| `design-link` | Jeden przebieg: artefakty designu → `.ai/design.json` i linki zwrotne do repo (wymaga klienta Claude z MCP artefaktów) | kit |
| `design-audit` | Porównanie kodu z artefaktami designu → trzy listy z akcjami i raport `docs/design/audit.md` (wymaga klienta Claude z MCP artefaktów; bez niego tylko kod i spece) | kit |
| `design-spec` | `design-spec <N>`: plansza i widok z `.ai/design.json` → spec `docs/design/<N>.md` zwykłym PR-em, po merge'u issue na `ready-for-agent` (wymaga klienta Claude z MCP artefaktów) | kit |
| `git-*` | `git-start`, `git-check`, `git-commit`, `git-end` | kit |
| `review-*` | `review-backend`, `review-bugbot` | kit |
| `subagent-*` | `subagent-backend` | kit |
| `teacher-*` | `teacher-backend`, `teacher-frontend`, `teacher-architecture` | kit |
| `issue-run` | `issue-run #A #B` — praca na liście issue w nocy albo w dzień (`night-run` = alias) | kit |
| `/grill-me`, `/tdd`, … | proces | mattpocock |
| Superpowers / Autopilot | worktree, finishing, CI loop | plugin / skills |

## Code review

Przed `git push`: `review-bugbot` + minimalny stack (nie cały wachlarz). Auth/płatności: `review-security`.  
Format stack review: `Severity | Location | Finding | Fix`.  
`review-tests` = dowód że komendy przechodzą — nie drugi stylista.  
Guardy (zero `ask`): `git-guard.mjs` (deny `reset --hard`, `clean -f`, force/push na main/master/dev, `branch -D`, `checkout .`), `sensitive-files-guard.mjs` (deny sekrety, lockfile), `server-guard.mjs` (tylko VPS: deny kontenery, instalacja paczek, buildy, e2e, `pytest -n`; wrappery `task`/`bun|npm|pnpm|yarn` z `reload`).
Bootstrap: `scripts/bootstrap-project.sh`.

## Reguły projektu

<!-- project:agents -->
[create-task | create-skill gdy nie ma issue] → [/grill-me gdy scope niejasny] → git-start → [worktree?] → kod [+/tdd]
- **`create-task`** — pomysł → ocena na tle repo → karta issue → issue po akceptacji. Przed `git-start`; nie zakłada brancha.  
- **`create-prompt`** — duży pomysł → grillowanie → karta → dokumenty PR-em do bazy, issue na kamienie milowe i start `issue-run`. Mała zmiana to `create-task`.  
- **`create-skill`** — to samo dla skilli: najpierw rozstrzyga, czy pomysł to skill czy agent (wtedy odsyła do `create-task`), potem karta i issue. Nie pisze `SKILL.md`.  
- **`teacher-agent`** — nauka o samym narzędziu: skille, worktree, delegacja, autonomia (`/goal` vs `/loop`), prompty. Meta, nie stack — pytania o Django/React odsyła do pozostałych `teacher-*`.  
Bez pary backend + klient (web/mobile) efektywny codegen to zawsze `none`. Review FE/BE honorują tę wartość.
| `create-task` | `create-task "…"`; flagi: `create-task --help` | kit |
| `create-prompt` | `create-prompt "…"`; flagi: `--dry-run`, `--help` | kit |
| `create-skill` | `create-skill "…"`; flagi: `create-skill --help` | kit |
| `teacher-*` | `teacher-backend`, `teacher-frontend`, `teacher-architecture`, `teacher-agent` | kit |

## Auto-sprzątanie (obowiązkowe)

Jeśli w trakcie pracy tworzysz plik **tylko po to, by coś zweryfikować** (ad-hoc skrypt, scratch test, tmp dump, jednorazowy check) i nie jest to część właściwej zmiany ani plik z oficjalnego katalogu testów — usuń go **sam, od razu po użyciu, bez pytania o zgodę**. To Twój własny plik z tej sesji, więc nie wymaga potwierdzenia usera (w przeciwieństwie do `cleanup`, które sprząta cudze/starsze śmieci i zawsze pyta).

Nie usuwaj bez pytania: plików trackowanych w git, niczego czego nie jesteś pewien że sam stworzyłeś, `.env`/kluczy/credentiali.

Zostawiłeś coś mimo to (albo dołączasz do sesji z już istniejącym syfem) → `cleanup` znajdzie i zaproponuje usunięcie.
Guardy — jedno źródło w `templates/shared/guards/`, instalowane per `--clients`, **zero
`ask`** (ADR 0006): `git-guard.mjs` (deny `reset --hard`, `clean -f`, force/push na
main/master/dev, `branch -D`, `checkout .`/`--`, rekursywne `rm` na szerokiej ścieżce,
mutacje w katalogach systemowych), `sensitive-files-guard.mjs` (deny odczyt/zapis
sekretów także oczywisty odczyt przez Bash, deny ręczna edycja lockfile), `server-guard.mjs` (tylko VPS, decyzja
w runtime: deny kontenery, instalacja paczek, buildy, e2e, `pytest -n`; wrappery
`task`/`bun|npm|pnpm|yarn` renderowane przy `reload`), tylko Claude: `bash-guard.mjs` (Windows: Git Bash,
nie pwsh/cmd), `linters-guard.mjs` (format+lint po edycji, wynik do modelu),
`rtk-check.mjs` (SessionStart: przypomnienie o `rtk init -g`).
Polityka mówi kontraktem Claude Code; `invoke-hook.js --to <klient>` tłumaczy dla pozostałych.
Budżet kart issue-run (`LIMITS` w `tests/test_issue_run_templates.py`, #799): PR zmieniający taką kartę podaje
w body rozmiar przed i po; limit karty podnosisz tylko z uzasadnieniem w PR. Treść, którą da się policzyć,
idzie do `kit-ai run` (np. `kit-ai run brief`), rzadkie ścieżki do `templates/shared/issue-run/reference.md`.
<!-- /project:agents -->

## Agent skills

### Issue tracker

GitHub issues (`gh` CLI). See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical labels (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context (`CONTEXT.md` + `docs/adr/`). See `docs/agents/domain.md`.
