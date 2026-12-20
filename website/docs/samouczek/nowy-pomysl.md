# Nowy pomysł: od pomysłu do merge

Ta strona prowadzi jedną nową funkcję sklepu „Lumen” od luźnego pomysłu do zmergowanych PR-ów. Funkcja to katalog: lista kategorii, lista produktów z paginacją i karta produktu. Dotyka backendu, webu i mobile, więc jedna karta nie wystarczy.

Zakładamy, że [projekt jest już skonfigurowany](projekt.md): kit jest w repo, a [Profil](../konfiguracja/profil.md) ma [Tiery](../konfiguracja/tiery-i-stacki.md) backend, web i mobile.

Wykonanie pokazujemy w dwóch wersjach. Sekcja „Ręcznie” to Ty, komenda po komendzie. Sekcja „Agentowo” to noc w T3 Code. Obie kończą się tym samym: PR-y z zielonym CI i zamkniętymi issue.

## Od pomysłu do karty

### 1. Pomysł jednym zdaniem i [`/grill-me`](../start/narzedzia-zewnetrzne.md)

**Co robisz:** w wątku T3 Code, w repo Lumen, piszesz pomysł jednym zdaniem i prosisz o przepytanie:

```text
Chcę, żeby kupujący przeglądał produkty w kategorii stronami. Przepytaj mnie o to: /grill-me
```

**Co się dzieje:** `/grill-me` zadaje pytania i czeka na odpowiedzi, aż zakres jest jasny. Przykład ma sześć pytań, w praktyce ich liczba zależy od pomysłu:

```text
Agent: Lista w jednej kategorii czy w całym katalogu?
Ty:    W jednej kategorii. Strona główna bez listy.
Agent: Paginacja numerami stron czy przyciskiem „następna strona”?
Ty:    Przycisk „następna strona” z kursorem. Na telefonie lista dociąga się przy przewijaniu.
Agent: Co pokazać, gdy kategoria jest pusta?
Ty:    Komunikat i link do katalogu.
Agent: Czy karta produktu jest dostępna bez logowania?
Ty:    Tak, pod adresem z identyfikatorem produktu.
Agent: Sortowanie i filtry w tej wersji?
Ty:    Nie. Osobne issue po pierwszej wersji.
Agent: Kursor zamiast numerów stron wpływa na kontrakt API. To decyzja na ADR?
Ty:    Tak.
```

Z dialogu wychodzą trzy rzeczy: decyzje (jedna kategoria, kursor, karta bez logowania), zakres poza tą wersją (sortowanie, filtry) i pytanie, czy któraś decyzja jest [ADR-em](../koncepcja/decyzje-adr.md). Na ADR zasługuje decyzja, która wpływa na kilka części projektu, jak kursor w kontrakcie API. Mniejsze wybory zostają w karcie.

**Dlaczego tak:** pytania przed kartą kosztują minuty. Ta sama zmiana decyzji po napisaniu kodu kosztuje kilka PR-ów.

**Czemu nie inaczej:** od razu `/kit-ai:create-task` daje kartę ze zgadniętym zakresem. Agent wybierze paginację sam, a Ty zauważysz to dopiero w review. `/grill-me` pomijasz, gdy zakres jest oczywisty, np. gdy zmieniasz tekst przycisku.

**Więcej:** [ADR](../koncepcja/decyzje-adr.md), [narzędzia zewnętrzne](../start/narzedzia-zewnetrzne.md).

### 2. Podział na karty: [`/kit-ai:create-task --split`](../komendy/zadania-i-konfiguracja.md#create-task)

**Co robisz:** w tym samym wątku opisujesz pomysł i podajesz flagę:

```text
/kit-ai:create-task --split "katalog Lumen: kategorie, lista produktów z paginacją, karta produktu"
```

**Co się dzieje:** w pierwszej fazie agent ocenia pomysł na tle repo i wydaje werdykt: jedno issue czy kilka. Tu werdykt to kilka issue, podzielonych po pionie. Każde issue przechodzi przez backend, web i mobile. Kontrakt API idzie pierwszy, a listy są zablokowane przez niego relacją [`blocked_by`](../koncepcja/glosariusz.md):

| Issue | Co obejmuje | Zależność |
| --- | --- | --- |
| #101 | kontrakt API: kategorie i produkty z paginacją | nie ma |
| #102 | lista kategorii (backend, web, mobile) | `blocked_by` #101 |
| #103 | lista produktów z paginacją (backend, web, mobile) | `blocked_by` #101 |
| #104 | ręczny test listy na telefonie | dziecko #103, `blocked_by` #103 |

Część, której nie sprawdzisz na VPS, np. test na telefonie, idzie do dziecka z etykietą [`needs-local`](../koncepcja/glosariusz.md). Główne issue zostaje bez tej etykiety.

Każdą kartę akceptujesz osobno: `t` zakłada issue, `a` anuluje, a każda inna odpowiedź to zmiana karty. Jedna karta, issue #103, wygląda tak:

```text
## Co ma działać
Lista produktów w kategorii pokazuje produkty stronami. „Następna strona” dociąga kolejną porcję z kursorem z odpowiedzi API.

## Zakres
- backend: endpoint listy produktów z kursorem (kontrakt z #101)
- web: lista w Next.js z przyciskiem „następna strona”
- mobile: lista w Expo z dociąganiem przy przewijaniu

Poza zakresem: sortowanie i filtry (osobne issue).

Design: teraz

## Kryterium ukończenia
- Automatycznie: test API zwraca kolejną stronę bez duplikatów; CI zielone.
- Ręcznie: lista na telefonie (dalej w #104).

## Plan skrócony
1. Test endpointu (czerwony).
2. Endpoint i klient z kontraktu.
3. Web i mobile.
```

**Dlaczego tak:** jedna karta to jeden PR, który da się przejrzeć i zamknąć osobno. Kontrakt idzie pierwszy, bo web i mobile biorą klienta API z kontraktu, więc muszą na niego czekać.

**Czemu nie inaczej:** podział po warstwach (#101 backend, #102 frontend) daje backend, którego nie da się zamknąć ani sprawdzić bez frontu. Jedna wielka karta daje PR, którego nikt nie przeczyta w całości.

**Więcej:** [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task), flagi i tryb `--split`.

### 3. Design ekranu listy: `Design: teraz`

**Co robisz:** na karcie listy produktów (#103) w kroku 2 zostawiasz linię `Design: teraz`. Kit przy zakładaniu issue dodaje wtedy etykietę `design: layout` i stan `ready-for-human`, czyli [etykietę stanu](../koncepcja/glosariusz.md), która czeka na człowieka. W [Claude Design](../koncepcja/glosariusz.md) rysujesz planszę listy ze wszystkimi stanami paginacji: pierwsza strona, środkowa, ostatnia, pusto, ładowanie i błąd. Potem łączysz repo z designem:

```text
/kit-ai:design-link
```

Gdy plansza jest zaakceptowana, piszesz:

```text
/kit-ai:design-spec 103
```

**Co się dzieje:** `design-link` pyta o slugi i zapisuje połączenie po Twojej akceptacji. `design-spec` zamienia planszę w spec layoutu w `docs/design/103.md` i zapisuje go commitem `docs(design): layout spec for #103`. Po merge speca przełącza issue na `ready-for-agent`, więc noc może je wziąć. Spec to osobny PR, więc implementację zaczynasz dopiero po jego merge. Element planszy, którego API nie ma, idzie do sekcji „Poza zakresem”. Przykład: przycisk „skocz do strony 12” wymaga pola `total` w odpowiedzi API. Gdy go nie ma, przycisk trafia do „Poza zakresem”, bo „design nie dodaje funkcji bez backendu”. Martwe guziki na planszy nie szkodzą: plansza pokazuje wygląd, a spec mówi, co wchodzi do kodu.

**Dlaczego tak:** layout pochodzi z planszy zaakceptowanej przez człowieka, a nie z domysłów agenta. Stany paginacji są na planszy, więc pusta lista i błąd nie wychodzą dopiero na telefonie.

**Czemu nie inaczej:** layout „z głowy” w kodzie rozjeżdża się z planszą przy pierwszym przeglądzie. Brak stanu pustego i błędu wychodzi dopiero u użytkowników.

**Więcej:** [`/kit-ai:design-link`](../design/komendy.md#design-link), [`/kit-ai:design-spec`](../design/komendy.md#design-spec).

## Ręcznie

Ty wpisujesz komendy w swoim tempie, a kit pilnuje kolejności. Wszystkie kroki idą na jednej gałęzi.

### 4. Gałąź: [`/kit-ai:git-start`](../komendy/git.md#git-start)

**Co robisz:** dla issue #103 piszesz:

```text
/kit-ai:git-start #103
```

**Co się dzieje:** kit tworzy branch od `dev` w konwencji Conventional, np. `feat/103-…` dla etykiety `type: feature`. Slug brancha jest po angielsku, a opisy i commity po polsku.

**Dlaczego tak:** branch od bazy i nazwa z typu sprawiają, że `git-commit` i `git-end` nie pytają o nic.

**Czemu nie inaczej:** własny branch od `main` albo nazwa wymyślona na miejscu rozjeżdża się z konwencją i zmienia, dokąd trafi PR.

**Więcej:** [Git: start, check, commit, end](../komendy/git.md).

### 5. Test najpierw, klient z kontraktu: [`/tdd`](../start/narzedzia-zewnetrzne.md)

**Co robisz:** w gałęzi piszesz najpierw test, który nie przechodzi, i prowadzisz pętlę czerwony, zielony, refaktor:

```text
/tdd
```

Po zmianie kontraktu API (#101) generujesz klienta [codegen](../konfiguracja/jezyk-i-codegen.md#codegen) orval. Komendę generowania bierzesz z [overlayu](../konfiguracja/overlay.md) projektu, z sekcji `## Komendy`.

**Co się dzieje:** `/tdd` pisze z Tobą test, potem minimalny kod, który go zielenia. Orval czyta kontrakt z backendu i generuje typy oraz funkcje klienta. Web i mobile nie piszą wywołań API ręcznie, tylko korzystają z wygenerowanego klienta.

**Dlaczego tak:** test najpierw pokazuje, że lista robi to, co obiecuje karta, zanim powstanie UI. Klient z kontraktu sprawia, że zmiana kontraktu wywraca kompilację, a nie produkcję.

**Czemu nie inaczej:** kod najpierw, testy na końcu, daje zielone testy, które sprawdzają to, co już napisałeś. Ręczne wywołania API w web i mobile rozjeżdżają się z backendem po cichu.

**Więcej:** [`/tdd`](../start/narzedzia-zewnetrzne.md), [codegen](../konfiguracja/jezyk-i-codegen.md#codegen).

### 6. Commit i review: [`/kit-ai:git-commit`](../komendy/git.md#git-commit)

**Co robisz:** po zielonych testach commitujesz, a potem uruchamiasz review diffa:

```text
/kit-ai:git-commit
/kit-ai:review-bugbot
/kit-ai:review-backend
/kit-ai:review-frontend
```

**Co się dzieje:** `git-commit` układa commity Conventional z lokalnego diffa, np. `feat(products): lista produktów z paginacją`. `review-bugbot` sprawdza zmianę regułami z `BUGBOT.md`, a `review-backend` i `review-frontend` konwencjami swoich Tierów. Każde ustalenie ma format `Severity | Location | Finding | Fix`. Poprawki z findingów High i Medium robisz przed pushem, w osobnym commicie.

**Dlaczego tak:** review przed pushem jest tańsze niż review PR-a, który już ma CI i komentarze. Stack backend i frontend widzi to, czego jeden nie zobaczy: kontrakt oraz to, jak web go zużywa.

**Czemu nie inaczej:** pominięcie review i liczenie na CI to błąd, bo CI uruchamia testy, a nie sprawdza zgodności z `BUGBOT.md`. Wszystkie `review-*` naraz dają szum, bo nie każdy dotyczy tej zmiany.

**Więcej:** [review: `/kit-ai:review-bugbot`, `/kit-ai:review-backend`, `/kit-ai:review-frontend`](../komendy/review.md).

### 7. PR: [`/kit-ai:git-end`](../komendy/git.md#git-end)

**Co robisz:**

```text
/kit-ai:git-end
```

**Co się dzieje:** kit pushuje branch i otwiera PR do `dev`. W opisie PR jest `Closes #103`, a potem kit sprawdza checki CI. Uwaga: gdy gałąź bazowa nie jest domyślna, GitHub nie zamyka issue przez `Closes #N` po merge. Zamykasz je wtedy ręcznie, np. `gh issue close 103`.

**Dlaczego tak:** PR z `Closes #N` łączy zmianę z issue, a reviewer widzi kontekst bez szukania.

**Czemu nie inaczej:** ręczny push i PR bez `Closes #N` zostawia issue bez połączenia. Zamknięcie łatwo wtedy pominąć.

**Więcej:** [`/kit-ai:git-end`](../komendy/git.md#git-end).

## Agentowo

Piszesz w T3 Code, a noc robi resztę. Karty i spec layoutu musisz mieć wcześniej, z kroków 2 i 3.

### 8. Noc w nowym wątku

**Co robisz:** otwierasz nowy wątek w repo Lumen i piszesz:

```text
/kit-ai:issue-run #101 #102 #103 #104
```

Wariant z [`/goal`](../start/narzedzia-zewnetrzne.md) kończy pracę, gdy noc skończy listę. Sędzia sprawdza warunek na podstawie transkryptu, więc warunek żąda dowodów:

```text
/goal Wykonaj #101–#104 wg /kit-ai:issue-run. Koniec, gdy w transkrypcie jest ISSUE-RUN REPORT, w którym każdy ticket ma: MERGED (wynik gh pr view --json state), needs-human (link do komentarza) albo skipped z powodem.
```

**Co się dzieje:** [orchestrator](../koncepcja/glosariusz.md) bierze issue z etykietą `ready-for-agent`, w kolejności [`blocked_by`](../koncepcja/glosariusz.md): najpierw #101, potem #102 i #103. Dla każdego ticketu uruchamia świeżą sesję, która robi branch, test-first, bramki i PR. Review według etykiety `size:` i merge po zielonym CI robi orchestrator. Problem zamiast pytania kończy się komentarzem [needs-human](../koncepcja/glosariusz.md) i noc idzie dalej. Zależne issue zatrzymanego ticketu jest pomijane z uwagą „czeka na #N”, a noc idzie dalej z niezależnymi issue. Issue z `ready-for-human` albo `needs-info` noc pomija z wpisem w raporcie. Ticket #104 ma `needs-local`, więc na hoście `vps` noc go pomija z powodem `needs-local`. Na hoście `local` bierze go normalnie.

**Dlaczego tak:** noc robi to, co Ty w wersji ręcznej, ale nie czeka na Ciebie przy każdym kroku. Każdy ticket to osobny PR, więc rano przeglądasz małe zmiany.

**Czemu nie inaczej:** jeden długi wątek na trzy issue zjada kontekst i gubi ślad między ticketami. Ręczne wykonanie wymaga Twojej obecności przy każdym teście i review.

**Więcej:** [`/kit-ai:issue-run`](../komendy/praca-nocna-i-headless.md#issue-run), [`/goal`](../start/narzedzia-zewnetrzne.md).

### 9. Rano: raport i pominięcia

**Co robisz:** czytasz [ISSUE-RUN REPORT](../koncepcja/glosariusz.md), czyli ostatnią wiadomość orchestratora, i sprawdzasz każdy wiersz tabeli:

- `merged`: PR jest zmergowany, a link prowadzi do raportu końcowego.
- `needs-human`: odpowiadasz na pytania z komentarza i zmieniasz etykietę z `ready-for-human` na `ready-for-agent`.
- Pominięte z powodem `needs-local`: wykonujesz część na urządzeniu (#104) i zamykasz issue.

**Co się dzieje:** raport składa `kit-ai run report` ze stanu nocy. Tabela ma kolumny: ticket, rozmiar, stan, PR, model implementacji, review, rundy i uwagi; pod nią są pominięte z powodem i przekazania między ticketami.

**Dlaczego tak:** raport mówi, co zrobiono i co czeka na człowieka, bez czytania transkryptów.

**Czemu nie inaczej:** przeglądanie transkryptów zajmuje godzinę. Ticket „zamknięty” bez linku do zmergowanego PR-a zostaje niesprawdzony.

**Więcej:** [Proces od issue do merge](../komendy/proces-od-issue-do-merge.md), [`issue-run`](../komendy/issue-run.md).

## Co zapamiętać

- Grillujesz tylko wtedy, gdy zakres jest niejasny. Oczywisty fix idzie prosto do karty.
- `--split` dzieli po pionie, a kontrakt API idzie pierwszy, z `blocked_by`.
- Layout bierzesz z planszy zaakceptowanej przez człowieka, przez `/kit-ai:design-spec`.
- Ręcznie i agentowo kończą się tym samym: PR z zielonym CI i zamkniętym issue.
- Noc nie pyta. Zostawia `needs-human` albo `skipped`, a raport czeka rano.
