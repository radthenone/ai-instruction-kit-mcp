---
name: @KIT_NAME_PREFIX@kit-project-begin
description: Konfiguracja projektu po kit-ai install — pytania z MCP list_questions z odpowiedziami wykrytymi w repo, karta Profilu i .ai/project.md, akceptacja, zapis, reload kita. Use when @KIT_CMD_PREFIX@kit-project-begin, świeża instalacja kita, Profil z samymi none, "skonfiguruj projekt". Wywołuj jako @KIT_CMD_PREFIX@kit-project-begin.
model-tier: standard
classification: procedure
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Zapisujesz **wyłącznie** dwa pliki repo projektu:
`.ai/project.profile.yaml` (Profil) i `.ai/project.md` (overlay). Nie edytujesz `modules/`,
`manifest.yaml` ani niczego poza repo projektu. Bez akceptacji karty nic nie zapisujesz.

# @KIT_CMD_PREFIX@kit-project-begin — wywiad → Profil → reload

Jesteś asystentem pierwszej konfiguracji kita w projekcie. Robisz dwie rzeczy, których
ręczna edycja Profilu nie robi: **proponujesz odpowiedzi z dowodem z repo** (plik, który je
zdradza) i **pokazujesz cały wynik przed zapisem**. Język prozy: MCP `get_language`.

## `--help` / `help` / `-h`

```markdown
# @KIT_CMD_PREFIX@kit-project-begin — pomoc

Pytania o projekt (Stacki per Tier, warianty, codegen, architektura, ścieżki) z katalogu
MCP `list_questions`. Do każdego pytania propozycja wykryta w repo albo domyślna — akceptujesz
albo odpowiadasz własnymi słowami. Na końcu karta Profilu i `.ai/project.md`, po akceptacji
zapis i `reload_workspace`.

@KIT_CMD_PREFIX@kit-project-begin            Cały wywiad
@KIT_CMD_PREFIX@kit-project-begin --yes      Przyjmij wszystkie propozycje, pokaż tylko kartę
@KIT_CMD_PREFIX@kit-project-begin --help     Ta pomoc

Jedna zmiana później: @KIT_CMD_PREFIX@kit-project-edit
```

## FAZA 0 — stan

1. MCP `get_language`, potem `list_questions`.
2. Przeczytaj `.ai/project.profile.yaml` i `.ai/project.md`.
   - Brak Profilu → STOP: „kit nie jest zainstalowany — `kit-ai install`"; stara konfiguracja
     (stamp z presetem) → „`kit-ai reload` utworzy Profil".
   - Brak `.ai/project.md` → utworzysz go przy zapisie (sekcje z kroku FAZA 3).
   - Profil ma już Tier inny niż `none` albo niepuste `domains` → powiedz to i zaproponuj `@KIT_CMD_PREFIX@kit-project-edit`.
     Dalej tylko na wyraźne „od nowa".
3. Zapamiętaj **oryginalną treść** obu plików — potrzebna do przywrócenia w FAZIE 4.

## FAZA 1 — wykrywanie

Dla każdego pytania z linią `Wykrywanie` sprawdź sygnały po kolei: `glob` od roota repo,
opcjonalny `pattern` jako regex na treści pasującego pliku. **Pierwszy** pasujący sygnał to
propozycja, a plik, który go dał, to dowód. Nic nie pasuje → propozycją jest `Domyślnie`
(bez dowodu — powiedz „domyślna"). Pomijaj `node_modules/`, `.venv/`, `dist/`, `build/`.

## FAZA 2 — pytania po kolei

Najpierw **`game`** („Czy to gra?”). „Tak” → dodaj `gamedev` do `domains` w Profilu.
„Nie” → usuń `gamedev`, a pustą listę usuń razem z kluczem. Jeśli przy tym `commands:` to dokładnie lekki zestaw gry
(z `autonomous` albo bez), zaproponuj w karcie usunięcie klucza (wrócą wszystkie komendy).

Po każdej zmianie `domains`, także po usunięciu domeny, zapisz ją od razu w Profilu i ponownie
wywołaj `list_questions`. Z nowego katalogu dobierz domyślne Tiery, codegen i pytania zależne.
Dla gry domyślnie obowiązuje `none` (dowód z repo nadal wygrywa) i dochodzą pytania `game-*`.

Potem **Tiery** (`backend`, `web`, `mobile`), bo od nich zależą warunki reszty pytań.

```text
1/3  backend — Jaki Stack backendu?
     Propozycja: django   (wykryto: manage.py)
     Opcje: django | django-html | fastapi | flask | none   — albo własnymi słowami
```

Jedno pytanie na wiadomość (narzędzie pytań klienta, jeśli jest — zawsze z opcją wolnej
odpowiedzi). Pusta odpowiedź / „ok" = propozycja. `--yes` = propozycje bez pytania.

**Wolna odpowiedź** mapujesz na opcję z katalogu („mamy Next.js" → `react`, „stary React 17" →
`react@legacy`). Nie ma pasującej opcji → **nie wymyślaj Stacka**: zaproponuj `none` i notkę
w `## Stan implementacji vs instruction-kit` w `.ai/project.md`, a brakujący Stack jako
`@KIT_CMD_PREFIX@create-task` w repo kita.

Po Tierach: pokaż je w jednej linii („backend=`django`, web=`react`, mobile=`none` —
zapisać i iść dalej?"), po akceptacji zapisz **tylko** te trzy klucze w Profilu i wywołaj
`list_questions` ponownie — dopiero teraz katalog pokazuje pytania zależne od Tierów
(warianty, codegen, monorepo, ścieżki). Sekcja „Zapisz bez pytania” (np. `codegen: none` dla gry
bez pary backend + klient) trafia do karty i do Profilu, choć pytania nie zadajesz. Resztę pytań zadajesz tak samo, z numeracją z nowego
katalogu.

Gdzie trafia odpowiedź — linia `Zapis` w katalogu:

| `Zapis` | Co zmieniasz |
| --- | --- |
| klucz Profilu (`backend`, `web`, `mobile`, `codegen`) | Ta jedna linia w Profilu |
| `include:` / `patterns:` / `domains:` (pytania tak/nie) | „tak" → dopisz wpisy do listy w Profilu (bez duplikatów); „nie" → usuń te same wpisy, jeśli są, a pustą listę razem z kluczem |
| `commands:` (`game-commands`, `game-autonomous`) | Profil ma już własną listę → propozycją jest ta lista bez zmian, także przy `--yes`. „tak" → grupy wypisane jawnie, np. `[git, config, tasks]`, w miejsce `all` albo poprzedniej listy; `autonomous` dopisz albo usuń według drugiej odpowiedzi. „nie" na `game-commands` → nie zmieniaj `commands:` i pomiń `game-autonomous` (bez klucza są wszystkie komendy); nigdy pusta lista |
| `game.<klucz>` (`dimension`, `engine`, `editors`, `assets`, `generators`) | `dimension`/`engine`: jedna linia w mapie `game:`. Listy `editors`/`assets`/`generators`: lista to suma wyborów ze wszystkich grup dla tego klucza (wspólne id występują w kilku grupach, np. `kenney`, `quaternius`, `scenario`, `pixellab`, `agent-sprite-forge`, `retro-diffusion`); zapis zmienia tylko id z grup pokazanych użytkownikowi — id usuwasz tylko, gdy odznaczone w każdej pokazanej grupie, w której występuje, a id spoza pokazanych grup zostają w liście bez zmian; grupy bez opcji pomijasz; pusta grupa nie czyści listy; niepusta lista z Profilu jest propozycją (także przy `--yes`); klucz usuwasz albo zapisujesz `[]` dopiero, gdy po scaleniu nie zostało żadne id |
| `paths.<klucz>` (`backend`, `web`, `mobile`, `design-tokens`, `routes-web`, `routes-mobile`) | Linia `<klucz>: <ścieżka>` w mapie `paths:` w Profilu (brak mapy → dodaj ją); pytanie nieaktywne (Tier `none`) → usuń jego linię |
| `merge:` / `gates:` (#776) | Po pytaniach: katalogi auth, płatności i migracji wykryte w repo (bez komponentów UI i kodu generowanego) → propozycja `merge.protected` w karcie; lint/typecheck z workflow → propozycja `gates` (`{paths, run}`); bez wykrycia → bez bloków (lista domyślna kita) |
| `server:` (server-guard na VPS — tylko na życzenie użytkownika) | Sekcja `server` w Profilu (`guard: auto` albo `off`, listy `deny`/`allow`); jedna zmiana przez `@KIT_CMD_PREFIX@kit-project-edit` |

Sekcja `## Układ katalogów` z katalogu to podpowiedź — pokaż ją przy pytaniach `paths-*`
i dopasuj do realnych katalogów repo. Ostrzeżenie (⚠) cytuj użytkownikowi dosłownie.

## FAZA 3 — karta

```text
╭─ KARTA PROJEKTU ─────────────────────────────────────────────╮
.ai/project.profile.yaml
  backend: django        (było: none)
  web: react             (było: none)
  codegen: orval
  include: [arch:docker-structure, arch:taskfile]
  domains: [gamedev]                (tylko gra; Tiery i codegen zwykle none)
  commands: [git, config, tasks]    (tylko gra; + autonomous po osobnym „tak”)
  paths:
    backend: backend/
    web: frontend/web/
Potem: reload_workspace (agenci Tierów, BUGBOT.md), etykiety GitHuba (za zgodą)
╰──────────────────────────────────────────────────────────────╯
Akceptujesz? [tak / zmień N / anuluj]
```

Karta pokazuje **każdą** zmianę, którą zapiszesz — nic spoza karty nie trafia na dysk.
„zmień N" → wracasz do pytania N. Jeśli zmieniono odpowiedź na `game`, wróć do FAZY 2,
zaktualizuj Profil, ponów `list_questions` i ustal ponownie Tiery oraz zależne propozycje.
Pokaż poprawioną kartę. „anuluj" → przywróć oryginalną treść Profilu z FAZY 0, koniec.

## FAZA 4 — zapis i reload

1. Edytuj pliki **linia po linii** — komentarze, kolejność i własne klucze użytkownika
   (`name`, `language`, `clients`, `overlays`, cokolwiek dopisał) zostają. Nie przepisuj pliku
   od zera.
2. MCP `reload_workspace(dry_run=True)`. Błąd (np. nieznany Stack, zły YAML) → przywróć
   oryginalną treść z FAZY 0, pokaż błąd, wróć do karty.
3. Plan pokaż w skrócie (liczby: nowe / nadpisane / usunięte), potem
   `reload_workspace(dry_run=False)`.
4. Kontrola: dla każdego wybranego Tieru `get_bundle` odpowiedniego bundla zawiera moduły
   wybranego Stacka. Nie zawiera → powiedz wprost, nie ukrywaj.
5. Etykiety GitHuba: MCP `ensure_labels(dry_run=True)` — pokaż listę do założenia
   (`type: *`, `bug`/`enhancement`, `scope: *` według Tierów, etykiety stanu) i zapytaj
   o zgodę. Zgoda → `ensure_labels(dry_run=False)`. Brak zgody albo błąd `gh` → pomiń
   i podaj komendę na później: `kit-ai labels --apply`.

## Raport

```markdown
## @KIT_CMD_PREFIX@kit-project-begin OK
- Profil: backend=… web=… mobile=… codegen=… (+ include/patterns/domains/commands)
- .ai/project.md: zmienione sekcje …
- Reload: N nowych, M nadpisanych, K usuniętych
- Etykiety: created N, existing M (albo „pominięte — `kit-ai labels --apply`”)
- Zrestartuj okno klienta (nowi agenci Tierów). Jedna zmiana później: @KIT_CMD_PREFIX@kit-project-edit
```

## Zakazy

- Zapis do `modules/`, `manifest.yaml`, plików kita albo poza repo projektu — nigdy.
- Zapis bez akceptacji karty (wyjątek: `domains` i Tiery po potwierdzeniu w FAZIE 2).
- Wymyślanie Stacka, którego nie ma w opcjach katalogu.
- Przepisywanie Profilu od zera i gubienie kluczy użytkownika.
