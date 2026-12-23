# Code review — lokalnie, GitHub, raporty

## Cel

Warstwowy pipeline review: szybkie bramki deterministyczne lokalnie, AI przed pushem, Bugbot na PR, CI przed merge.

## Warstwy (kolejność)

```text
1. pre-commit     → ruff, eslint (format + oczywiste błędy)
2. lokalny AI     → @KIT_CMD_PREFIX@review-bugbot lub @KIT_CMD_PREFIX@review-security
3. commit + push
4. PR             → Bugbot na GitHub (opcjonalna usługa zewnętrzna)
5. CI             → testy, typy, api-contract
6. merge          → branch protection + (opcjonalnie) review człowieka
```

Nie zastępuj testów review AI. AI łapie logikę i kontekst; CI łapie regresje.

## Lokalnie — przed commitem i pushem

### Komendy

| Skill | Kiedy |
|-------|-------|
| `@KIT_CMD_PREFIX@review-bugbot` | Domyślnie — bugi, logika, jakość |
| `@KIT_CMD_PREFIX@review-security` | Auth, płatności, uprawnienia, sekrety |

**Zakres diffu:**

- Domyślnie `branch changes` — wszystko względem bazy (`main`), committed + uncommitted.
- `uncommitted changes` — tylko przed pierwszym commitem lub gdy chcesz wąski feedback.

**Sync z GitHub:** po lokalnym `@KIT_CMD_PREFIX@review-bugbot` i otwarciu PR z tym samym diffem Bugbot na GitHubie może pominąć ponowny review (ten sam patch ID).

### Guardy — blokady destrukcyjne i sekrety

W projekcie skopiuj z instruction-kit (albo użyj `scripts/bootstrap-project.sh`):

- `.claude/settings.json` (rejestracja hooków)
- `.claude/hooks/git-guard.mjs`
- `.claude/hooks/sensitive-files-guard.mjs`

Pozostali klienci dostają te same guardy w `.codex/hooks/`, `.agents/hooks/` i `.opencode/hooks/`
przez adapter `invoke-hook.js`.

| Guard | Zachowanie |
|-------|------------|
| `git-guard.mjs` | **deny** force i zwykły push na main/master/dev, `reset --hard`, `clean -f`, `branch -D`, `checkout .`; wszystko inne **allow** |
| `sensitive-files-guard.mjs` | **deny** odczyt/zapis `.env*`, kluczy, `.netrc`; **deny** ręczna edycja lockfile |

Guard nigdy nie odpowiada `ask` (ADR 0006) — w auto mode `ask` blokuje jak prompt.

### Slash commands review (konwencja)

| Prefiks | Przykłady |
|---------|-----------|
| `@KIT_CMD_PREFIX@review-*` | `@KIT_CMD_PREFIX@review-backend`, `@KIT_CMD_PREFIX@review-frontend`, `@KIT_CMD_PREFIX@review-bugbot`, `@KIT_CMD_PREFIX@review-security` |
| `@KIT_CMD_PREFIX@subagent-*` | `@KIT_CMD_PREFIX@subagent-backend`, `@KIT_CMD_PREFIX@subagent-frontend` (dwa okna) |

**Minimalny zestaw** — nie odpalaj wszystkich `@KIT_CMD_PREFIX@review-*` naraz:

| Zmiana | Minimum |
|--------|---------|
| Drobna | `@KIT_CMD_PREFIX@review-bugbot` |
| Backend / Frontend | Bugbot + odpowiedni stack review |
| API + UI | Bugbot + BE+FE **lub** para subagentów |
| Auth / płatności | `@KIT_CMD_PREFIX@review-security` |
| Dowód „działa” | `@KIT_CMD_PREFIX@review-tests` (komendy, nie styl) |

**Bugbot** = blocking/security. **Stack** = konwencje MCP (`Severity | Location | Finding | Fix`). Bez dublowania.

**Codegen:** gdy overlay/`--codegen` = `orval` → po zmianie API regeneruj klienta; przy `manual`/`none` nie wymagaj Orval.

## GitHub — Bugbot (opcjonalnie)

Płatna usługa Cursora działająca na PR niezależnie od klienta; kit jej nie konfiguruje.

### Setup (jednorazowo)

1. Cursor Dashboard → Integrations → GitHub — podłącz org/repo.
2. Bugbot dashboard — włącz repo.
3. (Opcjonalnie) Branch protection — wymagaj check `Cursor Bugbot` + CI.

### Trigger na PR

- Automatycznie przy każdym push do PR.
- Ręcznie: komentarz `cursor review` lub `bugbot run`.
- Verbose: `cursor review verbose=true`.

### Check status

| Status | Znaczenie |
|--------|-----------|
| `success` | Brak findings + brak nierozwiązanych komentarzy Bugbota |
| `neutral` | Są findings lub run anulowany (domyślne przy findings) |
| `failure` | Fail-on-unresolved włączone i są nierozwiązane issues |

Aby blokować merge przy findings — włącz fail-on-unresolved w ustawieniach Bugbota (jeśli dostępne dla org).

### Autofix

Bugbot może spawnować Cloud Agent i pushować fix na branch lub nowy branch. Konfiguracja w Bugbot dashboard.

## Reguły review — `BUGBOT.md`

`@KIT_CMD_PREFIX@review-bugbot` czyta `BUGBOT.md` w root repo. Usługa Bugbot na GitHubie szuka reguł w
`.cursor/BUGBOT.md`; kit tej kopii nie instaluje, więc przy tej usłudze utrzymuj ją sam.

Szablon dla projektów: `templates/BUGBOT.md`.

Przykłady reguł (dashboard lub BUGBOT.md):

- Zmiana `backend/**` bez testów → blocking bug.
- Zmiana serializerów/viewsetów bez `task orval:generate` → blocking bug.
- `eval()`, `exec()`, hardcoded secrets → blocking bug.
- Import GPL w lockfile → compliance bug.

Uczenie inline: `@cursor remember [fakt]` w komentarzu PR.

## Raporty

| Źródło | Co dostajesz |
|--------|--------------|
| Klient po `@KIT_CMD_PREFIX@review-bugbot` / stack | Tabela: Severity, Location, Finding, Fix |
| GitHub PR | Komentarze inline + check status |
| Bugbot dashboard | Analytics, acceptance rate, rule performance |
| Bugbot API (Enterprise) | `POST /bugbot/review` + `GET /analytics/team/bugbot-reviews` |

**Dry-run API** (`dryRun: true`): pełna analiza bez publikacji na PR — raport w analytics, billing jak normalny run.

## Integracja z CI (ten sam repo)

W `arch:ci-cd` masz joby lint/test/typecheck. Bugbot **uzupełnia** CI, nie go zastępuje.

**Git flow:** kit `@KIT_CMD_PREFIX@git-start` → [worktree?] → review → `@KIT_CMD_PREFIX@git-end` | finishing → **Autopilot** → merge. Branch: `feat/<N>-<slug>`. Reguły: `AGENTS.md`.

Rekomendowany branch protection:

```text
Wymagane checks:
  - backend-test (lub odpowiednik z Taskfile)
  - frontend-types
  - api-contract (gdy PR dotyka API)
  - Cursor Bugbot (opcjonalnie, soft lub hard)
```

## Kiedy który review

| Zmiana | Minimum |
|--------|---------|
| Drobna poprawka, 1–2 pliki | lint + typecheck + `@KIT_CMD_PREFIX@review-bugbot` |
| Feature / refactor | Bugbot + stack review (BE/FE) przed pushem |
| Auth, ACL, płatności, webhooki | `@KIT_CMD_PREFIX@review-security` + Bugbot na PR |
| Kontrakt API (`codegen: orval`) | lint + `task orval:generate` + api-contract CI |
| Kontrakt API (`manual`/`none`) | spójność ręcznego klienta — bez Orval |
| Merge do main | CI green + Bugbot + (opcjonalnie) człowiek |

## Pliki do skopiowania z instruction-kit

```text
templates/BUGBOT.md
templates/shared/guards/git-guard.mjs
templates/shared/guards/sensitive-files-guard.mjs
templates/shared/guards/invoke-hook.js
scripts/bootstrap-project.sh
```

W projekcie docelowym:

```text
BUGBOT.md
.claude/settings.json
.claude/hooks/git-guard.mjs
.claude/hooks/sensitive-files-guard.mjs
```

## Powiązane

- `core:workflow` — tryby bugfix/feature/refactor
- `arch:ci-cd` — joby CI i branch protection
