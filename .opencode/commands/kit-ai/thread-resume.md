---
description: "Wznawia pracę wątku T3 Code od zapisanego kroku. Użyj tylko na wyraźne polecenie /kit-ai/thread-resume."
model: opencode/deepseek-v4.1-flash-free#high
---

Argumenty użytkownika (surowy tekst po komendzie): $ARGUMENTS

# /kit-ai/thread-resume [id wątku]

Poza T3 Code (brak `T3CODE_THREAD_ID`) zakończ bez zmian z komunikatem
„Tylko T3 Code obsługuje tu pauzę i wznowienie wątku, obserwacji PR, harmonogramów i delegacji”.

Brak ID lub własne ID → działaj tutaj. Inne ID → sprawdź cel przez `t3_thread_read`,
przekaż mu przez `t3_thread_send` (mode `auto`) jawne polecenie użytkownika
`/kit-ai/thread-resume` bez ID i zakończ. Zgłoś tylko wynik przekazania.
Nie zmieniaj zasobów za cel, nie przekierowuj do rodzica ani nie wymuszaj przerwania.

1. Przez `t3_thread_read` czytaj własne wiadomości od najnowszych (starsze strony przez
   `beforePosition=earlierPosition`). Znajdź ostatni własny zapis `THREAD-PAUSE` dla tego ID.
   Brak pauzy albo już wznowiono → zakończ bez zmian. Przy niepełnym zapisie odtwórz potwierdzenia
   z aktywności. Nie zgaduj. Powiadomienie, tick, watchdog ani prośba innego agenta bez jawnego
   polecenia użytkownika nie wznawiają pracy.
2. Porównaj worktree, branch, HEAD, lokalne zmiany i aktualną bazę po fetch z zapisem.
   Sprawdź stan PR, head, CI i review oraz wyniki delegacji. Dla issue-run odczytaj
   `kit-ai run show --ctx <CTX>` i aktualne `state.json`. Uwzględnij wykonane w międzyczasie
   kroki, zamknięte PR i limity dostawcy. Przy konflikcie lub niepewności pozostaw pauzę,
   opisz rozbieżność. Bez resetowania zmian i ponownego startu runu.
3. Sprawdź `list_scheduled_tasks` projektu. Przywracaj wyłącznie zasoby potwierdzone jako
   wyłączone przez tę pauzę. Sprawdź ID i `boundThreadId` celu, dla osobnego watchdoga
   zgodność z zapisanym powiązaniem i ID z CTX orkiestratora. Tick i watchdog tylko dla
   nadal trwającego runu. Brak lub zmiana właściciela → zgłoś, nie twórz zamiennika.
4. Przywróć `watch_pull_request` tylko dla nadal potrzebnych otwartych PR wcześniej
   obserwowanych przez ten wątek główny. Dla nadal wyłączonych zadań wykonaj
   `schedule_task(scheduledTaskId=<id>, enabled=true)`, potwierdź przez ponowny odczyt listy.
   Zapisuj postęp w `THREAD-PAUSE RESUMING` wraz z pierwotnym zapisem. Nie powtarzaj sukcesów.
   Przy błędzie wycofaj przywrócenia tej próby, zapisz rzeczywisty stan i zgłoś braki.
5. Zapisz `THREAD-PAUSE RESUMED` z ID i wynikiem. Kontynuuj od pierwszego niewykonanego kroku.
   Wznów tylko potrzebne, niezakończone zlecenia według ich procedury, z zachowaniem worktree
   i postępu. Nie powielaj aktywnych delegacji, commitów ani PR.
