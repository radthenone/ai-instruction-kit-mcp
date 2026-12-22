# Scenariusz

Ta strona prowadzi krok po kroku od instalacji kita do zamrożenia marki. Przy każdym kroku widzisz, co wpisujesz, co pokazuje karta, co akceptujesz w Claude i jakie pliki trafiają do repo. Opisujemy zachowanie, które kit ma dziś. Gdy strona i szablon komendy się rozjadą, obowiązuje szablon.

| Krok | Co wpisujesz | Efekt |
|---|---|---|
| A | `kit-ai install`, potem `/kit-ai:kit-project-begin` | Profil ze ścieżką `paths.design-tokens` |
| B | [`/kit-ai:design-link`](komendy.md#design-link) | `.ai/design.json` z artefaktami i ekranami (PR) |
| C | [`/kit-ai:design-files pull`](komendy.md#design-files) | Tokeny, fonty i assety w repo, pary w `assets` (PR) |
| D | [`/kit-ai:design-files push`](komendy.md#design-files) | Paczka tokenów w DS, `meta.ref` ustawione |
| E | [`/kit-ai:design-audit`](komendy.md#design-audit), potem [`/kit-ai:design-files pull`](komendy.md#design-files) (w T3: `@claude files pull`) | Nowy asset z DS w repo (PR) |
| F | [`/kit-ai:design-link`](komendy.md#design-link), [`/kit-ai:design-spec`](komendy.md#design-spec) | Nowy ekran ze specem (PR) |
| G | `/kit-ai:design-files push` albo `pull` | Zmiana tokena w jedną stronę |
| H | [`/kit-ai:design-audit`](komendy.md#design-audit) | Raport `docs/design/audit.md` |

Komendy opisuje [Komendy](komendy.md), a kierunki wymiany [Synchronizacja](synchronizacja.md).

## Założenia

Projekt `atelier-app` ma Tiery `web` (Next.js) i `mobile` (Expo). Nazwy w przykładach są wymyślone.

- W Claude są już design system `atelier-design` (artefakt typu Design System: kolory, kroje pisma, logo, zdjęcia hero) i canvas `atelier-pages` (artefakt typu Design) z planszami `Main.dc.html` (web) i `Mobile.dc.html` (mobile).
- Design powstał przed kodem. Repo ma tylko katalog `frontend/packages/tokens/` z plikiem `index.js`. Kit wymaga, żeby każda ścieżka z `paths:` w Profilu istniała ([Profil](../konfiguracja/profil.md#sciezki-projektu)).

## Kroki

### A. Kit

Instalujesz kit w repo, potem konfigurujesz projekt w kliencie Claude:

```text
kit-ai install
```

W Claude Code uruchamiasz `/kit-ai:kit-project-begin`. Karta Profilu ustawia Tiery i pyta o ścieżki. Ścieżkę paczki tokenów zapisuje w Profilu, w mapie `paths:`:

```yaml title=".ai/project.profile.yaml"
paths:
  design-tokens: frontend/packages/tokens/
```

### B. Połączenie: `/kit-ai:design-link`

Podajesz slug design systemu i slug canvasu. Z linku `claude.ai/…/artifact/<slug>` bierzesz sam slug:

```text
/kit-ai:design-link atelier-design atelier-pages
```

Komenda czyta `project/canvas.json`, pokazuje kartę i zapisuje dopiero po `tak`. Przy pierwszym zapisie pyta raz o `visual` (`design` albo `code`, domyślnie `design`). Ekran to plansza z widokiem. Klucz ekranu ma postać `<ekran>-<tier>`:

```text
.ai/design.json — karta (tryb: pierwszy zapis)
artifacts.system: atelier-design
artifacts.canvas.pages: atelier-pages
+ screens.home-web:     { "canvas": "pages", "board": "Main.dc.html", "view": null }
+ screens.start-mobile: { "canvas": "pages", "board": "Mobile.dc.html", "view": null }
Akceptujesz? [tak / popraw nazwy / anuluj]
```

Zmiana w repo idzie PR-em: `/kit-ai:git-start`, `/kit-ai:git-commit`, review, `/kit-ai:git-end`. Osobne pytanie dotyczy linii „Repo: `<owner>/<repo>`, `.ai/design.json`” w README design systemu i w notatce na canvasie. Bez zgody komenda nic nie zapisuje w artefaktach.

### C. Pliki i tokeny z Design do repo: `/kit-ai:design-files pull`

```text
/kit-ai:design-files pull
```

Komenda bierze slug design systemu z `.ai/design.json`, więc krok B musi być zmergowany do `dev`. Bez tego pliku komenda się zatrzymuje i wskazuje `/kit-ai:design-link`.

Karta pokazuje:

- tokeny: zmienione, nowe i bez zmian, z zapisem do paczki `design-tokens`,
- fonty z `type.fonts` i ścieżkę zapisu każdego pliku,
- assety z ścieżką i wynikiem porównania `source_sha256`; asset bez wpisu w `assets` dostaje propozycję ścieżki do poprawy,
- gałąź i tytuł PR.

Na końcu jest pytanie: `Akceptujesz? [tak / popraw ścieżki / anuluj]`.

Po `tak` komenda otwiera PR kita. Pliki assetów trafiają do repo bajt w bajt, tokeny do paczki w jej formacie, a pary dopisuje do `assets` w `.ai/design.json`. PR merguje człowiek.

Po krokach B i C plik wygląda tak:

```json
{
  "visual": "design",
  "artifacts": {
    "system": "atelier-design",
    "canvas": { "pages": "atelier-pages" }
  },
  "assets": {
    "assets/Logos/logo-light.svg": "frontend/web/public/brand/logo-light.svg",
    "assets/Hero/hero-wide.webp": "frontend/web/public/brand/hero-wide.webp",
    "assets/Hero/hero-portrait.webp": "frontend/mobile/assets/brand/hero-portrait.webp"
  },
  "screens": {
    "home-web": { "canvas": "pages", "board": "Main.dc.html", "view": null },
    "start-mobile": { "canvas": "pages", "board": "Mobile.dc.html", "view": null }
  },
  "components": {},
  "decisions": []
}
```

### D. Kontrola w drugą stronę: `/kit-ai:design-files push`

```text
/kit-ai:design-files push
```

Po merge'u C komenda czyta paczkę `design-tokens` z `origin/dev`. Karta pokazuje inwentarz: liczbę tokenów (kolory razy motywy, typografia, odstępy, promienie), fonty, assety (nowe, zmienione po `source_sha256`, bez zmian) oraz `meta.ref` przed i po. Tokeny, których paczka już nie definiuje, pokazuje osobno. Ich usunięcie wymaga zgody. Pytanie: `Akceptujesz? [tak / popraw nazwy / anuluj]`.

Po `tak` komenda zapisuje tokeny, fonty i assety w DS i ustawia `meta.ref` w `project/tokens.json` na `dev@<skrót SHA>`. DS przechodzi w stan „sync z repo”. README design systemu i grupa `Pliki` zostają bez zmian.

Osobno komenda pyta, czy odświeżyć kopię DS w canvasie. Po `tak` kopiuje `tokens.json` i `tokens.css` do `project/ds/<folder>/`, a rekord `designSystems` dostaje nową wersję i datę kopii. Bez zgody kopia zostaje stara, a `design-audit` to zgłosi.

Stan po D: repo i DS mają te same tokeny, fonty i assety. Ekrany są w stanie `draft`, bo nie mają `spec`. Świeżość liczy `design-audit` z `meta.ref`.

### E. Nowy obraz w Design

Obraz może trafić do designu na dwa sposoby. Każdy ma inny pierwszy krok.

**Obraz w grupie assetów DS** (np. `winter-hero.webp` w grupie `Hero`). `/kit-ai:design-audit` pokazuje go w liście „Tylko w DS”. Potem `/kit-ai:design-files pull` przenosi plik do repo PR-em i dopisuje parę w `assets`. Komentarz `@claude files pull` na planszy zleca to samo w T3 Code. Zadanie cykliczne odpowiada w wątku linkiem do PR.

**Obraz tylko na planszy** (`/_blob/<id>` bez grupy w DS). `/kit-ai:design-audit` pokazuje go w liście „Tylko na planszy”. Po zgodzie komenda kopiuje plik do DS (`copy_asset`), a wpis w `assetGroups` dopisuje po akceptacji karty. Potem `/kit-ai:design-files pull` przenosi plik do repo, jak w pierwszym wariancie. Plansza nadal wskazuje stary id, więc podmianę robi człowiek.

Po merge'u PR-u plik jest w repo, a w `assets` jest jego para.

### F. Nowy widok: design-link, spec i issue-run

1. Na canvasie dorysowujesz widok `cart` na planszy `Main.dc.html`.
2. `/kit-ai:design-link` w trybie ponownym pokazuje tylko brakujący ekran. Pola `visual` nie pyta ponownie:

```text
.ai/design.json — karta (tryb: ponowny, tylko brakujące)
+ screens.cart-web: { "canvas": "pages", "board": "Main.dc.html", "view": "cart" }
Akceptujesz? [tak / popraw nazwy / anuluj]
```

3. Ekran potrzebuje speca. Issue z etykietą `design: layout`, np. #40, zakłada `/kit-ai:design-audit` przez `create-task`, gdy widoku brakuje w kodzie.
4. Spec piszesz w Claude Code, albo komentarzem `@claude spec #40` na planszy w T3 Code:

```text
/kit-ai:design-spec 40 cart-web
```

Ekran podajesz jawnie, bo `spec` jeszcze nie jest ustawiony. Bez argumentu komenda szuka ekranu z `spec == 40` i pyta, gdy go nie ma. Zamknięte issue komenda odrzuca.

Efektem jest PR z plikiem `docs/design/40.md`. Pod nagłówkiem tego pliku stoi linia:

```markdown
- Plansza: `Main.dc.html`, widok `cart`
```

PR ustawia też `screens.cart-web.spec = 40`. Commit ma tytuł `docs(design): layout spec for #40`.

5. Po merge'u speca uruchom komendę z hand-backu, np. `gh issue edit 40 --remove-label ready-for-human --add-label ready-for-agent`. Komenda `design-spec` sama nie czeka na merge.
6. Issue-run bierze #40 tylko wtedy, gdy spec leży na bazie. Gdy sekcja „Nowe / zmienione tokeny” w specu odwołuje się do issue `#M` w stanie OPEN, issue-run pomija #40 z wpisem `skipped: design tokens pending (#M)`. Subagent robi układ wyłącznie według `docs/design/40.md`. Rozbieżność kończy się `needs-human`. Bramki issue-run opisuje [Komendy](komendy.md#bramki-issue-run).
7. Gdy issue-run zamknie #40 po merge'u kodu, `design-audit` pokaże `cart-web` jako `implemented`.

### G. Zmiana tokenu

**W kodzie.** PR zmienia paczkę `design-tokens`. Raport issue-run dostaje linię `Design: wymaga design-files push` z numerem PR i listą plików. Nowe issue nie powstaje. Człowiek uruchamia:

```text
/kit-ai:design-files push
```

Karta i zapis wyglądają jak w kroku D. Kopię w canvasie odświeżasz osobną zgodą.

**W Design, faza `visual: design`.** `/kit-ai:design-audit` zapisze różnicę w sekcji „Konflikty” z regułą `visual`. Wygrywa Design, więc `/kit-ai:design-files pull` przenosi nową wartość do paczki `design-tokens` w PR-ze kita.

**W Design, faza `visual: code`.** Po zamrożeniu wygrywa kod. Wyjątek od tej reguły zapisuje się jako decyzja `D<n>` po grillowaniu. Token, którego brakuje w kodzie, idzie jako issue `design: tokens`.

### H. Przegląd: `/kit-ai:design-audit`

Przegląd robisz np. raz w tygodniu:

```text
/kit-ai:design-audit
```

`@claude audit` na planszy w T3 Code robi to samo. Komenda najpierw sprawdza świeżość: czy slugi się otwierają, czy kopie DS są aktualne i jaki jest sync. Potem zapisuje `docs/design/audit.md` z sekcjami:

- linia `- Sync: …` z jedną wartością: `aktualny`, `wymaga syncu`, `nieznany`, `brak (DS edytowany ręcznie)` albo `nieczytany`,
- `## Jest w kodzie, brakuje w designie`,
- `## Jest w designie, brakuje w kodzie`,
- `## Konflikty`,
- `## Assety` z czterema listami: „Tylko w DS”, „Tylko w repo”, „Różny sha256”, „Tylko na planszy”,
- `## Stany ekranów` z tabelą `draft`, `spec`, `implemented`, `polished`,
- `## Do polishu`.

Pusta lista ma linię „brak”. Zmiany w raporcie idą zwykłą ścieżką kita, PR-em.

## Zamrożenie marki

Gdy marka jest gotowa, wygląd wyznacza kod. Kroki:

1. Ustaw `visual` na `code` w `.ai/design.json`. Kit nie ma jeszcze komendy, która to robi, więc zmianę robi człowiek w PR kita. To wyjątek od reguły „Ręczna edycja pliku poza tymi komendami nie jest dozwolona” z [.ai/design.json](design-json.md), obowiązujący, dopóki kit nie dostanie komendy do tej zmiany.
2. Człowiek uruchamia `/design-sync` w swojej sesji Claude Code. Indeks DS dostaje `"editing": "code"`. Kit nie zapisuje w tym DS nic więcej.
3. Od tej chwili `/kit-ai:design-files push` i `pull` odmawiają i wskazują `/design-sync`. Zmiany tokenów robi człowiek w `/design-sync`.
4. `/kit-ai:design-audit` zgłasza, że przed porównaniem trzeba uruchomić `/design-sync`, gdy od ostatniego syncu zmienił się kod tokenów albo komponentów.

## Co zostaje ręczne

- Akceptację kart i merge PR-ów robi człowiek.
- Synchronizacja nie działa na żywo. Wyzwala ją komenda, komentarz `@claude` na planszy (w T3 Code obsługuje go zadanie cykliczne, np. raz dziennie) albo linia `Design: wymaga design-files push` w raporcie issue-run.
- `/design-sync` uruchamia tylko człowiek. Agent najwyżej wskazuje, że trzeba go uruchomić.
- Podmianę starego id assetu na planszy po `copy_asset` robi człowiek.
- Udostępnianie i publikowanie artefaktów w claude.ai robi człowiek.

## Dalej

- [Synchronizacja](synchronizacja.md): kierunki wymiany i tabela „sytuacja → komenda → gdzie”.
- [Komendy](komendy.md): opis każdej komendy i bramki issue-run.
- [Proces](proces.md): tor od pustego canvasu do polishu.
- [T3 Code](t3.md): komentarze `@claude` i karta transportu.
