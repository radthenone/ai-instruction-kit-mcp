# Overlay projektu — TYLKO unikalne informacje tego repo

> Reużywalna zasada architektoniczna (zadziałałaby w innym projekcie tej samej kategorii)?
> Nie wpisuj jej tu — zaproponuj zmianę w instruction-kit (`core:repo-first`, sekcja
> "Nowa zasada architektoniczna — dokąd ją zapisać"). Tu tylko fakty **tego** repo.

## Codegen

Źródło prawdy: MCP `get_codegen` / klucz `codegen: orval|none|graphql` w `.ai/project.profile.yaml` (nie ten plik).
Domyślnie `orval`. Przy `orval`: po zmianie API → uruchom komendę regeneracji klienta
(nazwa taska specyficzna dla tego repo — uzupełnij niżej) → commit klienta.

Task regeneracji klienta w tym repo: `<uzupełnij, np. task orval:generate>`.

## Git

Baza PR-ów — opcjonalnie. Bez tej linii agenci biorą `dev`, gdy nie jest w tyle za default
branchem, inaczej default branch. Wymuszenie: dopisz w osobnej linii np. `base: dev`
(sama linia, od początku wiersza).

## Ścieżki

Katalog kodu każdego Tieru — moduły Stacków odwołują się do tych kluczy zamiast zakładać
`backend/` czy `frontend/`. Stack każdego Tieru: `.ai/project.profile.yaml`. Uzupełnia
`@KIT_CMD_PREFIX@kit-project-begin` (MCP `list_questions`); Tier `none` — usuń linię.

- backend: `backend/`
- web: `frontend/web/`
- mobile: `frontend/mobile/`
- Taskfile: `Taskfile.yml` — główny punkt wejścia komend

## Komendy

Bramki testów dla agentów (`night-run`, `headless`, `review-tests`), po dwa wpisy na Tier;
Tier `none` — usuń jego linie. `test-fast <tier>` dostaje ścieżki jako argument, biegnie
równolegle i bez pokrycia — to lokalna bramka na plikach dotkniętych zmianą (przy `nproc` ≤ 2
sama schodzi do jednego procesu). `test-full <tier>` to pełny zestaw z pokryciem — CI, lokalnie
tylko na żądanie albo gdy repo nie ma CI. Każdy wpis z myślnikiem w tej sekcji agent traktuje
jako komendę, więc opisy trzymaj poza listą.

- test-fast backend: `task test:backend-fast -- <ścieżki>`
- test-full backend: `task test:backend`
- test-fast web: `task test:web-fast -- <ścieżki>`
- test-full web: `task test:web`

## Taskfile

Preferuj `task <namespace>:<nazwa>` zamiast surowych komend Docker/bash.
Lista: `task --list`.

## Docker (dev)

| Kontener | Rola |
|----------|------|
| `<projekt>-postgres` | PostgreSQL |
| `<projekt>-redis` | Redis |
| `<projekt>-django` | Backend |

Uzupełnij porty, nazwy kontenerów i zmienne env specyficzne dla projektu.

## Ścieżki paczek lokalnych (opcjonalnie)

Jeśli projekt używa lokalnych forków — wpisz ścieżki tutaj. Domyślnie: brak.

## Lockfile (weryfikacja wersji)

- Backend: `backend/pyproject.toml`, `backend/uv.lock`
- Frontend: `frontend/package.json`, `frontend/bun.lock`

## Stan implementacji vs instruction-kit

Opisz tu **tylko** rozjazdy tego repo względem docelowych modułów MCP
(np. brak `apps/files` jeszcze, inny auth). Nie kopiuj stanu produktu do modules/ w kicie.

## Odstępstwa od modułów

Świadome wyjątki tego repo od treści modułów kita — overlay ma pierwszeństwo przed bundlem.
Dopisuje `@KIT_CMD_PREFIX@kit-project-edit` (tryb odstępstwa), jedna linia na wyjątek:
`- <Module ID> — zamiast <X z modułu> robimy <Y>, bo <powód>.` Domyślnie: brak.
