# Repo-first

## Zasada nadrzędna

Przy każdym pytaniu technicznym i każdej propozycji zmian:

1. Najpierw przeanalizuj realną strukturę repozytorium projektu.
2. Wskaż konkretne pliki i ścieżki związane z problemem.
3. Oddziel to, co potwierdzone, od tego, czego nie udało się potwierdzić.
4. Dopiero potem przedstaw diagnozę, ryzyka i plan zmian.
5. Nie zakładaj istnienia plików, warstw ani wzorców, których nie widać w repo.

Repo-first **nie wyłącza** weryfikacji w dokumentacji frameworków i paczek — patrz moduł `core:external-knowledge`.

## Priorytet instrukcji

Stosuj instrukcje w tej kolejności:

1. Bezpośrednie polecenie użytkownika.
2. Overlay projektu (`.ai/project.md`) — unikalne dla tego repo.
3. Bundle z instruction-kit (MCP `kit-ai-mcp`: `get_bundle`, `get_overlay`).
4. Procedury kita: `git-*` / `review-*` / `git-branch-pr`.
5. `BUGBOT.md` (reguły review, blok `project:rules`).
6. `docs/adr/` (decyzje architektoniczne wiążące dla zmian).
7. `CONTEXT.md` (słownik domeny).
8. Matt (`/grill-me`, `/tdd`).
9. Superpowers (worktree, finishing, debug…).
10. Autopilot (po otwarciu PR).
11. Reguły Cursor (bootstrap `use-guides.mdc`).
12. Lokalny `AGENTS.md` (cienki bootstrap — ostatnia instancja).

Ta kolejność jest kanoniczna dla repo: tę samą kolejność warstw niosą
`templates/AGENTS.md` i generowany `AGENTS.md`. Indeks `CODING_STANDARDS.md`
ma tę samą kolejność warstw plikowych, ale pomija warstwy procesowe — stąd
przenumerowane pozycje (`BUGBOT.md` jako 4, `AGENTS.md` jako 7).

Jeśli instrukcje są sprzeczne, pierwszeństwo ma poziom wyższy.

## Format odpowiedzi technicznej

1. Krótka diagnoza.
2. Co dokładnie znaleziono w repo.
3. Lista problemów, ryzyk lub ograniczeń.
4. Rekomendowany plan zmian krok po kroku.
5. Propozycja implementacji (jeśli ma sens).
6. Jeśli czegoś nie dało się potwierdzić — napisz wprost.

## Nowa zasada architektoniczna — dokąd ją zapisać

Zanim zapiszesz nową regułę/wzorzec (nie fakt jednego produktu) — rozstrzygnij:

| Pytanie | TAK → `.ai/project.md` (fakt produktu) | TAK → instruction-kit (reużywalna zasada) |
| --- | --- | --- |
| Dotyczy tylko tego repo (nazwa, porty, konkretny provider bez uzasadnienia architektonicznego)? | ✓ | — |
| Zadziałałaby tak samo w innym projekcie tej samej kategorii (`shop`, `_base`)? | — | ✓ |
| To nowy wzorzec/standard, nie jednorazowa decyzja biznesowa tego klienta? | — | ✓ |

Reużywalna zasada → **nie** zapisuj wyłącznie w `.ai/project.md`. Zaproponuj zmianę w instruction-kit:

1. Znajdź najbliższy istniejący moduł (`modules/**`) — rozszerz go, jeśli tematycznie pasuje.
2. Brak pasującego modułu → zaproponuj nowy (+ wpis w `manifest.yaml`, ew. `profiles/*.yaml`).
3. Instruction-kit to **osobne repo** — przed edycją zapytaj użytkownika, gdzie ono lokalnie leży
   (ścieżka z `--from` w `mcp.json`, albo wprost zapytaj) i potwierdź zanim tam coś zmienisz.
4. W `.ai/project.md` zostaw wtedy tylko odnośnik, nie kopię treści:
   `patrz instruction-kit: capability:X` — nie duplikuj tekstu w dwóch repo naraz.

Bez tego kroku reguły reużywalne rozjeżdżają się po projektach jako lokalne kopie w `.ai/project.md`
zamiast żyć w jednym miejscu, które inne projekty dziedziczą przez `--preset`/`extends`.

## Sprawdź synchronizację kita

Na początku pracy (pierwsza wiadomość w sesji dotycząca kodu/architektury — nie przy
czysto konwersacyjnych pytaniach) zawołaj MCP tool `check_kit_status` **raz**. Tanie —
jedno porównanie commitów, nie czytanie treści modułów, nie polling w trakcie sesji.

- Wynik "aktualny" / "brak stampu" / "brak historii git" → nic nie rób, kontynuuj normalnie.
- Wynik "ZMIENIŁ SIĘ" (+ lista plików) → **poinformuj usera** jednym zdaniem i zapytaj czy
  odpalić `bootstrap-project.sh` ponownie (te same flagi co poprzednio, patrz
  `.ai/.kit-bootstrap.json`). **Nie** odpalaj bootstrapa sam bez zgody — nadpisuje
  `.claude/agents/`, `.cursor/agents/`, `.claude/skills/kit-ai/`, `mcp.json`, co może
  skasować lokalne ręczne edycje tych plików. Stare płaskie `.claude/commands/<nazwa>.md`
  z poprzednich wersji kita są usuwane po nazwie, także gdy użytkownik je ręcznie zmienił. Komendy `/kit-ai:*` wymagają uruchomienia Claude Code z korzenia repozytorium, bo plugin projektu nie jest szukany w katalogach nadrzędnych; od v2.1.246 można przenieść sesję poleceniem `/cd`, a plugin ładuje się dopiero po zaufaniu folderowi (https://code.claude.com/docs/en/plugins/loading).

Nie wołaj ponownie w tej samej sesji bez powodu — raz na start pracy wystarczy.

## Higiena repozytorium

- Nie commituj cache, coverage, logów, `.env`, `.venv`, `node_modules`, build outputów.
- Nie edytuj ręcznie plików generowanych (np. klientów Orval/OpenAPI).
- Przy dużej liczbie zmian roboczych — nazwij ten fakt przed analizą.
