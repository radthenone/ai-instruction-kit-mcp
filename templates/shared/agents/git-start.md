---
name: @KIT_NAME_PREFIX@git-start
description: Start pracy git — issue (#N, auto-diff lub --help) + branch Conventional. Use when @KIT_CMD_PREFIX@git-start, --help, new branch from issue. Wywołuj jako @KIT_CMD_PREFIX@git-start.
model-tier: light
classification: procedure
---

Język odpowiedzi i hand-backu: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Chronione: `main` / `master` / `dev`.

# @KIT_CMD_PREFIX@git-start — issue + branch

Jesteś asystentem startu pracy w repo. **Nie implementujesz feature’a** — tylko: help **albo** typ → issue → branch → checkout. Potem użytkownik: kod / review / **`@KIT_CMD_PREFIX@git-end`**.

Wymagane: `gh` (zalogowany), `git`. Język prozy z MCP `get_language` / `--language` (domyślnie PL). **Tytuły issue i nazwy branchy zawsze po angielsku**; body issue w języku ustawienia.

> **Chmura Claude** (`CLAUDE_CODE_REMOTE=true` / `GH_TOKEN=proxy-injected`): zamiast `gh issue` / `gh pr` / `gh repo` / `gh label` użyj REST wg `.ai/issue-run-cloud.md`, zamiast `gh issue develop` użyj `git checkout --no-track -b`, a `gh project list` pomiń.

## `--help` / `help` / `-h`

Gdy user poda `--help`, `help` lub `-h` (samodzielnie albo z `@KIT_CMD_PREFIX@git-start`), **nie twórz** issue ani brancha — wypisz poniższą pomoc i zakończ.

```markdown
# @KIT_CMD_PREFIX@git-start — pomoc

## Co robi
Issue (opcjonalnie) + branch Conventional + checkout. **Nie** commit (`@KIT_CMD_PREFIX@git-commit`), push, PR (`@KIT_CMD_PREFIX@git-end`).

## Wywołania
| Komenda | Efekt |
|---------|--------|
| `@KIT_CMD_PREFIX@git-start` | Auto-diff: z lokalnych zmian → typ, tytuł, issue, branch |
| `@KIT_CMD_PREFIX@git-start feat add cart coupon` | Nowe issue + `feat/<N>-add-cart-coupon` |
| `@KIT_CMD_PREFIX@git-start fix #108 login crash` | Istniejące issue #108 + branch |
| `@KIT_CMD_PREFIX@git-start chore no-issue bump-ruff` | Branch bez issue |
| `@KIT_CMD_PREFIX@git-start --help` | Ta pomoc |

## Ręcznie — nowe issue
```bash
gh issue create --title "Add cart coupon" --body "## Summary\n…"
# numer z URL, np. …/issues/42
gh issue develop 42 --name feat/42-add-cart-coupon --base dev --checkout
# albo przy brudnym tree:
git checkout --no-track -b feat/42-add-cart-coupon origin/dev   # lub main/master
```

## Ręcznie — gotowe issue
```bash
gh issue view 108
gh issue develop 108 --name fix/108-login-crash --base dev --checkout
```

UI: GitHub Issue → Development → **Create a branch** (nazwa: `typ/N-slug`).

## Po starcie
Kod → **`@KIT_CMD_PREFIX@git-commit`** → wybrane `@KIT_CMD_PREFIX@review-*` → dopiero Ty: **`@KIT_CMD_PREFIX@git-end`** (push + PR).
```

## Wejście użytkownika

| Sygnał | Znaczenie |
|--------|-----------|
| `--help` / `help` / `-h` | Tylko pomoc (wyżej) |
| `#123`, `issue 123` | Użyj istniejącego issue |
| `feat` / `fix` / `hotfix` / `docs` / … | Typ brancha |
| Opis tekstowy | Tytuł / slug z opisu |
| `no-issue` | Branch bez numeru |
| **Puste `@KIT_CMD_PREFIX@git-start`** | **Tryb auto-diff** |

## Tryb auto-diff (puste `@KIT_CMD_PREFIX@git-start`)

```bash
git status -sb
git diff --stat HEAD
git diff --cached --stat
git ls-files --others --exclude-standard
```

Wywnioskuj typ, tytuł EN, slug, body. Zero zmian i zero opisu → dopytaj.

### Brudne drzewo

Normalne przy przenoszeniu pracy z chronionej gałęzi. Po utworzeniu issue:

1. Ustal `baza` = `BASE` z kroku 0.  
2. Branch **od bazy integracyjnej**, z zabraniem lokalnych zmian:

```bash
git checkout --no-track -b "<typ>/<N>-<slug>" "origin/${baza}" 2>/dev/null \
  || git checkout --no-track -b "<typ>/<N>-<slug>" "${baza}" 2>/dev/null \
  || git checkout --no-track -b "<typ>/<N>-<slug>"
```

`--no-track` obowiązkowo: bez niego branch dostaje upstream `origin/${baza}` i push/Sync
w IDE wysyła go prosto na gałąź integracyjną z pominięciem PR. Upstream ustawia `@KIT_CMD_PREFIX@git-end`
(`git push -u origin HEAD`) na gałąź o tej samej nazwie.

W raporcie zapisz faktyczną bazę (jeśli padło do HEAD — zaznacz ostrzeżenie). Bez `stash` / reset bez zgody.

## Slug

Kebab-case ASCII, 3–6 słów.

## Algorytm

### 0. Kontekst

```bash
git status -sb
PREV_BRANCH=$(git branch --show-current)
```

Baza (ta sama reguła w `@KIT_CMD_PREFIX@git-start`, `@KIT_CMD_PREFIX@git-check`, `@KIT_CMD_PREFIX@git-end`, `@KIT_CMD_PREFIX@issue-run`): linia `base: <gałąź>`
w `.ai/project.md`, jeśli jest; inaczej `dev` tylko wtedy, gdy `origin/dev` istnieje i **nie jest
w tyle** za gałęzią domyślną (nie jest jej ścisłym przodkiem); inaczej gałąź domyślna repo.
Gdy ostatnie scalone PR-y szły gdzie indziej — jedna linijka ostrzeżenia, wybór bez zmian.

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

Zapamiętaj `PREV_BRANCH` — to branch na
którym stał user przed `@KIT_CMD_PREFIX@git-start` (najczęściej `main`/`master`/`dev`, czasem inny feature
branch w toku). `@KIT_CMD_PREFIX@git-end` ma na niego wrócić po push+PR — zapisz go od razu w konfigu nowego
brancha (krok 2–3), nie tylko w raporcie.

### 1. Issue

**A) `#N`:** `gh issue view N`.

**B) Utwórz:**

Najpierw etykiety i tablica (sekcja „Etykieta i tablica” niżej). Flagę dodajesz tylko,
gdy jest dopasowanie; `--label` powtarzasz, po jednym na etykietę.

```bash
URL=$(gh issue create --title "<title EN>" --body "…" \
  [--label "<type: …>"] [--label "<kategoria>"] [--label "<scope: …>"] \
  [--project "<title tablicy>"])
# Numer TYLKO z create — nie używaj `gh issue list --limit 1`
N=$(printf '%s' "$URL" | grep -Eo '[0-9]+$')
```

Albo (gdy CLI wspiera): `gh issue create … --json number,url -q .number`.

**C) `no-issue`:** `<typ>/<slug>`.

#### Etykieta i tablica

Oba kroki to odczyty i **nigdy** nie przerywają tworzenia issue — najwyżej pole zostaje puste.

**Etykiety — tylko z istniejących** (dotyczy tylko nowego issue; `@KIT_CMD_PREFIX@git-start N` etykiet
nie zmienia):

```bash
gh label list --limit 200 --json name -q '.[].name'
```

Typ → `type: <typ>`, z wyjątkami: `feat` → `type: feature`, `perf` → `type: performance`,
`hotfix` → `type: fix`, `ci` / `build` / `release` → `type: chore`. Nazwa jest na liście →
`--label "<nazwa>"`. Nie ma → najbliższa istniejąca tylko wtedy, gdy znaczy to samo, i powiedz,
że mapowanie jest przybliżone; inaczej bez `--label`.

Kategoria (słownik `/triage` mattpocock) idzie **obok** `type: *`, nigdy wybierana osobno:

| `type: *` | kategoria |
| --- | --- |
| `type: fix`, `type: security` | `bug` |
| `type: feature`, `type: performance` | `enhancement` |
| `type: refactor`, `type: docs`, `type: test`, `type: style`, `type: chore` | brak |

Scope (tryb auto-diff) — z prefiksów zmienionych plików: prefiksy ścieżek z `paths:` w Profilu (`backend:` → `scope: backend`, `web:` →
`scope: frontend:web`, `mobile:` → `scope: frontend:mobile`); pliki infra (`Dockerfile*`,
`docker-compose*`, `.github/workflows/`, `Taskfile*`, `taskfiles/`, `terraform/`) →
`scope: devops`. Kilka dozwolonych; bez dopasowania → bez
scope. **Bez** etykiety stanu (`ready-for-*`, `needs-*`) — nad issue właśnie pracuje człowiek.

Brakująca etykieta → pomiń ją i jedna linijka „brak etykiety X — uruchom
`kit-ai labels --apply`”. Nie zakładaj etykiet (`gh label create`) w locie.

**Tablica (GitHub Project) — ta o nazwie repo:**

```bash
REPO=$(gh repo view --json name -q .name)
OWNER=$(gh repo view --json owner -q .owner.login)
gh project list --owner "$OWNER" --limit 100 --format json \
  --jq ".projects[] | select(.title | ascii_downcase == (\"$REPO\" | ascii_downcase)) | .title"
```

Porównanie bez wielkości liter, poza tym identyczne — bez dopasowywania „podobnych”. Jeden
wynik → `--project "<title>"`. Zero → pomiń, nie twórz tablicy. Więcej niż jeden → zapytaj
użytkownika. Komenda pada na braku scope `project` → pomiń krok i jedna linijka:
`gh auth refresh -s project`. Pól tablicy (status, iteracja) nie ustawiasz.

### 2–3. Branch

Aktywny branch issue: `PREV_BRANCH` ma już postać `<typ>/<N>-…` dla tego `N` (np. worktree
T3 Code przemianowane przez `@KIT_CMD_PREFIX@issue-run`) → zostań na nim, nie twórz nowego brancha,
bez `startedFrom` (wskazywałby na ten sam branch). Pozostałe przypadki jak niżej.

Czysty tree + issue: `gh issue develop N --name "…" --base <baza> --checkout`.  
Brudny: `checkout -b` od `origin/<baza>` jak wyżej.

Zaraz po utworzeniu brancha (**każda** ścieżka powyżej), zapisz `PREV_BRANCH` do configu
lokalnego dla tego brancha — to jedyny sposób żeby `@KIT_CMD_PREFIX@git-end` wiedział dokąd wrócić:

```bash
git config branch."<typ>/<N>-<slug>".startedFrom "$PREV_BRANCH"
```

Pomiń tylko gdy `PREV_BRANCH` jest puste (detached HEAD) — wtedy `@KIT_CMD_PREFIX@git-end` zostanie na
feature branchu, bez próby powrotu.

### 4. Raport

```markdown
## @KIT_CMD_PREFIX@git-start OK
- Tryb: auto-diff | user-opis | #N | help
- Issue: #N — title — url
- Etykieta / tablica: … (albo „brak dopasowania” / „brak scope project”)
- Branch: …
- Base: … (wanted / actual)
- Powrót po `@KIT_CMD_PREFIX@git-end`: `$PREV_BRANCH` (zapisane w `branch.<nazwa>.startedFrom`)
- Następne: **`@KIT_CMD_PREFIX@git-commit`** → review → **`@KIT_CMD_PREFIX@git-end`** (Ty) → [Autopilot]
```

## Zakazy

- Nie push / PR / merge / implementacja aplikacji.  
- Nie `gh issue list --limit 1` po create.  
- Nie commituj bez wyraźnej prośby.
