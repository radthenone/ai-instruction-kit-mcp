# Projekt „Lumen” krok po kroku w T3

Ta strona prowadzi przez konfigurację projektu „Lumen” w T3 Code: od `kit-ai install` do pierwszego ADR. Każdy krok ma ten sam układ: co robisz, co się dzieje, dlaczego tak, czemu nie inaczej i więcej. Zachowanie kita opisujemy tak, jak działa dziś. Gdy strona i szablon komendy się rozjadą, obowiązuje szablon. Inne klienty mają inny przedrostek komend, zob. [Klienci](../konfiguracja/klienci.md).

## Stack i układ repo

Lumen to monorepo z trzema częściami:

- backend: Django + DRF,
- web: Next.js. To aplikacja React, więc w Profilu wybierzesz `react`,
- mobile: Expo,
- klient API generowany z kontraktu backendu: [codegen](../konfiguracja/jezyk-i-codegen.md#codegen) `orval`.

```text
lumen/
├── backend/                  # Django + DRF
├── docs/adr/                 # decyzje architektoniczne
├── frontend/
│   ├── web/                  # Next.js
│   ├── mobile/               # Expo
│   └── packages/tokens/      # paczka tokenów designu dla web i mobile
├── .ai/                      # konfiguracja kita: Profil i overlay
└── .github/workflows/        # CI
```

Decyzje architektoniczne zapisujesz jako [ADR](../koncepcja/decyzje-adr.md) w `docs/adr/`. Kit zakłada, że ścieżki z `paths:` w [Profilu](../konfiguracja/profil.md#sciezki-projektu) istnieją w repo. `kit-ai doctor` to sprawdza.

## 1. Instalacja kita w repo

**Co robisz:** w katalogu repo Lumen uruchamiasz:

```text
kit-ai install
```

Potem zrestartuj T3 Code, bo serwer MCP i komendy ładują się przy starcie.

**Co się dzieje:** kit pyta o język i klientów (flagi `--language` i `--clients` pomijają te pytania), wpisuje serwer MCP i instrukcje do konfiguracji wybranych klientów oraz tworzy Profil (`.ai/project.profile.yaml`, zob. [glosariusz](../koncepcja/glosariusz.md)) z pustymi [Tierami](../konfiguracja/tiery-i-stacki.md). Stacki wybiera agent w kroku 2.

**Dlaczego tak:** agent dostaje reguły z serwera MCP na żądanie, a nie z kopii rozsianych po repo i narzędziach.

**Czemu nie inaczej:** ręczne wklejanie instrukcji do plików każdego narzędzia działa, dopóki jedna kopia się nie zmieni. Wtedy agent pracuje według starej wersji, a nikt tego nie widzi.

**Więcej:** [Instalacja](../start/instalacja.md), [MCP: narzędzia](../mcp/narzedzia.md).

## 2. Wywiad: [`/kit-ai:kit-project-begin`](../komendy/zadania-i-konfiguracja.md#kit-project-begin) w T3 Code

**Co robisz:** w T3 Code otwierasz wątek w repo Lumen i piszesz:

```text
/kit-ai:kit-project-begin
```

**Co się dzieje:** agent pobiera katalog pytań z serwera MCP (`list_questions`) i zagląda do plików repo, np. `manage.py`, `package.json`, `Taskfile.yml` i `.github/workflows/`. Pyta tylko o to, czego nie wykrył, i przy każdym pytaniu podaje propozycję. Poniżej uproszczony zapis takiej wymiany dla Lumen (to nie jest dosłowny tekst agenta):

```text
Czy to gra?      brak silnika gry, domyślnie: no             → akceptujesz
Stack backendu?  wykryto: django (manage.py)                 → akceptujesz
Stack web?       wykryto: react (react-dom w package.json)   → akceptujesz
Stack mobile?    wykryto: expo (app.json)                    → akceptujesz
Docker?          brak plików Dockera, domyślnie: yes         → no
Taskfile?        wykryto: Taskfile.yml                       → akceptujesz
CI/CD?           wykryto: .github/workflows/                 → akceptujesz
```

Po zapisaniu [Tierów](../konfiguracja/tiery-i-stacki.md) katalog pyta o kolejne rzeczy: codegen (dla Lumen `orval`), monorepo i ścieżki, w tym `design-tokens`. Na koniec agent pokazuje kartę z zawartością `.ai/project.profile.yaml` i `.ai/project.md`. Po akceptacji zapisuje pliki i przeładowuje konfigurację kita.

**Dlaczego tak:** agent wykrywa to, co już jest w repo, więc nie odpowiadasz na pytania, na które repo odpowiada samo. Każda odpowiedź trafia do karty, którą możesz przeczytać przed zapisem.

**Czemu nie inaczej:** wypełnienie Profilu ręcznie też działa. Musisz wtedy znać dozwolone wartości i wiedzieć, które pola są wymagane. Wywiad podaje opcje i wartości domyślne.

**Więcej:** [Pierwsza konfiguracja](../start/pierwsza-konfiguracja.md), [komenda kit-project-begin](../komendy/zadania-i-konfiguracja.md#kit-project-begin).

## 3. Profil: `.ai/project.profile.yaml`

**Co robisz:** otwierasz plik, który powstał w kroku 2, i sprawdzasz, czy wartości zgadzają się z repo:

```yaml title=".ai/project.profile.yaml"
name: lumen
language: pl
clients: claude
backend: django
web: react
mobile: expo
codegen: orval
paths:
  backend: backend/
  web: frontend/web/
  mobile: frontend/mobile/
  design-tokens: frontend/packages/tokens/
```

**Co się dzieje:** serwer MCP czyta Profil z repo i na jego podstawie wybiera moduły instrukcji, które dostaje agent. Każdy [Tier](../konfiguracja/tiery-i-stacki.md) (`backend`, `web`, `mobile`) ma jeden stack albo nic. `language: pl` ustawia język odpowiedzi agenta. `paths:` mówi, gdzie leży kod każdego Tieru. Klucz `design-tokens` wskazuje paczkę tokenów, która w kodzie jest jedynym źródłem tokenów (zob. [Claude Design](../design/przeglad.md)). Po wywiadzie mogą pojawić się też klucze `routes-web` i `routes-mobile`. `kit-ai doctor` ostrzega, jeśli ścieżka nie istnieje w repo.

**Co to jest i czemu tak:** Profil to pełny zestaw wyborów projektu: język, klienci, stacki w Tierach i ścieżki. Jest jedyną konfiguracją projektu, bo tak zdecydowano w [decyzjach ADR](../koncepcja/decyzje-adr.md) (ADR 0007). Agent i człowiek czytają wtedy to samo.

**Dlaczego tak:** jeden plik opisuje wybory, więc agent i zespół pracują na tych samych założeniach, a stacku nie trzeba zgadywać.

**Czemu nie inaczej:** porty i komendy testów wpisane do Profilu wymieszałyby dane, które czyta kit, z faktami pisanymi prozą. Trafiają do [overlayu](../konfiguracja/overlay.md) w kroku 4.

**Więcej:** [Profil projektu](../konfiguracja/profil.md), [Tiery i stacki](../konfiguracja/tiery-i-stacki.md).

## 4. Overlay: `.ai/project.md`

**Co robisz:** poprawiasz sekcję `## Komendy` na prawdziwe komendy Lumen:

```markdown title=".ai/project.md"
# Overlay projektu

base: dev

## Komendy
- test-fast backend: `uv run pytest <ścieżki>`
- test-fast web: `pnpm --dir frontend/web test -- <ścieżki>`
```

**Co się dzieje:** agent czyta overlay przez `get_overlay` przed pierwszą edycją. Po pierwszym zapisie kit go nie nadpisuje.

**Co to jest i czemu tak:** overlay zawiera fakty tylko tego repo: porty, nazwy zadań i komendy testów.

**Dlaczego tak:** agent nie zgaduje, jak uruchomić testy. Czyta to z pliku, który leży w repo obok kodu.

**Czemu nie inaczej:** ścieżki wpisane w ogólnym przewodniku albo w pamięci agenta nie zmieniają się razem z repo. Overlay zmienia się razem z kodem, bo leży w tym samym repo.

**Więcej:** [Overlay](../konfiguracja/overlay.md), [Pierwsza konfiguracja](../start/pierwsza-konfiguracja.md).

## 5. Połączenie z designem: [`/kit-ai:design-link`](../design/komendy.md#design-link)

**Co robisz:** w T3 Code, w wątku z Claude, podajesz slugi design systemu i canvasu z Claude:

```text
/kit-ai:design-link lumen-design lumen-pages
```

**Co się dzieje:** komenda bierze slugi (z linku `claude.ai/…/artifact/<slug>` bierze sam slug), czyta canvas i pokazuje kartę ekranów. Klucz ekranu ma postać `<ekran>-<tier>`, np. `katalog-web`. Przy pierwszym zapisie pyta raz o `visual` (domyślnie `design`). Zapisuje dopiero po akceptacji, a zmiana w repo idzie PR-em. Komenda wymaga Claude z dostępem do artefaktów. Bez niego kończy się komunikatem o braku tego dostępu.

Po zapisie plik `.ai/design.json` wygląda mniej więcej tak (skrót):

```json title=".ai/design.json (skrót)"
{
  "visual": "design",
  "artifacts": {
    "system": "lumen-design",
    "canvas": { "pages": "lumen-pages" }
  },
  "screens": {
    "katalog-web": { "canvas": "pages", "board": "Main.dc.html", "view": null },
    "katalog-mobile": { "canvas": "pages", "board": "Mobile.dc.html", "view": null }
  }
}
```

**Co to jest i czemu tak:** `.ai/design.json` mówi repo, które artefakty Claude są źródłem designu i które plansze odpowiadają ekranom. `"visual": "design"` znaczy, że na etapie szukania marki wygląd wyznacza artefakt w Claude. Po zamrożeniu marki zmieniasz to pole na `code`, bo wtedy wygląd wyznacza kod. Szczegóły w sekcji [Claude Design](../design/przeglad.md).

**Dlaczego tak:** plik mówi, który artefakt jest źródłem wyglądu. Bez niego agent tego nie wie.

**Czemu nie inaczej:** kopiowanie kolorów i krojów pisma ręcznie do kodu. Różnica między designem a kodem wychodzi dopiero przy przeglądzie, po wielu zmianach.

**Więcej:** [Komendy Claude Design](../design/komendy.md#design-link), [Scenariusz](../design/scenariusz.md).

## 6. Pierwszy ADR w `docs/adr/`

**Co robisz:** zapisujesz pierwszą decyzję architektoniczną jako plik w `docs/adr/`, np. `docs/adr/0001-mobile-w-expo-tokeny-w-jednej-paczce.md`. Plik ma kontekst i uzasadnienie, jak ADR-y kita. Możesz też poprosić agenta: „zapisz ADR: mobile w Expo, tokeny w jednej paczce dla web i mobile”.

**Co się dzieje:** plik jest zwykłym dokumentem w repo. Komenda [`/kit-ai:teacher-architecture`](../komendy/nauka-subagenty-narzedzia.md) zagląda do `docs/adr/`, zanim podpowie opcje, bo decyzja mogła już zapaść.

**Dlaczego tak:** za pół roku nikt nie będzie pamiętał, czemu mobile jest w Expo, a tokeny leżą w jednej paczce. ADR mówi to wprost i ma stałe miejsce.

**Czemu nie inaczej:** komentarz w kodzie nie ma numeru ani stałego miejsca. Dokument poza repo szybko przestaje być zgodny z kodem.

**Więcej:** [Decyzje ADR w kicie](../koncepcja/decyzje-adr.md), czyli jak kit prowadzi własne ADR-y.

## 7. Co agent wie sam

**Co robisz:** nic. Od tej chwili piszesz zadania zwykłym językiem, np. „dodaj koszyk w web”, a agent sam dobiera zasady.

**Co się dzieje:** agent pobiera moduły instrukcji dla zadania przez `get_bundle` (np. [bundle](../konfiguracja/moduly-i-bundle.md) `frontend` dla web i mobile), czyta overlay przez `get_overlay` (ścieżki, komendy testów, baza `dev`) i odpowiada po polsku, bo tak jest w Profilu.

**Dlaczego tak:** zasady leżą w serwerze MCP i w repo, więc nie musisz powtarzać ich w każdym wątku.

**Czemu nie inaczej:** pisanie „pamiętaj o bazie dev i o języku polskim” w każdym zadaniu. Szybko to przestaje działać, a z kitem agent zna te zasady od startu.

**O co nie musisz pytać:** język odpowiedzi, bazę brancha (`dev`), komendy testów z overlayu i nazwy ścieżek. Pytasz o decyzje, których repo nie rozstrzyga.

**Więcej:** [MCP: narzędzia](../mcp/narzedzia.md), [Przepływ zmiany](../koncepcja/przeplyw-zmiany.md).

## Co zapamiętać

- Kit instaluje się w repo jednym poleceniem, a wybory projektu zbiera wywiadem w T3 Code.
- Profil opisuje wybory projektu, a overlay fakty tego repo. Oba leżą w repo.
- Design łączysz z repo przez `/kit-ai:design-link`. Dopóki marka nie jest zamrożona, wygląd wyznacza artefakt w Claude.
- Decyzje architektoniczne zapisujesz jako ADR w `docs/adr/`.
- Agent zna bundle, overlay, język i bazę `dev`. O te rzeczy nie musisz go pytać.
