# Profil projektu

Profil to **jedyna konfiguracja** kita. Leży w repo aplikacji jako `.ai/project.profile.yaml`, jest commitowany i wspólny dla wszystkich maszyn. Kit nie dostarcza gotowych profili.

## Przykład

```yaml title=".ai/project.profile.yaml"
name: moja-appka
language: pl
clients: claude,codex

backend: django          # none | django | django-html | fastapi | flask
web: react               # none | react | react@legacy | angular | angular@rxjs | expo
mobile: none             # none | expo | react-native

codegen: orval           # orval | none | graphql (bez pary backend + klient: zawsze none)

paths:
  backend: backend/
  web: frontend/web/

capabilities:
  - auth
  - payments

decisions:
  database: postgres
  auth: jwt

integrations:
  - coderabbit
```

## Klucze

| Klucz | Wartości | Znaczenie |
|---|---|---|
| `name` | tekst | nazwa produktu, widoczna w Brief |
| `language` | `pl` \| `en` | język prozy. Tytuły issue, PR i branchy zawsze po angielsku |
| `clients` | lista albo `all` | klienci, dla których bootstrap zapisuje pliki |
| `commands` | lista grup lub nazw albo `all` (domyślnie) | instalowane komendy i skille kita, zob. [niżej](#wybor-komend-i-skilli) |
| `backend`, `web`, `mobile` | stack albo `none` | stack per Tier. Zob. [Tiery i stacki](tiery-i-stacki.md) |
| `codegen` | `orval` \| `none` \| `graphql` | generowanie klienta API. Zob. [Język i codegen](jezyk-i-codegen.md) |
| `paths` | mapa klucz → ścieżka | katalogi projektu, zob. niżej |
| `capabilities` | lista | funkcje produktu: `auth`, `files`, `payments` |
| `decisions` | mapa | technologie w slotach, np. `database: postgres`. Zob. [Sloty i decyzje](sloty-i-decyzje.md) |
| `patterns` | lista | wzorce, np. `capability-provider`, `webhooks` |
| `domains` | lista | dziedzina produktu. Dziś tylko `gamedev` (gry): włącza moduł `domain:gamedev` i linię w Brief, zob. [niżej](#gra) |
| `include` | lista ID modułów | dodatkowe moduły po ID, routing po tagach |
| `integrations` | lista | zewnętrzne narzędzia, zob. niżej |
| `targets`, `agents` | bloki | modele agentów. Zob. [Modele agentów](modele-agentow.md) |
| `worktree` | blok | synchronizacja worktree. Zob. [Managed Worktree](../koncepcja/managed-worktree.md) |
| `server` | blok | konfiguracja server guarda. Zob. [Server guard](../hosty/server-guard.md) |
| `cloud_check` | `true` \| `false` (domyślnie) | odmowa server guarda podaje, jak uruchomić to samo w chmurze, a `issue-run` na VPS uruchamia przed merge polecenia z sekcji issue `## Sprawdzenie w chmurze`. Zob. [Podpowiedź `cloud_check`](../hosty/server-guard.md#podpowiedz-cloud_check) i [`issue-run`](../komendy/issue-run.md#sprawdzenie-w-chmurze) |
| `merge` | blok | ścieżki chronione (`protected`, lista globów) i tryb (`protected_mode`: `review` \| `human`) dla `kit-ai gates` i `issue-run`, zob. niżej |
| `parallel` | liczba ≥ 1 | włącza fale równoległe w `issue-run` i ogranicza liczbę sesji naraz; brak = tickety po kolei. Zob. [`issue-run`](../komendy/issue-run.md#fale-rownolegle) |
| `gates` | lista `{paths, run, host?}` | bramki po ścieżkach przed pushem (`kit-ai gates --run`), zob. niżej |

## Gra

```yaml title=".ai/project.profile.yaml"
domains: [gamedev]
backend: none
web: none
mobile: none
codegen: none
commands: [git, config, tasks]
```

`domains: [gamedev]` włącza moduł `domain:gamedev`: struktura kodu gry, przewodnik stylu, źródła modeli 3D z licencjami i sprawdzanie wyglądu. Modułu nie ma w Bundle'ach `backend`, `frontend` i `architecture`. Agent czyta go na żądanie przez `get_module("domain:gamedev")`, a w Brief jest o tym jedna linia. Profil bez tej domeny nie ma ani modułu, ani linii.

`/kit-ai:kit-project-begin` pyta o to najpierw („Czy to gra?”). Po „tak” proponuje Tiery i `codegen` równe `none` oraz lekki zestaw komend; o grupę `autonomous` pyta osobno. Do Profilu trafiają jawne wartości, jak wyżej. Później zmienisz je przez `/kit-ai:kit-project-edit`.

Moduł podaje serwer MCP kita, więc działa lokalnie i w T3 Code. Wątki w chmurze Claude nie uruchamiają tego serwera.

Domena `gamedev` włącza też pięć skilli z `manifest.yaml` (`domain_skills`): `scripting-blender-scenes`, `gd-economy-balance`, `web-game-playtest`, `isometric-ops` i `gltf-models` (dołączane automatycznie również przy zawężonym `commands:`, jak w przykładzie wyżej; projekty bez `gamedev` nie dostają żadnego z nich, a ich nazwy trafiają do `.gitignore` tylko przy `gamedev`). Każdy z pięciu skilli ma w `SKILL.md` (i komendzie OpenCode) trwały znacznik pochodzenia kita: katalog ze znacznikiem jest aktualizowany bez kasowania dodatkowych plików użytkownika (zmienione lokalnie pliki kita są nadpisywane z ostrzeżeniem `UWAGA: nadpisuję zmieniony plik <ścieżka>`), a po usunięciu domeny albo `kit-ai remove` znikają tylko jego niezmienione pliki (zgodne ze stampem albo renderem). Istniejący katalog lub komenda OpenCode bez znacznika nie są nadpisywane ani usuwane — kit zgłasza kolizję i zachowuje dotychczasowe wpisy stampu. W OpenCode skille trafiają jako pojedyncze pliki komend, więc zasoby obok `SKILL.md` przepadają — instalator wypisuje wtedy ostrzeżenie z pełną listą pominiętych plików.

### Ścieżka do Blendera (`BLENDER_PATH`) i narzędzia w Profilu (`tools:`)

Skille `scripting-blender-scenes` i `isometric-ops` szukają Blendera wyłącznie w kolejności:
zmienna środowiskowa `BLENDER_PATH` → `blender` w `PATH` — bez przeszukiwania dysku. Jeśli
`BLENDER_PATH` wskazuje nieistniejący plik (np. po aktualizacji Blendera), agent zgłasza to
wprost zamiast cicho brać inną wersję. Ścieżka różni się między komputerami, więc nie trafia do
Profilu ani innego pliku w repo; kit nie instaluje Blendera i nie ustawia zmiennej.

Ścieżkę ze spacjami zapisuj i wywołuj w cudzysłowie (np. `"$BLENDER_PATH" -b ...`, PowerShell:
`& "$env:BLENDER_PATH" -b ...`, cmd: `"%BLENDER_PATH%" -b ...`):

```bat title="Windows (cmd / PowerShell — nowe powłoki)"
setx BLENDER_PATH "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
```

```bash title="Linux / macOS (~/.bashrc, ~/.zshrc albo ~/.profile)"
export BLENDER_PATH="/opt/blender/blender"
# macOS:
export BLENDER_PATH="/Applications/Blender.app/Contents/MacOS/Blender"
```

W środowisku chmurowym na Linuxie (np. w chmurze Claude) ta sama kolejność działa bez zmian,
ale Blender nie musi tam być preinstalowany — trzeba go doinstalować w konfiguracji środowiska
(szczegóły w dokumentacji dostawcy). Na hoście `vps` kit nadal niczego nie instaluje.

Analogiczne zmienne działają dla Godota (`GODOT_PATH` → `godot` / `godot4` w `PATH`) i Unity
(`UNITY_PATH` → `unity` w `PATH`). Miejsce uruchamiania narzędzi w `issue-run` deklaruje osobny
klucz `tools:` (nie `integrations:`; `kit-ai install --from` go nie kopiuje):

```yaml title=".ai/project.profile.yaml"
tools:
  blender: { run: ask }   # ask | local | cloud
  godot: { run: local }
  unity: { run: cloud }
```

- Silnik lub edytor wybrany w `game.engine` / `game.editors` bez wpisu w `tools:` działa jak `ask`.
- `kit-ai reload` sprawdza lokalną obecność i wersję zadeklarowanych narzędzi (najwyżej ostrzega;
  niczego nie instaluje). Nieznana nazwa albo wartość `run:` daje ostrzeżenie.
- W `issue-run` kolejność wyboru to: flaga `--cloud` / `--local` (nadpisuje wszystko) → `run:` z Profilu →
  `--ask-tools local|cloud` (tylko dla narzędzi z `tools_ask`, bez zmiany Profilu) → jedno pytanie
  przed pierwszym ticketem (gdy któreś issue wymaga narzędzia). Bez obecnego użytkownika (brak TTY)
  start wybiera `local`, a gdy programu brak — `cloud` (dla ticketów `--local-env`: `local` bez
  sondowania hosta orkiestratora). Wybór trafia do `state.json` i do briefu każdej sesji ticketu
  (także po wznowieniu). Przy pracy w chmurze pliki muszą być wypchnięte na GitHub.

- `tools:` deklaruje *gdzie* uruchamiać program (`ask | local | cloud`). Wybór *czego* używa projekt
  (wymiar, silnik, edytory, biblioteki assetów, generatory — w tym audio i animacja) trafia do
  osobnej sekcji `game:` (`kit-ai install --from` jej nie kopiuje):

```yaml title=".ai/project.profile.yaml"
game:
  dimension: 3d          # 2d | 2.5d | 3d
  engine: godot          # godot | unity | web
  editors: [blender]
  assets: [kenney, freesound, mixamo]
  generators: [sculta]
```

Dostępne identyfikatory pochodzą z `catalog/gamedev-providers.yaml` (nowy dostawca = jeden wpis bez
zmian w Pythonie, zob. [Katalog dostawców gamedev](../autorzy/katalog-gamedev.md)). Nieznane id,
nieznany wymiar albo dostawca płatny bez `free_alternative` dają ostrzeżenie w `kit-ai doctor`
i w katalogu pytań.

## Wybór komend i skilli

```yaml title=".ai/project.profile.yaml"
commands: [git, config, tasks]
```

Bez klucza albo z wartością `all` kit instaluje wszystkie komendy i skille. Lista zawęża je u każdego klienta. Wpis to nazwa grupy albo pojedynczej komendy lub skilla (np. `kit-retro`).

| Grupa | Komendy |
|---|---|
| `git` | `git-start`, `git-check`, `git-commit`, `git-end`, `cleanup` |
| `config` | `kit-project-begin`, `kit-project-edit`, `kit-check` |
| `tasks` | `create-task`, `review-bugbot` |
| `autonomous` | `create-prompt`, `issue-run`, `issue-run-ticket`, `review-edge`, `review-security` |

- Przy instalacji wybór podajesz flagą: `kit-ai install --commands git,config,tasks`. Później zmieniasz listę w Profilu i uruchamiasz `kit-ai reload` (`--dry-run` pokaże zmiany).
- Reload usuwa odznaczone pliki kita. Twoje agenty i skille zostają, tak samo jak plik kita, który ręcznie zmieniłeś. Dotyczy to też Twojego pliku o nazwie odznaczonej komendy, również w katalogu klienta wyłączonego w `clients:`. Bez stampu `.ai/.kit-bootstrap.json` (np. w świeżym klonie) reload usuwa tylko pliki identyczne z bieżącą wersją kita, a kopie ze starszej wersji zostawia z komunikatem „treść inna niż kopia kita”.
- Reload usuwa z bloku `agents:` agentów, których nie instaluje. Po ponownym wybraniu dostają domyślny model z szablonu.
- Wybrana komenda może wymagać Tieru albo klienta (np. `review-backend` ustawionego `backend:`, `headless` dwóch klientów). Gdy ich brakuje, kit ją pomija i wypisuje ostrzeżenie z powodem.
- `issue-run` wymaga `issue-run-ticket`, `review-bugbot` i `review-edge`, więc do `autonomous` dodaj `tasks`. `night-run`, `wave-run` i `create-prompt` wymagają `issue-run`, a `design-audit` wymaga `design-files`. Nieznana nazwa i niepełny zestaw kończą się błędem przed zapisem plików.
- Bez `kit-project-edit` doctor nie podaje tej komendy, tylko prosi o ręczną poprawkę i `kit-ai reload`.
- Guardów nie wybierasz, są instalowane zawsze.

## Ścieżki projektu

```yaml title=".ai/project.profile.yaml"
paths:
  backend: backend/
  web: frontend/web/
  design-tokens: frontend/packages/tokens/
```

| Klucz | Co wskazuje | Bez wpisu |
|---|---|---|
| `backend`, `web`, `mobile` | katalog kodu Tieru | `backend/`, `frontend/web/`, `frontend/mobile/` |
| `design-tokens` | paczka tokenów, źródło design systemu | brak |
| `design-guide` | przewodnik stylu wskazany w sekcji „Wygląd (UI)” `AGENTS.md`; sekcja jest tylko przy `.ai/design.json` | `docs/design/style.md` |
| `routes-web`, `routes-mobile` | katalog plików route'ów | brak |
| `api-generated` | wygenerowany klient API | `src/api/generated/` pod `web` |
| `ui` | komponenty biblioteki UI | `src/components/ui/` pod `web` |

- Ścieżki liczysz od korzenia repo. Czytają je reguły `BUGBOT.md`, sekcja „Wygląd (UI)” `AGENTS.md`, doctor, brief i `get_bundle`. Po zmianie uruchom `kit-ai reload`.
- Możesz dodać własne klucze. Doctor sprawdza każdą ścieżkę i ostrzega, gdy nie istnieje.
- Błędny typ albo pusta wartość zatrzymuje renderowanie `BUGBOT.md` i `AGENTS.md`, a doctor zgłasza `invalid-paths-config`.
- Starsze projekty trzymały ścieżki w sekcji `## Ścieżki` overlayu. `kit-ai reload` przenosi je raz do `paths:` i wypisuje przeniesione klucze. Klucz z inną wartością w Profilu zostaje w overlayu do ręcznej decyzji, a doctor zgłasza `deprecated-overlay-paths`.

## Ścieżki chronione i bramki

```yaml title=".ai/project.profile.yaml"
merge:
  protected:
    - "backend/src/apps/accounts/**"
    - "backend/src/core/services/allauth/**"
    - "**/migrations/**"
  protected_mode: review
gates:
  - paths: ["backend/**/*.py"]
    run: "task lints:backend:ruff:check && task lints:backend:typecheck"
  - paths: ["backend/**"]
    run: "task backend:run && curl -fsS http://127.0.0.1:8020/health/"
    host: local                  # opcjonalnie: local | vps
```

- `merge.protected` zastępuje listę domyślną w całości. Bez bloku obowiązuje: `**/auth/**`, `**/acl/**`, `**/permissions/**`, `**/payments/**`, `**/stripe/**`, `**/migrations/**`, `.github/workflows/**`, `.env*`. Ścieżki jednego repo (np. `templates/shared/guards/**` w repo kita) wpisujesz do jego Profilu. Zmiana samego Profilu jest chroniona zawsze, także przy `protected: []`. Globy liczysz od korzenia repo, z `/`, bez `./`, `\` i `{}` (takie odrzuca walidacja, bo nigdy nie pasują).
- `merge.protected_mode: review` (domyślnie): PR z plikami chronionymi dostaje dodatkowe `review-security` na tierze `ultra` (bez wpisu: `heavy`) i Spec bez `niespełnione`, potem merge idzie sam. `human`: PR czeka na człowieka z `ready-for-human`. W obu trybach raport nocy wymienia PR-y z plikami chronionymi.
- `gates`: komenda `run` startuje, gdy zmieniony plik pasuje do któregoś globu z `paths`. Pusty `gates:` daje bramki wyprowadzone z `## Komendy` overlayu i kroków CI, z ostrzeżeniem. Na hoście z `rtk` w PATH `kit-ai gates --run` skraca wyjście: zielona bramka pokazuje ostatnie 5 linii, czerwona wszystko poza testami, które przeszły, i ścieżkę pełnego logu. Komenda i kod wyjścia się nie zmieniają; bez `rtk` wyjście idzie w całości.
- `gates[].host` (`local` albo `vps`, opcjonalnie): bramka działa tylko na tym hoście (`kit-ai host`), na innym `kit-ai gates` wypisuje ją jako pominiętą z powodem. Zob. [Bramka tylko na jednym hoście](../komendy/issue-run.md#bramka-tylko-na-jednym-hoscie).
- Błędny typ, pusty glob, nieznany tryb, host albo pole: ostrzeżenie doctora `invalid-gates-config` po `kit-ai reload` i błąd `kit-ai gates`, oba z nazwą klucza.

`targets` może mieć w tierze listę wpisów, czyli łańcuch zapasowy. Pierwszy wpis jest domyślny:

```yaml title=".ai/project.profile.yaml"
targets:
  opencode:
    standard:
      - providerInstanceId: opencode
        model: nvidia/moonshotai/kimi-k3.1-pro
      - providerInstanceId: opencode
        model: nvidia/qwen/qwen4-35b-a3b
```

Szczegóły i składnię wpisów opisuje [Modele agentów](modele-agentow.md).

## Integracje

Lista zewnętrznych narzędzi. Pusta lista oznacza brak integracji. Nieznana nazwa daje ostrzeżenie i jest pomijana.

- `orca`: renderuje `orca.yaml`. Reload usuwa plik, gdy Profil go już nie wymienia.
- `coderabbit`: renderuje `.coderabbit.yaml`, z językiem z `language:`, i kartę `.ai/integration-coderabbit.md` (wątki review bota, bramka merge). Bez tej integracji procedury kita nie wspominają CodeRabbit.
- `t3code`: nie tworzy pliku. Włącza kartę transportu T3 Code dla `/kit-ai:issue-run`.

## Zmiana Profilu

1. Edytuj `.ai/project.profile.yaml`, albo zrób to przez `/kit-ai:kit-project-edit "…"`, które pokazuje podgląd.
2. Uruchom `kit-ai reload` (albo MCP `reload_workspace(dry_run=False)`).
3. Zrestartuj klienta.

Reload nie rusza `.ai/project.md`.

!!! warning "Stare klucze"
    Klucze `stacks:` i `patterns:` nadal są czytane. Stare `models:` i `t3.targets` przerywają reload z komunikatem o migracji. Przenieś je do bloku `targets:`.

## Błędy składni

Profil z błędem YAML: reload ostrzega i nie zmienia plików integracji ani karty T3. Zdublowany klucz `integrations:` albo nieprawidłowa data zostawiają kartę T3 bez zmian. Bez PyYAML reload nie sprawdzi składni, więc karta T3 też zostaje bez zmian, a pojawia się ostrzeżenie.
