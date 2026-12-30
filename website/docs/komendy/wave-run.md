# wave-run

`/kit-ai:wave-run` to dzienny, nadzorowany tryb równoległy w T3 Code: kilka niezależnych issue naraz, każde w osobnym worktree, a merge szeregowo w wątku głównym. Działa jak [`issue-run`](issue-run.md) (te same rozmiary, review, bramki i stan w `kit-ai run`), ale przy wątpliwości pyta Ciebie w wątku zamiast zostawiać `needs-human`.

## Przykłady

```text
/kit-ai:wave-run #150 #151 #152          # plan fal do potwierdzenia: [t] start / [a] anuluj
/kit-ai:wave-run #150 #151 --auto        # bez pytania
/kit-ai:wave-run #150 #151 #152 równolegle: 3   # do 3 sesji naraz (domyślnie 2)
/kit-ai:wave-run #150 #151 --with agy    # implementacja najpierw na Antigravity, zapas: zwykły łańcuch
/kit-ai:wave-run #150 review: target claude.heavy
/kit-ai:wave-run #150 #151 #151 implementacja: target claude:claude-opus-5-6@medium   # tylko #151
```

Nadpisania targetów (globalne i per ticket `#N`, jawny model) działają jak w [`issue-run`](issue-run.md).

## Przebieg

1. **Plan:** `kit-ai run plan #… --parallel` dzieli issue na fale tym samym kodem co `kit-ai issue waves` (niezależne w jednej fali, zależne w kolejnych; issue bez ścieżek w `## Zakres` zawsze osobno) i liczy rozmiary oraz modele. Po potwierdzeniu `kit-ai run start #… --parallel --ctx wave` zapisuje stan.
2. **Fala:** jedna sesja `issue-run-ticket` na ticket, najwyżej `k` naraz (`delegate_task`, `isolation: worktree`).
3. **Review** wg rozmiaru: agenci z `reviews` planu, każdy na swojej klasie z `agents:`; do sesji wracają tylko potwierdzone High/Medium.
4. **Kolejka merge:** jeden PR naraz, w kolejności fal; przed każdym merge re-sync z bazą, potem bramki i merge jak w `issue-run`.
5. **Następna fala** startuje po opróżnieniu kolejki poprzedniej. Na końcu `kit-ai run report`.

Plan, kolejkę i stan liczy ten sam kod co w [`issue-run --parallel`](issue-run.md#fale-rownolegle): kolejny krok podaje `kit-ai run next`.

`wave-run` działa tylko w T3 Code. Poza T3 użyj [`issue-run`](issue-run.md), który robi tickety po kolei.

## `wave-run` a `issue-run`

| | `wave-run` | `issue-run` |
| --- | --- | --- |
| Kiedy | za dnia, jesteś w wątku | w nocy albo w dzień, bez Ciebie |
| Tickety | równolegle, falami | po kolei, z `--parallel` falami |
| Niejasność | pytanie w wątku | `needs-human` i następny ticket |
| Klient | tylko T3 Code | dowolny (T3 z kartą transportu) |
