# Overlay: `.ai/project.md`

Overlay zawiera **fakty tego jednego repo**: ścieżki, porty, nazwy zadań, komendy testów. Leży w repo aplikacji. Agent czyta go przez narzędzie MCP `get_overlay` przed pierwszą edycją. Overlay jest dołączany do Bundle, nigdy w nim nie scalany, i nigdy nie jest wklejany do briefu.

## Kto go zakłada i kto go zmienia

- `kit-ai install` tworzy `.ai/project.md`, ale tylko gdy go nie ma.
- Kolejne `kit-ai reload` **nie rusza** tego pliku.
- Zmieniasz go ręcznie albo przez `/kit-ai:kit-project-edit`.

## Co tu wpisać

Fakty repo, których nie da się wywnioskować z modułów:

- **Ścieżki** w sekcji `## Ścieżki`: klucze `backend:`, `web:`, `mobile:` i opcjonalne `routes-web:`, `design-tokens:`. Każdy wskazuje katalog albo plik, który musi istnieć.
- **Komendy**: lint, typecheck, nazwy zadań Taskfile oraz testy jako `test-fast <tier>` i `test-full <tier>`, osobno dla każdego Tieru (zob. niżej).
- **Porty i usługi lokalne**, np. baza na porcie, kolejka, dev server.
- **Odstępstwa od modułów** w sekcji `## Odstępstwa od modułów`. Zapisujesz tu świadome „nie stosujemy tej reguły”.
- **Gałąź bazowa** w linii `base: <gałąź>`, używana przez `git-start` i `git-end`.

## Czego tu nie wpisywać

Reguły architektoniczne, które mogłyby działać w innym projekcie, nie należą do overlayu. Zaproponuj je jako zmianę w kicie przez `/kit-ai:create-task` w repo kita. Overlay trzyma tylko to, co prawdziwe wyłącznie dla tego repo.

## Przykład (fikcyjny)

```markdown title=".ai/project.md (przykład)"
# Overlay projektu

base: dev

## Ścieżki

backend: apps/
web: frontend/web/

## Komendy

- Lint: `task lint`
- test-fast backend: `task test:backend-fast -- <ścieżki>`
- test-full backend: `task test:backend`

## Odstępstwa od modułów

- Migracje piszemy ręcznie, bez `makemigrations --check` w lokalnym runnerze. Pełna weryfikacja w CI.
```

## Testy w `## Komendy`

- `test-fast <tier>`: szybki zestaw. Dostaje ścieżki jako argument, biegnie równolegle i bez pokrycia. Agent odpala go na plikach dotkniętych ticketem. W pętli poprawek puszcza ponownie tylko testy, które padły (`--lf` w pytest).
- `test-full <tier>`: pełny zestaw z pokryciem. Odpala go CI. Lokalnie tylko na żądanie albo w repo bez CI.

Kroki testowe z CI nie trafiają do bramek lokalnych. Bez wpisu `test-fast` bramką testów jest domyślnie `pytest <pliki dotknięte ticketem>`, więc w projekcie bez Pythona dopisz własny `test-fast`.

## Klucz `design-tokens-build`

Opcjonalny klucz w `## Komendy`. `design-files pull` uruchamia tę komendę po zapisie paczki `design-tokens`, żeby odświeżyć pliki wygenerowane z tej paczki:

- design-tokens-build: `bun run --cwd frontend/web tokens`

Komenda działa w katalogu głównym repo, a zmienione przez nią pliki idą do tego samego PR-a co paczka. Bez klucza `pull` pisze w hand-backu „pliki pochodne: brak komendy `design-tokens-build`”. Gdy komenda padnie, PR zostaje z samą paczką, a body PR dostaje „pliki pochodne nieodświeżone: <pierwsza linia błędu>” i etykietę `needs-local`.

## Doctor sprawdza overlay

`kit-ai doctor` czyta overlay i porównuje ścieżki z drzewem repo. Ścieżka, której nie ma, daje ostrzeżenie `stale-path`. Zob. [Doctor](../diagnostyka/doctor.md).
