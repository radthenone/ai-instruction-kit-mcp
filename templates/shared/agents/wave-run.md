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
@KIT_CMD_PREFIX@wave-run [#N1 #N2 …] [--auto] [--agy] [[#N] implementacja: target <ref>] [[#N] review: target <ref> | review: none]
```

Nadpisania i `--agy` jak w `@KIT_CMD_PREFIX@issue-run` (sekcja Argumenty): z `#N` tylko dla ticketu N (`--impl N=<ref>`),
`<ref>` = `<klient>.<tier>` albo `<klient>:<model>[@<effort>]`, np. `#699 implementacja: target claude:claude-opus-5-6@medium`.

## Krok 0 — plan

1. `kit-ai issue waves #N1 #N2 … --format json`: fale (`waves[].numbers`) i `excluded` z powodem.
2. `kit-ai run start #N1 #N2 … --ctx wave --client <klient sesji> [--impl …] [--review …] [--agy]`: katalog,
   rozmiary, targety i pominięcia (stan jak w nocy, sufit można wyłączyć `--hours 0`).
   Host `vps`: najpierw `.ai/issue-run-reference.md` §8 (`--local-env`).
3. Tabela `Fala | # | Tytuł | Rozmiar | Uwaga`; bez `--auto` pytasz `[t] start / [a] anuluj`.

## Krok 1 — fala równolegle

Dla każdego ticketu fali jedna sesja `issue-run-ticket` (karta §1, `isolation: "worktree"`), wszystkie
naraz; zlecenie jak w `@KIT_CMD_PREFIX@issue-run` (łańcuch, krok 1). Handoffy tylko od zmergowanych
blokujących z poprzednich fal. W wątku trzymasz jedną linię stanu na ticket.

## Krok 2 — review i kolejka merge

- Review: agenci z `reviews` ticketu i `required_reviews` z `kit-ai gates`, każdy na swoim `target` (karta §1a); do sesji ticketu wracają
  tylko potwierdzone High/Medium, reszta do body PR. Nie zakładasz issue z uwag review.
- Merge szeregowo, jeden PR naraz, w kolejności fal: `link_pull_request` dla PR fali, `watch_pull_request`
  dla bieżącego, przed każdym kolejnym merge re-sync dziecka z `origin/<BASE>` (`t3_thread_send`: merge
  `origin/<BASE>` + push), potem bramki i merge wg karty §4a, sprzątanie wg §5.
- Czerwone CI, konflikty i niejasności: pytasz w wątku albo przekazujesz sesji ticketu; bez zielonego CI nie mergujesz.
- Porażka wykonawcy (limit, błąd providera, brak hand-backu, niedostępny model): `kit-ai run limit --reason <powód>`
  jak w `@KIT_CMD_PREFIX@issue-run` (karta §2). Fala nie ma ticku: przy `paused`
  piszesz w wątku godzinę `until`, a po niej `kit-ai run tick --ctx <CTX>` daje `resume #N` do wznowienia.

## Krok 3 — następna fala i koniec

Fala N+1 startuje po opróżnieniu kolejki merge fali N (każdy PR `MERGED` albo zatrzymany decyzją
człowieka). Ticket zależny od niezmergowanego blokującego → `skipped`. Na końcu
`kit-ai run set --ctx <CTX> finished=now` i wynik `kit-ai run report --ctx <CTX>`.

## Zakazy

Dziecko nie obserwuje PR i nie merguje. Bez `sleep`, pętli `task_status` i `gh pr checks --watch`.
Na `BASE` tylko merge PR po zielonym CI, nigdy push. Nie podstawiasz innego modelu bez pytania.
