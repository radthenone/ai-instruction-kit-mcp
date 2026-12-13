# Przegląd

Claude Design to artefakty w claude.ai: design system i canvasy z planszami. Kit łączy je z repo, żeby wygląd przechodził z planszy do kodu przez spec, a nie przez pamięć sesji. Dotyczy projektów z Tierem `web` albo `mobile`.

## Po co połączenie

Plansza w Claude Design i ekran w kodzie żyją osobno. Bez połączenia agent nie wie, która plansza opisuje który ekran, kto ma rację przy różnicy i czy ekran ma już spec. Połączenie odpowiada na te trzy pytania jednym plikiem w repo.

## Gdzie Claude trzyma połączenia dziś

| Miejsce | Co trzyma | Ograniczenie |
|---|---|---|
| konto claude.ai | artefakty i ich slugi | link bez konta właściciela nic nie otwiera |
| `.design-sync/artifact.json`, jeśli jest zacommitowany | powiązanie repo z design systemem dla `/design-sync` | tylko design system, bez canvasów i ekranów |
| `project/canvas.json` w canvasie | plansze, widoki i kopię design systemu | żyje w artefakcie, nie w repo |

Żadne z tych miejsc nie mówi, który ekran w kodzie odpowiada której planszy, ani nie trzyma decyzji. Dlatego kit dodaje `.ai/design.json`: jeden plik w gicie, czytany przez komendy i przez każdego klienta. Format opisuje [.ai/design.json](design-json.md).

## Stan design systemu

Design system to artefakt typu „Design System” w Claude. Samodzielny claude.ai/design zostaje zamknięty 2026-12-14, więc stan DS czytamy z artefaktu: `project/design-system.json` i `project/tokens.json`. Pierwszy pasujący wariant wygrywa:

- `"editing": "code"`: DS z `/design-sync`. Kit nie zapisuje w nim nic.
- `meta.source` w `project/tokens.json`: DS zsynchronizowany z repo. Świeżość z `meta.ref`.
- Ani jedno, ani drugie: `brak (DS edytowany ręcznie)`. Tokeny porównuje się wprost z `project/tokens.json`.

Świeżość bierze się po kolei z: `.design-sync/artifact.json` (jeśli jest zacommitowany) → `meta.ref` z `project/tokens.json` → „sync: nieznany”.

## Reguły rozstrzygania

Gdy design i kod się różnią, rozstrzyga reguła. Przełączalne jest tylko pole `visual`:

- `design`: faza szukania marki, wygląd wyznacza artefakt.
- `code`: po zamrożeniu marki wygląd wyznacza kod, czyli paczka tokenów.

Reguły stałe, niezależne od `visual`:

- **Układ = spec.** Układ ekranu wyznacza `docs/design/<N>.md`.
- **Zachowanie = kod.** Design nie dodaje funkcji bez backendu.
- **Tokeny z kodu.** Paczka tokenów w kodzie jest jedynym źródłem. Design system dostaje tokeny przez `/design-sync` albo `design-files push`. Jedyna droga DS → repo to `design-files pull`, zawsze PR-em kita.
- **Wyjątki w `decisions`.** Wyjątek od reguły powstaje po grillowaniu i trafia do `decisions`.

## Ekran = plansza + widok

Ekran to plansza (plik w canvasie, np. `Main.dc.html`) plus widok w interaktywnym prototypie, np. `login` albo `register`.

- `view: null`: widok domyślny planszy.
- `view: "*"`: wspólny shell, np. panel boczny obecny we wszystkich widokach.

Planszy nie dzielisz na osobne pliki ekranów: prototyp traci wtedy nawigację i wspólny układ.

## Stan obecny

- **Assety.** `assets` w `.ai/design.json` paruje pliki repo z assetami DS po `source_sha256`. Źródłem assetów jest repo. Asset tylko na planszy zgłasza `/kit-ai:design-audit`.
- **`design-files`.** `/kit-ai:design-files push` wysyła tokeny, fonty i assety do DS po akceptacji karty. `/kit-ai:design-files pull` przenosi assety, fonty i tokeny do repo PR-em kita. Obie komendy odmawiają przy `"editing": "code"`.
- **Podpięcie speców.** `/kit-ai:design-link` podpina istniejące pliki `docs/design/<N>.md` do ekranów przez `screens.*.spec` i nie nadpisuje istniejącego pola. Nowy spec pisze `/kit-ai:design-spec`.

Kierunki wymiany i tabelę „sytuacja → komenda → gdzie” opisuje [Synchronizacja](synchronizacja.md).

## Dalej

- [Scenariusz](scenariusz.md): krok po kroku od instalacji kita do zamrożenia marki.
- [.ai/design.json](design-json.md): schemat i kto zapisuje które pole.
- [Proces](proces.md): tor od pustego canvasu do polishu.
- [Synchronizacja](synchronizacja.md): kierunki wymiany i tabela „sytuacja → komenda → gdzie”.
- [Komendy](komendy.md): `design-link`, `design-audit`, `design-spec`, `design-files`, `/design-sync`.
- [T3 Code](t3.md): synchronizacja i komentarze `@claude` w T3.
