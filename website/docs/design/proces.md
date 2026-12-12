# Proces

Tor tworzenia wyglądu w nowym projekcie, od pustego canvasu do polishu. Komendy działają w kliencie Claude z MCP artefaktów. Implementację po specu robi dowolny klient.

## Obie strony

```text
CANVAS (claude.ai)                          REPO (git)
──────────────────                          ──────────
design system + canvas                      .ai/design.json
       │                                          ▲
       ├──────── 1. design-link ─────────────────►│ artifacts, screens,
       │                                          │ screens.*.spec (istniejące spece)
       │                                          │
 2. plansze i widoki                              │
       │                                          │
       │◄─────── 3. design-audit ─────────────────┤ docs/design/audit.md,
       │   notatki na planszy                     │ decisions, issue
       │                                          │
       ├── 3a. @claude files pull | push ────────►│ design-files: pull (PR kita), push (karta)
       │   wyzwalacz T3: spec #N, audit, files    │
       │◄── reply_comment: link do PR / powód ────┤ wynik w wątku komentarza
       │                                          │
 4. dorysowanie wg notatek                        │
       │                                          │
       ├──────── 5. design-spec <N> ─────────────►│ docs/design/<N>.md,
       │                                          │ screens.*.spec
       │                                          │
       │                                          │ 6. night-run | git-start:
       │                                          │    kod ekranu wg speca
       │                                          │
       │◄─────── 7a. design-files push ───────────┤ paczka tokenów (faza visual: design)
       │◄─────── 7b. /design-sync (człowiek) ─────┤ paczka tokenów (editing: code)
       │                                          │ project/design-system.json, project/tokens.json
       │                                          │ 8. visual: design → code
       │                                          │    (wygląd wyznacza kod)
       │                                          │ 9. polish: components.*.polish
```

## Kroki

1. **`design-link` raz.** Podajesz slug design systemu i canvasów. Komenda czyta `project/canvas.json`, pokazuje kartę ekranów i po akceptacji zapisuje `.ai/design.json`. Powtarzasz ją przy nowej planszy albo nowym widoku: w trybie ponownym dopisuje tylko brakujące ekrany i brakujące pola `spec`.
2. **Projektowanie na canvasie.** Człowiek rysuje plansze i widoki w Claude Design. W fazie szukania marki `visual` ma wartość `design`.
3. **`design-audit`.** Porównuje kod z artefaktami i daje trzy listy: jest w kodzie, a brakuje w designie; jest w designie, a brakuje w kodzie; konflikty. Konflikt bez reguły to pytanie (grill), a odpowiedź trafia do `decisions`. Brak w designie daje notatkę na planszy, brak w kodzie daje issue przez `create-task` z etykietą `design: layout` albo `design: tokens`. Raport trafia do `docs/design/audit.md`.
4. **Dorysowanie według notatek.** Człowiek albo Claude w canvasie uzupełnia plansze według notatek z audytu.
5. **`design-spec <N>`.** Dla issue `design: layout` komenda czyta planszę i widok, pisze `docs/design/<N>.md` w formacie `stack:frontend:ui-structure` i ustawia `screens.<ekran>.spec`. Spec, który już leży w `docs/design/`, podpina też `design-link`: `design-link` ustawia `screens.*.spec` dla istniejących speców (ta sama plansza i widok), nowego nie pisze. Spec idzie zwykłym PR-em. Po merge issue przechodzi na `ready-for-agent`.
6. **Implementacja.** `night-run` albo `git-start` w dowolnym kliencie. Układ ekranu bierze się wyłącznie ze speca. `night-run` pomija ticket bez speca na bazie.
7. **Tokeny z kodu do DS: dwie drogi.** Świeżość liczy `design-audit` z `.design-sync/artifact.json`, jeśli jest zacommitowany, a bez niego z `meta.ref` w `project/tokens.json`.

    7a. **`design-files push`** w fazie `visual: design`. Re-sync bez promptu, po akceptacji karty.

    7b. **`/design-sync`** (człowiek, `editing: code`). Paczkę ściąga człowiek w swojej sesji, po zamrożeniu marki.

8. **Przełączenie `visual` na `code`.** Po zamrożeniu marki wygląd wyznacza kod. Od tej chwili różnicę wyglądu rozstrzyga paczka tokenów, a nie plansza.
9. **Polish komponent po komponencie.** Każdy PR z czyszczeniem UI ustawia `components.<Komponent>.polish`. `review-ui` pokazuje komponenty bez polishu, a `design-audit` wypisuje je w sekcji „Do polishu”.

## Nowy ekran w trakcie projektu

Zmergowany ticket bez etykiety `design: *`, który dodał plik w trasach web albo mobile, dostaje po nocy follow-up „zaprojektuj layout” (`design: layout`). Ten ekran wchodzi do toru od kroku 2.

Szczegóły komend: [Komendy](komendy.md). Wymianę tokenów, assetów i pomysłów w obie strony opisuje [Synchronizacja](synchronizacja.md).
