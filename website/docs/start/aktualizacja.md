# Aktualizacja kita

Aktualizacja to nowa wersja narzędzia i jedno wywołanie `/kit-ai:kit-check` w projekcie:

```bash title="Git Bash · bash"
uv tool upgrade guides-mcp      # nowa wersja kita (dla lokalnego klonu: git -C <klon> pull)
```

```text
/kit-ai:kit-check               # status, reload, doctor, jednoznaczne poprawki i PR chore: sync kit files
```

W istniejącym projekcie **za pierwszym razem** (gdy komendy `kit-check` jeszcze nie ma) wykonaj najpierw `kit-ai reload`, zrestartuj klienta, dowieź zmiany przez osobny branch, PR i merge, wróć na gałąź bazową (`git pull --ff-only`) i dopiero uruchom `/kit-ai:kit-check`.

Komenda `kit-check` działa na gałęzi bazowej z **czystego worktree** i bez pytań o akceptację podglądu (wyjątek od trybu C `kit-project-edit` dotyczy wyłącznie jej): sprawdza, czy lokalny klon kita nie jest za `origin` (samego klonu nie aktualizuje), uruchamia `kit-ai status`, `kit-ai reload` i `kit-ai doctor --json`, naprawia jednoznaczne zgłoszenia oraz sekcję „ręcznie” i otwiera osobny PR `chore: sync kit files` po review i bramkach (bez automatycznego merge — merge wykonuje człowiek po zielonym CI). Niejednoznaczne zgłoszenia trafiają do issue w projekcie (obszary bezpieczeństwa i danych zawsze jako `ready-for-human`). Przy brudnym drzewie roboczym albo lokalnych commitach na bazie zatrzymuje się (przy brudnym drzewie wypisuje listę plików) — odłóż zmiany albo przenieś je na osobny branch (przy commitach na bazie użytkownik uruchamia `git switch -c <nowy-branch>`, potem `git branch -f <BASE> origin/<BASE>`, bo po squash merge `git pull --ff-only` się nie uda), przejdź przez PR i merge, wróć na gałąź bazową i wykonaj `git pull --ff-only`.

Ręcznie w terminalu (bez agenta): `kit-ai reload`, a potem `kit-ai status` i `kit-ai doctor`.

Inny ref, np. `dev`: `uv tool install --force git+https://github.com/radthenone/ai-instruction-kit-mcp@dev`, a potem `/kit-ai:kit-check` albo `kit-ai reload`.

## Wersje i tagi

Wydania są tagowane `vX.Y.Z` (np. `v0.1.0`), a lista zmian trafia do
`CHANGELOG.md` w repozytorium. Jedyne źródło wersji pakietu to `version`
w `pyproject.toml` — tag wydania musi się z nią zgadzać (workflow
`release.yml` to sprawdza, buduje koło i tworzy GitHub Release; publikacji
na PyPI nie ma).

Aby przypiąć konkretną wersję albo przejść na nowsze wydanie:

```bash title="Git Bash · bash"
uv tool install --force git+https://github.com/radthenone/ai-instruction-kit-mcp@v0.1.0
kit-ai reload
```

Bez dopisku `@<ref>` instalowana jest gałąź domyślna (`master`), z `@dev` —
najnowsze, jeszcze niewydane zmiany. `uv tool upgrade guides-mcp` działa dla
instalacji wykonanej z gita.

## Kiedy aktualizować

Narzędzie MCP `check_kit_status` porównuje commit kita zapisany przy bootstrapie (`.ai/.kit-bootstrap.json`) z aktualnym. Mówi, co się zmieniło, które pliki bootstrap wciągnie sam, a które trzeba przenieść ręcznie.

## Co `reload` nadpisuje

| Co | Przy `kit-ai reload` |
|---|---|
| agenci, komendy, skille, hooki klientów | **zawsze nadpisane** świeżą kopią. Traktuj jak wygenerowany kod |
| konfiguracje MCP (`.mcp.json`, `.codex/config.toml`, …) | scalane: podmieniany jest tylko wpis kita, Twoje serwery zostają. Wyjątek: pliku, którego nie da się sparsować (np. JSON z komentarzami w `.mcp.json`), kit nie scala. Oryginał trafia do `<plik>.bak`, a aktywny plik dostaje szablon kita, więc Twoje serwery przenieś z `.bak` ręcznie |
| `BUGBOT.md` | renderowany z szablonu. Blok `<!-- project:rules -->` przechodzi bez zmian |
| `AGENTS.md` | renderowany z szablonu. Blok `<!-- project:agents -->` przechodzi bez zmian |
| `.ai/project.md` | kopiowany **tylko gdy go brak**. Zmiany kita w tym pliku przenosisz ręcznie |
| `modules/*.md` (treść instrukcji) | **nie są kopiowane**. MCP czyta je z klona kita przy każdym `get_bundle` |

## Gdy masz pracę w toku

Bootstrap nadpisuje `.claude/{agents,commands,hooks}/`, `.codex/` i pliki MCP. Jeśli edytowałeś je ręcznie, najpierw sprawdź `git diff`.

Plan bez zapisu (dry run) z poziomu agenta:

```text
reload_workspace()                  # dry run: lista plików nowych, nadpisanych, usuniętych
reload_workspace(dry_run=False)     # odświeżenie z Profilu
```

## Lokalny klon kita

Serwer MCP ze **zdalnego** źródła (`git+https://…`) czyta moduły z kopii w cache `uv`, która zmienia się dopiero po zmianie wersji. Przy **lokalnym klonie** bootstrap generuje `uv run --no-sync --project <klon> python <klon>/scripts/start_server.py`, więc edycja `modules/` albo `src/guides/` działa po restarcie klienta.

Start serwera niczego nie instaluje i nie używa pliku `guides-mcp.exe`, więc działa także wtedy, gdy inna sesja trzyma ten plik. Zależności klonu dogrywają `kit-ai install` i `kit-ai reload`.

`kit-ai` musi być zainstalowane **z tego klonu**:

```bash title="Git Bash · bash"
uv tool install --force --editable <klon>
```

`kit-ai` zainstalowane przez `uv tool install git+https://…` nie widzi klonu: jego `reload` przepisze konfigurację MCP na `uvx --from git+https://…` i nie dogra zależności klonu.

Aktualizacja na PC (Windows, macOS, Linux):

```bash title="Git Bash · bash"
git -C <klon> pull
kit-ai reload                   # w każdym projekcie: konfiguracja MCP i zależności klonu
```

Gdy `git pull` zmienił zależności (`pyproject.toml` albo `uv.lock`), przed `reload` zamknij sesje klientów AI i ponów `uv tool install --force --editable <klon>`. Narzędzie ma własne środowisko, którego `reload` nie aktualizuje.

Potem zrestartuj klienta. Jeśli `reload` ostrzeże, że nie zainstalował zależności, zamknij sesje klientów AI i uruchom komendę z ostrzeżenia.

Aktualizacja na VPS: `reload` niczego tam nie instaluje. Zob. [Linux (serwer VPS)](../hosty/linux-vps.md#aktualizacja-lokalnego-klonu).

Objaw nieaktualnego cache: edytujesz `modules/…`, restartujesz klienta, a `get_bundle` zwraca starą treść, bez żadnego komunikatu. Rozwiązanie: lokalny klon albo nowa wersja narzędzia.

## Migracja z `project-guides`

Serwer MCP nazywał się `project-guides`, teraz nazywa się `kit-ai-mcp`. Ponowne `kit-ai install` albo `kit-ai reload` podmienia wpis kita w konfiguracji klienta i usuwa stary wpis: klucz JSON `project-guides` oraz tabelę TOML `[mcp_servers.project-guides]` z podtabelami. Wpis zapisany ręcznie inaczej (tabela inline `project-guides = { … }` albo klucz z kropkami) usuń sam. Cudzych serwerów nie rusza. Nazwy narzędzi zmieniają się na `mcp__kit-ai-mcp__…`, więc zaktualizuj też uprawnienia w `.claude/settings.local.json`, jeśli tam je masz.
