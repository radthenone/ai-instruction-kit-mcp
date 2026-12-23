# Nauka, subagenty i narzędzia

## Teacher: uczy przed kodem

`review-*` sprawdza gotowy diff. `teacher-*` działa **zanim** napiszesz kod. Bierze twoją koncepcję (albo bieżący diff, gdy nie podasz argumentu), tłumaczy, o co naprawdę chodzi, pokazuje do trzech opcji z kosztami i wskazuje **jedną** rekomendację. Zadanie zostawia tobie.

| Komenda | Zakres |
|---|---|
| `teacher-backend` | Django i DRF (opcjonalnie FastAPI, Flask): warstwy, modele, migracje, transakcje, Celery, ACL, pytest |
| `teacher-frontend` | React, React Native, Expo Router (opcjonalnie Angular): stan serwera i klienta, granice komponentów, re-rendery, typy, testy |
| `teacher-architecture` | granice FE i BE, kontrakt API, kiedy **nie** dzielić, infra, Docker i Taskfile, odwracalność decyzji, ADR |
| `teacher-agent` | praca z agentami: skille, worktree, delegacja, `/goal` vs `/loop`, pisanie promptów, spinanie komend kita w jeden przepływ |

Kontrakt: agenci `teacher-*` **nie edytują plików** i nie dają gotowego kodu do wklejenia. Szkic ma najwyżej 20 linii. Nazywają wzorce po imieniu i mówią wprost, gdy koncepcja jest zła. Czytają `get_bundle` i `get_overlay`, więc uczą na twoim stacku.

```text
/kit-ai:teacher-backend czy walidację ceny dać do serializera czy do serwisu
/kit-ai:teacher-frontend                 # bez argumentu: o tym, co masz w git diff
/kit-ai:teacher-architecture czy dodać Redisa pod cache koszyka
```

## Subagenty: cross-review w dwóch oknach

`subagent-backend` i `subagent-frontend` pracują w dwóch oknach naraz. Każdy przegląda swoją część. Raport z jednego okna wklejasz do drugiego.

```text
/kit-ai:subagent-backend przejrzyj zmiany…
# potem wklej raport do /kit-ai:subagent-frontend w drugim oknie
```

## `cleanup`

Szuka zbędnych plików zostawionych po weryfikacji: skryptów scratch, testów ad hoc, zrzutów. Przed usunięciem **pyta o potwierdzenie**. Uruchom go przed `git-commit`, gdy podejrzewasz śmieci w drzewie.

## `issue-stats` i `pr-stats`

- `issue-stats` analizuje otwarte issues pod kątem gotowości do pracy autonomicznej. Daje raport statusu, roadmapę, metodykę per zadanie i segmentację.
- `pr-stats` sprawdza otwarte PR-y: stan CI, ryzyka, konflikty, bazę inną niż gałąź integracyjna i blokery merge.

Nakład w `issue-stats` bierze się z etykiety `size: S|M|L`, a bez niej z liczby kryteriów. W Claude Code obie komendy działają w osobnym kontekście na modelu ze swojej klasy w Profilu ([modele agentów](../konfiguracja/modele-agentow.md)).

Te same raporty z terminala: `kit-ai issue stats` i `kit-ai pr stats`.

### Sekcja 5: plan fal, VPS vs local i rekomendacja uruchomienia

Do raportu `issue-stats` dokleja deterministyczny plan fal z komendy repo kita:

```bash
kit-ai issue waves            # markdown: fale, VPS vs local, kolejność, gotowe komendy
kit-ai issue waves #A #B      # tylko wskazane issues
kit-ai issue waves --format json --host vps   # plan tylko dla VPS-ready (+ waves[].numbers)
kit-ai issue waves --host local               # wszystko (host local wykona też local-only)
```

`kit-ai issue waves` pobiera otwarte issues (`gh`), relacje `blocked_by`, parent/epiki, etykiety (`ready-for-agent`, `needs-local`, `design:*`) oraz ścieżki z sekcji `## Zakres`, a potem grupuje tickety w fale równoległe (brak `blocked_by` i brak przecięć ścieżek) oraz fale szeregowe (kolizja plikowa albo zależność wymusza osobną falę). Issue bez żadnej ścieżki ma nieznany zakres (gołe nazwy plików planner rozwija według `git ls-files`, a te spoza repo pomija), więc dostaje własną falę z powodem `brak ścieżek w ## Zakres — szeregowo`; issue bez sekcji `## Zakres` trafia do ostrzeżeń planu (`warnings` w JSON) z sugestią uzupełnienia jej przez `/kit-ai:create-task`. Nakład liczy z `## Kryterium ukończenia` i `## Plan skrócony`, nie tylko z „Kryteriów akceptacji”; review domenowe dobiera do faktycznych Tierów Profilu (przy samych `none` zostaje tylko `review-bugbot`).

Wynik ma cztery części — w raporcie `issue-stats` ujmij go jako sekcję 5 „Plan fal, VPS vs local i rekomendacja uruchomienia” (albo wskaż `kit-ai issue waves` jako źródło planu):

### Fale

Tabela `Fala | Tryb | Issues | Host | Ścieżki zakresu` — fale równoległe i szeregowe z numerami ticketów. Numeracja fal i numery w falach przejmujesz bez przeliczania; tickety spoza planu (zmergowane, etykieta blokująca, brak `ready-for-agent`, issue nadrzędne z sub-issues (i zależne od niego), cykl `blocked_by`, numer nieistniejący) lądują w sekcji „Odrzucone z planu” z powodem.

### VPS vs local

Ocena per issue: **VPS-ready** albo **local-only** wraz z powodem (`needs-local`, `design:*` bez speca w `docs/design/*.md`; w repo kita dodatkowo zmiany objęte `tests/fixtures/reload_snapshot.json` oraz issue bez żadnej ścieżki w `## Zakres`, bo nieznany zakres może wymagać reloadu i snapshotu). Flaga `--host vps` odrzuca local-only do `excluded` (zależne od nich też wypadają z planu); `--host local` planuje wszystko; `auto` tylko klasyfikuje, bez filtrowania (w raporcie: „bezpieczne na VPS”).

### Kolejność krok po kroku

Numerowana lista ticketów w kolejności wynikającej z zależności i nakładu — to jest kolejność zwykłego, szeregowego `issue-run`. Fale powyżej mówią, które tickety mogą iść równolegle naraz, a kolejność mówi, w jakiej kolejności idą PR-y w kolejce merge.

### Gotowe komendy uruchomienia

Dwie komendy copy-paste dla tego samego planu: `issue-run` (szeregowo, także w nocy) i `wave-run` (fale równoległe, fala po fali, T3 Code). Sam planner fal w T3 Code nie wykonuje — to robią tryby uruchomienia; planner tylko je układa.

### Od `issue-stats` do uruchomienia: przykłady

Domyślnie, z `targets:`/`agents:` Profilu (model i effort dziedziczy target `targets.<klient>.<tier>` z tieru wynikającego z rozmiaru ticketu):

```text
/kit-ai:issue-run #150 #151
/kit-ai:wave-run #150 #151
```

Z jednorazowym nadpisaniem implementacji albo review (reszta z Profilu):

```text
/kit-ai:wave-run #150 #151 implementacja: target antigravity.light
/kit-ai:wave-run #150 #151 implementacja: target opencode:<model-id>@high
/kit-ai:wave-run #150 #151 review: none
```

Z `#N` przed nadpisaniem dotyczy ono tylko ticketu N. Składnia jest wspólna dla `issue-run` i `wave-run`:

```text
/kit-ai:issue-run #150 #151 implementacja: target antigravity.light #151 review: target claude.heavy
/kit-ai:wave-run #150 #151 #150 implementacja: target claude:claude-opus-5-6@medium
```

Szczegóły trybów: [`issue-run`](issue-run.md) i [`wave-run`](wave-run.md).

## `kit-retro`

Skill, który klasyfikuje znaleziska z analizy sesji: do kitu, projektu, agenta albo zewnętrzne. Nic nie zmienia i nie zakłada issue bez akceptacji. Szczegóły i komendy `kit-ai retro`: [Retro](../diagnostyka/retro.md).
