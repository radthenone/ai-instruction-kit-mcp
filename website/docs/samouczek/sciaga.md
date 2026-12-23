# Ściąga: cel → komendy

Wybierz cel z tabeli i wpisuj komendy po kolei w T3 Code. Każda komenda ma link do opisu, a każdy wiersz do strony scenariusza z pełnym przebiegiem. Ściąga nie zastępuje tych stron. Pokazuje, którą drogą iść. W innym kliencie przedrostek jest inny, zob. [Klienci](../konfiguracja/klienci.md).

## Cele i komendy

| Cel | Komendy po kolei | Ręcznie czy agentowo | Link do strony samouczka |
| --- | --- | --- | --- |
| Nowa funkcja | [`/grill-me`](../start/narzedzia-zewnetrzne.md), gdy zakres niejasny → [`/kit-ai:create-task --split`](../komendy/zadania-i-konfiguracja.md#create-task) → [`/kit-ai:git-start`](../komendy/git.md#git-start) → [`/tdd`](../start/narzedzia-zewnetrzne.md) → [`/kit-ai:git-commit`](../komendy/git.md#git-commit) → [`/kit-ai:review-bugbot`](../komendy/review.md) → [`/kit-ai:git-end`](../komendy/git.md#git-end) | Ręcznie. W nocy tylko karta z etykietą `ready-for-agent`. | [Nowy pomysł](nowy-pomysl.md) |
| Poprawka błędu | [`/diagnosing-bugs`](../start/narzedzia-zewnetrzne.md) → [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task) (karta `type: fix`) → [`/tdd`](../start/narzedzia-zewnetrzne.md) (test odtwarzający błąd) → [`/kit-ai:git-start`](../komendy/git.md#git-start) → [`/kit-ai:git-commit`](../komendy/git.md#git-commit) → [`/kit-ai:review-bugbot`](../komendy/review.md) → [`/kit-ai:git-end`](../komendy/git.md#git-end) | Ręcznie, albo w nocy po karcie `type: fix` z `ready-for-agent`. | [Poprawka](poprawka.md) |
| Zmiana wyglądu | [`/kit-ai:design-audit`](../design/komendy.md#design-audit), potem według fazy `visual` z `.ai/design.json`: [`/kit-ai:design-files pull`](../design/komendy.md#design-files) (zmiana w Claude Design, PR przez [`/kit-ai:git-start`](../komendy/git.md#git-start) do [`/kit-ai:git-end`](../komendy/git.md#git-end)) albo [`/kit-ai:design-files push`](../design/komendy.md#design-files) (token w kodzie, po akceptacji karty) | Ręcznie. Noc pomija `design: tokens`, więc paczkę tokenów wypycha człowiek. | [Poprawka: wygląd](poprawka.md) |
| Zmiana decyzji | [`/grill-me`](../start/narzedzia-zewnetrzne.md) (przepytanie i nowy ADR) → [`/kit-ai:kit-project-edit`](../komendy/zadania-i-konfiguracja.md#kit-project-edit), gdy spór dotyczy modułu kita → [`/kit-ai:create-task --split`](../komendy/zadania-i-konfiguracja.md#create-task) → dalej jak przy nowej funkcji | Ręcznie. Noc nie zmienia decyzji i nie pyta. | [Poprawka: zmiana decyzji](poprawka.md) |
| Funkcja z auth lub płatnościami | [`/grill-me`](../start/narzedzia-zewnetrzne.md) → [`/kit-ai:create-task --split`](../komendy/zadania-i-konfiguracja.md#create-task) → [`/kit-ai:git-start`](../komendy/git.md#git-start) → [`/tdd`](../start/narzedzia-zewnetrzne.md) → [`/kit-ai:git-commit`](../komendy/git.md#git-commit) → [`/kit-ai:review-bugbot`](../komendy/review.md) → [`/kit-ai:review-security`](../komendy/review.md) → [`/kit-ai:git-end`](../komendy/git.md#git-end) | Karta zostaje `ready-for-human`, dopóki nie przełączysz jej na `ready-for-agent`. Wtedy bierze ją noc. | [Logowanie](logowanie.md) |
| Nowy ekran z designem | [`/kit-ai:design-link`](../design/komendy.md#design-link) (raz, przy połączeniu repo z designem) → karta z linią `Design: teraz` → [`/kit-ai:design-spec <N>`](../design/komendy.md#design-spec) (PR ze specem) → [`/kit-ai:git-start`](../komendy/git.md#git-start) → [`/tdd`](../start/narzedzia-zewnetrzne.md) → [`/kit-ai:git-commit`](../komendy/git.md#git-commit) → [`/kit-ai:git-end`](../komendy/git.md#git-end) | Ręcznie po akceptacji planszy. Noc bierze ekran po merge speca, gdy issue ma `ready-for-agent`. | [Nowy pomysł, krok 3](nowy-pomysl.md) |
| Zmiana stacku lub odstępstwo od kita | [`/kit-ai:kit-project-edit`](../komendy/zadania-i-konfiguracja.md#kit-project-edit) (jedna zmiana w Profilu albo odstępstwo od modułu) → [`/kit-ai:create-task --split`](../komendy/zadania-i-konfiguracja.md#create-task) → dalej jak przy nowej funkcji | Ręcznie. Decyzję podejmuje człowiek, noc jej nie zmienia. | [Projekt](projekt.md), [Poprawka: zmiana decyzji](poprawka.md) |
| Praca na noc | [`/kit-ai:issue-run #N`](../komendy/issue-run.md) w nowym wątku albo [`/goal`](../start/narzedzia-zewnetrzne.md), który kończy pracę, gdy raport pokaże każdy ticket; fale równoległe: [`/kit-ai:wave-run #N`](../komendy/issue-run.md) nocą albo [`/kit-ai:wave-run #N`](../komendy/wave-run.md) za dnia w T3 Code (`--auto` bez potwierdzenia `[t] start / [a] anuluj`) | Agentowo. Noc bierze tylko `ready-for-agent`, resztę pomija z wpisem w raporcie. Warianty wywołań i ręczny odpowiednik bez nocy: [strona `issue-run`](../komendy/issue-run.md); dzienna fala z nadzorem: [`wave-run`](../komendy/wave-run.md). | [Nowy pomysł, krok 8](nowy-pomysl.md) |
| Sprzątanie po sesji | [`/kit-ai:cleanup`](../komendy/nauka-subagenty-narzedzia.md#cleanup) → [`/kit-ai:git-commit`](../komendy/git.md#git-commit) | Ręcznie, w tej samej sesji, przed commitem. | Brak osobnej strony, zob. [mapa samouczka](index.md) |

## Ręcznie czy agentowo

Ręcznie idziesz przez komendy w jednym wątku T3 Code i zatwierdzasz każdy krok (pełny przebieg bez nocy: [ręczny łańcuch](<../komendy/issue-run.md>)). Fale równoległe za dnia z Twoim nadzorem prowadzi [`/kit-ai:wave-run`](../komendy/wave-run.md) (plan fal z [`issue-stats`](../komendy/nauka-subagenty-narzedzia.md#issue-stats-i-pr-stats) do potwierdzenia, kolejka merge w wątku głównym). Agentowo piszesz kartę, nadajesz jej etykietę gotowości i zostawiasz noc: [`/kit-ai:issue-run`](../komendy/issue-run.md) bierze issue z etykietą `ready-for-agent` szeregowo; cały proces jedną treścią opisuje [Od issue do merge](../komendy/proces-od-issue-do-merge.md). Problem, którego noc nie rozwiąże, zostaje jako [needs-human](../koncepcja/glosariusz.md) z komentarzem, a noc idzie dalej.

Który tryb wybrać, mówią [etykiety stanu i warunku](../koncepcja/glosariusz.md) z tabeli niżej. Na hoście `vps` karta z `needs-local` zostaje przy Tobie (chyba że T3 Code ma połączony komputer i noc dostała `--local-env`), a `design: tokens` zawsze wypycha człowiek. Karta `design: layout` idzie w nocy dopiero ze specem na bazie.

**Dlaczego tak:** ręczna praca zostaje tam, gdzie liczy się Twoja decyzja, np. przy auth albo zmianie decyzji. Noc bierze karty, które są już jasne, i zostawia po jednym PR-ze na ticket.

**Czemu nie inaczej:** wszystko ręcznie oznacza Twoją obecność przy każdym teście i review. Wszystko w nocy bez gotowej karty zgaduje zakres i decyzje, a te wychodzą dopiero w PR-ze.

## Etykiety w jednym miejscu

Etykiety [stanu](../koncepcja/glosariusz.md) i warunku wpływają na to, co noc bierze. Wpis `skipped: …` w raporcie mówi, dlaczego issue zostało pominięte.

| Etykieta | Co znaczy dla nocy |
| --- | --- |
| `ready-for-agent` | Noc bierze issue. Gdy kolejka jest pusta, raport kończy się wpisem „brak ready-for-agent”. |
| `ready-for-human` | Noc pomija issue (`skipped: ready-for-human`). Zmianę na `ready-for-agent` robi człowiek. |
| `needs-info` | Noc pomija issue (`skipped: needs-info`). Czeka na odpowiedź zgłaszającego. |
| [`needs-local`](../koncepcja/glosariusz.md) | Na hoście `vps` noc pomija issue (`skipped: needs-local`), chyba że w T3 Code dostała `--local-env`. Na hoście `local` bierze je normalnie. |
| `design: layout` | Noc bierze issue, gdy spec layoutu `docs/design/<N>.md` jest już na bazie. Bez speca wpis `skipped: design spec missing`. |
| `design: tokens` | Noc pomija issue (`skipped: design: tokens`). Paczkę tokenów wypycha człowiek przez [`/kit-ai:design-files push`](../design/komendy.md#design-files). |

## Zasady w T3

- Kit instaluje kartę transportu nocy `.ai/issue-run-t3.md`, gdy Profil ma `t3code` w `integrations:`. Karta mówi nocy, jak działać w T3 Code.
- Komendę kita zaczynaj od pierwszej linii wiadomości. Komenda w środku zdania może nie zadziałać, więc po wysłaniu sprawdź w wątku, czy ruszyła.
- Osobną pracę zaczynaj w nowym wątku. Jeden długi wątek na kilka issue zjada kontekst i gubi ślad między ticketami.
- Po utworzeniu PR wątek podpina go przez `link_pull_request`, więc PR jest podpięty do wątku.
- Ticket z `needs-local` noc na hoście `vps` pomija, o ile T3 Code nie ma połączonego komputera (`--local-env`). Wykonujesz go na swoim komputerze, na hoście `local`.
- Wbudowanego `/design-sync` uruchamia tylko człowiek w swojej sesji Claude Code. Agent go nie woła.

## Codzienna praca

- Przed nową pracą zrób `git pull` na gałęzi bazowej (np. `dev`). Auto-pull w T3 Code przesuwa tylko czystą gałąź domyślną.
- Komendy kita biorą model z Profilu i etykiety rozmiaru `size:` ([modele agentów](../konfiguracja/modele-agentow.md)). Model wybrany w T3 Code dotyczy wątku głównego, więc do zwykłej rozmowy nie potrzebujesz najdroższego.
- Po zmianie w kicie uruchom w projekcie `kit-ai reload` ([aktualizacja](../start/aktualizacja.md)).
- `kit-ai doctor` zgłasza „Bootstrap Stamp nieaktualny”? Stempel `.ai/.kit-bootstrap.json` jest lokalny i nie przyszedł z `git pull`. Odświeża go `kit-ai reload`.
- Sprzątanie worktree w T3 Code: reguła „scalone” patrzy na gałąź domyślną. Gdy PR-y idą do `dev`, włącz usuwanie dokończonych worktree.

## Co zapamiętać

- Zacznij od celu w tabeli, nie od nazwy komendy.
- Każdy wiersz podaje kolejność. Flagi i argumenty znajdziesz w opisie komendy.
- Ręcznie idziesz krok po kroku. Noc bierze tylko karty z etykietą `ready-for-agent`.
- Pominięte issue mają wpis w raporcie nocy, więc nic nie znika po cichu.
- Auth i zmiany decyzji zaczynają od przepytania. Noc bierze je dopiero po Twojej zmianie etykiety.
