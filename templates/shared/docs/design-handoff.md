# Przekazanie sesji designu (Claude Code)

Plik instaluje kit, gdy projekt ma `claude` w `clients:` i Tier web lub mobile. Opisuje, jak
issue z etykietą `design: layout` albo `design: tokens` przechodzi przez sesję designu
w Claude Code i wraca do wspólnej ścieżki, którą implementuje dowolny klient.

Komendy designu (wymagają klienta Claude z MCP artefaktów):

- `@KIT_CMD_PREFIX@design-link` — łączy repo z design systemem i canvasami (`.ai/design.json`).
- `@KIT_CMD_PREFIX@design-audit` — porównuje kod z artefaktami i zakłada issue na różnice.
- `@KIT_CMD_PREFIX@design-spec <N>` — zamienia planszę i widok w spec `docs/design/<N>.md`.

## Design system

Design system to artefakt typu „Design System” w Claude. Samodzielny claude.ai/design zostaje zamknięty 2026-12-14. Stan DS czytasz z artefaktu (`project/design-system.json` i `project/tokens.json`), nie z repo. Pierwszy pasujący wariant wygrywa:

- `"editing": "code"` w `project/design-system.json`: DS z `/design-sync`. Kit nie zapisuje w nim nic.
- `meta.source` w `project/tokens.json`: DS zsynchronizowany z repo. Świeżość z `meta.ref`.
- Ani jedno, ani drugie: `brak (DS edytowany ręcznie)`. Tokeny porównujesz wprost z `project/tokens.json`.

Świeżość bierze się po kolei z: `.design-sync/artifact.json` (jeśli jest zacommitowany) → `meta.ref` z `project/tokens.json` → „sync: nieznany”.

## `design: layout` — nowy albo zmieniany ekran

Stan wejściowy: `design: layout` + `ready-for-human` (czeka na sesję designu).

Człowiek:

1. Modeluje layout na planszy w artefakcie Design / panelu design systemu (Claude Design,
   claude.ai/design). Tokeny w design systemie pochodzą z kodu: `/design-sync` wysyła do niego
   paczkę tokenów, nigdy w drugą stronę.
2. Nowa plansza albo nowy widok → uruchamia `@KIT_CMD_PREFIX@design-link`, żeby ekran trafił do
   `screens` w `.ai/design.json`.
3. Uruchamia `@KIT_CMD_PREFIX@design-spec <N>` (w sesji albo z komentarza na planszy) i akceptuje PR.

Komenda `@KIT_CMD_PREFIX@design-spec`:

- pisze `docs/design/<N>.md` według formatu speca z bundla frontendu
  (`stack:frontend:ui-structure`) z linią planszy i widoku;
- ustawia `screens.<ekran>.spec = N` w `.ai/design.json`;
- prowadzi `@KIT_CMD_PREFIX@git-start` → commit `docs(design): layout spec for #<N>` → review →
  `@KIT_CMD_PREFIX@git-end` (gałąź bazowa jest chroniona — spec idzie zwykłym PR-em);
- po merge'u przełącza issue na `ready-for-agent`.

Od tej chwili issue wraca do wspólnej ścieżki: `@KIT_CMD_PREFIX@issue-run` albo `@KIT_CMD_PREFIX@headless` w dowolnym kliencie
implementuje ekran wyłącznie według speca. Rozjazd kodu i planszy po implementacji wykrywa
`@KIT_CMD_PREFIX@design-audit`.

## `design: tokens` — wygląd całej aplikacji

Stan wejściowy: `design: tokens` + `ready-for-human`. Tokeny mają jedno źródło: paczkę tokenów
w kodzie (klucz `paths.design-tokens` w `.ai/project.profile.yaml`). Zmiana zrobiona tylko w panelu
design systemu nie trafia do repo — trzeba ją przenieść do paczki tokenów.

1. Claude Code aktualizuje źródło tokenów według decyzji z issue.
2. Mały PR (`@KIT_CMD_PREFIX@git-start` → `@KIT_CMD_PREFIX@git-end`). Bez zmian w komponentach — tokeny niosą wygląd.
3. Po merge'u człowiek uruchamia `/design-sync` (narzędzie działa tylko w jego sesji), który
   wysyła paczkę tokenów do design systemu.
