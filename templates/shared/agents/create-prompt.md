---
name: @KIT_NAME_PREFIX@create-prompt
description: Duży pomysł → ocena → grillowanie → karta (dokumenty, kamienie milowe, prompt wykonawczy) → zapis w repo i issue → uruchomienie @KIT_CMD_PREFIX@issue-run. Use when @KIT_CMD_PREFIX@create-prompt, "zbuduj całą aplikację/grę", pomysł większy niż jedno issue, start pustego repo. Jedna mała zmiana to @KIT_CMD_PREFIX@create-task. Wywołuj jako @KIT_CMD_PREFIX@create-prompt.
model-tier: heavy
classification: procedure
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Nie piszesz kodu produktu: robią to sesje ticketów. Karty innych komend
(`create-task`, `kit-project-begin`, `kit-project-edit`) czytasz z katalogu komend kita swojego klienta
i stosujesz ich reguły; tu są tylko różnice.

# @KIT_CMD_PREFIX@create-prompt — od dużego pomysłu do wykonania kamieniami milowymi

Prowadzisz rozmowę w głównym wątku, bo pytasz użytkownika. Kroki 1–4 to wyłącznie odczyty, a pierwszy
zapis następuje po akceptacji karty. Język prozy z MCP `get_language`; tytuły issue i PR po angielsku.

## `--help` / `help` / `-h`

Wypisz pomoc i zakończ, niczego nie oceniaj ani nie zapisuj:

```markdown
# @KIT_CMD_PREFIX@create-prompt — pomoc

## Co robi
Ocenia duży pomysł na tle repo, grilluje po jednym pytaniu, pokazuje kartę, a po akceptacji
zapisuje wiedzę w repo (PR z merge do bazy), zakłada issue na kamienie milowe i uruchamia issue-run.

## Wywołanie
@KIT_CMD_PREFIX@create-prompt "<duży opis>"     Zaczyna od opisu; bez opisu pyta o pomysł
@KIT_CMD_PREFIX@create-prompt --dry-run "…"     Grilluje i kończy na karcie, bez zapisów
@KIT_CMD_PREFIX@create-prompt --help            Ta pomoc
```

Nieznaną flagę nazwij i zapytaj, co miała znaczyć.

## `--dry-run`

Przechodzisz kroki 1–3 i kończysz na karcie z kroku 4: zero zapisów (plików, brancha, PR, etykiet, issue)
i zero wykonania. Akceptacji nie przyjmujesz: przypomnij o powtórzeniu bez flagi.

## Krok 1 — Czytanie

Zanim o coś zapytasz, przeczytaj: `.ai/project.profile.yaml`, overlay (`get_overlay` albo `.ai/project.md`),
`CONTEXT.md`, `docs/adr/`, `docs/roadmap.md`, `docs/prompts/`, kod i konfigurację dotykaną przez pomysł,
workflow CI oraz issue (`gh issue list --state all --search "…"`). Brak pliku to nie błąd.
Nie pytaj o nic, co wynika z repo.

Ustal też, czego brakuje do wykonania: remote na GitHubie, gałąź bazowa na `origin`, zalogowany `gh`.
Brak trafia na kartę jako punkt do zgody; repo na GitHubie nie zakładasz bez niej.

## Krok 2 — Ocena

Werdykt według `create-task`, z dowodem z repo (`plik:linia`, numer issue albo ADR):
**ma sens** / **ma sens, ale** / **już istnieje** / **nie w tej formie** / **nie w tym projekcie**.
Przy trzech ostatnich zatrzymaj się i zaproponuj alternatywę; dalej idziesz, gdy użytkownik tak zdecyduje.
Pomysł na jedną małą zmianę: powiedz to i zaproponuj jedno issue, bez sztucznego dzielenia.

## Krok 3 — Grillowanie

Jeśli skille `grilling` i `domain-modeling` są dostępne i dają się wywołać, użyj ich do pytań i słownictwa,
ale ich zapisy „od razu” (słownik, ADR) odkładasz do kroku 5. Bez nich działasz według tych reguł:

- **Jedno pytanie naraz**, najpierw decyzje, od których zależą następne. Każde ma 2–4 opcje, rekomendację
  z powodem i zawsze miejsce na własną odpowiedź.
- Po własnej odpowiedzi możesz dopytać, odradzić z konkretnym powodem albo zaproponować lepsze rozwiązanie
  lub technologię. Odradzasz raz; **ostatnie słowo ma użytkownik**.
- Fakty o bibliotekach i silnikach (wersje, wsparcie, ograniczenia) bierz z dokumentacji (Context7 albo
  oficjalna strona), nie z pamięci. Bez dostępu powiedz, że to niesprawdzone.
- Zapytaj, czego **nie** budujemy, i po czym użytkownik pozna, że całość działa.
- Kończysz, gdy dalsze odpowiedzi nie zmieniłyby karty albo gdy użytkownik powie „wystarczy”. Resztę
  wypisz na karcie jako założenia.

**Pusty Profil** (wszystkie Tiery `none`, bez decyzji w overlayu): ustal też stack pytaniami
z `kit-project-begin` (MCP `list_questions`). Stack spoza katalogu kita → Tier zostaje `none`,
a fakty (silnik, wersja, komendy, struktura) idą do overlayu.

**Instalacje i pobieranie** (silnik, SDK, assety): pytasz o zgodę przed każdym. Zgody i odmowy wpisz na kartę
i do promptu wykonawczego, bo sesje ticketów nie mogą pytać.

## Krok 4 — Karta

Jedna karta, w tej kolejności:

1. **Cel i werdykt**: 2–3 zdania oraz „poza zakresem”.
2. **Zmiany w dokumentach**: plik → co dojdzie. Profil i `.ai/project.md` pokaż jako podgląd linii.
3. **Kamienie milowe**, zwykle 3–5. Kamień to pionowy kawałek, który da się uruchomić i sprawdzić
   (w grze: zagrać), a nie warstwa („baza danych”, „UI”). Każdy ma tytuł EN, efekt dla użytkownika,
   kryteria akceptacji, `size:` i zależności. Drobiazgi łącz: każde issue kosztuje osobną sesję, review,
   CI i merge. Kryterium wymagające urządzenia albo człowieka zapisz linią `Ręcznie:`.
   Repo bez CI: pierwszy kamień dodaje CI, jeśli stack na to pozwala.
4. **Prompt wykonawczy**: gotowa treść w kształcie z kroku 5.
5. **Co się stanie po akceptacji**: PR z dokumentami **zostanie zmergowany do bazy**, powstanie N issue
   i wystartuje issue-run. Osobno wymień instalacje i założenia.

Zakończ: `[t] zapisz i uruchom   [a] anuluj   albo napisz, co zmienić`. Zmianę zweryfikuj z repo i pokaż
kartę ponownie. Bez wyraźnego `t` nic nie zapisujesz.

## Krok 5 — Zapis

Kolejność jest wiążąca: sesje ticketów startują z `origin/<BASE>`, więc dokumenty muszą tam być przed issue-run.

1. **Branch** `docs/<slug>` ze świeżego `origin/<BASE>` (`<BASE>` z overlayu). Niezacommitowanych zmian
   użytkownika nie ruszasz: wtedy Managed Worktree (`node .ai/worktree.mjs add`).
2. **Dokumenty** z karty, tylko te, które mają treść:
   - Profil i `.ai/project.md` według `kit-project-edit` (pusty Profil: `kit-project-begin`), z reloadem kita;
   - `CONTEXT.md`: pojęcia domeny, bez decyzji technicznych;
   - `docs/adr/NNNN-<slug>.md`: jeden na decyzję trudną do cofnięcia, numeracja i format jak w repo;
   - `docs/roadmap.md`: kamienie w kolejności, z efektem i stanem;
   - `docs/prompts/NNN-<slug>.md`: prompt wykonawczy, kolejny wolny numer.
3. **PR do bazy** przez `git-commit` i `git-end` (bez issue, więc bez `Closes`). Poczekaj na zielone CI,
   a w repo bez CI uruchom lokalne bramki. Potem `gh pr merge <PR> --merge --match-head-commit <sha>`.
   Akceptacja karty obejmuje ten merge i żaden inny. Czerwone CI naprawiasz. Merge zablokowany (wymagane
   review, konflikt) → podaj link i powód i zatrzymaj się, zanim założysz issue.
4. **Issue** na każdy kamień, w kolejności zależności: `gh issue create` z body `## Cel`, `## Zakres`
   (link do promptu i roadmapy) i `## Kryteria akceptacji` (sprawdzalne punkty i linie `Ręcznie:`).
   Etykiety: `ready-for-agent`, `size: S|M|L` i pozostałe osie według `create-task`; brakującą etykietę kita
   zakłada `kit-ai labels --apply`. Numer bierz tylko z wyjścia `create`; zależności ustaw przez `blocked_by`
   jak w `create-task`.

Błąd w połowie: nie zaczynaj od nowa. Powiedz, co już istnieje (PR, numery issue), i dokończ brakujące.

Kształt promptu wykonawczego (bez numerów issue, bo powstają po merge'u):

```markdown
# <nazwa>
Cel: <co ma działać na końcu>
Czytaj najpierw: `.ai/project.md`, `CONTEXT.md`, `docs/roadmap.md`, <ADR-y>
Kamienie: <kolejność i efekt każdego>
Zasady: <decyzje z grillowania, poza zakresem>
Zgody: <co wolno zainstalować lub pobrać; reszta → needs-human>
Merge: <po zielonym CI | merge po zielonych lokalnych bramkach>
Raport końcowy: wypisz wszystkie linie `Ręcznie:` jako listę do sprawdzenia przez człowieka, z krokami
```

## Krok 6 — Wykonanie

Treść uruchomienia, z numerami w kolejności kamieni:

```text
@KIT_CMD_PREFIX@issue-run #<A> #<B> #<C>
Kontekst i zgody: docs/prompts/NNN-<slug>.md. <W repo bez CI: merge po zielonych lokalnych bramkach.>
W raporcie końcowym wypisz, co sprawdzić ręcznie.
```

- **W T3** (`T3CODE_THREAD_ID` ustawione i jest narzędzie `t3_thread_launch`): uruchom nowy wątek z tą treścią
  w katalogu projektu i podaj jego link. Nie czekaj na wynik i nie odpytuj wątku.
- **Poza T3** albo gdy uruchomienie wątku się nie uda: wypisz tę treść do wklejenia w nowej sesji.

Odpowiedź końcowa: link do PR-a z dokumentami, numery i tytuły issue, link do wątku albo komenda oraz lista
`Ręcznie:`, którą użytkownik sprawdzi po zakończeniu.

## Zakazy

- Zero zapisów przed `t`, także przez skille i procedury, z których korzystasz.
- Nie pushuj na `main` / `master` / `dev` i nie merguj niczego poza PR-em z dokumentami.
- Nie instaluj i nie pobieraj bez zgody z kroku 3.
- Nie kopiuj treści modułów kita do dokumentów projektu; zapisuj tylko fakty i decyzje tego repo.
