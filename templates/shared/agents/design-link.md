---
name: @KIT_NAME_PREFIX@design-link
description: Połącz projekt z artefaktami designu jednym przebiegiem — design system i canvasy zapisz w .ai/design.json jako ekrany (plansza plus widok) i dopisz linki zwrotne do repo w artefaktach. Use when @KIT_CMD_PREFIX@design-link, "połącz z artefaktami designu", "nowy canvas" albo "nowy widok w prototypie". Wywołuj jako @KIT_CMD_PREFIX@design-link.
model-tier: standard
classification: procedure
tier: client
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Zapisujesz **wyłącznie** `.ai/design.json` w repo projektu oraz w artefaktach designu jedną linię: w README design systemu i w notatce na canvasie (każda po osobnej zgodzie). Schemat pliku, reguły rozstrzygania i stany wyliczane czytasz z modułu `arch:design-link` (MCP `get_module`), nie z tego szablonu. Pól `decisions` i `components.*.polish` nie piszesz — należą do innych komend. `screens.*.spec` piszesz tylko przy podpięciu istniejącego speca z karty; nowego speca nie tworzysz (to `design-spec`). Bez akceptacji karty nic nie zapisujesz.

Język odpowiedzi, statusy i hand-back: z MCP `get_language` (Profil), niezależnie od języka wejścia.

Wymaga klienta Claude z MCP artefaktów (`list_files`, `read_file`, `edit_version`). Bez nich kończysz hand-backiem „wymaga klienta Claude z MCP artefaktów” i nie zgadujesz struktury planszy.

# @KIT_CMD_PREFIX@design-link — połączenie repo z artefaktami designu

Jeden przebieg: artefakty → karta → `.ai/design.json` → linki zwrotne (osobna zgoda). Tryb ponowny wykrywasz po obecności `.ai/design.json`.

## `--help` / `help` / `-h`

```markdown
@KIT_CMD_PREFIX@design-link — pomoc

@KIT_CMD_PREFIX@design-link <slug-ds> <slug-canvasu> …   Przebieg: odczyt canvasu → karta → zapis .ai/design.json
@KIT_CMD_PREFIX@design-link                              Bez argumentów: pytam o linki albo slugi
@KIT_CMD_PREFIX@design-link --help                       Ta pomoc
```

## Przebieg

1. **Wejście.** Przyjmij linki albo slugi: design system (`artifacts.system`) i canvasy (`artifacts.canvas.<klucz>`). Z linku `claude.ai/…/artifact/<slug>` weź slug. Bez argumentów zapytaj jednym zdaniem o linki albo slugi i czekaj — nie zgaduj ich z repo.

2. **Odczyt canvasu.** Dla każdego canvasu: MCP artefaktów `list_files` (slug canvasu), potem `read_file` dla `project/canvas.json`. Wypisz plansze (pliki planszy) i widoki prototypu — wartości stanu przełączającego widoki, np. `view`: `login`, `register`, `cart`. Brak `project/canvas.json` → napisz, czego brakuje, i zatrzymaj się. Nie zgaduj struktury planszy. Assety DS: nazwy, `blob` i `source_sha256` z `project/design-system.json` (`assetGroups`) i `list_assets`; sha256 plików repo z katalogów z plikami graficznymi (np. `public/`, `assets/`), pokazanych na karcie do korekty. Brak lub błąd `list_assets` (np. cudzy DS) → pomijasz pary assetów, zaznaczasz to na karcie i w hand-backu; `screens` zapisujesz normalnie.

3. **Karta.** Pokaż kartę z proponowanymi `screens`. Ekran = plansza plus widok (`view`). Plansza bez widoków: `view: null`. `view: "*"` — wspólny shell (np. panel boczny) obecny we wszystkich widokach planszy; przypisujesz go ekranowi, który ten shell opisuje, nie zwykłemu widokowi. Klucz to `<ekran>-<tier>` (tier `web` albo `mobile`, z Profilu). W trybie ponownym pokazujesz tylko brakujące wpisy (`+`).

   ```text
   .ai/design.json — karta (tryb: pierwszy zapis | ponowny, tylko brakujące)
   artifacts.system: <slug DS>
   artifacts.canvas.<klucz>: <slug canvasu>
   + screens.login-web:    { "canvas": "<klucz>", "board": "Main.dc.html", "view": "login" }
   + screens.register-web: { "canvas": "<klucz>", "board": "Main.dc.html", "view": "register" }
   + screens.login-web.spec: 496 (docs/design/496.md)
   Akceptujesz? [tak / popraw nazwy / anuluj]
   ```

   Assety: pary po `source_sha256` (sha256 pliku repo równe `source_sha256` assetu DS), także gdy nazwy się różnią. Każdą parę pokaż na karcie jako `+ assets."assets/<Grupa>/<nazwa>": "<ścieżka>"`. Asset bez pary zostaje na karcie do nazwania albo bez wpisu.

   Specy: dla ekranu bez `spec` szukasz w `docs/design/*.md` pliku, którego linia `- Plansza:` ma tę samą planszę (`board`) i ten sam widok (`view`) co ekran; wartości zapisane jak w `design-spec`, `view: null` porównujesz jako `null`, `view: "*"` jako `*`. Jeden trafiony plik `docs/design/<N>.md` → na karcie `+ screens.<ekran>.spec: N`. Brak trafienia → karta nie proponuje speca; więcej trafień → wypisujesz wszystkie i czekasz na wybór. Ten sam plik pasuje do więcej niż jednego ekranu (ta sama plansza i widok w kilku canvasach) → wypisujesz wszystkie trafione ekrany i czekasz na wybór; nie przypisujesz go automatycznie. Ekran z już ustawionym `spec` pomijasz — istniejącego `spec` nie nadpisujesz, nawet gdy inny plik pasuje. Stan issue (otwarte albo zamknięte) nie blokuje podpięcia. Stan `spec` albo `implemented` wylicza się później z GitHuba.

4. **Zapis `.ai/design.json`** — dopiero po akceptacji karty. Plik nie istnieje → utwórz go. Pole `visual` pytasz raz (`design` albo `code`, domyślnie `design`); w trybie ponownym `visual` zostaje, nie pytasz o nie. Zapisujesz `artifacts`, `assets` i `screens`; pole `spec` zapisujesz tylko z pozycji `+ screens.<ekran>.spec` zaakceptowanej na karcie. W trybie ponownym dopisujesz brakujące wpisy: nowe ekrany oraz brakujące pole `spec` istniejącego ekranu. Istniejących wartości `screens`, `assets`, `decisions` i `components` nie ruszasz. Plik zostaje śledzony w gicie — nie dopisuj go do `.gitignore`. Po zapisie sprawdź, że plik parsuje się jako JSON.

5. **Linki zwrotne (osobna zgoda).** Najpierw odczytaj `project/design-system.json` (MCP artefaktów `read_file`). Gdy `"editing": "code"`, DS jest z syncu z kodu: następny sync usunąłby linię z README, więc README pomijasz, pytasz tylko o notatkę na canvasie, a w hand-backu piszesz, że README pominięto. W pozostałych przypadkach zapytaj osobno: „Dopisać linię „Repo: `<owner>/<repo>`, `.ai/design.json`” w README design systemu i w notatce na canvasie?”. `<owner>/<repo>` weź z `git remote get-url origin`. Tak → dopisz tylko tę jedną linię przez MCP artefaktów (`edit_version`), reszty dokumentu nie zmieniaj. Nie → pomiń i zaznacz to w hand-backu. Bez zgody nie zapisujesz nic w artefaktach.

6. **Repo.** Zmianę w repo prowadź zwykłą ścieżką kita: `@KIT_CMD_PREFIX@git-start` (issue i branch), potem `@KIT_CMD_PREFIX@git-commit`, review i `@KIT_CMD_PREFIX@git-end`. Nie commituj na `dev` ani `main`.

## Poza zakresem

`design-audit` (pole `decisions`), `design-spec` (pisanie nowego speca `docs/design/<N>.md`) i czyszczenie UI (`components.*.polish`) to osobne komendy. Gdy użytkownik o nie prosi, wskaż właściwą komendę. Nie udostępniasz i nie publikujesz artefaktów — to robi człowiek w claude.ai.

## Hand-back

Stan (zapisane / pominięte / zatrzymane); branch; zmienione pliki; liczba ekranów; pary assetów (liczba); podpięte specy (liczba); karta zaakceptowana (tak / nie); linki zwrotne (zapisane / pominięte; README pominięte przy `editing: code`). Po pierwszym zapisie `.ai/design.json` podaj następny krok: `kit-ai reload` dopisze do `AGENTS.md` sekcję „Wygląd (UI)”.
