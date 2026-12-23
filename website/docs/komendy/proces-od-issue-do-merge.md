# Proces od issue do merge

Ta strona opisuje całą drogę zmiany w projekcie z kitem, w pięciu etapach: analiza, tworzenie issue, wykonanie, zakończenie i wydanie. Każdy etap ma dwie drogi:

- **Bez `issue-run`.** Prowadzisz pracę sam, w wątku T3 Code, i zatwierdzasz kroki.
- **Z [`issue-run`](issue-run.md).** Orkiestrator przerabia listę issue bez Ciebie, w nocy albo w dzień.

Obie drogi używają tych samych komend, zasad i bramek.

## Mapa procesu

| Etap | Bez `issue-run` (Ty w wątku) | Z `issue-run` (bez Ciebie) |
| --- | --- | --- |
| 1. Analiza | `/kit-ai:issue-stats`, `kit-ai issue waves` | to samo, a do tego `kit-ai run plan` jako podgląd kolejki |
| 2. Tworzenie issue | `/grill-me`, `/to-spec` i `/to-tickets` albo `/kit-ai:create-task` | to samo; issue musi mieć `ready-for-agent` |
| 3. Wykonanie | jedna wiadomość w wątku (wariant A) albo [`/kit-ai:wave-run`](wave-run.md) dla kilku issue naraz | `/kit-ai:issue-run #A #B …` |
| 4. Zakończenie | merge po zielonym CI za Twoją zgodą, zamknięcie issue | merge robi orkiestrator, Ty czytasz `ISSUE-RUN REPORT` |
| 5. Wydanie | PR `dev → master` i merge commitem | to samo |

## Zasady, które trzymają koszt i jakość

1. **Jeden wątek to jedna zmiana albo jedna noc.** Nie kontynuuj starego wątku nową pracą, bo każda tura czyta całą historię. Po skończonej pracy archiwizujesz wątek.
2. **Issue ma kryteria i rozmiar.** Sekcję `Kryterium ukończenia` i etykietę `size: S|M|L` nadaje `create-task`. Bez kryteriów agent nie startuje.
3. **Rozmiar wybiera review, nie model.** Implementacja zawsze idzie na tierze `standard`. Review dostaje każdy rozmiar, a rozmiar wybiera zestaw agentów: S `review-bugbot`, M także `review-edge`, L także `/open-code-review-delegate`. Model agenta review to jego klasa w `agents:` Profilu.
4. **Review nie produkuje issue.** Potwierdzone uwagi High i Medium poprawiasz w tym samym PR. Low i Minor lądują w opisie PR.
5. **Bramki przed pushem.** `/kit-ai:git-end` (a w nocy sesja ticketu) uruchamia `kit-ai gates --run`: sprawdzenia przypisane do zmienionych ścieżek (blok `gates:` w Profilu). Samo `kit-ai gates` bez `--run` pokazuje, które bramki obejmą zmianę i czy przejdzie auto-merge. Dzięki temu CI nie wykrywa błędów dopiero po pushu. Bramka z `host: local`, np. smoke `task backend:run && curl -fsS http://127.0.0.1:8020/health/`, działa tylko na Twoim komputerze, a na VPS jest pomijana z adnotacją „weryfikuje CI” ([przykład](issue-run.md#bramka-tylko-na-jednym-hoscie)).
6. **Maks. 2 rundy poprawek** po review i 2 po CI. Potem decyduje człowiek, a nie kolejna runda.

## 1. Analiza: co jest do zrobienia

Zaczynasz od stanu backlogu, a nie od pierwszego issue z listy:

```text
/kit-ai:issue-stats
```

Raport pokazuje gotowość każdego issue (kryteria, etykiety, zależności), roadmapę i proponowaną metodykę. Kończy się planem fal z gotowymi komendami `issue-run` i `wave-run`. Sam plan fal, bez całego raportu, daje komenda w terminalu:

```text
kit-ai issue waves              # wszystkie ready-for-agent
kit-ai issue waves #150 #151    # tylko wskazane
```

Przed oddaniem listy agentowi sprawdzasz, co faktycznie wykona:

```text
kit-ai run plan #150 #151 #152
```

Wynik pokazuje bazę, kolejność po `blocked_by`, rozmiar każdego issue (z etykiety albo z heurystyki), model implementacji i review. Pokazuje też pominięcia z powodem: `needs-local` na VPS (bez `--local-env`), brak speca designu, tokeny czekające na otwarte issue, ticket z innej nocy, issue nadrzędne z sub-issues (także gdy wszystkie dzieci są zamknięte: sprawdź je i zamknij ręcznie). Plan niczego nie zapisuje. Zły rozmiar poprawiasz etykietą `size:`, a brakujące kryteria uzupełniasz w issue.

## 2. Tworzenie issue

1. **Grill pomysłu**, gdy zakres jest niejasny: `/grill-me`, albo `/grill-with-docs`, gdy pytania dotyczą istniejących ADR i glosariusza. Oczywistą poprawkę możesz od razu opisać w karcie.
2. **Karta albo podział:**
   - jedna zmiana: `/kit-ai:create-task "<opis>"`;
   - większa funkcja: `/to-spec`, potem `/to-tickets`. Każdy ticket dostaje relację `blocked_by`, a kontrakt API idzie pierwszy;
   - cała aplikacja albo duży pomysł: `/kit-ai:create-prompt "<opis>"` grilluje, zapisuje dokumenty, zakłada issue na kamienie milowe i uruchamia `issue-run`.
3. **Gotowość:** każde issue ma kryteria, `size:` i stan `ready-for-agent`. Niejasne issue oznaczasz `needs-info`, a issue tylko dla człowieka `ready-for-human`.

Rozmiar dobierasz po ryzyku, nie po liczbie linii. Auth, ACL, płatności, migracje i bezpieczeństwo to zawsze `L`. Docs, chore i testy z jednym albo dwoma kryteriami to `S`.

## 3a. Wykonanie bez `issue-run`

### Jedna zmiana w jednym wątku T3

Otwierasz nowy wątek w projekcie (tryb worktree), wklejasz poniższą treść i uzupełniasz `<…>`:

```text
Repo <owner>/<repo>, baza dev. Odpowiadaj po polsku; tytuły issue/PR i branche po angielsku.

Zadanie: <opis pomysłu albo #N istniejącego issue>

Kroki, po kolei, bez pomijania:
1. Brak issue → /kit-ai:create-task "<opis>": karta z kryteriami ukończenia, etykietą size: i stanem
   ready-for-agent. Pokaż kartę i załóż issue po mojej akceptacji.
2. /kit-ai:git-start #<N>
3. Implementacja test-first według kryteriów #<N> (/tdd albo /implement). Commit po każdym zielonym
   kroku przez /kit-ai:git-commit.
4. Review wg rozmiaru: size: S → /kit-ai:review-bugbot; M → także /kit-ai:review-edge; L → także
   /open-code-review-delegate. Poprawiasz tylko potwierdzone High/Medium (z testem), resztę wpisujesz do
   opisu PR. Nie zakładasz nowych issue z uwag review.
5. /kit-ai:git-end (sam uruchamia bramki przed pushem; czerwone poprawiasz do zielonego), potem
   watch_pull_request. Czerwone CI naprawiasz, maks. 2 rundy.
6. Po zielonym CI pokaż mi podsumowanie. Merge (gh pr merge <PR> --merge) dopiero po mojej zgodzie,
   potem gh issue close <N> (baza dev nie zamyka issue sama).
```

Te same kroki możesz wpisywać ręcznie, komenda po komendzie: sekcja „Bez `issue-run`” na stronie [`issue-run`](issue-run.md).

### Kilka niezależnych issue naraz, za dnia

```text
/kit-ai:wave-run #150 #151 #152
```

`wave-run` pokazuje plan fal i czeka na `[t] start`. Każde issue robi w osobnym worktree, a PR-y merguje po kolei. Przy wątpliwości pyta Ciebie w wątku. Działa tylko w T3 Code. Szczegóły: [`wave-run`](wave-run.md).

## 3b. Wykonanie z `issue-run`

Otwierasz nowy wątek w projekcie i wysyłasz jedną wiadomość:

```text
/kit-ai:issue-run #150 #151 #152
```

Bez listy orkiestrator bierze kolejkę `ready-for-agent`. Opcje:

- `bez merge`: PR-y zostają otwarte, a merge robisz rano sam;
- `review: target claude.heavy`: mocniejsze review dla wszystkich ticketów;
- `godzin: 6`: sufit nocy (domyślnie 8 h);
- `ctx: b`: druga, równoległa noc w tym samym repo.

W T3 Code orkiestrator obsługuje każdy ticket tak samo:

1. Deleguje ticket do świeżej sesji w osobnym worktree.
2. Robi review według rozmiaru.
3. Obserwuje PR (`watch_pull_request`).
4. Merguje po zielonym CI, o ile `kit-ai gates` pozwala na auto-merge. Ścieżki chronione (`merge.protected` w Profilu, domyślnie auth, ACL, płatności, migracje, workflowy CI i `.env*`) dostają dodatkowe `review-security` i merge idzie dalej; tylko przy `merge.protected_mode: human` PR czeka na człowieka.

Co godzinę tick (`schedule_task`) sprawdza stan nocy i budzi wątek, który się zatrzymał. Komputer z T3 musi działać i nie usypiać do końca nocy.

Problem, którego orkiestrator nie rozwiąże, kończy się statusem `needs-human`: komentarzem na issue z pytaniami i etykietą `ready-for-human`. Tickety zależne od niego są pomijane, a niezależne idą dalej.

## 4. Zakończenie

**Bez `issue-run`:** PR ma zielone CI, review według rozmiaru jest zrobione, a tabela Spec nie ma wiersza `niespełnione`. Wtedy:

```text
gh pr merge <PR> --merge
gh issue close <N> --comment "Zmergowane w #<PR>"
```

**Z `issue-run`:** ostatnia wiadomość wątku to `ISSUE-RUN REPORT`. Tabela ma kolumny: numer, rozmiar, stan, PR, model implementacji, review, rundy i uwagi. Pod nią są sekcje: pominięte z powodem, linia „wymaga design-files push” i przekazania między ticketami. Wtedy:

1. `merged`: nic nie robisz, bo issue jest zamknięte z linkiem do raportu końcowego na PR.
2. `needs-human`: odpowiadasz na pytania z komentarza, przełączasz issue z powrotem na `ready-for-agent` i dajesz je do następnej nocy.
3. Pominięte z powodem (`needs-local`, spec designu, tokeny): robisz je ręcznie albo uzupełniasz to, czego brakuje.
4. Wątek nocy archiwizujesz.

Gdy noc się przerwie, ponowne `/kit-ai:issue-run` z tymi samymi numerami ją wznawia. Stan wraca z `state.json`, a nie z historii wątku. Podgląd stanu w terminalu:

```text
kit-ai run show --ctx <katalog nocy>
kit-ai run report --ctx <katalog nocy>
```

## 5. Wydanie: `dev → master`

Gdy `dev` ma zestaw zmian do wydania:

```text
gh pr create --base master --head dev --title "release: merge dev into master"
gh pr merge <PR> --merge          # po zielonym CI
```

Wydanie mergujesz **merge commitem**, nigdy squashem. Squash tworzy na `master` commit, którego `dev` nie zna, i następne wydanie kończy się konfliktem.

## Jak dobrać model

Model wybiera Profil (`targets` w `.ai/project.profile.yaml`), a rozmiar decyduje tylko o zestawie agentów review. Domyślnie implementacja idzie na tierze `standard`, a każdy agent review na swojej klasie z `agents:` (`review-bugbot` i `review-edge` na `standard`, `/open-code-review-delegate` na `heavy`). Ustawienia per projekt zmieniasz blokiem `sizes:` w Profilu ([issue-run](issue-run.md#rozmiar-ticketu)). Porażka wykonawcy (limit, błąd providera, sesja bez hand-backu, utknięcie, niedostępny model) przełącza na następny wpis łańcucha zapasowego targetu ([modele agentów](../konfiguracja/modele-agentow.md)).
