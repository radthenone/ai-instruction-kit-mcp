# Managed Worktree

Zwykły `git worktree add` tworzy katalog bez plików, których nie ma w gicie: konfiguracji MCP, `.env`, zależności. Agent w takim worktree jest ślepy. **Managed Worktree** to worktree zsynchronizowane metodą kita. Przenosi to, czego potrzebuje, z głównego checkoutu.

## Komendy

```bash title="Git Bash · bash"
node .ai/worktree.mjs add ../moja-appka-feat --detach <commit>   # nowy worktree z synchronizacją
node .ai/worktree.mjs index                                       # sam indeks codegraph w bieżącym worktree
node .ai/worktree.mjs remove ../moja-appka-feat                   # sprzątanie
```

## Co jest przenoszone

Bez sekcji `worktree:` w Profilu skrypt kopiuje istniejące wpisy:

- pliki MCP i stampy kita (`.mcp.json`, `.codex/config.toml`, `.ai/.kit-bootstrap.json`, …),
- `.env`,
- `.claude/settings.local.json`.

## Konfiguracja w Profilu

```yaml title=".ai/project.profile.yaml (przykład)"
worktree:
  copy: [.env]                 # kopiowane z głównego checkoutu, bez nadpisywania istniejących
  link: [frontend/node_modules] # symlink (na Windows: kopia pliku, katalog pomijany); tylko ścieżki ignorowane przez git
  setup: [task install:backend] # komendy po copy/link, sprawdzane przez server-guard
  venv: auto                    # auto | overlay | none
```

## Automatyczna synchronizacja

`kit-ai install` i `kit-ai reload` dopisują blok kita do hooka gita `post-checkout`. Każdy nowy worktree, także zakładany z terminala, Orci albo przez agenta, dostaje `copy`, `link` i overlay venv. Cudzy hook zostaje. Pole `setup:` uruchamia się tylko przy `node .ai/worktree.mjs add`.

## Indeks codegraph

Gdy `codegraph` jest w `PATH`, `add`, `sync` i `index` budują indeks w worktree: bez katalogu `.codegraph/` uruchamiają `codegraph init`, a przy istniejącym `codegraph sync`. Dzięki temu agent szuka kodu przez `codegraph_search` i `codegraph_context`, a nie zgaduje nazw Grepem. Wynik trafia do linii `[worktree] codegraph:`. Brak CLI albo błąd indeksowania nie przerywa komendy, tylko kończy się wpisem `pominięty` albo `błąd`. Zmienna `KIT_WORKTREE_CODEGRAPH=0` wyłącza ten krok.

Gdy repo nie ignoruje `.codegraph/` w `.gitignore`, skrypt dopisuje wpis do lokalnego `.git/info/exclude`, więc `git status` zostaje czysty. `remove` usuwa worktree razem z indeksem.

## Python: overlay venv

Dla Pythona `venv: auto` tworzy lekki overlay na bazie głównego `.venv`. Ma ograniczenia:

- testy i komendy uruchamiaj przez `python -m …` albo `uv run --no-sync python -m …`. Overlay nie ma console scripts w `bin/`,
- metadane i entry pointy pochodzą z głównego venv.

## Zasady

- **Linkowane zależności są tylko do odczytu.** Postinstall w worktree zmieniłby środowisko głównego checkoutu.
- **Nie linkuj ścieżek śledzonych przez git**, np. `.agents/skills`. Checkout i tak daje je w worktree, a skrypt pomija taki wpis z ostrzeżeniem.
- **Na Windows `link` nie działa dla katalogów.** Byłby to junction, a `git worktree remove` (także automatyczne sprzątanie w T3 Code) kasuje przez niego pliki głównego checkoutu. Skrypt pomija taki wpis z ostrzeżeniem; instalację zależności dodaj do `setup:`. Pliki z `link` są na Windows kopiowane.
- **Worktree założone starszą wersją kita mogą mieć junction.** Usuń je przez `node .ai/worktree.mjs remove` albo `prune`, które najpierw zdejmują dowiązania.
- **Konfiguracje MCP w worktree wskazują główny checkout.** To zamierzone.
- **Guard serwerowy działa w worktree**, gdy projekt commituje pliki hooków kita (np. `.claude/hooks/`). Sprawdź: `git ls-files .claude/hooks`.

## Stary worktree z linkiem do śledzonego katalogu

Starsze wersje kita linkowały np. `.agents/skills`. Zdejmij sam link, zanim cokolwiek usunie worktree:

```powershell title="PowerShell, w katalogu worktree"
cmd /c rmdir .agents\skills        # bez /s: usuwa tylko junction, nie jego zawartość
git checkout -- .agents/skills     # przywraca pliki z brancha worktree
```

Pliki już skasowane w głównym checkoucie przywraca tam `git checkout -- .agents/skills`.

Metoda jest opisana w [ADR-0014](https://github.com/radthenone/ai-instruction-kit-mcp/blob/master/docs/adr/0014-the-kit-owns-the-worktree-method-not-the-decision-to-isolate.md). Kit posiada metodę synchronizacji, a nie decyzję o izolacji. Czy użyć worktree, decydujesz ty albo Superpowers.
