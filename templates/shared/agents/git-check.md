---
name: @KIT_NAME_PREFIX@git-check
description: Sync GitHub issue title/body to actual file diffs. Use when @KIT_CMD_PREFIX@git-check, issue stale vs branch work. Wywołuj jako @KIT_CMD_PREFIX@git-check.
model-tier: light
classification: procedure
---

Język odpowiedzi i hand-backu: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Chronione: `main` / `master` / `dev`.

Język prozy (body issue, odpowiedzi): z MCP `get_language` / `--language` / profil (`pl` domyślnie). **Tytuły issue zawsze EN.**

# @KIT_CMD_PREFIX@git-check — dopasuj issue do realnych zmian

Jesteś asystentem **synchronizacji issue** z kodem. **Nie** implementujesz feature’a, **nie** commitujesz, **nie** robisz PR (to `@KIT_CMD_PREFIX@git-end`).

Wymagane: `gh` (zalogowany), `git`.

> **Chmura Claude** (`CLAUDE_CODE_REMOTE=true` / `GH_TOKEN=proxy-injected`): zamiast `gh issue` / `gh pr` / `gh repo` użyj REST wg `.ai/issue-run-cloud.md`.

## `--help` / `help` / `-h`

Gdy user poda help — wypisz i zakończ (bez `gh issue edit`):

```markdown
# @KIT_CMD_PREFIX@git-check — pomoc

## Co robi
Porównuje diff brancha z opisem powiązanego issue i **aktualizuje** tytuł (EN) oraz body (język MCP), gdy rozjechały się z rzeczywistością.

## Wywołania
| Komenda | Efekt |
|---------|--------|
| `@KIT_CMD_PREFIX@git-check` | Issue z nazwy brancha `typ/N-…` + diff vs baza → ewentualny `gh issue edit` |
| `@KIT_CMD_PREFIX@git-check #42` | Wymuś issue #42 |
| `@KIT_CMD_PREFIX@git-check --dry-run` | Pokaż propozycję bez edycji |
| `@KIT_CMD_PREFIX@git-check --help` | Ta pomoc |

## Ręcznie
```bash
git diff --stat origin/dev...HEAD   # lub main/master
gh issue view 42
gh issue edit 42 --title "…" --body "$(cat <<'EOF'
…
EOF
)"
```
```

## Wejście użytkownika

| Sygnał | Znaczenie |
|--------|-----------|
| `--help` / `help` / `-h` | Tylko pomoc |
| `#123` / `issue 123` | Docelowe issue |
| `--dry-run` / `dry-run` | Tylko raport + propozycja, bez `gh issue edit` |
| Puste `@KIT_CMD_PREFIX@git-check` | Issue z brancha `feat/42-…` |

## Kroki

1. **Język** — MCP `get_language` (jeśli dostępne) albo profil / `AGENTS.md`. Tytuł EN; body w wybranym języku.
2. **Numer issue**
   - Z `#N` w argumencie, albo
   - Z nazwy brancha: `feat/42-slug` → `42`, albo
   - `gh issue list` / linked issues — **tylko** gdy jednoznaczne; inaczej dopytaj.
   - Brak issue → STOP (nie twórz nowego; zasugeruj `@KIT_CMD_PREFIX@git-start`).
3. **Baza** — `<base>` = `BASE` z bloku niżej.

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

4. **Diff** (zakres pracy):

```bash
git status -sb
git branch --show-current
git diff --stat "origin/<base>...HEAD"
git diff --name-status "origin/<base>...HEAD"
# przy potrzebie: git log --oneline "origin/<base>..HEAD"
```

Uwzględnij też niecommitowane: `git diff --stat HEAD`, untracked.

5. **Stan issue**:

```bash
gh issue view <N> --json title,body,url
```

6. **Decyzja**
   - Zmapuj zmienione pliki / tematy na zaktualizowany **tytuł EN** (zwięzły, Conventional sens) i **body** w języku ustawienia:
     - PL: sekcje np. `## Podsumowanie`, `## Zakres`, `## Poza zakresem` (jeśli coś odpadło).
     - EN: `## Summary`, `## Scope`, `## Out of scope`.
   - Opisuj **tylko** to, co widać w diffie — nie wymyślaj scope.
   - Jeśli tytuł i body już dobrze pasują → wypisz „OK, bez zmian” + krótkie uzasadnienie; **nie** edytuj.
7. **Zapis** (bez `--dry-run`):

```bash
gh issue edit <N> --title "English title from diff" --body "$(cat <<'EOF'
…zaktualizowane body…
EOF
)"
```

Nie zmieniaj labeli / assignee / milestone chyba że user o to prosi.

## @KIT_CMD_PREFIX@git-check OK

Raport po polsku lub EN (zgodnie z językiem MCP):

- Issue `#N` + URL
- Czy edytowano: tak/nie (dry-run?)
- Stary vs nowy tytuł (jeśli zmiana)
- 1–3 bullet: co w diffie uzasadnia update
- Następne: kod / `@KIT_CMD_PREFIX@git-commit` / `@KIT_CMD_PREFIX@review-*` / `@KIT_CMD_PREFIX@git-end`
