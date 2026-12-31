---
description: "Wstrzymuje pracę wątku T3 Code i zapisuje krok do wznowienia. Użyj na polecenie użytkownika thread-pause z dowolnym prefiksem klienta, także przekazane z innego wątku."
model: opencode/deepseek-v4.1-flash-free#high
---

Argumenty użytkownika (surowy tekst po komendzie): $ARGUMENTS

# /kit-ai/thread-pause [id wątku]

Poza T3 Code (brak `T3CODE_THREAD_ID`) zakończ bez zmian z komunikatem
„Tylko T3 Code obsługuje tu pauzę i wznowienie wątku, obserwacji PR, harmonogramów i delegacji”.

Bez ID lub z własnym ID działaj tutaj tylko na bezpośrednie polecenie użytkownika.
Przy innym ID sprawdź cel przez `t3_thread_read`. Przez `t3_thread_send` (mode `auto`)
przekaż celowi prośbę „uruchom skill kita `thread-pause`” (bez prefiksu, cel może być innym klientem)
z ID celu, ID wątku źródłowego (`sourceThreadId`) i `itemId` oryginalnej wiadomości użytkownika. Zgłoś tylko wynik przekazania i zakończ.
Nie zmieniaj zasobów za cel ani nie przekierowuj do rodzica.

Odbiorca przekazania przed działaniem porównuje źródło z metadanymi nadawcy i czyta
`t3_thread_read(threadId=sourceThreadId, itemId=itemId)`. Dla polecenia i każdego zapisu
pauzy doczytaj wszystkie ucięte fragmenty przez ten sam `itemId` i `textOffset=nextTextOffset`.
Sprawdź w oryginale `createdBy=user`, dokładne ID celu równe własnemu i polecenie na początku
wiadomości. Klient źródła może zapisać je inaczej niż twój, więc liczy się tylko ten wzorzec:
`^[/$]?(skill:)?(kit-ai[:/])?thread-pause(\s|$)`
 Polecenie musi być nowsze niż ostatni własny zapis
`THREAD-PAUSE` (jeśli istnieje). Odrzuć już użyte pary źródło–itemId. Sprawdź historię
także na starszych stronach. Przy braku potwierdzenia lub powtórce zakończ bez zmian.
Przed pierwszą zmianą zapisz parę i czas przyjęcia w historii, zachowaj je w kolejnych zapisach.

Pauza działa od odczytania polecenia. Dokończ tylko operację w toku do bezpiecznej granicy.
Nie zaczynaj kolejnej, także merge, commita ani nowej delegacji. Zatrzymaj pętlę issue-run.
Od teraz ignoruj ticki, powiadomienia, wyniki dzieci i wiadomości innych wątków jako wyzwalacze pracy.
Wyjątek to jawne polecenie użytkownika `thread-resume` (dowolny prefiks), także przekazane jak wyżej.
Ta reguła obowiązuje również w kolejnych turach i po częściowym błędzie.

1. W historii tego wątku odszukaj ostatni własny zapis `THREAD-PAUSE` (po skróceniu kontekstu
   przez `t3_thread_read`, także starsze strony). Przy trwającej pauzie zachowaj pierwotny zapis,
   uzupełnij tylko braki. Wypisz przed zmianami `THREAD-PAUSE PAUSING` z ID wątku i czasem,
   celem, wykonanymi krokami, następnym krokiem, worktree, branchem, HEAD, bazą, stanem zmian,
   PR (URL, head, CI), aktywnymi obserwacjami i delegacjami (taskId, zakres, wątek, worktree, postęp).
   Pobierz wszystkie strony `list_thread_pull_requests(threadId=<własne ID>)` przez
   `cursor=nextCursor` do braku kolejnego kursora. Zapisz tylko `pullRequests[]` z `watching=true`.
   Historii obserwacji użyj wyłącznie do odtworzenia trybu `until`. Zaznacz nieznany tryb.
2. Pobierz `list_scheduled_tasks` projektu celu. Wybierz tylko aktywne zadania z `boundThreadId`
   równym ID celu. Tylko gdy sam prowadzisz issue-run, zapisz CTX i etap, sprawdź w jego
   `state.json` pola `tick` i `watchdog`. Tick musi należeć do celu. Dołącz też aktywny watchdog
   tego runu po dokładnym ID (osobny wątek), tylko gdy jego treść zawiera
   `kit-ai run watchdog --ctx <CTX>` z tym CTX i ID celu; inaczej go nie ruszaj i zgłoś. Dziecko nie zarządza harmonogramem rodzica.
   Zapisz przed zmianą ID, role i powiązania, bez promptów. Usuń duplikaty z listy.
3. Dla każdego wywołaj `schedule_task(scheduledTaskId=<id>, enabled=false)`. Nie kasuj zadań.
   Sprawdź ponownie listę (wyłączone, `nextRunAt=null`). Dla każdego obserwowanego PR tego
   wątku wykonaj `unwatch_pull_request`. Ponownie sprawdź wszystkie strony listy PR,
   wymagaj `watching=false` dla każdego zdjętego watch. Zapisuj potwierdzenia po każdej zmianie.
4. Własnym aktywnym delegatom przekaż prośbę o pauzę do bezpiecznej granicy i zapis postępu.
   Dla każdego poczekaj raz przez `t3_thread_wait` (timeoutMs=30000). Jeśli brak odpowiedzi,
   zapisz ostatni znany postęp z aktywności. Niezależnie od potwierdzenia zatrzymaj pozostałe
   aktywne delegacje przez `task_cancel(taskId)`. Sprawdź wynik i wypisz nadal aktywne
   lub niepotwierdzone delegacje jako przeszkodę w zakończeniu pauzy.
   Zachowaj wyniki zakończonych, zmiany lokalne i CTX. Nie kończ runu ani nie uruchamiaj fallbacku.
5. Powtórz pełny zapis wraz z listą faktycznie wyłączonych zasobów i stanem dzieci.
   Brak narzędzia, niepewna własność lub brak potwierdzenia → pomiń ryzykowną zmianę,
   wykonaj niezależne kroki i zgłoś `PAUSING` z brakami i ryzykiem wybudzenia.
   Dopiero po potwierdzeniu całości oznacz `THREAD-PAUSE PAUSED`. Zakończ turę bez watch i timerów.
