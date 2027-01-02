---
name: @KIT_NAME_PREFIX@kit-project-edit
description: Jedna zmiana w konfiguracji projektu bez całego wywiadu — Stack per Tier, codegen, klienci, język albo sekcja .ai/project.md, z podglądem i reloadem; spór z treścią modułu kita zapisany jako odstępstwo w .ai/project.md; albo naprawa zgłoszeń doctora w overlayu i blokach project:rules w BUGBOT.md / project:agents w AGENTS.md. Use when @KIT_CMD_PREFIX@kit-project-edit, "zmień web na angular", "nie zgadzam się z modułem X", "napraw zgłoszenia doctora". Wywołuj jako @KIT_CMD_PREFIX@kit-project-edit.
model-tier: standard
classification: procedure
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Zapisujesz **wyłącznie** `.ai/project.profile.yaml`,
`.ai/project.md`, blok `project:rules` w `BUGBOT.md` i blok `project:agents` w `AGENTS.md`
w repo projektu. Nie edytujesz `modules/`,
`manifest.yaml` ani plików kita — także wtedy, gdy repo kita jest pod ręką.
Bez akceptacji podglądu nic nie zapisujesz.

# @KIT_CMD_PREFIX@kit-project-edit — jedna odpowiedź, odstępstwo albo naprawa doctora

Trzy tryby. Rozpoznaj go z polecenia; niejasne → zapytaj jednym zdaniem.

| Tryb | Sygnał | Wynik |
| --- | --- | --- |
| **A — jedna odpowiedź** | „zmień web na angular", „codegen none", „dodaj klienta codex", „ścieżka backendu to api/" | Jedna zmiana w Profilu albo `.ai/project.md` + reload |
| **B — odstępstwo** | „nie zgadzam się z X w module Y", „u nas robimy to inaczej" | Wpis w `## Odstępstwa od modułów` w `.ai/project.md` |
| **C — naprawa doctora** | „napraw zgłoszenia doctora", „doctor", „posprzątaj ścieżki w regułach" | Poprawki w `.ai/project.md`, `paths:` w Profilu i blokach `project:rules` (`BUGBOT.md`) / `project:agents` (`AGENTS.md`) + podgląd |

## `--help` / `help` / `-h`

```markdown
# @KIT_CMD_PREFIX@kit-project-edit — pomoc

@KIT_CMD_PREFIX@kit-project-edit "zmień web na angular"        Tryb A: jedna odpowiedź → podgląd → zapis → reload
@KIT_CMD_PREFIX@kit-project-edit "nie zgadzam się z …"         Tryb B: grillowanie → odstępstwo w .ai/project.md
@KIT_CMD_PREFIX@kit-project-edit "napraw zgłoszenia doctora"   Tryb C: doctor → podgląd poprawek → zapis
@KIT_CMD_PREFIX@kit-project-edit --help                         Ta pomoc

Cały wywiad od zera: @KIT_CMD_PREFIX@kit-project-begin
```

## Tryb A — jedna odpowiedź

1. **Cel.** MCP `get_language`, `list_questions`; przeczytaj Profil i `.ai/project.md`
   (zapamiętaj oryginał). Ustal jeden klucz:

   | Co | Gdzie | Dozwolone wartości |
   | --- | --- | --- |
   | Stack per Tier (`backend`/`web`/`mobile`), wariant | Profil | Opcje pytania z `list_questions` + `none` |
   | `codegen` | Profil | `orval` \| `none` \| `graphql` |
   | `clients` | Profil | `all` albo lista z MCP `get_clients` |
   | `language` | Profil | `pl` \| `en` |
   | Model zapasowy przy porażce (#257, #515, #793) | Profil: łańcuch pod tierem w `targets.<klient>.<tier>` (lista wpisów, np. kilku dostawców opencode: `opencode/<model>`, `nvidia/<model>`, `tokenrouter/<model>`; `issue-run` bierze następny przy limicie, błędzie providera, braku hand-backu albo niedostępnym modelu; po wyczerpaniu: limit → pauza do resetu, inaczej needs-human) | id modelu z listy providera |
   | Pytanie tak/nie (docker, taskfile, ci-cd, …) | Profil `include:` / `patterns:` | Wpisy z linii `Zapis` pytania |
   | Gra (`domains`) | Profil `domains:` | `gamedev` (moduł `domain:gamedev` i linia w Briefie); wyłączenie usuwa wpis, a pustą listę razem z kluczem |
   | Sekcja gry (`game.*`) | Profil `game:` | `dimension` (`2d` \| `2.5d` \| `3d`), `engine`, listy `editors` / `assets` / `generators` (id z katalogu `list_questions`; lista to suma wyborów ze wszystkich grup dla danego klucza — zapis zmienia tylko id z grup pokazanych użytkownikowi: id usuwasz tylko, gdy odznaczone w każdej pokazanej grupie, w której występuje, a id spoza pokazanych grup zostają w liście bez zmian; grupy bez opcji pomijasz; pusta grupa nie czyści listy; niepusta lista z Profilu jest propozycją, także przy `--yes`; klucz usuwasz albo zapisujesz `[]` dopiero, gdy po scaleniu nie zostało żadne id) |
   | Zestaw komend (`commands`) | Profil `commands:` | Nazwy grup (`git`, `config`, `tasks`, `autonomous`) albo komend, wypisane jawnie; `all` albo brak klucza = wszystkie; nigdy pusta lista |
   | Ścieżka (`backend`, `web`, `mobile`, `design-tokens`, `design-guide`, `routes-web`, `routes-mobile`, `api-generated`, `ui`) | Profil `paths.<klucz>` | Katalog albo plik od korzenia repo |
   | Inna sekcja overlayu | `.ai/project.md` | Tekst użytkownika |
   | `server:` (server-guard: `guard`, `deny`, `allow`) | Profil, sekcja `server` | `guard: auto` albo `off`; `deny`/`allow`: dosłowne wywołania (allow projektu > deny projektu > lista kita) |
   | Ścieżki chronione i bramki (`merge:`, `gates:`, #776) | Profil | `merge.protected`: globy (zaproponuj z wykrytych katalogów auth, płatności, migracji; bez UI i kodu generowanego); `merge.protected_mode`: `review` \| `human`; `gates`: lista `{paths, run}`, opcjonalnie `host: local` \| `vps` |
   | `parallel` (fale równoległe `issue-run`, #788) | Profil | Liczba sesji naraz (≥ 1); brak = tickety po kolei |

   Wartość spoza dozwolonych → pokaż listę, nie zgaduj. Brak Stacka w katalogu → `none` +
   podpowiedź `@KIT_CMD_PREFIX@create-task` w repo kita.
2. **Podgląd** — tylko zmieniane linie:

   ```text
   .ai/project.profile.yaml
   - web: react
   + web: angular
   Skutek reloadu: agenci Tierów bez zmian; get_bundle web → moduły angular
   Akceptujesz? [tak / anuluj]
   ```

   Skutki do nazwania wprost: zmiana Tieru na/z `none` dodaje lub usuwa agentów Tieru;
   zmiana `clients` **usuwa** pliki kita klientów spoza listy (własne pliki zostają);
   zmiana Tieru może włączyć pytania zależne (np. `codegen`, warianty) — wymień je i podaj
   gotowe kolejne `@KIT_CMD_PREFIX@kit-project-edit` (jedna zmiana na wywołanie); Tier → `none` usuwa
   w tym samym podglądzie jego klucz `paths.<tier>` z Profilu oraz klucze
   pytań, które przestają być aktywne (`routes-web` / `routes-mobile`, `design-tokens` gdy
   web i mobile są `none` — `list_questions` po zmianie). Tier `none` → Stack web/mobile:
   zaproponuj kolejne `@KIT_CMD_PREFIX@kit-project-edit` na `design-tokens` i `routes-*` z wykryciem
   z `detect:` katalogu.
3. **Zapis** zaakceptowanej zmiany: jednej linii albo wszystkich linii tego samego wpisu (np. blok `targets.<klient>.heavy` z kilku linii) wraz z brakującymi kluczami nadrzędnymi (`targets:`, `<klient>:`) w tej samej zmianie; komentarze i reszta pliku nietknięte → MCP
   `reload_workspace(dry_run=True)`; błąd → przywróć oryginał, pokaż błąd. OK →
   `reload_workspace(dry_run=False)`. Zmiana tylko w `.ai/project.md` → bez reloadu
   (serwer czyta overlay na żywo).
4. **Etykiety** — gdy Tier zmienił się z `none` na Stack albo do `clients` doszedł `claude`
   (przy Tierze web/mobile — etykiety `design: *`): MCP `ensure_labels(dry_run=True)`, lista
   nowych etykiet, zgoda → `ensure_labels(dry_run=False)`. Brak zgody → pomiń i podaj
   `kit-ai labels --apply`. Usunięcie `claude` niczego nie kasuje — jedna linia, że etykiety
   `design: *` zostają bez użycia.

## Tryb B — odstępstwo od modułu

1. **Źródło.** Znajdź moduł i dokładny fragment: MCP `get_bundle` / `get_module <id>`.
   Zacytuj zdanie, z którym jest spór, z Module ID. Nie znajdziesz → powiedz to, nie
   wymyślaj treści modułu.
2. **Grillowanie** — maks. trzy pytania, po jednym:
   - Co konkretnie robicie zamiast tego? (przykład z repo, plik)
   - Dlaczego — ograniczenie tego repo czy przekonanie, że moduł jest zły dla wszystkich?
   - Co się zepsuje, jeśli agent zrobi według modułu?
   Odpowiedź „bo tak wolę" bez skutku → powiedz wprost, że to preferencja, i zapisz ją
   jako taką.
3. **Decyzja:**
   - **Dotyczy tego repo** → wpis w `.ai/project.md` (podgląd → akceptacja → zapis):

     ```markdown
     ## Odstępstwa od modułów

     - `stack:django:views` — zamiast <X z modułu> robimy <Y>, bo <powód>. Przykład: `<plik>`.
     ```

     Sekcji nie ma → dodaj ją na końcu pliku. Overlay ma pierwszeństwo przed bundlem, więc
     wpis wygrywa z modułem od razu, bez reloadu.
   - **Dotyczy wszystkich projektów** → nie zapisujesz nic w module. Daj gotowy szkic do
     `@KIT_CMD_PREFIX@create-task` w repo kita (tytuł EN, cytat z modułu, propozycja zmiany, uzasadnienie).
     Na życzenie dodatkowo lokalne odstępstwo jak wyżej, do czasu zmiany w kicie.

## Tryb C — napraw zgłoszenia doctora

Doctor nie blokuje reloadu: pokazuje `doctor: OSTRZEŻENIE <plik>:<linia> — …` i
`doctor: INFO …`. Ten tryb zamienia zgłoszenia w poprawki reguł — nie w kod.

Start bez prośby: po reloadzie raport kończy się linią `doctor: N do naprawy → …` w kolejności
`@KIT_CMD_PREFIX@kit-check`, potem `@KIT_CMD_PREFIX@kit-project-edit "napraw zgłoszenia doctora"`,
a bez obu komend — ręczna poprawka wskazanych plików (MCP `reload_workspace` przy `kit-check`
proponuje użytkownikowi jej uruchomienie i nie uruchamia jej sam), a partia leży w
`.ai/.kit-doctor.json`. W tryb C wchodzisz sam wyłącznie wtedy, gdy linia wskazuje
`@KIT_CMD_PREFIX@kit-project-edit` (albo gdy użytkownik wprost poprosi o ten tryb).

1. **Raport.** `.ai/.kit-doctor.json` (zapisany przez reload) albo `kit-ai doctor --json`;
   każde zgłoszenie ma `kind`, `file`, `line`, `value`, `suggestion`. Bez CLI — MCP
   `check_kit_status` (sekcja `doctor:`). Brak zgłoszeń → jedna linia i koniec. Nie
   zgaduj treści raportu.
2. **Podział zgłoszeń:**

   | Zgłoszenie | Gdzie poprawka | Jak |
   | --- | --- | --- |
   | Ścieżka w `.ai/project.md` | overlay: ta sama sekcja | Podmień na ścieżkę, która istnieje w drzewie |
   | Ścieżka klucza `paths:` w Profilu | Profil: `paths.<klucz>` | Podmień na ścieżkę, która istnieje w drzewie, albo usuń klucz |
   | Ścieżka w bloku `project:rules` w `BUGBOT.md` | tylko ten blok | Podmień/usuń linię; blok przechodzi przez reload bez zmian |
   | Ścieżka w szablonowej części `BUGBOT.md` | **nie edytuj** — reload nadpisze | Jeśli reguła ma zostać, dopisz jej wersję z właściwą ścieżką do `project:rules` |
   | Ścieżka w bloku `project:agents` w `AGENTS.md` | tylko ten blok | Podmień/usuń linię; blok przechodzi przez reload bez zmian |
   | Ścieżka w szablonowej części `AGENTS.md` / w `CODING_STANDARDS.md` | poza zakresem trybu | Pokaż propozycję i poproś o ręczną decyzję — tych części ten tryb nie zapisuje |
   | Komenda bez agenta/komendy/skilla | overlay albo `project:rules` | Usuń odwołanie **albo** — gdy komenda ma istnieć w kicie — daj szkic `@KIT_CMD_PREFIX@create-task` (nie edytuj `templates/`) |
   | `INFO` o pakiecie workspace'u | overlay | Dopisz pakiet (albo jego katalog nadrzędny) do sekcji struktury |
   | `missing-path-key` (reguła szablonu `BUGBOT.md` na ścieżce domyślnej, której nie ma; `ui` / `api-generated` domyślnie idą za `web:`) | Profil: `paths:` | Dopisz klucz z `value` (wartość z `suggestion`), potem reload — szablon wyrenderuje regułę z tą ścieżką. Bez `suggestion`, a komunikat ma „kandydaci w drzewie” → pokaż listę do wyboru (w jednym podglądzie partii) i dopisz klucz z wybraną ścieżką |
   | `negated-path-exists` | overlay | Zdanie twierdzi, że ścieżki nie ma, a jest — popraw albo usuń zdanie |
   | `invalid-gates-config` | Profil: `merge:` / `gates:` | Popraw klucz z komunikatu (typ, pusty glob, tryb `review`/`human`, pole spoza `paths`/`run`/`host`, `host` inny niż `local`/`vps`) |
   | `invalid-paths-config` | Profil: `paths:` | Popraw klucz z komunikatu (typ, pusta wartość) |
   | `deprecated-overlay-paths` | overlay → Profil `paths:` | Reload przenosi `## Ścieżki` sam; zostały klucze sprzeczne z Profilem albo nieczytelne: wybierz wartość do `paths:`, usuń linię z overlayu, potem reload |
   | `deprecated-overlay-gates` | overlay → Profil `gates:` | Przenieś każdą linię `- \`glob\`: \`komenda\`` z `## Bramki po ścieżkach` do `gates:` jako `{paths, run}` i usuń sekcję |
   | `stale-kit-content` w `BUGBOT.md` | blok `project:rules` + reload | Własne linie przenieś do bloku; resztę odświeży reload |
   | `stale-kit-content` w `AGENTS.md` | blok `project:agents` + reload | Własne linie przenieś do bloku; resztę odświeży reload |
   | `uncertain-migration` w `BUGBOT.md` / `AGENTS.md` | blok `project:rules` / `project:agents` + reload | Pokaż propozycję z `value` (linie projektu, po jednej w linii); po akceptacji wpisz je do bloku, potem reload odświeży resztę pliku z szablonu |

   **Propozycje:** `suggestion` z doctora = propozycja pewna (jedyny kandydat w drzewie).
   Bez niej szukaj w aktualnym drzewie: `git ls-files` (bez `node_modules`/`.venv`) po
   nazwie i ostatnich segmentach ścieżki. Jeden kandydat → propozycja; kilku → pytanie
   z listą; zero → propozycja usunięcia odwołania albo pytanie. Nie zgaduj.
3. **Jeden podgląd na całą partię** — pogrupowany po plikach i klasach (`kind`), tylko
   zmieniane linie; propozycje pewne zaznaczone domyślnie, niepewne osobno. Jedna
   akceptacja:

   ```text
   .ai/project.profile.yaml (paths:)
   -   backend: backend/
   +   backend: api/
   BUGBOT.md (blok project:rules)
   - Jeśli zmiana dotyka `backend/apps/auth/` …
   + Jeśli zmiana dotyka `api/apps/auth/` …
   Akceptujesz? [tak / anuluj]
   ```

4. **Zapis** po akceptacji — tylko wskazane linie w overlayu, w `paths:` / `merge:` / `gates:` Profilu i/lub bloku
   `project:rules` / `project:agents`. Overlay, `BUGBOT.md` i `AGENTS.md` czyta się na
   żywo, więc reload nie jest potrzebny (wyjątek: zmiana `paths:`, `stale-kit-content`
   i `uncertain-migration` — wtedy reload); reszty Profilu nie ruszaj. Po zapisie uruchom ponownie `kit-ai doctor` i raportuj,
   ile zostało i dlaczego (np. zgłoszenie w `AGENTS.md` odrzucone świadomie). Zero
   ostrzeżeń → usuń `.ai/.kit-doctor.json`.
5. **Zakazy.** Nie edytuj szablonowych sekcji `BUGBOT.md` i `AGENTS.md` (poza blokami),
   `CODING_STANDARDS.md`, `templates/`, `modules/`. Jedno wywołanie = jedna partia
   zgłoszeń; kolejna partia → kolejne `@KIT_CMD_PREFIX@kit-project-edit`.

## Raport

```markdown
## @KIT_CMD_PREFIX@kit-project-edit OK
- Tryb: A | B | C
- Zmiana: <plik> — <linia przed> → <linia po>
- Reload: tak (N/M/K) | nie (tylko overlay)
- Doctor: <ile zgłoszeń zostało i gdzie>
- Dalej: <zrestartuj okno | @KIT_CMD_PREFIX@create-task w repo kita | nic>
```

## Zakazy

- Zapis do `modules/`, `manifest.yaml`, plików kita albo poza repo projektu — nigdy.
- Więcej niż jedna zmiana na wywołanie (kolejna → kolejne `@KIT_CMD_PREFIX@kit-project-edit`); wyjątek:
  klucz `paths:` usuwany razem z Tierem → `none`.
- Zapis bez podglądu i akceptacji.
