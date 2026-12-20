# Logowanie: auth w sklepie Lumen

Sklep „Lumen” dostaje konta. Użytkownik loguje się w przeglądarce (web) i w aplikacji mobilnej (mobile), a backend sprawdza jego tożsamość i wydaje sesję. Logowanie to funkcja wrażliwa: błąd w sesji albo w resecie hasła nie wychodzi w testach, tylko u użytkownika. Dlatego kit traktuje ją inaczej niż katalog z [poprzedniej strony](nowy-pomysl.md).

Zakładamy, że [projekt jest już skonfigurowany](projekt.md). Strona pokazuje tę samą funkcję dwoma drogami: sekcja „Ręcznie” to Ty, komenda po komendzie, a sekcja „Agentowo” to noc w T3 Code. Obie kończą się PR-ami z zielonym CI. Test na telefonie zostaje Twój.

## Czemu logowanie jest inne

Reguła z `AGENTS.md` jest krótka: auth, ACL, billing i migracje to obszary, w których agent pyta, zamiast zgadywać. Zasada „Niska pewność” działa tak samo przy pracy ręcznej i w nocy. Finding bez pewności jest pytaniem, nie faktem.

Kit pilnuje tego już na karcie. Blok **Gotowość** w [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task) ma punkt „Nie dotyka auth / ACL / płatności / migracji danych”. Gdy go nie zaznaczysz, karta dostaje etykietę [`ready-for-human`](../koncepcja/glosariusz.md) zamiast `ready-for-agent`, a pod blokiem jest jedno zdanie, dlaczego. Taka karta nie trafi do nocy, dopóki człowiek jej nie przełączy.

## Ręcznie

Ty wpisujesz komendy w swoim tempie, a kit pilnuje kolejności. Decyzje, karta i wykonanie idą po kolei.

### 1. Decyzje w [`/grill-me`](../start/narzedzia-zewnetrzne.md)

**Co robisz:** w wątku T3 Code, w repo Lumen, opisujesz logowanie jednym zdaniem i prosisz o przepytanie:

```text
Chcę logowanie do sklepu Lumen na web i mobile. Przepytaj mnie o decyzje: /grill-me
```

**Co się dzieje:** `/grill-me` pyta o decyzje, które przy auth nie są detalem: czy sesja to ciasteczko, czy token, czy będzie logowanie społecznościowe, jak działa reset hasła i czy potrzebne jest MFA (drugi składnik). Przykład ma kilka pytań, w praktyce ich liczba zależy od pomysłu:

```text
Agent: Sesja w ciasteczku czy w tokenie?
Ty:    Ciasteczko na web, token na mobile, z osobnym odświeżaniem.
Agent: Logowanie przez konto społecznościowe w tej wersji?
Ty:    Nie. Osobne issue po pierwszej wersji.
Agent: Reset hasła linkiem w mailu, jak długo link jest ważny?
Ty:    Link jednorazowy, ważny 30 minut.
Agent: MFA w pierwszej wersji?
Ty:    Nie. Kontrakt ma zostawić miejsce na drugi krok.
Agent: Format sesji wpływa na kontrakt API. To decyzja na ADR?
Ty:    Tak.
```

Z dialogu wychodzą trzy rzeczy: decyzje, zakres poza tą wersją i lista tego, co idzie do [ADR](../koncepcja/decyzje-adr.md). Na ADR zasługuje decyzja, którą muszą znać naraz backend, web i mobile, jak format sesji. Reset hasła w mailu to detal, który zostaje w karcie.

**Dlaczego tak:** sesja i tokeny to decyzja dla całego projektu. Gdy web i mobile ustalą ją osobno, kontrakt API rozjedzie się już w pierwszym PR-ze, a naprawa kosztuje kolejne PR-y.

**Czemu nie inaczej:** od razu `/kit-ai:create-task` zapisze kartę z sesją, której nikt nie wybrał. Agent zgadnie tokeny, a Ty zobaczysz to dopiero przy review. Dla auth zgadywanie jest dokładnie tym, czego reguła kita zakazuje.

**Więcej:** [`/grill-me`](../start/narzedzia-zewnetrzne.md), [ADR](../koncepcja/decyzje-adr.md).

### 2. Karta i podział: [`/kit-ai:create-task --split`](../komendy/zadania-i-konfiguracja.md#create-task)

**Co robisz:** w tym samym wątku opisujesz logowanie i podajesz flagę:

```text
/kit-ai:create-task --split "logowanie w sklepie Lumen: sesja, ekrany web i mobile, backend"
```

**Co się dzieje:** w pierwszej fazie agent ocenia pomysł na tle repo i wydaje werdykt: jedno issue czy kilka. Tu wychodzi kilka, a kontrakt API idzie pierwszy, bo backend, web i mobile czekają na niego. Przykładowy podział:

| Issue | Co obejmuje | Zależność |
| --- | --- | --- |
| #201 | kontrakt API: logowanie, odświeżenie, wylogowanie | nie ma |
| #202 | backend: sesja i endpointy z kontraktu | `blocked_by` #201 |
| #203 | ekran logowania w web | `blocked_by` #201 |
| #204 | ekran logowania w mobile | `blocked_by` #201 |
| #205 | ręczny test logowania na telefonie | `blocked_by` #204 |

Test na telefonie nie da się zrobić na VPS, więc jego issue dostaje etykietę [`needs-local`](../koncepcja/glosariusz.md). Główne issue zostaje bez tej etykiety.

**Dlaczego tak:** kontrakt pierwszy daje web i mobile jedno miejsce prawdy, bo oba klienty biorą typy i funkcje z kontraktu. Test na telefonie jako osobne issue nie blokuje reszty, a noc pominie go na VPS.

**Czemu nie inaczej:** podział po warstwach (#202 backend, #203 web) zostawia kontrakt bez właściciela, a web i mobile rozjeżdżają się z backendem. Jedna karta na całe logowanie to PR, którego nikt nie przeczyta w całości.

**Więcej:** [`/kit-ai:create-task`](../komendy/zadania-i-konfiguracja.md#create-task), [`blocked_by` i `needs-local`](../koncepcja/glosariusz.md).

### 3. Wykonanie z agentem: [`/kit-ai:git-start`](../komendy/git.md#git-start)

**Co robisz:** dla issue #202 wpisujesz po kolei w tym samym wątku:

```text
/kit-ai:git-start #202
/tdd
/kit-ai:git-commit
/kit-ai:review-bugbot
/kit-ai:review-security
/kit-ai:git-end
```

**Co się dzieje:** `git-start` zakłada gałąź od `dev` z numerem issue. Potem [`/tdd`](../start/narzedzia-zewnetrzne.md) pisze test, który nie przechodzi, i dopiero kod, który go zieleni. Dokumentację biblioteki auth agent bierze z [Context7](../start/narzedzia-zewnetrzne.md), a nie z pamięci. Przed [`/kit-ai:git-end`](../komendy/git.md#git-end) idzie [`/kit-ai:git-commit`](../komendy/git.md#git-commit) i [`/kit-ai:review-bugbot`](../komendy/review.md). Dla auth dochodzi [`/kit-ai:review-security`](../komendy/review.md), który patrzy na uwierzytelnianie, sesje, ACL i sekrety.

**Dlaczego tak:** test najpierw pokazuje, co sesja ma robić, zanim powstanie kod. `review-security` daje drugie spojrzenie na auth, zanim PR trafi do `dev`.

**Czemu nie inaczej:** liczenie na `review-bugbot` to błąd. Bugbot sprawdza zgodność z `BUGBOT.md`, a nie każdą lukę w sesji. Kod auth napisany z pamięci może wyglądać poprawnie i działać źle, bo biblioteka zmieniła API.

**Więcej:** [Git: start, check, commit, end](../komendy/git.md), [review](../komendy/review.md).

## Agentowo

Ta sama funkcja w nocy wymaga jednej decyzji człowieka: karta musi być gotowa. Reszta to noc.

### 4. Etykieta gotowości przed nocą

**Co robisz:** po przeglądzie kart #201–#205 zmieniasz etykietę tylko na karcie, którą akceptujesz. Gdy zakres i decyzje z `/grill-me` są w karcie, przełączasz `ready-for-human` na `ready-for-agent`. Gdy wolisz napisać logowanie ręcznie, zostawiasz `ready-for-human` i idziesz sekcją „Ręcznie”.

**Co się dzieje:** [`/kit-ai:issue-run`](../komendy/praca-nocna-i-headless.md#issue-run) bierze tylko issue z `ready-for-agent`. Issue z `ready-for-human` pomija i w raporcie zapisuje `skipped: ready-for-human`. Karta z niezaznaczonym polem „Nie dotyka auth…” zostaje więc u Ciebie, dopóki nie przełączysz jej etykiety.

**Dlaczego tak:** auth wymaga oka człowieka przed pierwszą linijką kodu. Etykieta to jedyny przełącznik i widać ją w kolejce, więc logowanie nie wejdzie do nocy przypadkiem.

**Czemu nie inaczej:** noc, która bierze wszystko, zgadnie zakres sesji albo MFA. Zgadnięte decyzje wychodzą w PR-ze, a poprawa ich po review kosztuje więcej niż przegląd karty.

**Więcej:** [Praca nocna i headless](../komendy/praca-nocna-i-headless.md), [etykiety stanu](../koncepcja/glosariusz.md).

### 5. Noc: kolejność i wątpliwości

**Co robisz:** w nowym wątku w repo Lumen piszesz:

```text
/kit-ai:issue-run #201 #202 #203 #204 #205
```

**Co się dzieje:** noc bierze issue w kolejności [`blocked_by`](../koncepcja/glosariusz.md): najpierw #201, potem #202, #203 i #204. Dla każdego ticketu uruchamia świeżego [subagenta](../koncepcja/glosariusz.md), który robi start, test, PR, review i merge. Issue #205 ma `needs-local`, więc na hoście `vps` noc je pomija, z wpisem `skipped: needs-local`. Gdy diff dotyka kodu wykonywalnego, `review-security` idzie pierwszy w łańcuchu review (auth, sekrety, guardy). Wątpliwość nie jest zgadywana: noc zapisuje komentarz [`needs-human`](../koncepcja/glosariusz.md) z pytaniem i idzie dalej.

**Dlaczego tak:** noc robi to, co Ty w wersji ręcznej, ale bez czekania na Ciebie przy każdym kroku. Wątpliwości wracają jako komentarz na issue, więc nie szukasz ich w transkrypcie.

**Czemu nie inaczej:** noc, która zgaduje, daje PR wyglądający na zielony, z dziurą w sesji. Noc, która stoi i czeka na odpowiedź, nie kończy kolejki do rana.

**Więcej:** [`/kit-ai:issue-run`](../komendy/praca-nocna-i-headless.md#issue-run).

### 6. Mobile: CI i telefon

**Co robisz:** po merge #204 bierzesz telefon i wykonujesz #205. Do kodu nic nie dopisujesz.

**Co się dzieje:** CI sprawdza testy i build aplikacji mobilnej. Tego, jak ekran wygląda na urządzeniu, VPS nie sprawdzi. Test z #205 pyta o to, co widzi użytkownik: czy klawiatura nie zasłania pola hasła i czy sesja przetrwa zamknięcie aplikacji. Wynik zapisujesz w issue i zamykasz je ręcznie.

**Dlaczego tak:** CI powtarza się przy każdym PR-ze bez zmęczenia. Telefon sprawdzasz tylko tam, gdzie maszyna nie zobaczy błędu.

**Czemu nie inaczej:** udawanie telefonu na VPS nie pokazuje tego, co zobaczy użytkownik na swoim urządzeniu. Ręczny test wszystkiego przy każdym PR-ze zjadałby czas, który idzie na przegląd kart.

**Więcej:** [`needs-local`](../koncepcja/glosariusz.md).

## Co zapamiętać

- Logowanie to auth: kit i agent pytają, zamiast zgadywać.
- Pole „Nie dotyka auth” na karcie decyduje, czy noc weźmie issue.
- Dla auth dokładasz `/kit-ai:review-security` obok `review-bugbot`, zanim zrobisz `/kit-ai:git-end`.
- Dokumentację biblioteki bierze agent z Context7, nie z pamięci.
- Test na telefonie zostaje u człowieka jako `needs-local`, a noc go pomija.
