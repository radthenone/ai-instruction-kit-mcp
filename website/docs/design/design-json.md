# .ai/design.json

Jeden plik połączenia repo z Claude Design. Jest śledzony w gicie, nie wpisuj go do `.gitignore`. Artefakty wskazujesz po slugach, nie po linkach. Pełny opis daje moduł `arch:design-link` (MCP `get_module`).

## Przykład

```json
{
  "visual": "design",
  "artifacts": {
    "system": "<slug DS>",
    "canvas": { "app": "<slug canvasu>" }
  },
  "assets": { "assets/Pliki/hero-web-1280.webp": "public/brand/hero-web-1280.webp" },
  "screens": {
    "login-web": { "canvas": "app", "board": "Main.dc.html", "view": "login", "spec": 486 },
    "shell-web": { "canvas": "app", "board": "Main.dc.html", "view": "*" }
  },
  "components": {
    "LoginForm": { "polish": null },
    "Sidebar": { "polish": { "tool": "<narzędzie>", "date": "2026-11-20", "pr": 512 } }
  },
  "decisions": [
    { "id": "D1", "about": "login-web", "q": "Przycisk Apple?", "a": "Nie, brak backendu", "date": "2026-11-18" }
  ]
}
```

## Pola

| Pole | Znaczenie |
|---|---|
| `visual` | `design` albo `code`, zob. [Przegląd](przeglad.md) |
| `artifacts.system` | slug design systemu |
| `artifacts.canvas` | mapa klucz → slug canvasu |
| `assets` | mapa `assets/<Grupa>/<nazwa>` → ścieżka w repo albo lista ścieżek; pary po `source_sha256` (zob. `arch:design-link`) |
| `screens.<ekran>-<tier>` | `canvas` (klucz z `artifacts.canvas`), `board` (plik planszy), `view` (widok), `spec` (numer issue ze specem; `design-link` podpina nim istniejący plik, bez nadpisania) |
| `components.<Komponent>` | `polish` (`null` albo wpis z PR); `web` i `mobile` tylko dla ścieżki poza konwencją `stack:frontend:ui-structure` |
| `decisions` | wyjątki od reguł, zapisane po grillowaniu |

## Kto zapisuje które pole

| Pole | Zapisuje |
|---|---|
| `artifacts`, `screens` (bez `spec`) | `design-link` |
| `assets` | `design-link`, `design-files pull` |
| `screens.*.spec` (nowy spec) | `design-spec` |
| `screens.*.spec` (podpięcie istniejącego speca) | `design-link`, bez nadpisania istniejącego `spec` |
| `decisions` | `design-audit`, po grillowaniu |
| `components.*.polish` | PR z czyszczeniem UI: `{ "tool": "…", "date": "YYYY-MM-DD", "pr": <numer> }` |

Ręczna edycja pliku poza tymi komendami nie jest dozwolona. Każda komenda po zapisie sprawdza, że plik parsuje się jako JSON.

Reguła kierunku dla assetów: źródłem assetów jest repo. Nowy asset najpierw idzie PR-em do repo, dopiero potem do DS po zgodzie. Jedyna droga DS → repo to `design-files pull`, zawsze PR-em. Indeks DS z `"editing": "code"` zmienia tylko `/design-sync` uruchomiony przez człowieka. Szczegóły: moduł `arch:design-link`, sekcja „Assety”.

## Stany wyliczane

Stanu nie zapisujesz w pliku. Kit wylicza go z pól i ze stanu issue na GitHubie, czytanego na żywo:

| Stan | Warunek |
|---|---|
| `draft` | ekran nie ma `spec` |
| `spec` | ekran ma `spec`, a issue speca jest otwarte |
| `implemented` | issue speca jest zamknięte |
| `polished` | komponent ma ustawione `polish` |

Stany pokazuje raport `design-audit` (tabela „Stany ekranów”) i wiersze `info` w `review-ui`.

## `decisions`

Wpis powstaje, gdy reguły nie rozstrzygają konfliktu. `design-audit` zadaje jedno pytanie na konflikt (pytanie, opcje, rekomendacja), a odpowiedź zapisuje jako `D<n+1>`. Ten sam ekran z tą samą różnicą nie wraca w kolejnym audycie jako konflikt, tylko z odwołaniem `D<n>`.

## `polish`

`polish` oznacza, że komponent przeszedł czyszczenie UI. Ustawia go PR z polishem, nie komenda designu. `review-ui` przy dotkniętym komponencie bez `polish` daje wiersz `info`. Gdy PR deklaruje polish, a nie ustawia wpisu albo wpis ma zły format, daje wiersz `medium`.
