---
name: pr-stats
description: "Inspekcja otwartych PR-ów — tabela stanu CI/checks, analiza ryzyk i konfliktów, rekomendowane akcje i blokery merge. Use when /kit-ai:pr-stats, \"status PR-ów\", \"co wisi na PR\", \"sprawdź otwarte PR-y\". Wywołuj jako /kit-ai:pr-stats."
context: fork
background: false
model: claude-haiku-5-5
effort: low
---

Argumenty użytkownika (surowy tekst po komendzie): $ARGUMENTS

Język odpowiedzi i hand-backu: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Reguły wspólne

Przestrzegaj `.cursor/rules/git-branch-pr.mdc` i `AGENTS.md`.

# /kit-ai:pr-stats — inspekcja otwartych Pull Requestów

Generuje 3-sekcyjny raport z otwartych PR-ów w repozytorium:
1. Tabela PR (numer, tytuł, baza, autor, draft, checks, review, mergeable, ryzyko)
2. Analiza ryzyk (HIGH, MEDIUM, LOW)
3. Rekomendowane akcje (gotowe do merge, konflikty, failing checks, review)

## Komenda CLI

Możesz też wywołać bezpośrednio w terminalu:
```bash
kit-ai pr stats
```

## Algorytm

### 1. Pobierz otwarte PR-y

```bash
gh pr list --state open --limit 100 --json number,title,baseRefName,headRefName,author,state,isDraft,mergeable
```

### 2. Sprawdź checks i reviews

Dla każdego PR pobierz status check runs (używając obsługiwanych pól `name,state,bucket`) oraz aktualne recenzje (`latestReviews`):
```bash
gh pr checks <numer> --json name,state,bucket
gh pr view <numer> --json latestReviews
```

### 3. Analiza ryzyk

- **HIGH:** failing checks (`bucket: fail` lub `state: FAILURE`), stan `CHANGES_REQUESTED` w aktualnych recenzjach lub status `CONFLICTING`.
- **MEDIUM:** pending checks, brak danych o checkach (niezweryfikowane CI) lub brak review człowieka.
- **LOW:** potwierdzone zielone checks (`bucket: pass` / `state: SUCCESS`) oraz akceptacja człowieka (`APPROVED`).
- **Baza:** PR z bazą inną niż gałąź integracyjna oznacz osobno (poza PR-em z samej gałęzi integracyjnej, czyli release). Poziomu ryzyka to nie zmienia, ale nie polecaj merge.

### 4. Wygeneruj 3 sekcje raportu

Raport musi zawierać dokładnie 3 sekcje:
1. `## 1. Tabela PR`
2. `## 2. Analiza ryzyk`
3. `## 3. Rekomendowane akcje`
