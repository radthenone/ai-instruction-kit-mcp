---
name: @KIT_NAME_PREFIX@thread-pause
description: Wstrzymuje pracę wątku T3 Code i zapisuje krok do wznowienia. Użyj tylko na wyraźne polecenie @KIT_CMD_PREFIX@thread-pause.
model-tier: standard
classification: procedure
---

# @KIT_CMD_PREFIX@thread-pause [id wątku]

Poza T3 Code (brak `T3CODE_THREAD_ID`) zakończ bez zmian z komunikatem
„Tylko T3 Code obsługuje tu pauzę i wznowienie wątku, obserwacji PR, harmonogramów i delegacji”.

Brak ID lub własne ID → działaj tutaj. Inne ID → sprawdź cel przez `t3_thread_read`,
przekaż mu przez `t3_thread_send` (mode `auto`) jawne polecenie użytkownika
`@KIT_CMD_PREFIX@thread-pause` bez ID i zakończ. Zgłoś tylko wynik przekazania.
Nie zmieniaj zasobów za cel, nie przekierowuj do rodzica ani nie wymuszaj przerwania.

Pauza działa od odczytania polecenia. Dokończ tylko operację w toku do bezpiecznej granicy.
Nie zaczynaj kolejnej, także merge, commita ani nowej delegacji. Zatrzymaj pętlę issue-run.
Od teraz ignoruj ticki, powiadomienia, wyniki dzieci i wiadomości innych wątków jako wyzwalacze pracy.
Wyjątek to jawne polecenie użytkownika `@KIT_CMD_PREFIX@thread-resume`, także przekazane jak wyżej.
Ta reguła obowiązuje również w kolejnych turach i po częściowym błędzie.

1. W historii tego wątku odszukaj ostatni własny zapis `THREAD-PAUSE` (po skróceniu kontekstu
   przez `t3_thread_read`, także starsze strony). Przy trwającej pauzie zachowaj pierwotny zapis,
   uzupełnij tylko braki. Wypisz przed zmianami `THREAD-PAUSE PAUSING` z ID wątku i czasem,
   celem, wykonanymi krokami, następnym krokiem, worktree, branchem, HEAD, bazą, stanem zmian,
   PR (URL, head, CI), aktywnymi obserwacjami i delegacjami (taskId, zakres, wątek, worktree, postęp).
   Ustal obserwacje z potwierdzonych watch/unwatch w aktywności, samo powiązanie PR nie wystarcza.
2. Pobierz `list_scheduled_tasks` projektu celu. Wybierz tylko aktywne zadania z `boundThreadId`
   równym ID celu. Tylko gdy sam prowadzisz issue-run, zapisz CTX i etap, sprawdź w jego
   `state.json` pola `tick` i `watchdog`. Tick musi należeć do celu. Dołącz też aktywny watchdog
   tego runu po dokładnym ID (osobny wątek). Dziecko nie zarządza harmonogramem rodzica.
   Zapisz przed zmianą ID, role i powiązania, bez promptów. Usuń duplikaty z listy.
3. Dla każdego wywołaj `schedule_task(scheduledTaskId=<id>, enabled=false)`. Nie kasuj zadań.
   Sprawdź ponownie listę (wyłączone, `nextRunAt=null`). Dla każdego obserwowanego PR tego
   wątku wykonaj `unwatch_pull_request`. Zapisuj potwierdzenia po każdej zmianie.
4. Własnym aktywnym delegatom przekaż prośbę o pauzę do bezpiecznej granicy i zapis postępu.
   Po ich zapisie zatrzymaj pozostałe aktywne delegacje przez `task_cancel(taskId)`.
   Zachowaj wyniki zakończonych, zmiany lokalne i CTX. Nie kończ runu ani nie uruchamiaj fallbacku.
5. Powtórz pełny zapis wraz z listą faktycznie wyłączonych zasobów i stanem dzieci.
   Brak narzędzia, niepewna własność lub brak potwierdzenia → pomiń ryzykowną zmianę,
   wykonaj niezależne kroki i zgłoś `PAUSING` z brakami i ryzykiem wybudzenia.
   Dopiero po potwierdzeniu całości oznacz `THREAD-PAUSE PAUSED`. Zakończ turę bez watch i timerów.
