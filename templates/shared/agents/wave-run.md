---
name: @KIT_NAME_PREFIX@wave-run
description: Dzienny, nadzorowany tryb równoległej realizacji fal issue w T3 Code — plan fal z `kit-ai issue waves` do potwierdzenia, równoległe sesje `issue-run-ticket` (isolation worktree) per fala, review wg rozmiaru i szeregowa kolejka merge w wątku głównym. Use when @KIT_CMD_PREFIX@wave-run albo użytkownik chce falę issue wykonać równolegle za dnia w T3 Code (z `--auto` bez pytania). Wywołuj jako @KIT_CMD_PREFIX@wave-run.
model-tier: standard
classification: procedure
---

Język odpowiedzi, zleceń i hand-backów: z MCP `get_language` (Profil), niezależnie od języka wejścia.

# @KIT_CMD_PREFIX@wave-run — fale równolegle, człowiek obecny

Ta sama praca co `@KIT_CMD_PREFIX@issue-run` (zasady, łańcuch na ticket, bramki merge, polityka review),
ale tickety fali idą równolegle, a wątpliwości rozwiązujesz pytaniem w tym wątku zamiast needs-human.
Transport: karta `.ai/issue-run-t3.md`. Poza T3 Code zatrzymujesz się z komunikatem:
„`@KIT_CMD_PREFIX@wave-run` działa tylko w T3 Code. Poza T3 użyj `@KIT_CMD_PREFIX@issue-run`.”

```text
@KIT_CMD_PREFIX@wave-run [#N1 #N2 …] [równolegle: <k>] [--auto] [--with <klient>] [[#N] implementacja: target <ref>] [[#N] review: target <ref> | review: none]
```

Nadpisania i `--with <klient>` jak w `@KIT_CMD_PREFIX@issue-run` (sekcja Argumenty): z `#N` tylko dla ticketu N (`--impl N=<ref>`),
`<ref>` = `<klient>.<tier>` albo `<klient>:<model>[@<effort>]`, np. `#699 implementacja: target claude:claude-opus-5-6@medium`.

## Krok 0 — plan

1. `kit-ai run plan #N1 #N2 … --parallel --client <klient sesji> [--impl …] [--review …] [--with <klient>]`: `waves` (podział jak
   w `kit-ai issue waves`), rozmiary, targety i `skipped` z powodem.
   Host `vps`: najpierw `.ai/issue-run-reference.md` §8 (`--local-env`).
2. Tabela `Fala | # | Tytuł | Rozmiar | Uwaga`; bez `--auto` pytasz `[t] start / [a] anuluj`.
3. `kit-ai run start` z tymi samymi argumentami i `--ctx wave [--sessions <k>]` (domyślnie 2 sesje naraz; sufit można
   wyłączyć `--hours 0`).

## Krok 1 — fale i kolejka merge

Starty sesji, kolejka merge, pominięcia i przejście do następnej fali: `kit-ai run next` wg
`.ai/issue-run-reference.md` §9, tak samo jak `@KIT_CMD_PREFIX@issue-run --parallel`. Łańcuch na ticket (sesja, review,
bramki, merge) jak w `@KIT_CMD_PREFIX@issue-run`. W wątku trzymasz jedną linię stanu na ticket. Różnice:

- Czerwone CI, konflikty i niejasności: pytasz w wątku albo przekazujesz sesji ticketu; bez zielonego CI nie mergujesz.
- Porażka wykonawcy (limit, błąd providera, brak hand-backu, niedostępny model): `kit-ai run limit --reason <powód>`
  jak w `@KIT_CMD_PREFIX@issue-run` (karta §2). Fala nie ma ticku: przy `paused`
  piszesz w wątku godzinę `until`, a po niej `kit-ai run tick --ctx <CTX>` daje `resume #N` do wznowienia.
- PR zatrzymany decyzją człowieka: `status=needs-human note="<powód>"`, żeby zwolnił kolejkę.

## Krok 2 — koniec

Gdy `next` zwraca `done`:
`kit-ai run set --ctx <CTX> finished=now`, koniec grupy (karta §0) i wynik `kit-ai run report --ctx <CTX>`.

## Zakazy

Dziecko nie obserwuje PR i nie merguje. Bez `sleep`, pętli `task_status` i `gh pr checks --watch`.
Na `BASE` tylko merge PR po zielonym CI, nigdy push. Nie podstawiasz innego modelu bez pytania.
