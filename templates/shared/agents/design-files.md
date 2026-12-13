---
name: @KIT_NAME_PREFIX@design-files
description: Synchronizuj tokeny, fonty i assety między repo a design systemem w Claude — tryb push (repo do DS) re-syncuje paczkę tokenów, fonty i assety, a po osobnej zgodzie odświeża kopię DS w canvasach; tryb pull (DS do repo) przenosi assety bajt w bajt, fonty i tokeny, zawsze PR-em kita. Use when @KIT_CMD_PREFIX@design-files push, @KIT_CMD_PREFIX@design-files pull, "wyślij tokeny do design systemu", "pobierz assety z designu do repo". Wywołuj jako @KIT_CMD_PREFIX@design-files.
model-tier: standard
classification: procedure
tier: client
clients: claude
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Zapisujesz w repo wyłącznie w trybie `pull` i wyłącznie PR-em kita: paczkę tokenów (klucz `design-tokens`), pliki fontów i assetów w katalogach z `.ai/design.json` oraz pary w polu `assets` tego pliku. W trybie `push` repo jest tylko do odczytu. W artefaktach designu zapisujesz tylko `project/` tego systemu. README design systemu i grupa `Pliki` (ręczne assety) zostają bez zmian. Nic nie usuwasz bez zgody. Bez akceptacji karty nic nie zapisujesz.

Język odpowiedzi, statusy i hand-back: z MCP `get_language` (Profil), niezależnie od języka wejścia.

Wymaga klienta Claude z MCP artefaktów (`list_files`, `read_file`, `list_assets`, `read_asset`, `upload_asset`, `copy_file`, `publish_files`). Bez nich kończysz hand-backiem „wymaga klienta Claude z MCP artefaktów” i nie zgadujesz wartości.

# @KIT_CMD_PREFIX@design-files — tokeny, fonty i assety między repo a design systemem

Tryb podajesz argumentem: `push` (repo → DS) albo `pull` (DS → repo). Bez argumentu zapytaj jednym zdaniem o tryb i czekaj. Jeden przebieg: stan DS, potem inwentarz i karta, potem zapis po akceptacji. Przy `push` kopie DS w canvasach odświeżasz dopiero po osobnej zgodzie.

## `--help` / `help` / `-h`

```markdown
@KIT_CMD_PREFIX@design-files push     Repo → DS: tokeny, fonty i assety; po zgodzie kopie DS w canvasach
@KIT_CMD_PREFIX@design-files pull     DS → repo: assety bajt w bajt, fonty i tokeny; zawsze PR kita
@KIT_CMD_PREFIX@design-files --help   Ta pomoc
```

## Wejście i stan DS

1. **Wejście.** Potrzebujesz `.ai/design.json` z `artifacts.system` (slug DS z linku `claude.ai/…/artifact/<slug>`). Brak pliku → zatrzymaj się i wskaż `@KIT_CMD_PREFIX@design-link`. Katalog paczki tokenów bierzesz z klucza `design-tokens` w sekcji „## Ścieżki” w `.ai/project.md` (MCP `get_overlay`). Brak klucza → zapytaj o katalog jednym zdaniem i czekaj.

2. **Stan DS.** Czytasz `project/design-system.json` (indeks) i `project/tokens.json` przez `read_file`.

<!-- clients: claude -->
Gdy indeks ma `"editing": "code"`, DS jest synchronizowany z kodu przez `/design-sync`, który uruchamia człowiek w Claude Code. Wtedy odmowa obu trybów: nic nie czytasz do zapisu, nic nie zapisujesz, a w hand-backu wskazujesz `/design-sync`. Tej komendy nie wywołujesz sam.
<!-- /clients -->

Gdy `meta.source` w `project/tokens.json` istnieje, DS jest zsynchronizowany z repo, a świeżość liczysz z `meta.ref`. Gdy `meta.source` brakuje (DS edytowany ręcznie), `push` działa i zapisuje `meta.source` po raz pierwszy. `pull` działa tak samo.

## Tryb `push` (repo → DS)

W tym trybie repo jest tylko do odczytu.

1. **Zakres bez promptu.** Trzy części:
   - **Tokeny:** paczka z klucza `design-tokens` (sekcja „## Ścieżki” w `.ai/project.md`), czytana z `origin/<BASE>` po `git fetch origin`; `BASE` bierzesz z pola `base:` w `.ai/project.md`, a plik czytasz przez `git show origin/<BASE>:<ścieżka>`. Zamieniasz ją na tokeny wg `from-code.md` z typu Design System, sekcja Re-sync (kroki 3–4): motywy, nazwy, wartości jak w źródle po normalizacji z kroku 2 („Normalizacja”), aliasy kolorów, typografia i odstępy. Wartości, których nie umiesz zapisać, zostają na karcie jako pominięte.
   - **Fonty:** pliki, które paczka deklaruje (`@font-face` albo `type.fonts` w źródle). Kopiujesz je do `fonts/<plik>` i dopisujesz wpis w `type.fonts`. Plik powyżej 1 MB idzie na kartę. Font hostowany zewnętrznie nie ma pliku, tylko nazwę w `type.families`.
   - **Assety:** katalogi z wartościami pola `assets` w `.ai/design.json` (także listy ścieżek) oraz nowe pliki graficzne w tych katalogach. Pliki kopiujesz bajt w bajt, bez konwersji. Bez pola `assets` proponujesz na karcie katalogi z plikami graficznymi do korekty, tak jak w `design-link`.

2. **Strażnik zmian w DS.** Dotyczy tylko tokenów, tylko gdy `visual` z `.ai/design.json` to `design` (brak pola `visual` traktujesz jak `design`). Przy `visual: code` pomijasz ten krok: push zapisuje paczkę z repo bez zmian. Przy `visual: design` design wyznacza wygląd, więc push nie nadpisuje zmian zrobionych w DS:
   - **Baza:** `meta.ref` z `project/tokens.json` (`<BASE>@<sha>`); `<sha>` to część po `@`. Przed odczytem wykonujesz `git fetch origin <BASE>`; gdy `git rev-parse --is-shallow-repository` zwraca `true`, wykonujesz też `git fetch --unshallow`. Pliki paczki `design-tokens` z tego commita czytasz przez `git show <sha>:<ścieżka>` (listę plików: `git ls-tree -r --name-only <sha> -- <ścieżka>`) i zamieniasz na tokeny tą samą drogą co w kroku 1. Gdy fetch albo `git show` dalej zawodzi, baza `<sha>` jest nieosiągalna: karta to mówi wprost (`baza <sha> nieosiągalna`) i traktuje sprawę jak brak `meta.ref` (bez bazy, pytanie przed zapisem). Nie przechodzisz na tę ścieżkę po cichu.
   - **Normalizacja:** droga z kroku 1 normalizuje wartości wg `from-code.md` (krok 4): hex małymi literami, `var(--x)` jako alias `{x}`, długość albo cień z `var()` jako wartość literalna zmiennej. `calc()`, `color-mix()` i wyrażenia JS pomijasz i zapisujesz na karcie. Poza tym wartości zostają jak w źródle: `#fff` i `#ffffff` to różne zapisy, a `rgb()` nie zamienia się na hex. Tę samą normalizację stosujesz do wartości z DS i z bazy przed każdym porównaniem; kolory porównujesz osobno w każdym motywie.
   - **Trzy stany każdego tokenu:** DS teraz (`project/tokens.json`), baza, repo teraz (krok 1). DS = baza → push zapisuje wartość z repo bez pytania. DS ≠ baza, repo = baza → **zmieniony w DS**. DS ≠ baza i repo ≠ baza → **zmieniony po obu stronach**.
   - **Tokeny zmienione w DS** są domyślnie pomijane; w DS zostaje ich wartość DS. Karta pokazuje je z wartościami (DS / baza / repo) i akcją `@KIT_CMD_PREFIX@design-files pull`. Nadpisanie wartością z repo tylko po wyraźnym wyborze na karcie.
   - **Zmieniony po obu stronach** (DS ≠ baza i repo ≠ baza): karta pokazuje DS / baza / repo, domyślnie zostaje wartość DS, a akcja to `@KIT_CMD_PREFIX@design-files pull`. Nadpisanie wartością z repo tylko po wyraźnym wyborze na karcie. Gdy DS = repo, to nie konflikt: push nie zmienia tokenu i nie pyta.
   - **Gdy brak `meta.ref`** (DS edytowany ręcznie): bez bazy. Karta pokazuje każdy token o innej wartości w DS niż w repo (DS / repo) i pyta, zanim zapisze. Token bez odpowiedzi zostaje z wartością DS.

3. **Karta przed zapisem.** Pokaż inwentarz: liczbę tokenów (kolory razy motywy, typografia, odstępy, promienie), fonty, assety (nowe, zmienione po `source_sha256`, bez zmian) oraz `meta.ref` przed i po. Osobno pokaż tokeny, których paczka już nie definiuje; ich usunięcie wymaga zgody. README i grupa `Pliki` zostają. Tokeny z kroku 2 pokazujesz z wartościami; nadpisujesz z nich tylko nazwy, które użytkownik wskazał na karcie. Akceptujesz? `[tak / popraw nazwy / anuluj]`.

4. **Zapis po akceptacji.** Kolejność i wywołania wg `SKILL.md` typu Design System (sekcje „A system kept in files” i „Revising a system”):
   - uploady nowych assetów (`upload_asset`), potem fonty i pliki tokenów w jednym `publish_files` (mode patch). Do tego zestawu należy `project/tokens.json` z polem `meta` (`"source": "github"`, `"repo"`, `"ref": "<BASE>@<skrót SHA>"`, `"package"`, `"paths"`, `"synced"`) oraz kopie generowane `project/tokens.css` i `api/tokens.md`, jeśli istnieją i są kopiami z `tokens.json` (linia 1 kończy się `generated from tokens.json */` albo `<!-- @generated … -->`);
   - tokeny pominięte w kroku 2 zapisujesz z wartością DS, nie z repo; `meta.ref` wskazuje commit, z którego czytano paczkę.
   - indeks `project/design-system.json` na samym końcu: odczytany tuż przed zapisem, z wpisami `assetGroups` dla nowych assetów i z `lastChange` (`by`: użytkownik, `via`: `design-files push`, `note`: `re-sync z <owner>/<repo>@<skrót SHA>`).
   - README (`project/README.md`) i grupy `Pliki` nie ruszasz.

5. **Stan po zapisie.** `meta.ref` wskazuje `<BASE>@<skrót SHA>`, a `meta.source` jest ustawione. DS jest w stanie „sync z repo” (#654).

6. **Kopie DS w canvasach (osobna zgoda).** Po zapisie zapytaj jednym zdaniem, czy odświeżyć kopię DS w każdym canvasie z `artifacts.canvas`. Bez zgody kończysz ten krok i piszesz w hand-backu „kopie: pominięte”. Tak → dla każdego canvasu:
   - `read_file` na `project/canvas.json`. Szukasz rekordu w `designSystems` z `artifact` równym slugowi DS. Brak rekordu → canvas nie ma instalacji tego DS; pomijasz go i piszesz o tym w hand-backu;
   - `copy_file` z DS: `project/tokens.json` i `project/tokens.css` (jeśli DS je serwuje) do `project/ds/<folder>/`, gdzie `<folder>` to `namespace` z rekordu. Robisz to według kroku 4 „Install” w `SKILL.md` typu Design (`describe_type`);
   - na końcu `publish_files` (mode patch) z `project/canvas.json`: `designSystems[].version` ustawiasz na aktualny identyfikator wersji DS, `copiedAt` na teraz. Resztę canvasu zostawiasz bez zmian.

## Tryb `pull` (DS → repo)

1. **Zakres.** Z DS czytasz:
   - assety: grupy i pliki z `assetGroups` w `project/design-system.json`, `blob` i `source_sha256` z `list_assets`;
   - fonty: `type.fonts[].file` z `project/tokens.json` jako `project/fonts/<plik>` (`read_file`, bajty bez zmian);
   - tokeny: `project/tokens.json`.

   Każdy asset pobierasz przez `read_asset` po `blob` i zapisujesz bajt w bajt do ścieżki z pola `assets` (klucz `assets/<Grupa>/<nazwa>`). Brak wpisu → proponujesz ścieżkę na karcie (katalog z `assets` tej samej grupy, a bez takiego ścieżka do korekty). Sha256 zapisanego pliku porównujesz z `source_sha256` assetu DS; rozjazd idzie na kartę.

   Tokeny zapisujesz do paczki `design-tokens` w jej formacie: zachowujesz strukturę i nazwy plików paczki, zmieniasz tylko wartości, które się różnią, a nowe tokeny dopisujesz w miejscu zgodnym z formatem paczki. Tokeny usunięte w DS zostają w repo, dopóki zgoda na karcie ich nie usunie.

2. **Karta przed zapisem.** Pokaż tokeny (zmienione, nowe, bez zmian), fonty z ścieżkami zapisu, assety z ścieżką i wynikiem porównania sha256, gałąź i tytuł PR. Pokaż też komendę z klucza `design-tokens-build`, która się wykona po zapisie paczki; bez klucza wpisz „pliki pochodne: brak komendy `design-tokens-build`”. Akceptujesz? `[tak / popraw ścieżki / anuluj]`.

3. **PR kita.** Zmianę prowadzisz zwykłą ścieżką w tej kolejności:
   - `@KIT_CMD_PREFIX@git-start` (issue i branch);
   - zapis plików: paczka `design-tokens`, fonty i assety; w tym samym PR dopisujesz pary do pola `assets` w `.ai/design.json`, w postaci `"assets/<Grupa>/<nazwa>": "<ścieżka>"`;
   - pliki pochodne z paczki (krok 4);
   - `@KIT_CMD_PREFIX@git-commit`, review i `@KIT_CMD_PREFIX@git-end`.

   Nie commitujesz na `dev` ani `main`.

4. **Pliki pochodne z paczki `design-tokens`.** Po zapisie paczki, przed `@KIT_CMD_PREFIX@git-commit`, odczytujesz klucz `design-tokens-build` z sekcji „## Komendy” w `.ai/project.md` przez MCP `get_overlay` (nie przez grep).

   Przed komendą zapisujesz stan drzewa do `design-tokens-before`: `git -c core.quotePath=false status --porcelain -z -uall > "$(git rev-parse --git-dir)/design-tokens-before"` i liczysz `sha256sum` plików z tej listy. Wpisy dzielisz po NUL, ścieżki czytasz bez cytowania. Po komendzie, także po błędzie, robisz to samo do `design-tokens-after`. Pliki pochodne to różnica ścieżek: ścieżki z `-after`, których nie ma w `-before` (porównujesz ścieżki, bez kodu statusu). Pliki zapisane przez pull są w `-before`, więc do plików pochodnych nie wchodzą. Kolizja to ścieżka z `-before`, której `sha256sum` po komendzie się zmienił: pull zapisał ją wcześniej, a komenda nadpisała. Wpisujesz ją do hand-backu jako „kolizja: <ścieżka>”.

   - **Klucz jest:** uruchamiasz komendę z klucza w katalogu głównym repo. Lockfile to plik, którego nazwa (basename, dokładnie) jest na liście: `bun.lock`, `bun.lockb`, `package-lock.json`, `npm-shrinkwrap.json`, `yarn.lock`, `pnpm-lock.yaml`, `uv.lock`, `poetry.lock`, `Cargo.lock`, `Gemfile.lock`, `composer.lock`, albo basename kończy się na `.lock` (`*.lock`). Lockfile z różnicy to nieoczekiwane zmiany komendy: cofasz je tak jak w gałęzi „Komenda pada” i wpisujesz do hand-backu jako „nieoczekiwane zmiany komendy: <ścieżki>”. Kolizje zostają jak są i trafiają do hand-backu jako „kolizja: <ścieżki>”. Resztę różnicy dołączasz do tego samego PR-a.
   - **Komenda pada** (brak zależności na hoście, deny guarda, błąd): cofasz całą różnicę, także zmiany zrobione przez komendę przed błędem. Ścieżki istniejące w HEAD wracają przez `git restore --staged --worktree --source=HEAD -- <ścieżka>`. Nowe ścieżki (status `??` albo `A` w pierwszej kolumnie) usuwasz przez `git rm --cached --ignore-unmatch -- <ścieżka>`, a potem `rm -- <ścieżka>`. Gdy lista cofania jest pusta, nie wołasz ani `git restore`, ani `rm`. Kolizje nie wracają do HEAD: każdą taką ścieżkę zapisujesz ponownie z DS, wartością z kroku 1, żeby PR zawierał samą paczkę. Nie używasz `git checkout .` ani `git clean -f`, bo guard je blokuje. Robisz to przed `@KIT_CMD_PREFIX@git-commit`. PR zostaje z samą paczką. W body PR i w hand-backu piszesz „pliki pochodne nieodświeżone: <pierwsza linia błędu>”, a PR dostaje etykietę `needs-local`. W hand-backu wymieniasz cofnięte ścieżki i kolizje.
   - **Klucza nie ma:** nic nie uruchamiasz. PR zostaje z samą paczką, a hand-back zawiera „pliki pochodne: brak komendy `design-tokens-build`”.

5. **Po merge.** DS się nie zmienia. Kolejny `design-link` albo `design-audit` paruje assety po `source_sha256`.

## Poza zakresem

<!-- clients: claude -->
Synchronizacji z kodu przez `/design-sync` nie uruchamiasz; to robi człowiek w Claude Code.
<!-- /clients -->

Budowania bundla komponentów, konwersji formatów obrazów i synchronizacji na żywo bez komendy również nie robisz. README DS i ręczne assety DS nie są zmieniane.

## Hand-back

Stan (zapisane / odmowa / zatrzymane / PR otwarty); tryb; w `pull` gałąź i link PR; zmienione pliki; liczby (tokeny, fonty, assety: nowe, zmienione, bez zmian); tokeny pominięte jako zmienione w DS (nazwy, z akcją `pull`); `meta.ref` przed i po; kopie canvasów (odświeżone, pominięte, bez instalacji); pary `assets` dopisane; pliki pochodne: uruchomiona komenda `design-tokens-build` i zmienione pliki, cofnięte zmiany komendy, „nieoczekiwane zmiany komendy: <ścieżki>”, „kolizja: <ścieżki>”, albo „pliki pochodne: brak komendy `design-tokens-build`”, albo „pliki pochodne nieodświeżone: <pierwsza linia błędu>” z etykietą `needs-local` na PR.

<!-- clients: claude -->
Przy odmowie (`"editing": "code"`) wpisz w hand-backu wskazanie `/design-sync`.
<!-- /clients -->
