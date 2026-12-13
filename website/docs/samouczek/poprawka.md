# Poprawka: zmiana tego, co już działa

Ta strona pokazuje, jak kit prowadzi zmianę czegoś, co już istnieje w sklepie „Lumen”. Są trzy przypadki: błąd, wygląd i zmiana decyzji. Zakładamy, że [projekt jest już skonfigurowany](projekt.md) i że katalog z [nowego pomysłu](nowy-pomysl.md) już działa.

W sekcji „Ręcznie” idziesz krok po kroku, komenda po komendzie. W sekcji „Agentowo” każdy przypadek to jedna wiadomość w T3 Code, a noc robi resztę. Obie wersje kończą się tym samym, co widzi zespół w repo: PR z testem, nowym ADR albo zapisanym odstępstwem.

## Ręcznie

Ty wybierasz przypadek i wpisujesz komendy w swoim tempie. Najpierw zdecyduj, czego dotyczy zmiana: objawu, wyglądu czy decyzji.

### 1. Błąd: diagnoza objawu

**Co robisz:** w wątku T3 Code, w repo Lumen, opisujesz objaw. Gdy nie wiesz, skąd błąd, prosisz o diagnozę:

```text
Na drugiej stronie listy produkty się powtarzają. Zdiagnozuj to: /diagnosing-bugs
```

**Co się dzieje:** `/diagnosing-bugs` prowadzi pętlę diagnozy trudnego błędu albo spadku wydajności. Najpierw ustala objaw i przyczynę, a dopiero potem proponuje zmianę.

**Dlaczego tak:** poprawka napisana na ślepo często leczy objaw. Najpierw wiadomo, co się psuje i gdzie.

**Czemu nie inaczej:** od razu [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task) daje kartę z domysłem przyczyny. Gdy przyczyna jest oczywista, na przykład zły numer strony w zapytaniu, pomijasz diagnozę i przechodzisz do kroku 2.

**Więcej:** [`/diagnosing-bugs` i inne skille spoza kita](../start/narzedzia-zewnetrzne.md).

### 2. Błąd: karta `type: fix` i test najpierw

**Co robisz:** zakładasz kartę przez [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task):

```text
/kit-ai:create-task "Produkty powtarzają się na drugiej stronie listy w kategorii"
```

Na karcie typ ustawiasz na `type: fix`. Po akceptacji test odtwarzający błąd piszesz pierwszy, przez [`/tdd`](../start/narzedzia-zewnetrzne.md), i widzisz go czerwonym, zanim powstanie poprawka.

**Co się dzieje:** kit zadaje pytania o zakres, pokazuje kartę i po akceptacji zakłada issue. Typ `fix` daje kategorię karty `bug` i commity `fix:`.

**Dlaczego tak:** test, który odtwarza błąd, dowodzi, że poprawka coś zmienia. Zostaje w repo i pilnuje, żeby błąd nie wrócił.

**Czemu nie inaczej:** poprawka bez czerwonego testu pokazuje tylko, że kod się zmienił, a nie że błąd zniknął.

**Więcej:** [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task), [`/tdd`](../start/narzedzia-zewnetrzne.md).

### 3. Błąd: gałąź, commit, review i PR

**Co robisz:** w repo Lumen, dla karty z kroku 2:

```text
/kit-ai:git-start #N
```

Po poprawce i zielonym teście:

```text
/kit-ai:git-commit
/kit-ai:review-bugbot
/kit-ai:git-end
```

**Co się dzieje:** [`/kit-ai:git-start`](../komendy/git.md#git-start) zakłada gałąź z numerem issue. [`/kit-ai:git-commit`](../komendy/git.md#git-commit) robi commit Conventional z diffa. [`/kit-ai:review-bugbot`](../komendy/review.md) sprawdza zmianę regułami projektu. [`/kit-ai:git-end`](../komendy/git.md#git-end) wypycha gałąź i otwiera PR z `Closes #N`.

**Dlaczego tak:** każdy krok zostawia ślad w PR-ze: co się zmieniło, po co i jak to sprawdzono.

**Czemu nie inaczej:** gałęzi `dev` nie pushujesz bezpośrednio, bo jest chroniona. Poprawka i tak wchodzi przez PR z zielonym CI.

**Więcej:** [Git: start, check, commit, end](../komendy/git.md).

### 4. Wygląd: audyt designu

**Co robisz:** w repo Lumen uruchamiasz [`/kit-ai:design-audit`](../design/komendy.md#design-audit). Zaczynasz od audytu, bo wygląd ma dwie strony: kod i Claude Design.

```text
/kit-ai:design-audit
```

**Co się dzieje:** audyt porównuje kod z artefaktami designu i daje trzy listy: co jest w kodzie, a brakuje w designie; co jest w designie, a brakuje w kodzie; oraz konflikty. Każda pozycja ma dowód i akcję, a raport trafia do `docs/design/audit.md`.

**Dlaczego tak:** zanim zmienisz kolor, trzeba wiedzieć, czy wygląd wyznacza design, czy kod. Tę fazę pokazuje pole `visual` w `.ai/design.json`.

**Czemu nie inaczej:** poprawka tylko w kodzie rozjedzie kod z designem, gdy faza to `visual: design`.

**Więcej:** [Synchronizacja z designem](../design/synchronizacja.md).

### 5. Wygląd: pull albo push, zależnie od fazy

**Co robisz:** po audycie wybierasz komendę według tego, gdzie powstała zmiana i w jakiej jest fazie:

| Zmiana | Faza | Komenda |
|---|---|---|
| w Claude Design | `visual: design` | [`/kit-ai:design-files pull`](../design/komendy.md#design-files), czyli PR z tokenami do repo |
| token w kodzie | `visual: design` | [`/kit-ai:design-files push`](../design/komendy.md#design-files), po akceptacji karty |
| w Claude Design | `visual: code` | decyzja `D<n>` po [`/grill-me`](../start/narzedzia-zewnetrzne.md) |
| tokenu brakuje w kodzie | `visual: code` | issue `design: tokens` przez [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task) |

**Co się dzieje:** `design-files push` pokazuje kartę z inwentarzem i zapisuje dopiero po akceptacji. Token zmieniony w design systemie po ostatniej synchronizacji nie jest nadpisywany, tylko pokazany na karcie. `design-files pull` przygotowuje PR z tokenami do repo.

**Dlaczego tak:** w `visual: design` wygląd wyznacza Claude Design, więc zmiany z designu płyną do repo, a tokeny z kodu trafiają do design systemu bez nadpisywania cudzych zmian. W `visual: code` po zamrożeniu wygrywa kod.

**Czemu nie inaczej:** ręczna zmiana w design systemie omija kartę z inwentarzem, czyli to, co chroni przed nadpisaniem.

**Więcej:** [Synchronizacja z designem](../design/synchronizacja.md).

### 6. Zmiana decyzji: przepytanie

**Co robisz:** w wątku T3 Code, zanim cokolwiek zmienisz:

```text
Chcę nieskończone przewijanie zamiast przycisku „następna strona”. Przepytaj mnie o to: /grill-me
```

**Co się dzieje:** [`/grill-me`](../start/narzedzia-zewnetrzne.md) zadaje pytania o koszty zmiany, o to, co zostaje, i o to, co się cofa, aż zakres jest jasny. Z odpowiedzi wynika nowy ADR.

**Dlaczego tak:** przepytanie zamienia pomysł w decyzję z uzasadnieniem. Bez tego zmiana opiera się na przekonaniu jednej osoby.

**Czemu nie inaczej:** zmiana po cichu w kodzie zostawia dwie prawdy: stary ADR i nowy kod. Następna osoba nie wie, która obowiązuje.

**Więcej:** [Decyzje ADR](../koncepcja/decyzje-adr.md).

### 7. Zmiana decyzji: ADR, odstępstwo i karty

**Co robisz:** piszesz nowy ADR w repo Lumen, a w starym dopisujesz, że został zastąpiony przez nowy. Potem wybierasz to, co pasuje do sporu:

- zmiana dotyczy designu w `visual: code`: zapisujesz wyjątek jako decyzję designu `D<n>` w `decisions` w `.ai/design.json`,
- spór dotyczy reguły modułu kita: uruchamiasz [`/kit-ai:kit-project-edit`](../komendy/zadania-i-konfiguracja.md#kit-project-edit) z opisem sporu i wybierasz odstępstwo. Nie edytujesz `.ai/project.md` ręcznie.

Na koniec rozbijasz zmianę na karty:

```text
/kit-ai:create-task --split
```

**Co się dzieje:** `/kit-ai:kit-project-edit` pyta o regułę i uzasadnienie, a potem zapisuje odstępstwo w sekcji „Odstępstwa od modułów” w `.ai/project.md`. Moduły kita się nie zmieniają. `--split` rozbija zmianę na osobne karty w pionie, tak jak w [nowym pomyśle](nowy-pomysl.md).

**Dlaczego tak:** wyjątek zapisany w repo jest widoczny dla zespołu i dla agenta. Karty w pionie mogą iść do PR-ów po kolei.

**Czemu nie inaczej:** ręczna edycja `.ai/project.md` omija wywiad, który zapisuje uzasadnienie wyjątku.

**Więcej:** [Overlay](../konfiguracja/overlay.md), [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task).

## Agentowo

Piszesz w T3 Code, a noc robi resztę. Karty i decyzje musisz mieć wcześniej, z kroków 2, 6 i 7 w sekcji „Ręcznie”. Noc nie pyta: zostawia `needs-human` albo `skipped`, a raport czeka rano.

### 8. Błąd: noc z kartą

**Co robisz:** w nowym wątku T3 Code, w repo Lumen, dla karty `type: fix` z etykietą `ready-for-agent`:

```text
/kit-ai:night-run #N
```

**Co się dzieje:** [`/kit-ai:night-run`](../komendy/praca-nocna-i-headless.md#night-run) bierze kartę, zaczyna od testu odtwarzającego błąd i robi poprawkę na osobnej gałęzi. Gdy testy i CI są zielone, merguje PR i zamyka issue. Gdy coś blokuje, zostawia `needs-human` z komentarzem na karcie.

**Dlaczego tak:** nocą nikt nie czeka na wynik. Rano jest PR z testem albo jasny powód, czemu go nie ma.

**Czemu nie inaczej:** kartę bez znanej przyczyny lepiej zdiagnozować w dzień (krok 1), zanim trafi do nocy.

**Więcej:** [Praca nocna i headless](../komendy/praca-nocna-i-headless.md).

### 9. Wygląd: tokeny zostają dla człowieka

**Co robisz:** w T3 Code piszesz:

```text
Uruchom /kit-ai:design-audit i załóż karty dla różnic z akcją issue.
```

**Co się dzieje:** agent uruchamia audyt i zakłada karty z etykietą `design: layout` (układ ekranu) albo `design: tokens` (tokeny). Noc bierze kartę `design: layout`, gdy spec layoutu jest już na bazie. Kartę `design: tokens` pomija z wpisem `skipped: design: tokens`. Gdy zmergowany PR zmienił paczkę tokenów, raport pisze „wymaga design-files push”, a push uruchamia człowiek.

**Dlaczego tak:** tokeny zmieniają paczkę, którą czyta design system. Zapis do niego robi człowiek: `design-files push` albo wbudowany `/design-sync`, który uruchamia tylko człowiek w swojej sesji.

**Czemu nie inaczej:** noc mogłaby zmienić tokeny sama, ale wtedy zapis do design systemu przechodziłby bez człowieka, a kit tego nie przewiduje.

**Więcej:** [Komendy designu i bramki night-run](../design/komendy.md).

### 10. Zmiana decyzji: przepytanie przed nocą

**Co robisz:** w wątku T3 Code, zanim noc dostanie kartę:

```text
Przepytaj mnie o zmianę przycisku „następna strona” na przewijanie: /grill-me. Po pytaniach napisz ADR i rozbij zmianę: /kit-ai:create-task --split
```

**Co się dzieje:** `/grill-me` pyta, aż zakres jest jasny. Potem agent pisze nowy ADR, oznacza stary jako zastąpiony i zakłada karty. Odstępstwo od reguły modułu zapisuje [`/kit-ai:kit-project-edit`](../komendy/zadania-i-konfiguracja.md#kit-project-edit), nie ręcznie w `.ai/project.md`.

**Dlaczego tak:** agent bez pytań zgadnąłby decyzję. Przepytanie zamienia ją w odpowiedzi, a karty dostają jasne kryteria.

**Czemu nie inaczej:** noc nie zmienia decyzji i nie pyta. Gdy karta wymaga wyboru, zostaje `needs-human` z pytaniem, zamiast wyboru architektury zrobionego po cichu.

**Więcej:** [`/grill-me`](../start/narzedzia-zewnetrzne.md), [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task).

## Którą ścieżkę wybrać

| Objaw | Przypadek | Pierwsza komenda |
|---|---|---|
| Na drugiej stronie listy produkty się powtarzają | Błąd | [`/diagnosing-bugs`](../start/narzedzia-zewnetrzne.md), gdy przyczyna niejasna; inaczej [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task) z `type: fix` |
| Przyciski za małe, kolor akcentu za ciemny | Wygląd | [`/kit-ai:design-audit`](../design/komendy.md#design-audit) |
| Chcę nieskończone przewijanie zamiast przycisku „następna strona” | Zmiana decyzji | [`/grill-me`](../start/narzedzia-zewnetrzne.md) |

## Co zapamiętać

- Najpierw objaw, potem komenda: błąd diagnozujesz, zanim poprawisz kod.
- Test odtwarzający błąd piszesz pierwszy. Bez czerwonego testu nie wiadomo, czy poprawka coś zmieniła.
- Pole `visual` w `.ai/design.json` mówi, kto wyznacza wygląd: design czy kod.
- Odstępstwo od reguły modułu zapisuje `/kit-ai:kit-project-edit` w `.ai/project.md`, nie ręcznie.
- Noc nie pyta. Pomija `design: tokens` i zostawia `needs-human` albo `skipped`, a raport czeka rano.
