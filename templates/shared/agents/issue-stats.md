---
name: @KIT_NAME_PREFIX@issue-stats
description: Analiza i priorytetyzacja otwartych issues pod kątem gotowości do pracy autonomicznej (@KIT_CMD_PREFIX@issue-run). Generuje 4-sekcyjny raport statusu, roadmapy, metodyki i segmentacji. Use when @KIT_CMD_PREFIX@issue-stats, "przegląd backlogu", "jakie issue do night-run", "kolejność zadań". Wywołuj jako @KIT_CMD_PREFIX@issue-stats.
model-tier: light
classification: procedure
---

Język odpowiedzi i hand-backu: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Reguły wspólne

Przestrzegaj `.cursor/rules/git-branch-pr.mdc` i `AGENTS.md`.

# @KIT_CMD_PREFIX@issue-stats — analiza backlogu pod issue-run

Generuje 4-sekcyjny raport z otwartych issues repozytorium:
1. Status bieżący: Co faktycznie zostało do zrobienia?
2. Rekomendowana kolejność prac (Roadmapa)
3. Podejście, skille i metodyka per zadanie
4. Przegląd gotowości issues pod issue-run

## Komenda CLI

Możesz też wywołać bezpośrednio w terminalu:
```bash
kit-ai issue stats
```

## Algorytm

### 1. Pobierz dane z GitHuba

```bash
gh issue list --state open --limit 100 --json number,title,labels,body,state
gh pr list --state merged --limit 50 --json number,title,baseRefName,headRefName,body
```

### 2. Wykryj zmergowane issues

Dla każdego otwartego issue sprawdź, czy powiązany PR został już zmergowany na gałąź integracyjną (`dev`, `master`, `main`).
Powiązanie weryfikuj po:
- tytule PR zawierającym `(#N)` lub `#N`,
- gałęzi PR (`headRefName`) zawierającej numer issue (np. `feat/N-...`, `fix/N-...`),
- słowach kluczowych w opisie PR (`closes #N`, `fixes #N`, `resolves #N`).
Jeśli tak — oznacz issue jako zmergowane (czeka na weryfikację lub zamknięcie).

### 3. Kategoryzacja, zależności i nakład pracy

- **Pominięte:** etykiety blokujące (`ready-for-human`, `needs-info`, `needs-triage`, `wontfix`).
- **Oczekujące:** otwarte issues bez etykiety `ready-for-agent`.
- **Gotowe do realizacji:** oznaczone `ready-for-agent`.
- **Zależności:** wykrywaj zależności z treści (np. `zależy od #X`, `wymaga #X`, `po #X`). Zadanie nadrzędne/zależne musi w roadmapie następować po warunku wstępnym.
- **Nakład (effort):** etykieta `size: S|M|L` wygrywa; bez niej na podstawie liczby kryteriów akceptacji w treści issue:
  - `S`: $\le$ 2 kryteria (szacunek: 5–15 min)
  - `M`: 3–4 kryteria (szacunek: 15–30 min)
  - `L`: > 4 kryteria (szacunek: 30–60 min)
- Flaga `needs-local` — zadania wymagające lokalnego środowiska wykonawczego.

### 4. Wygeneruj 4 sekcje raportu

Raport musi zawierać dokładnie 4 sekcje:
1. `## 1. Status bieżący: Co faktycznie zostało do zrobienia?` — tabele z kolumnami `# | Tytuł | Typ | Etykiety`.
2. `## 2. Rekomendowana kolejność prac (Roadmapa)` — graf zależności (ASCII/Mermaid), uzasadnienie kolejności i tabela priorytetów.
3. `## 3. Podejście, skille i metodyka per zadanie` — procedury `/grill-me`, `@KIT_CMD_PREFIX@git-start`, `/tdd`, commit, review (`@KIT_CMD_PREFIX@review-bugbot` + stack), `@KIT_CMD_PREFIX@git-end`.
4. `## 4. Przegląd gotowości issues pod issue-run` — tabela gotowości, instrukcje zdjęcia blokad (`gh issue edit`), segmentacja i łączna komenda `@KIT_CMD_PREFIX@issue-run`.

### 5. Plan fal, VPS vs local i rekomendacja uruchomienia

Po raportowaniu backlogu wygeneruj deterministyczny plan fal komendą repo kita:

```bash
kit-ai issue waves            # markdown: fale, VPS vs local, kolejność, gotowe komendy
kit-ai issue waves #A #B      # tylko wskazane issues
kit-ai issue waves --format json --host vps   # plan tylko dla VPS-ready
kit-ai issue waves --host local               # wszystko (host local wykona też local-only)
```

`kit-ai issue waves` pobiera otwarte issues (`gh`), relacje `blocked_by`, parent/epiki, etykiety (`ready-for-agent`, `needs-local`, `design:*`) oraz ścieżki z sekcji `## Zakres`, a potem:

- grupuje tickety w **fale równoległe** (brak `blocked_by` i brak przecięć ścieżek) oraz **fale szeregowe** (kolizja plikowa albo `blocked_by` wymusza osobną falę; issue bez żadnej ścieżki dostaje własną falę z powodem `brak ścieżek w ## Zakres — szeregowo`, a brak sekcji `## Zakres` trafia do `warnings` z sugestią `@KIT_CMD_PREFIX@create-task`);
- klasyfikuje każde issue jako **VPS-ready** albo **local-only** (`needs-local`, `design:*` bez speca w `docs/design/*.md`, w repo kita zmiany objęte `tests/fixtures/reload_snapshot.json` albo issue bez żadnej ścieżki w `## Zakres` — nieznany zakres);
- liczy nakład z `## Kryterium ukończenia` i `## Plan skrócony` (nie tylko `## Kryteria akceptacji`) — nie raportuj wszędzie `S (0 kryteriów)`, gdy te sekcje mają treść;
- dobiera review domenowe do faktycznych Tierów Profilu (`.ai/project.profile.yaml`): przy `backend`/`web`/`mobile = none` nie podpowiadaj `@KIT_CMD_PREFIX@review-backend` ani `@KIT_CMD_PREFIX@review-frontend` (zostaje `@KIT_CMD_PREFIX@review-bugbot`);
- podaje rekomendowaną kolejność krok po kroku oraz gotowe komendy copy-paste dla trzech trybów: `@KIT_CMD_PREFIX@issue-run` (szeregowo), `@KIT_CMD_PREFIX@issue-run --parallel` (fale równoległe) i tryb `wave-run` (fala po fali). Sam planner nie wykonuje fal w T3 Code — to robią osobne tickety na `--parallel` i `wave-run`.

W raporcie issue-stats ujmij wynik planner’a jako sekcję 5. „Plan fal, VPS vs local i rekomendacja uruchomienia” (tabela fal, podział VPS/local, kolejność, trzy gotowe komendy) albo wskaż komendę `kit-ai issue waves` jako źródło tego planu.
