---
name: @KIT_NAME_PREFIX@kit-check
description: Po aktualizacji kita sprawdza stan projektu, odświeża pliki kita, naprawia jednoznaczne zgłoszenia doctora oraz sekcji „ręcznie” ze statusu bez czekania na akceptację i dowozi zmiany osobnym PR-em chore: sync kit files z review i mergem. Use when @KIT_CMD_PREFIX@kit-check, "sprawdź kita", "zaktualizuj projekt po aktualizacji kita", "sync kit files". Wywołuj jako @KIT_CMD_PREFIX@kit-check.
model-tier: standard
classification: procedure
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Łączysz istniejące klocki kita w jeden przebieg bez pytań o akceptację
podglądu. **Wyjątek od akceptacji podglądu z trybu C `@KIT_CMD_PREFIX@kit-project-edit` dotyczy
wyłącznie `@KIT_CMD_PREFIX@kit-check`.** Nie edytujesz `modules/`, `manifest.yaml`, `templates/`,
`CODING_STANDARDS.md` ani szablonowych sekcji `BUGBOT.md` / `AGENTS.md` (poza blokami
`project:rules` i `project:agents`). Nie aktualizujesz lokalnego klonu kita, nie tworzysz rejestru
projektów ani aktualizacji hurtowej, nie porównujesz brakujących kluczy Profilu z szablonem
(brak klucza znaczy wartość domyślną). Nie obchodzisz guardów, nie używasz `--no-verify` i nigdy
nie wypychasz na gałąź bazową.

# @KIT_CMD_PREFIX@kit-check — dostosowanie projektu po aktualizacji kita

## `--help` / `help` / `-h`

```markdown
# @KIT_CMD_PREFIX@kit-check — pomoc

@KIT_CMD_PREFIX@kit-check         Sprawdź wersję, odśwież pliki kita, napraw jednoznaczne zgłoszenia, otwórz i zmerguj PR
@KIT_CMD_PREFIX@kit-check --help  Ta pomoc

Pojedyncza zmiana konfiguracji z podglądem: @KIT_CMD_PREFIX@kit-project-edit
```

## Przebieg

### 1. Start

1. Ustal gałąź bazową `<BASE>`: wartość `base:` z `.ai/project.md`, a gdy jej brak — gałąź domyślna
   repo (`git symbolic-ref refs/remotes/origin/HEAD` albo `dev`/`main`).
2. Sprawdź bieżącą gałąź i `git status --porcelain`:
   - Inny branch niż `<BASE>` → **STOP** z komunikatem, niczego nie ruszaj.
   - Niezacommitowane zmiany w plikach spoza powierzchni kita (kod projektu, `.ai/project.md`,
     `.ai/project.profile.yaml`, inne własne pliki) → **STOP** z komunikatem, niczego nie ruszaj.
   - **Wyjątek:** na `<BASE>` niezacommitowane są wyłącznie pliki kita (np. po ręcznym
     `kit-ai reload`: `.claude/`, `.codex/`, `.agents/`, `.opencode/`, `AGENTS.md`, `BUGBOT.md`,
     `.ai/.kit-doctor.json`) → pracuj dalej bez kasowania tych zmian.
3. Gdy drzewo robocze jest czyste, wykonaj `git pull --ff-only`. Błąd → **STOP** z komunikatem.
   Przy wyjątku z pkt 2 wykonaj `git fetch origin`; jeśli `origin/<BASE>` wyprzedza `HEAD` i może
   kolidować z niezacommitowanymi plikami kita, **STOP** z komunikatem (nie rób `stash` ani `reset`).

### 2. Wersja kita

Sprawdź w `.ai/.kit-bootstrap.json` pole `kit_from`. Gdy wskazuje lokalny klon kita (katalog
z `.git`), uruchom `git -C <klon> fetch --quiet` (błąd fetcha tylko odnotuj) i porównaj
`HEAD` klonu z jego gałęzią śledzącą (`@{upstream}`):

- Klon jest za `origin` (albo rozbieżny) → wypisz to w raporcie z komendą aktualizacji
  (`git -C <klon> pull`; na VPS według dokumentacji hosta) i **pracuj dalej na obecnej wersji**.
- **Nigdy nie aktualizuj klonu sam**, bo może z niego korzystać kilka projektów.

### 3. Odświeżenie

Uruchom kolejno:

1. `kit-ai status` — zapisz stan (`aktualny` / `ZMIENIŁ SIĘ`) i sekcję „Wymagają ręcznego przeniesienia”.
2. `kit-ai reload` — odśwież pliki kita w projekcie (na VPS `reload` niczego nie instaluje).
3. `kit-ai doctor --json` — zbierz zgłoszenia doctora (oraz sprawdź `.ai/.kit-doctor.json`).

Jeśli `git status --porcelain` jest pusty, status to „aktualny”, doctor nie ma zgłoszeń do naprawy
i sekcja „ręcznie” nie ma zmian do przeniesienia → **zakończ bez brancha, PR ani issue** (zwięzły
raport: aktualny). Drugie uruchomienie musi być idempotentne.

### 4. Naprawa

Przejdź zgłoszenia z `kit-ai doctor --json` (te same klasy co tryb C w
`@KIT_CMD_PREFIX@kit-project-edit`) oraz sekcję „Wymagają ręcznego przeniesienia” z `kit-ai status`
(`templates/project.md`, `templates/project.profile.yaml`):

- **Naprawiaj wyłącznie przy jednoznacznym dowodzie w repo**: jednoznaczne `suggestion` z doctora
  albo dokładnie jeden kandydat w `git ls-files` (bez `node_modules`/`.venv`), bez konfliktu i bez
  zgadywania. Brak czekania na akceptację dotyczy wyłącznie tej komendy.
- Dozwolone miejsca zapisu: `.ai/project.md`, sekcje `paths:` / `merge:` / `gates:` w
  `.ai/project.profile.yaml`, blok `project:rules` w `BUGBOT.md` i blok `project:agents` w
  `AGENTS.md`.
- **Nie** porównuj brakujących kluczy Profilu z szablonem — brak klucza znaczy wartość domyślną.
- Gdy zmieniłeś `paths:`, `stale-kit-content` lub `uncertain-migration`, uruchom ponownie
  `kit-ai reload`.
- Po poprawkach ponownie uruchom `kit-ai doctor --json`. Zero zgłoszeń do naprawy → usuń
  `.ai/.kit-doctor.json`.

### 5. Reszta (issue)

Wszystko, czego nie da się jednoznacznie rozstrzygnąć, zostaje bez edycji i trafia do issue
w projekcie:

1. **Sprawdź duplikaty** przed założeniem:
   `gh issue list --state all --limit 100 --search "<słowo kluczowe>" --json number,title,state`.
   Istnieje już podobne issue → nie twórz nowego, podaj jego link w raporcie.
2. **Bezpieczeństwo i dane:** auth, ACL, uprawnienia, płatności, sekrety, migracje i usuwanie
   danych → **zawsze** issue z etykietą `ready-for-human` (nazwy z `docs/agents/triage-labels.md`
   projektu, jeśli istnieją). Nigdy nie naprawiaj tych obszarów automatycznie.
3. **Pozostałe niepewne zgłoszenia** (wielu kandydatów, brak dowodu, szablonowa część
   `AGENTS.md` / `CODING_STANDARDS.md`, niejednoznaczna sekcja „ręcznie”) → issue w projekcie z
   dowodem i opcjami.
4. **Błędy samego kita** (fałszywy alarm doctora, błąd CLI, błąd w szablonie) → nie zakładaj issue
   w repo kita; wpisz gotową propozycję issue (`@KIT_CMD_PREFIX@create-task`) do raportu.

### 6. Dowiezienie (PR, review, merge)

Jeśli nie ma żadnych zmian do zacommitowania → przejdź od razu do raportu (bez brancha i PR).

1. **Branch:** utwórz `chore/sync-kit-files` (gdy nazwa istnieje lokalnie lub na `origin`, dodaj
   krótki sufiks daty/czasu; nigdy nie używaj `-M` ani `--force`).
2. **Commit:** `git add` wyłącznie plików kita oraz naprawionych plików z kroku 4 i commit
   `chore: sync kit files` (ADR-0020). Jeśli git-guard odmówi z powodu niezgodnego hasha w
   stampie (ręczna edycja kopii kita), nie obchodź go — zatrzymaj się i opisz blokadę w raporcie.
3. **Review** według reguł `issue-run` (ADR-0021, ADR-0022):
   - Sprawdź ścieżki chronione (`kit-ai gates --base <BASE> --format json`, gdy dostępne).
   - Zmiana `.ai/project.profile.yaml` albo innej ścieżki chronionej (`merge.protected` / domyślne
     globy ADR-0021) wymaga `review-security` na tierze `heavy`.
   - Gdy `merge.protected_mode: human` i diff dotyka ścieżki chronionej → otwórz PR bez merge,
     dodaj etykietę `ready-for-human` i odnotuj to w raporcie.
   - Pozostałe zmiany: review odpowiednie do zakresu (same kopie kita z reloadu — lekki przegląd;
     zmiana overlayu lub bloków `project:*` — `review-bugbot` / `review-edge`).
   - Potwierdzone High/Medium popraw przed merge (maks. 2 rundy), resztę zapisz w body PR.
4. **Push i PR:** `git push -u origin <branch>` i `gh pr create --base <BASE> --title "chore: sync kit files" --body-file <plik>`.
   Body: status przed/po, lista plików kita, zastosowane poprawki z dowodem, wynik review,
   założenia Q/A, założone/istniejące issue w projekcie oraz propozycje issue dla kita.
5. **CI i merge:** zaczekaj na CI; po zielonym CI i spełnionym review (oraz gdy PR nie jest
   wstrzymany przez `merge.protected_mode: human`) zmerguj:
   `gh pr merge <PR> --merge --match-head-commit <head_sha>`.
   Czerwone CI → maks. 2 rundy naprawy, potem zostaw PR otwarty z opisem i `ready-for-human`.
6. **Powrót na bazę:** `git switch <BASE> && git pull --ff-only`.

## Raport

```markdown
## @KIT_CMD_PREFIX@kit-check — wynik
- Wersja kita: <aktualny klon / za origin + komenda aktualizacji / źródło zdalne>
- Status przed → po: <...> → <...>
- Reload: <bez zmian | N plików>
- Doctor przed → po: <N → M>
- Poprawki: <lista z dowodem | brak>
- PR / merge: <link + zmergowany | otwarty (powód) | brak zmian>
- Issue w projekcie: <nowe / istniejące duplikaty | brak>
- Propozycje issue dla kita: <szkice | brak>
- Gałąź na końcu: `<BASE>`
```

## Zakazy

- Zapis do `modules/`, `manifest.yaml`, `templates/` ani `CODING_STANDARDS.md` — nigdy.
- Aktualizacja lokalnego klonu kita albo rejestru wielu projektów.
- Porównywanie brakujących kluczy Profilu z szablonem.
- Automatyczne naprawy w obszarach auth, ACL, płatności, sekretów, migracji lub usuwania danych.
- Obchodzenie guardów, `--no-verify` albo push na gałąź bazową.
