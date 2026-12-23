# Nowe, puste repo

Jeden prompt instaluje kit w nowym, prawie pustym repo. Potem zostaje już tylko [`create-prompt`](../komendy/zadania-i-konfiguracja.md#create-prompt), który dobiera stack i prowadzi projekt od pomysłu do issue. Do istniejącego projektu służy [Szybki start](szybki-start.md).

## Zanim wkleisz

- Otwórz folder projektu w T3 Code jako nowy projekt. Wystarczy samo `git init`.
- Przygotuj repo na GitHubie jako `origin` i zaloguj `gh` (`gh auth login`). Bez remote’a `kit-ai labels --apply` kończy się błędem `no git remotes found`. Nowe prywatne repo założysz w folderze projektu:

```bash title="Git Bash · bash"
gh repo create moja-appka --private --source=. --remote=origin
```

## Prompt

Skopiuj i wklej do agenta:

```text
To repo jest nowe i prawie puste. Zainstaluj w nim ai-instruction-kit.

1. Sprawdź narzędzia (git, uv, node, python3, gh, bash) i stan repo: pliki,
   gałąź, remote. Jeśli czegoś brakuje, zapytaj przed instalacją.
2. Jeśli nie ma komendy kit-ai:
   uv tool install git+https://github.com/radthenone/ai-instruction-kit-mcp
3. kit-ai install --language pl --clients claude,codex,opencode,antigravity
   a zaraz po nim: kit-ai reload
   (kit już zainstalowany: samo kit-ai reload)
4. kit-ai labels --apply
5. Zacommituj pliki kita przeznaczone do repo. Nie wypychaj: pierwszy push na
   domyślną gałąź robię ja. Podaj mi komendę i poczekaj, aż potwierdzę.
6. Uruchom nowy wątek T3 w tym projekcie (kit ładuje się przy starcie sesji).
   Niech sprawdzi check_kit_status i kit-ai doctor. Podaj mi link.

Nie pisz kodu aplikacji i nie wybieraj stacka. Zrobi to /kit-ai:create-prompt.
```

Język i klientów w kroku 3 zmień, jeśli chcesz inne.

## Czego się spodziewać

**Pierwszy push należy do Ciebie.** Push na `main` / `master` / `dev` blokuje `git-guard`, ale w sesji, która dopiero instaluje kit, hooki mogą jeszcze nie działać. Dlatego prompt zabrania agentowi pushować. Po kroku 5 wykonaj push sam w terminalu i potwierdź:

```bash title="Git Bash · bash"
git push -u origin main        # albo master: nazwa Twojej gałęzi
```

**`kit-ai reload` zaraz po `install` jest potrzebny.** Sam `install` zostawia w `AGENTS.md` brief niezgodny z Profilem i overlayem (`doctor` to zgłasza); `reload` go odświeża, zanim pliki trafią do commita.

**`kit-ai doctor` w świeżym repo zgłasza 5 ostrzeżeń.** Dotyczą ścieżek z szablonu `.ai/project.md` (`Taskfile.yml`, `backend/…`, `frontend/…`), których jeszcze nie ma. To nie jest błąd instalacji: znikają, gdy overlay opisze prawdziwy projekt.

**Pliki maszynowe zostają poza commitem.** `.mcp.json`, `.codex/config.toml`, `opencode.json` i podobne są w sekcji kita w `.gitignore`. Po klonie na innym komputerze uruchom `kit-ai reload`.

## Bez T3 Code

Kroki 1–5 działają tak samo w Claude Code, Codex, OpenCode i Antigravity. Zamiast kroku 6 zrestartuj klienta (nowa sesja w tym samym folderze) i poproś: „sprawdź `check_kit_status` i uruchom `kit-ai doctor`”.

## Następny krok

W wątku, w którym status kita to „aktualny”:

```text
/kit-ai:create-prompt "sklep z rezerwacją stolików dla małej restauracji"
```

To zapis dla Claude Code; inne klienty mają inny przedrostek, zob. [Przegląd komend](../komendy/przeglad.md).
