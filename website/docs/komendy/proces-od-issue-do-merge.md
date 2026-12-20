# Proces od issue do merge

Cała droga zmiany w projekcie z kitem: od pomysłu przez issue do merge. Dwa warianty: jedna zmiana w jednym wątku T3 Code (z Tobą) albo lista issue przez [`issue-run`](issue-run.md) (bez Ciebie). Obie drogi używają tych samych komend i tych samych zasad.

## Zasady, które trzymają koszt i jakość

1. **Jeden wątek = jedna zmiana albo jedna noc.** Nie kontynuuj starego wątku nową pracą: każda tura czyta całą historię. Po skończonej pracy wątek archiwizujesz.
2. **Issue ma kryteria i rozmiar.** Sekcja `Kryterium ukończenia` i etykieta `size: S|M|L` (nadaje je `create-task`). Bez kryteriów agent nie startuje.
3. **Review nie produkuje issue.** Potwierdzone High/Medium poprawiasz w tym samym PR. Low/Minor ląduje w opisie PR. Jeśli chcesz, raz w tygodniu zbierasz je w jedno issue „polish”.
4. **Bramki przed pushem.** `kit-ai gates --run` uruchamia testy przypisane do zmienionych ścieżek (overlay `## Bramki po ścieżkach`), więc CI nie czerwieni się po fakcie.
5. **Maks. 2 rundy poprawek** po review i 2 po CI. Potem decyzja człowieka, nie kolejna runda.

## Wariant A: jedna zmiana w jednym wątku T3

Nowy wątek w projekcie (tryb worktree), wklej i uzupełnij `<…>`:

```text
Repo <owner>/<repo>, baza dev. Odpowiadaj po polsku; tytuły issue/PR i branche po angielsku.

Zadanie: <opis pomysłu albo #N istniejącego issue>

Kroki, po kolei, bez pomijania:
1. Brak issue → /kit-ai:create-task "<opis>": karta z kryteriami ukończenia, etykietą size: i stanem
   ready-for-agent. Pokaż kartę i załóż issue po mojej akceptacji.
2. /kit-ai:git-start #<N>
3. Implementacja test-first według kryteriów #<N> (/tdd albo /implement). Commit po każdym zielonym
   kroku przez /kit-ai:git-commit.
4. kit-ai gates --run — czerwone poprawiasz do zielonego.
5. Review wg rozmiaru: size: S → bez review; M → /kit-ai:review-bugbot; L → /kit-ai:review-bugbot
   i /kit-ai:review-security. Poprawiasz tylko potwierdzone High/Medium (z testem), resztę wpisujesz do
   opisu PR. Nie zakładasz nowych issue z uwag review.
6. /kit-ai:git-end, potem watch_pull_request. Czerwone CI naprawiasz, maks. 2 rundy.
7. Po zielonym CI pokaż mi podsumowanie. Merge (gh pr merge <PR> --merge) dopiero po mojej zgodzie.
```

## Wariant B: lista issue przez `issue-run`

**Za dnia — planowanie (z Tobą):**

1. Grill pomysłu: `/grill-me` albo `/grill-with-docs` (decyzje, zakres, ryzyka).
2. Specyfikacja i podział: `/to-spec`, potem `/to-tickets`, albo `/kit-ai:create-task` dla pojedynczych issue. Każde issue: kryteria, `size:`, `ready-for-agent`, relacje `blocked_by`.
3. Podgląd planu nocy bez zapisu:

   ```text
   kit-ai run plan #150 #151 #152
   ```

   Sprawdzasz rozmiary, kolejność i pominięcia. Złe rozmiary poprawiasz etykietą `size:`.

**W nocy — wykonanie (bez Ciebie):** nowy wątek w projekcie, jedna wiadomość:

```text
/kit-ai:issue-run #150 #151 #152
```

Opcje: `bez merge` (rano mergujesz sam), `review: target claude.heavy` (mocniejsze review dla całej nocy), `godzin: 6`. Komputer z T3 musi działać do rana.

**Rano — odbiór:**

1. Ostatnia wiadomość wątku to `ISSUE-RUN REPORT`: stan każdego ticketu, PR, model, rundy, pominięcia.
2. Issue z `needs-human` mają komentarz z pytaniami. Odpowiadasz, przełączasz z powrotem na `ready-for-agent` i dajesz je do następnej nocy.
3. Wątek nocy archiwizujesz.

Za dnia z Tobą w wątku, kilka niezależnych issue naraz: [`/kit-ai:wave-run #150 #151`](wave-run.md).

## Jak dobrać model

Model wybiera Profil (`targets` w `.ai/project.profile.yaml`), a rozmiar decyduje tylko o review. Domyślnie implementacja idzie na tierze `standard`, review M na `standard`, review L na `heavy`. Zmiany per projekt: blok `sizes:` w Profilu ([issue-run](issue-run.md#rozmiar-ticketu)).
