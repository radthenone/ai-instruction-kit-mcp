# Szybki start

Cykl życia kita w projekcie to dwa kroki. Szczegóły każdego są na osobnych stronach.

Zaczynasz od pustego repo? Zamiast kroku 1 wklej [prompt startowy](nowe-repo.md).

## 1. Nowy projekt

Pełna ścieżka od pustego repo (4 komendy):

```bash title="Git Bash · bash"
uv tool install git+https://github.com/radthenone/ai-instruction-kit-mcp
cd /m/projects/moja-appka          # repo aplikacji, nie repo kita
kit-ai install                     # opcjonalnie: --from ../inny-projekt
```

Potem zrestartuj IDE albo CLI i w kliencie AI uruchom jedną komendę (forma Claude Code; w innych klientach inny przedrostek, zob. [Przegląd komend](../komendy/przeglad.md)):

```text
/kit-ai:kit-project-begin          # pytania o stack, karta Profilu i .ai/project.md
```

Po zapisie zrestartuj klienta jeszcze raz. Bez `@` instalujesz gałąź domyślną (`master`); nowsze zmiany są na `dev` (`…/ai-instruction-kit-mcp@dev`). Późniejsza pojedyncza zmiana: `/kit-ai:kit-project-edit "…"`. Szczegóły: [Instalacja](instalacja.md), [Pierwsza konfiguracja](pierwsza-konfiguracja.md).

## 2. Aktualizacja

Pełna ścieżka po zmianie wersji kita (kolejne aktualizacje: 2 komendy):

```bash title="Git Bash · bash"
uv tool upgrade guides-mcp         # nowa wersja kita (dla lokalnego klonu: git -C <klon> pull)
```

W istniejącym projekcie **za pierwszym razem** (przed pierwszym reloadem komendy `kit-check` jeszcze nie ma): uruchom `kit-ai reload`, zrestartuj klienta, dowieź zmiany przez osobny branch, PR i merge, wróć na gałąź bazową (`git pull --ff-only`), a potem wywołaj `/kit-ai:kit-check`.

Potem w kliencie AI:

```text
/kit-ai:kit-check                  # status, reload, doctor, jednoznaczne poprawki i PR chore: sync kit files
```

Szczegóły i tabela tego, co nadpisywane: [Aktualizacja](aktualizacja.md).

## Jednorazowo, bez instalowania narzędzia

```bash title="bash"
uvx --from git+https://github.com/radthenone/ai-instruction-kit-mcp kit-ai install
```
