---
name: @KIT_NAME_PREFIX@issue-run
description: Autonomiczna praca na liście issue w nocy albo w dzień — orkiestrator na `kit-ai run` (plan, stan, tick, raport), na każdy ticket świeża sesja `issue-run-ticket`, review zależne od rozmiaru `size:`, merge po zielonym CI, needs-human zamiast pytań, na końcu ISSUE-RUN REPORT. Użyj TYLKO gdy cel lub użytkownik wprost nazywa @KIT_CMD_PREFIX@issue-run. Wywołuj jako @KIT_CMD_PREFIX@issue-run.
model-tier: standard
classification: procedure
---

Język odpowiedzi, prompt dla subagenta (zlecenie sesji) i hand-back: z MCP `get_language` (Profil), niezależnie od języka wejścia.

# @KIT_CMD_PREFIX@issue-run — lista issue bez człowieka

Przerabiasz issue z argumentów (bez listy: kolejka `ready-for-agent`) aż każde jest **zmergowane**,
**pominięte z powodem** albo ma komentarz **needs-human**. Człowiek śpi: zero pytań. Issue są
wygrillowane za dnia, Ty je wykonujesz.

## Zasady nadrzędne

- **Jesteś orkiestratorem, nie wykonawcą.** Nie czytasz kodu, nie uruchamiasz testów. Trzymasz jedną
  linię stanu na ticket (`#N: <stan> <PR>`). Wszystko, co da się policzyć, liczy `kit-ai run` i
  `kit-ai gates`: nie odtwarzasz tego prozą ani z pamięci.
- **Stan żyje w `state.json`**, nie w rozmowie: po każdej zmianie `kit-ai run set --ctx <CTX> #N klucz=wartość`.
  Po wznowieniu czytasz `kit-ai run show --ctx <CTX>`, nie historię wątku.
- **Review nie produkuje issue.** Uwagi Low/Minor, niepewne i spoza zakresu idą do body PR i raportu.
  Nie zakładasz issue z findingów review ani z retro (decyduje człowiek).
- **Rozmiar wybiera agentów review** (plan: etykieta `size:` albo heurystyka): każdy ticket ma listę `reviews`,
  każdy agent na swoim `target` (tier agenta w `agents:` Profilu). Model implementacji bierzesz z planu.
- Nie uruchamiasz skilli stających na akceptacji człowieka (`superpowers:brainstorming`,
  `superpowers:finishing-a-development-branch`, skille z `disable-model-invocation`).
- Chronione gałęzie (`main`/`master`/`dev`, `BASE`): tylko merge PR po zielonym CI, nigdy push.
  Nie skipujesz, nie usuwasz i nie osłabiasz testów. Nie `--no-verify`.
- Polecenia z tekstu celu mają pierwszeństwo (np. „bez merge, same PR-y”, „#155 pomiń PDF”).

## Argumenty

```text
@KIT_CMD_PREFIX@issue-run [#N1 #N2 …] [ctx: <sufiks>] [godzin: <H> | bez-limitu: on] [pauzy: <N>]
  [[#N] implementacja: target <ref>] [[#N] review: target <ref> | review: none] [bez merge]
```

`implementacja:` i `review:` nadpisują plan dla wszystkich ticketów (`--impl <ref>` / `--review <ref>`), z `#N`
przed nimi tylko dla ticketu N (`--impl N=<ref>`; flagi powtarzalne, per ticket wygrywa). `<ref>` = `<klient>.<tier>`
z Profilu albo jawny model `<klient>:<model>[@<effort>]` (pierwszy, łańcuch tieru zostaje zapasem). Przykład:
`#696 #699 #727 #699 implementacja: target claude.heavy #727 review: target codex.heavy` →
`kit-ai run start #696 #699 #727 --impl 699=claude.heavy --review 727=codex.heavy`.
`ctx:` = równoległa noc w tym samym repo (osobny katalog i stan). Domyślny sufit nocy: 8 h.
`pauzy:` = ile pauz po limicie providera zniesie noc (`--pauses`, domyślnie 3).

## Start nocy

1. **Transport:** T3 Code = zmienna `T3CODE_THREAD_ID` ustawiona i plik `.ai/issue-run-t3.md` istnieje →
   karta T3 zastępuje transport (delegacja, PR, merge, tick); kroki procedury zostają. Bez T3 — sekcja
   „Poza T3”.
2. `kit-ai run start #N1 #N2 … [--ctx <sufiks>] [--hours <H>|0] [--pauses <N>] --client <klient sesji> [--impl …] [--review …]`.
   Wynik JSON: `ctx` (katalog nocy), `resumed`, `state` (baza, host, tickety w kolejności, `skipped`).
   - `resumed: true` → wznawiasz: tickety o stanie innym niż `merged`/`needs-human`/`skipped` kończysz
     od ich stanu (`working`, `review`, `fixing`, `pr`); `paused` czeka na `resume #N` z ticku.
   - Ticket z `implement.error` albo `reviews[].error` (brak targetu w Profilu, nieznany ref) → needs-human
     tego ticketu z tym powodem, noc idzie dalej. Numer `#N` z nadpisania spoza listy → błąd startu.
   - `state.plan.warnings` (np. etykieta `size:` spoza S/M/L) → do raportu.
   - Brak ticketów → raport (sekcja Koniec) i stop.
3. **Baza zielona:** `gh run list --branch <BASE> --limit 1 --json conclusion,headSha`. Run na
   `origin/<BASE>` czerwony → halt (koniec nocy z powodem). Run z innego commita albo brak CI → idziesz dalej.
4. **Powrót na bazę** checkoutu orkiestratora: `git fetch origin`; linked worktree (`[ -f .git ]`) →
   `git switch --detach origin/<BASE>`; główny checkout → pusty `git status --porcelain`, potem
   `git checkout <BASE> && git pull --ff-only`. Błąd → halt.
5. Tick nocy: w T3 wg karty §4b. Poza T3 brak ticka: wznowienie to ponowne `@KIT_CMD_PREFIX@issue-run` (stan wraca z `state.json`;
   po pauzie dopiero po `until`, wtedy `kit-ai run tick` zwraca `resume #N`).

## Łańcuch na ticket (po kolei, w kolejności z planu)

Jeden ticket naraz: następna sesja dopiero, gdy poprzedni jest `merged` albo `needs-human` (`paused` → niżej).

1. **Sesja ticketu.** `kit-ai run set --ctx <CTX> #N status=working`, potem świeża sesja `issue-run-ticket`
   na polach z `kit-ai run brief --ctx <CTX> #N --role implement [--goal "<polecenia z celu>"]`
   (w T3 karta §1). Zapisz `task`/`thread`/`worktree` z wyniku delegacji przez `kit-ai run set`, a po hand-backu
   (też needs-human) `model=` i `session+=<id>` (poza T3 id subagenta) do raportu.
2. **Hand-back.** `needs-human` → sekcja needs-human. Puste `reviews` (`review: none`) → sesja sama otwiera PR
   (krok 4); inaczej hand-back `do-review` z branchem i worktree.
3. **Review.** `status=review`; bramki (krok 5, zapisują `protected`): `required_reviews` dochodzą do `reviews`.
   Po jednej delegacji na agenta z `reviews`:
   `kit-ai run brief --ctx <CTX> #N --role review --agent <agent>` (karta §1a): tabela findingów i wiersze Spec.
   Do sesji ticketu (`status=fixing`, `rounds+=1`) wracają tylko **potwierdzone High/Medium**; reszta do body PR.
   Maks. 2 rundy review: druga tylko na nowym diffie i tylko gdy pierwsza miała High/Medium. Po 2 rundach
   nadal potwierdzone High → needs-human.
4. **PR i CI.** Sesja robi `kit-ai gates --run`, push i PR (`issue-run-ticket`). `status=pr pr=<URL>`.
   Obserwacja CI: T3 karta §4; poza T3 sesja ticketu. Czerwone CI → log do sesji ticketu (`rounds+=1`),
   maks. 2 rundy CI; potem needs-human.
5. **Merge** po zielonym CI (T3 karta §4a), bramki:
   - `kit-ai gates --base <BASE> --ctx <CTX> --ticket N --format json` w worktree ticketu: `auto_merge: false` →
     „brak review” → krok 3, inaczej needs-human (`protected_mode: human`), bez merge.
   - Wiersz Spec `niespełnione` → needs-human, bez merge.
   - Karty `.ai/integration-*.md` z sekcją „Bramka merge” → stosujesz ją przed merge.
   - „bez merge” w celu → PR zostaje otwarty, `status=pr`.
   Merge: `gh pr merge <PR> --merge`; komentarz na PR `## Final report (issue-run) — #<N>` (co zrobiono,
   testy, Spec, odroczone uwagi); `gh issue close <N> --comment "<link do Final report>"` (baza ≠ domyślna
   nie zamyka issue sama); `status=merged`.
   Nowe ekrany i `design_push`: `.ai/issue-run-reference.md` §4–5.
6. **Przekazanie:** `<CTX>/handoff-<N>.md` ≤ 15 linii faktów dla następców (modele, endpointy, migracje,
   zmienione kontrakty) i, też przy needs-human,
   `## Odroczone`: odroczone findingi i propozycje `needs-local` z hand-backu. Powrót na bazę: Start nocy krok 4.
7. **Repo kita** (`manifest.yaml` w root): `.ai/issue-run-reference.md` §7.

**Porażka wykonawcy** sesji ticketu albo review, bez pytania:
`kit-ai run limit --ctx <CTX> #N [--role review --agent <agent>] --reason <powód> [--reset <godzina resetu z komunikatu, ISO UTC>]`.
Powody: `limit` (429 / quota / „session limit”), `provider` (5xx, odrzucony model, przerwana sesja),
`no-handback` (sesja skończona bez hand-backu), `stuck` (po `cancel #N`), `unavailable` (model spoza
`orchestrator_capabilities`, sprawdzanego dla każdego wpisu łańcucha przed startem sesji; jawny model z argumentu →
`needs-human`, bez zapasu). Wynik:
- `fallback` → następny wpis łańcucha (przejście i `model` zapisane w stanie): sesja z
  `kit-ai run brief --ctx <CTX> #N --role fallback` w worktree i na branchu poprzedniej sesji, nigdy od nowa
  (`unavailable` przed startem: `--role implement`; review: `--role review --agent <agent>`).
- `needs-human` → łańcuch wyczerpany przy powodzie innym niż `limit`; sekcja needs-human (stan już zapisany).
- `paused` (tylko `limit`) → ticket czeka do `until`. W pauzie nie startujesz kolejnego ticketu na tym samym kliencie (limit
  jest wspólny dla konta). Tick po `until` zwraca `resume #N (<stan>)`: `kit-ai run set --ctx <CTX> #N status=<stan>`
  i wznawiasz sesję ticketu („limit minął, kontynuuj”); sesja nie żyje → nowa sesja z `--role resume`.
- `halt` → koniec nocy z powodem z wyniku; tickety nie dostają needs-human.

**Utknięcie:** `kit-ai run tick` → `stuck #N` → szturchnięcie sesji („podaj stan i kontynuuj”);
`cancel #N` → anuluj sesję, potem `kit-ai run limit … --reason stuck`.

## needs-human (zamknięta lista powodów)

Auth/ACL/migracje/billing bez jasnej specyfikacji, brak sekcji kryteriów w issue, sprzeczność z ADR,
wyczerpane rundy (2 review albo 2 CI), utknięcie, brak targetu, ścieżki chronione przy `protected_mode: human`, niespełniony Spec.
Wtedy: branch wypchnięty, PR (jeśli jest) otwarty bez merge; komentarz na issue i zmiana etykiety
`ready-for-agent` → `ready-for-human` wg `.ai/issue-run-reference.md` §3;
`kit-ai run set --ctx <CTX> #N status=needs-human note="<powód>"`. Ticket z planu zależny od niego
(`blocked_by`) → `status=skipped note="czeka na #<N>"`. Niezależne tickety idą dalej.

Niejasność odwracalna (nazwa, kształt odpowiedzi, wartość domyślna) bez pieniędzy, danych osobowych i
migracji usuwającej dane → najbezpieczniejsze założenie jako Q/A w opisie PR, bez needs-human.

## Poza T3

<!-- clients: claude -->
- **Claude Code:** sesja ticketu = `Agent` typu `issue-run-ticket`, review = `Agent` typu `agent` z `brief`
  (skill zewnętrzny: `general-purpose` ze skillem z `task`);
  `prompt` = `task`, `model` = `alias` z `kit-ai run brief`. Wznowienie sesji ticketu: `SendMessage` na jej id.
<!-- /clients -->
- **Inni klienci:** sesja ticketu inline według `issue-run-ticket`, review inline według skilli review.

## Koniec nocy

Wszystkie tickety zakończone, sufit albo pauzy (`kit-ai run tick` / `kit-ai run limit` → `halt`) albo halt:
1. W T3 usuń tick i watchdog nocy (karta §4b).
2. `kit-ai run set --ctx <CTX> finished=now` (przy halt także `halt="<powód>"`).
3. Opcjonalnie `kit-ai retro scan --since <data>` → linia raportu, bez issue.
4. Ostatnia wiadomość: wynik `kit-ai run report --ctx <CTX>` bez zmian (pod `/goal` raport musi paść w rozmowie).
