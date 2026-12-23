# VPS — lekki tryb agenta

Ten moduł dokleja się automatycznie do każdego bundle'a, gdy host wygląda na
słaby VPS (heurystyka zasobów + wirtualizacja, bez nazw hostów) albo gdy
`KIT_HOST_PROFILE=vps`. Na mocnej maszynie dewelopera i w CI moduł się nie pojawia.

## Wykrywanie

- Nadpisanie: `KIT_HOST_PROFILE=vps|local` (alias `GUIDES_HOST_PROFILE`). Puste /
  nierozpoznane = heurystyka.
- Heurystyka VPS: Linux, brak CI, brak WSL, małe zasoby (CPU ≤ 2, RAM ≤ 8 GB,
  brak swapu) i sygnał serwerowy (wirtualizacja przez `systemd-detect-virt`
  albo brak desktopu: brak `DISPLAY` / `WAYLAND_DISPLAY` / `XDG_CURRENT_DESKTOP`).
- Bez hardkodowanych hostname'ów. CI (`CI=true`, GitHub Actions, GitLab CI, …)
  zawsze dostaje profil `local` — pełna weryfikacja należy do CI.
- Jedno źródło dla agentów: `kit-ai host` wypisuje `vps` / `local` z tej samej
  heurystyki i tego samego nadpisania (`detect_host_profile()`). Nie wnioskuj
  profilu z treści bundle'a — nagłówek CTX nocy składa `kit-ai night-ctx`.

## Zakazane na VPS (kategorie, bez względu na stack)

- Kontenery: `docker compose up/build/run`, `docker build`, `docker run` z buildem.
- Dev serwery: `next dev`, `runserver`, `vite dev`, `ng serve` i odpowiedniki.
- Buildy produkcyjne frontu / backendu oraz testy e2e.
- Operacje na demonie i cudzych kontenerach: restart `dockerd`, `docker system prune`,
  stop / restart kontenerów spoza bieżącego projektu.

## Dozwolone na VPS

- Lint, typecheck, format-check.
- Testy unit / in-memory bez zewnętrznych usług (bez bazy, brokera, S3, sieci).
- Czytanie logów i plików, `git`, edycja kodu.

## Pełna weryfikacja w CI

Ciężkie rzeczy zostaw dla CI: push → checki PR (kontenery testowe, migracje,
integracje, e2e, build produkcyjny). Lokalnie na VPS nie próbuj odtwarzać CI.

## Overlay projektu (`.ai/project.md`)

Kit nie wie, które taski Twojego repo są lekkie. Dopisz to w overlay, np.:

```markdown
## VPS — podział tasków

- Lekkie (wolno na VPS): `task lint`, `task typecheck`, `task test:unit`.
- Ciężkie (tylko CI): `task test:e2e`, `task build`, `docker compose up`.
```

Podział edytujesz przez `@KIT_CMD_PREFIX@kit-project-edit` (jedna zmiana na wywołanie),
np. `@KIT_CMD_PREFIX@kit-project-edit "w VPS lekkie to…"`. Overlay ma pierwszeństwo przed bundlem.

## Twardy guard: server-guard

Tekst powyżej to domyślne zachowanie agenta. Twardą blokadę egzekwuje
**server-guard** (`templates/shared/guards/server-guard.mjs`, szczegóły: dokumentacja kita
„Server guard" i ADR 0009): na VPS odrzuca kontenery, instalację paczek
w każdym ekosystemie (uv, pip, npm/bun/pnpm/yarn, cargo, go, apt, corepack),
pobieranie przez launchery (`npx`, `bunx`, `pnpm dlx`, `yarn dlx`, `uvx`),
buildy produkcyjne (także `nuxt`, `astro`, `tsup`, `webpack`, `cargo build`),
przeglądarki/e2e i `pytest -xdist` — także schowane w tasku,
skrypcie `package.json`, `turbo run` albo za `sudo`. Wprowadzony po incydencie
z 2026-10-15 (restart serwera po `uv run` bez `--no-sync`), kiedy okazało się,
że sama reguła tekstowa nie wystarcza dla subagentów.

Zakres jest per host: na Windows (Git Bash, PowerShell), macOS, WSL, Codespaces
i w CI guard przepuszcza wszystko, a blokuje tylko na małym VPS / kontenerze
serwerowym. Nic nie ustawia się per projekt — ten sam commit działa w kicie
i w projektach aplikacyjnych na PC i na VPS. Gdy heurystyka się myli, wymuszasz
profil per maszyna (`KIT_HOST_PROFILE=vps|local` w `~/.profile` / `~/.bashrc`;
Windows: `setx KIT_HOST_PROFILE local`), a nie `server.guard: off` w commitowanym
Profilu. Nową wersję guarda wdrażasz w projekcie przez aktualizację klona kita →
`kit-ai reload` → commit podmienionych plików hooków.

## Issue-run na VPS (dotyczy @KIT_CMD_PREFIX@issue-run)

- Nagłówek CTX składa `kit-ai night-ctx` (BASE, `Host:` z `kit-ai host`, bramki szybkie,
  język, linia-znacznik generatora). Nie ustalasz `Host` z bundle'a.
- Stan nocy trzyma `state.json` w katalogu CTX. Zapisują go tylko komendy kita
  (`kit-ai run start|next|set|limit|brief|tick|watchdog`, `kit-ai gates --ctx`), nie edytujesz go ręcznie.
  `halt: …` zgłaszają `tick` (sufit nocy, wyczerpane pauzy), `limit` (wyczerpane pauzy) i `watchdog`
  (orkiestrator nie wstaje); `koniec` z `tick` znaczy, że noc już się skończyła.
- CTX (`context.md`, `state.json`) i logi pracy w tle w `~/.cache/issue-run-<repo>-<data>/`, nigdy
  w `/tmp` (restart kontenera kasuje `/tmp`). Commit po każdym zielonym kroku —
  restart nie gubi pracy.
- Bramki z kroków CI: krok odrzucony przez guard = tylko CI — w nagłówku CTX oznaczasz
  go „tylko CI”, lokalnie idzie reszta. `uv run` zawsze z `--no-sync`.
- brak CI = brak merge: PR zostaje otwarty, ticket dostaje needs-human
  „brak CI na <BASE>”, w raporcie przypadek A.
- Nowe e2e: test piszesz, ale oznaczasz „nieuruchomione lokalnie (VPS), weryfikuje CI”.

## Powiązane

- `arch:ci-cd` — gdzie ląduje pełna weryfikacja
- `arch:docker-structure` — czego nie ruszać na VPS
- `arch:testing` — co znaczy unit vs integracja vs e2e
