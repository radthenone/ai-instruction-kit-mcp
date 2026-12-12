# Design link — połączenie repo z Claude Design

Moduł dotyczy projektów z Tierem `web` albo `mobile`. Opisuje, jak repo łączy się z artefaktami Claude Design: design systemem i canvasami. Połączenie zapisuje jeden plik, `.ai/design.json`. Komendy `design-link`, `design-spec` i `design-audit` go czytają i zapisują; ten moduł opisuje format i reguły, nie komendy.

## Plik `.ai/design.json`

Jeden plik, śledzony w gicie (nie wpisuj go do `.gitignore`). Artefakty wskazuje się po slugach, nie po linkach: link bez konta właściciela nic nie otwiera.

```json
{
  "visual": "design",
  "artifacts": { "system": "<slug DS>", "canvas": { "<klucz>": "<slug canvasu>" } },
  "assets": { "assets/<Grupa>/<nazwa>": "<ścieżka w repo albo lista ścieżek>" },
  "screens": {
    "<ekran>-web": { "canvas": "<klucz>", "board": "Main.dc.html", "view": "login", "spec": 486 }
  },
  "components": {
    "<Komponent>": { "polish": null, "web": "<ścieżka tylko poza konwencją>", "mobile": "<j.w.>" }
  },
  "decisions": [{ "id": "D1", "about": "<ekran>", "q": "…", "a": "…", "date": "YYYY-MM-DD" }]
}
```

- `visual` — `design` albo `code`, patrz „Reguły rozstrzygania”.
- `artifacts.system` — slug design systemu. `artifacts.canvas` — mapa klucz → slug canvasu.
- `assets` — mapa `assets/<Grupa>/<nazwa>` → ścieżka w repo albo lista ścieżek. Zasady w sekcji „Assety”.
- `screens` — klucz `<ekran>-<tier>`. `canvas` wskazuje klucz z `artifacts.canvas`, `board` to plik planszy w canvasie, `view` to widok w prototypie (patrz „Ekran”), `spec` to numer issue ze speciem `docs/design/<N>.md`; zapisują go `design-spec` (nowy spec) i `design-link` (podpięcie istniejącego pliku).
- `components` — klucz to nazwa komponentu. `polish` to `null` albo wpis z PR (patrz „Kto zapisuje które pole”). `web` i `mobile` podają ścieżkę tylko wtedy, gdy komponent leży poza konwencją z `stack:frontend:ui-structure`.
- `decisions` — wyjątki od reguł, zapisane po grillowaniu.

## Ekran

Ekran to plansza plus widok (`view`) w interaktywnym prototypie Claude Design.

- `view: null` — widok domyślny planszy.
- `view: "*"` — wspólny shell, obecny we wszystkich widokach planszy.
- Planszy nie dzielimy na ekrany: prototyp wtedy traci nawigację i wspólny układ.

## Reguły rozstrzygania

Gdy design i kod się różnią, rozstrzyga reguła z tej listy. Przełączalny jest tylko `visual`:

- `design` — faza szukania marki: wygląd wyznacza artefakt w Claude Design.
- `code` — po zamrożeniu marki: wygląd wyznacza kod, czyli paczka tokenów.

Reguły stałe, niezależne od `visual`:

- Układ ekranu wyznacza spec `docs/design/<N>.md`, gdzie `<N>` to `screens.*.spec`.
- Zachowanie wyznacza kod. Design nie dodaje funkcji, które nie mają backendu.
- Tokeny mają jedno źródło: paczkę tokenów w kodzie. Design system dostaje je przez `/design-sync` albo `design-files push`. Jedyna droga DS → repo to `design-files pull`, zawsze PR-em kita.
- `decisions` to wyjątki od powyższych reguł. Wyjątek powstaje po grillowaniu (`/grill-me`) i zapisuje się jako wpis w `decisions`.

Stan DS czytasz z artefaktu: z indeksu `project/design-system.json` i `project/tokens.json`. Pierwszy pasujący wariant wygrywa:

- `"editing": "code"` w `project/design-system.json`: DS z `/design-sync`. Kit nie zapisuje w nim nic.
- `meta.source` w `project/tokens.json`: DS zsynchronizowany z repo. Świeżość z `meta.ref`.
- Ani jedno, ani drugie: `brak (DS edytowany ręcznie)`. Tokeny porównujesz wprost z `project/tokens.json`. Pierwszy `design-files push` zapisuje w takim DS `meta.source`.

Świeżość bierze się po kolei z: `.design-sync/artifact.json` (jeśli jest zacommitowany) → `meta.ref` z `project/tokens.json` → „sync: nieznany”.

## Stany wyliczane

Stanu nie zapisuje się w pliku. Wylicza się go z pól i z GitHuba:

- `draft` — ekran nie ma `spec`.
- `spec` — ekran ma `spec`, a jego issue jest otwarte.
- `implemented` — issue speca jest zamknięte.
- `polished` — ustawione jest `polish` komponentu.

Stan issue czyta się na żywo z GitHuba, nie z pliku.

## Assety

Assety design systemu (grupy `assetGroups` w indeksie DS) mapuje pole `assets` na pliki w repo. Klucz to `assets/<Grupa>/<nazwa>`, np. `assets/Pliki/hero-web-1280.webp`, a wartość to ścieżka w repo albo lista ścieżek.

- Skąd dane: nazwa → `blob` z `project/design-system.json` (`assetGroups.<Grupa>.files.<nazwa>`); `blob` to `opaque_id` z `list_assets`.
- Pary wyznacza się po `source_sha256` assetu DS i sha256 pliku w repo, nie po `sha256` assetu: serwer przerabia SVG, więc jego `sha256` się różni. Para może mieć inną nazwę po obu stronach.
- Reguła kierunku: źródłem assetów jest repo. Nowy asset najpierw idzie PR-em do repo, dopiero potem do DS po zgodzie (`upload_asset` i wpis w indeksie). Indeks czytany tuż przed zapisem i zapisywany ostatni, z `lastChange`. Indeks z `"editing": "code"` zmienia tylko `/design-sync` uruchomiony przez człowieka. Asset stworzony w Design wchodzi do repo przez `design-files pull` (`read_asset` po `blob`, bajt w bajt, PR kita).

## Kto zapisuje które pole

| Pole | Zapisuje | Uwagi |
|------|----------|-------|
| `artifacts`, `screens` (bez `spec`) | `design-link` | |
| `assets` | `design-link`, `design-files pull` | mapa z parami po `source_sha256` |
| `screens.*.spec` | `design-spec` (nowy spec), `design-link` (tylko podpięcie istniejącego `docs/design/<N>.md`) | numer issue ze speciem; `design-link` nie nadpisuje istniejącego `spec` |
| `decisions` | `design-audit` | po grillowaniu |
| `components.*.polish` | PR z czyszczeniem UI | `{ "tool": "<narzędzie>", "date": "YYYY-MM-DD", "pr": <numer PR> }` |

Ręczna edycja pliku jest dozwolona tylko przez te komendy.

## Ograniczenia klientów

- Odczyt i zapis artefaktów wymaga MCP artefaktów claude.ai, czyli klienta Claude.
- Inni providerzy implementują wyłącznie ze speców w repo (`docs/design/<N>.md`).
- `/design-sync` uruchamia tylko człowiek. Narzędzie DesignSync działa tylko w jego sesji.
- `design-files` wymaga klienta Claude z MCP artefaktów. Przy `"editing": "code"` odmawia obu trybów i wskazuje `/design-sync`. `pull` zawsze idzie PR-em kita.
- `.design-sync/artifact.json` jest opcjonalny: gdy jest zacommitowany, świeżość liczy się z niego; gdy go nie ma, z `meta.ref` (patrz „Reguły rozstrzygania”).

## Powiązane

- `stack:frontend:ui-structure` — tokeny, sekcja i strona, format speca layoutu.
