# Zadania, skille i konfiguracja

Te komendy zaczynają pracę: od pomysłu do issue i od pustego projektu do działającej konfiguracji.

## `create-task`

Od pomysłu do karty issue. Agent ocenia pomysł na tle repo, przygotowuje kartę i zakłada issue po twojej akceptacji. **Nie zakłada brancha**, to robi `git-start`.

```text
/kit-ai:create-task                  # interaktywnie
/kit-ai:create-task "eksport CSV"    # z opisem
/kit-ai:create-task --help
```

| Flaga | Efekt |
|---|---|
| `--dry-run` | pokazuje kartę bez zakładania issue |
| `--quick` | szybki tryb |
| `--split` | tryb z podziałem na kilka issue |
| `--no-assign` | nie przypisuje issue do nikogo |
| `--parent #N` | podpina issue pod issue nadrzędne |

## `create-prompt`

Od dużego pomysłu do działającego wykonania. Pomysł na jedną małą zmianę zostaw dla `create-task`.

```text
/kit-ai:create-prompt "gra logiczna na telefon, 30 poziomów"
/kit-ai:create-prompt --dry-run "sklep z rezerwacją stolików"
/kit-ai:create-prompt --help
```

| Flaga | Efekt |
|---|---|
| `--dry-run` | grilluje i pokazuje kartę; niczego nie zapisuje i nie uruchamia |
| `--help` | wypisuje pomoc |

1. **Czytanie:** Profil, overlay, `CONTEXT.md`, ADR-y, roadmapa i kod.
2. **Ocena:** werdykt jak w `create-task`, z dowodem z repo.
3. **Grillowanie:** jedno pytanie naraz, z opcjami, rekomendacją i miejscem na własną odpowiedź. Ostatnie słowo masz ty. W projekcie z pustym Profilem agent ustala też stack.
4. **Karta:** zmiany w dokumentach, zwykle 3–5 kamieni milowych i gotowy prompt wykonawczy.
5. **Zapis:** dokumenty (Profil, `.ai/project.md`, `CONTEXT.md`, ADR, `docs/roadmap.md`, `docs/prompts/`) idą PR-em do bazy, potem powstaje issue na każdy kamień.
6. **Wykonanie:** w T3 Code nowy wątek z `issue-run`, poza T3 gotowa komenda do wklejenia.

!!! warning "Akceptacja karty obejmuje merge"
    Sesje ticketów startują z bazy na `origin`, więc agent merguje PR z dokumentami przed wykonaniem. Bez twojej akceptacji karty nic nie zapisuje.

## `create-skill`

Pomysł na skill, czyli wiedzę, którą model ładuje **sam**, gdy opis pasuje do sytuacji. Komenda rozstrzyga, czy to skill, czy agent. Jeśli agent, odsyła do `create-task`. Potem zakłada kartę issue z nazwą, opisem i kryterium odpalenia. **Nie pisze pliku `SKILL.md`.**

```text
/kit-ai:create-skill "konwencje migracji"
```

Flagi są jak w `create-task`: `--dry-run`, `--quick`, `--no-assign`, `--parent #N`.

Skille kita leżą w `templates/shared/skills/<nazwa>/SKILL.md`. Piszesz je według skilla `skill-authoring`, który trzyma zasady frontmatter, długości i kryteriów odpalania.

## Skill czy agent

| | Skill | Agent |
|---|---|---|
| Kto go uruchamia | model sam, gdy `description` pasuje | człowiek przez `/nazwa` |
| Co zawiera | wiedzę: `SKILL.md`, opcjonalnie `scripts/` i `references/` | procedurę |
| U klientów bez natywnych skilli | zostaje komenda, która gubi wszystko poza `SKILL.md` | bez zmian |

Skill, którego sens leży w `scripts/`, w OpenCode będzie tylko wydmuszką. Wtedy to prawdopodobnie powinien być agent.

## `kit-project-begin`

Pierwsza konfiguracja po `kit-ai install`. Szczegóły: [Pierwsza konfiguracja](../start/pierwsza-konfiguracja.md).

```text
/kit-ai:kit-project-begin          # wywiad z propozycjami
/kit-ai:kit-project-begin --yes    # zaakceptuj propozycje wykryte w repo
```

## `kit-project-edit`

Jedna zmiana bez całego wywiadu. Działa w trzech trybach:

- **A: jedna odpowiedź**: Stack per Tier, codegen, klienci, język albo sekcja `project.md`. Agent pokazuje podgląd, zapisuje i robi reload.
- **B: spór z modułem**: gdy nie zgadzasz się z regułą modułu, agent prowadzi wywiad i zapisuje odstępstwo w `## Odstępstwa od modułów` w `.ai/project.md`. Moduły kita nie są zmieniane.
- **C: naprawa doctora**: poprawia zgłoszenia w overlayu, bloku `project:rules` w `BUGBOT.md` i bloku `project:agents` w `AGENTS.md`. Pokazuje jeden podgląd na całą partię.

```text
/kit-ai:kit-project-edit "zmień web na angular"
/kit-ai:kit-project-edit "nie zgadzam się z modułem X"
/kit-ai:kit-project-edit "napraw zgłoszenia doctora"
```

Zmiana dla **wszystkich** projektów nie idzie tą drogą. Agent proponuje szkic `create-task` w repo kita. Komenda nigdy nie edytuje `modules/`.

## `kit-check`

Jedna komenda po aktualizacji kita (**wymaga czystego worktree bez lokalnych commitów na gałęzi bazowej**). Sprawdza gałąź bazową i wersję lokalnego klonu (samego klonu nie aktualizuje), uruchamia `kit-ai status`, `kit-ai reload` i `kit-ai doctor --json`, naprawia jednoznaczne zgłoszenia doctora oraz sekcję „ręcznie” bez czekania na akceptację podglądu i otwiera osobny PR `chore: sync kit files` po review i bramkach (bez automatycznego merge — merge wykonuje człowiek po zielonym CI). Przy brudnym drzewie roboczym albo lokalnych commitach na gałęzi bazowej zatrzymuje się (przy brudnym drzewie wypisuje listę plików) — odłóż zmiany albo przenieś je na osobny branch (przy commitach na bazie użytkownik uruchamia `git switch -c <nowy-branch>`, potem `git branch -f <BASE> origin/<BASE>`, bo po squash merge `git pull --ff-only` się nie uda), przejdź przez PR i merge, wróć na gałąź bazową i wykonaj `git pull --ff-only`.

```text
/kit-ai:kit-check
/kit-ai:kit-check --help
```

- Niejednoznaczne zgłoszenia trafiają do issue w projekcie (po sprawdzeniu duplikatów).
- Gdy wersja kita wygląda na starszą albo nie da się jej potwierdzić, komenda nie zatrzymuje się — dodaje ostrzeżenie w raporcie i w body PR.
- Auth, płatności, migracje i usuwanie danych: zawsze issue `ready-for-human`, bez automatycznych zmian.
- Zmiana Profilu w PR-ze wymaga `review-security`.
- Brak zmian po `reload` i brak zgłoszeń: komenda kończy bez brancha, PR i issue.
