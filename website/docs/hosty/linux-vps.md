# Linux (serwer VPS)

Na VPS agent pracuje w **trybie lekkim**. Mały serwer (np. 1 vCPU, 4,5 GB RAM, bez swapu, LXC) nie zniesie `docker compose up`, dev serwera ani e2e obok działającej usługi. Reguły wynikają z profilu hosta, a twardą blokadę zapewnia server guard.

## Instalacja

Te same komendy co na Windows, w `bash`:

```bash title="bash"
uv tool install git+https://github.com/radthenone/ai-instruction-kit-mcp
cd ~/projects/moja-appka
kit-ai install
```

Wymagania są takie same: `uv`, `git`, `bash`, `node`, `python3`.

## Aktualizacja lokalnego klonu

Start serwera MCP z klonu niczego nie instaluje ani nie buduje, a `kit-ai reload` na VPS pomija zależności. Instalacje wykonuje właściciel, w zwykłym terminalu: server guard blokuje agentom `uv sync` i `uv tool install`.

`kit-ai` musi pochodzić **z tego klonu**, a nie z `uv tool install git+https://…` jak w sekcji [Instalacja](#instalacja). Wersja z gita nie widzi klonu i jej `reload` przepisze konfigurację MCP na `uvx --from git+https://…`, które pobiera pakiet z sieci.

Krok właściciela, tylko w świeżym klonie i po zmianie zależności (`pyproject.toml` albo `uv.lock`). Najpierw zamknij sesje klientów AI:

```bash title="bash (VPS, właściciel)"
git -C <klon> pull
uv sync --project <klon> --frozen --no-dev --inexact --no-install-project
uv tool install --force --editable <klon>
```

Każda aktualizacja:

```bash title="bash (VPS)"
git -C <klon> pull
kit-ai reload                   # w każdym projekcie
```

Potem zrestartuj klienta. `--no-install-project` pomija budowanie pakietu kita w `.venv` klonu; `uv tool install --editable` buduje narzędzie w osobnym środowisku, dlatego to krok właściciela. Bez zależności serwer kończy pracę z tą komendą na stderr.

## Profil hosta

VPS wykrywany jest automatycznie: Linux, bez CI, bez WSL, z małymi zasobami. Sprawdź `kit-ai host`, który wypisze `vps` albo `local`.

Gdy heurystyka się pomyli, wymuś profil **na tej maszynie**:

Na VPS, którego heurystyka nie rozpoznała:

```bash title="~/.profile albo ~/.bashrc (VPS)"
export KIT_HOST_PROFILE=vps
```

Na PC, który heurystyka uznała za VPS:

```bash title="~/.profile albo ~/.bashrc (PC)"
export KIT_HOST_PROFILE=local
```

Ustaw tylko jedną z tych wartości. Druga linia nadpisałaby pierwszą.

Nie wpisuj tego do repo. Profil w repo jest wspólny dla wszystkich maszyn.

## Co się zmienia na VPS

- `get_bundle` dokleja `infra:vps-lightweight` do każdego bundla.
- Server guard jest aktywny. Zob. [Server guard](server-guard.md).
- Reload zapisuje `env.UV_NO_SYNC="1"` do `.claude/settings.local.json`, ale tylko na hoście VPS. Komendy `uv run` bez `--no-sync` wtedy przechodzą tylko w tym trybie.
- OpenCode nie ma pliku env per maszyna. Zmienną `UV_NO_SYNC=1` ustaw w powłoce serwera, np. w `~/.profile`.

## Co wolno, a czego nie

| Wolno | Nie wolno |
|---|---|
| edycja, git, lint, typecheck | `docker`, `podman` |
| testy jednostkowe | instalacja paczek: `uv sync`, `npm install`, `pip install` |
| `tsc --noEmit`, `turbo run lint` | buildy: `next build`, `vite build` |
| `uv lock --no-build`, `npm install --package-lock-only --ignore-scripts` | `npx` i `uvx` pobierające z sieci |
| | e2e: `playwright`, `cypress`, `maestro` |

Pełna weryfikacja (kontenery, migracje, integracje, e2e, build) należy do CI. Na VPS przechodzą szybkie bramki: lint, typecheck i testy jednostkowe.

## Sprawdzenie w chmurze: `kit-ai cloud run`

Czego VPS nie uruchomi (kontenery, buildy, testy wymagające instalacji), sprawdzisz w sesji chmury Claude. Komenda czeka na wynik, wypisuje go i kończy się kodem wyjścia:

```bash title="bash (VPS)"
git push
kit-ai cloud run -- "uv run python -m unittest tests.test_api" "docker run --rm hello-world"
kit-ai cloud run --ref <commit> --timeout 45 -- "npm ci && npm run build"
```

Z [`cloud_check: true`](server-guard.md#podpowiedz-cloud_check) w Profilu server guard sam podaje tę komendę w odmowie.

Każde polecenie podaj w osobnym cudzysłowie. Startują po kolei, także po nieudanym poprzednim.

| Kod | Znaczenie |
|---|---|
| 0 | wszystkie polecenia przeszły |
| 1 | któreś nie przeszło albo wynik jest niewiarygodny (np. inny commit) |
| 2 | przekroczony czas (`--timeout` w minutach, domyślnie 30); komenda podaje adres sesji |
| 3 | nie dało się wystartować, np. commita nie ma na `origin` albo polecenie jest puste |
| 130 | przerwane przez Ctrl+C; sesja w chmurze działa dalej, komenda podaje jej adres |

- **Wymagania:** `claude` zalogowany na konto claude.ai z dostępem do sesji w chmurze, GitHub podłączony do repo z prawem push, Linux, macOS albo Windows 10 1809 lub nowszy (także bez WSL). Na Windows `claude` musi być natywnym `claude.exe`; wrapper `claude.cmd` z npm nie wystarczy.
- **Commit:** sprawdzany jest commit z `origin` (domyślnie `HEAD`). Niezacommitowane zmiany nie trafiają do chmury.
- **Koszt:** sesja zużywa limit planu użytkownika. Samo czekanie nie zużywa tokenów.
- **Widoczność:** wynik (treść poleceń i ostatnie 100 linii każdego z nich) leży na gałęzi `claude/kit-cloud/<id>` do czasu odczytu, potem komenda ją usuwa. W publicznym repo każdy może go w tym czasie przeczytać, więc nie wpisuj sekretów w polecenia i ich nie wypisuj. Po przekroczonym czasie gałąź może pojawić się później; komenda podaje polecenie, którym ją usuniesz.

## Worktree na VPS

Worktree tworzysz tak samo: `node .ai/worktree.mjs add …`. Pole `setup:` przechodzi przez server guard, więc niebezpieczne komendy są pomijane. Zob. [Managed Worktree](../koncepcja/managed-worktree.md).

## Zalecenia dla hosta

Guard tekstowy nie złapie wszystkiego. Agent może napisać własny skrypt i go uruchomić. Dlatego po stronie hosta:

- wyłącz plugin Playwright MCP na serwerze. Guard blokuje narzędzia, ale proces MCP i tak startuje,
- użytkownik agenta nie należy do grupy `docker` i nie ma sudo bez hasła,
- ustaw limit pamięci na sesję agenta, jeśli host na to pozwala.

## Issue-run na VPS

Kroki odrzucone przez guard idą jako „tylko CI” albo, gdy issue ma sekcję `## Sprawdzenie w chmurze`, do [chmury](../komendy/issue-run.md#sprawdzenie-w-chmurze). Brak checków CI oznacza brak merge. Zob. [Praca nocna i headless](../komendy/praca-nocna-i-headless.md).
