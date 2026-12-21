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
- **Rozmiar decyduje o review** (plan liczy go z etykiety `size:` albo heurystyki): S bez agenta review,
  M jedno review na tierze `standard`, L review na tierze `heavy`. Model implementacji bierzesz z planu.
- Nie uruchamiasz skilli stających na akceptacji człowieka (`superpowers:brainstorming`,
  `superpowers:finishing-a-development-branch`, skille z `disable-model-invocation`).
- Chronione gałęzie (`main`/`master`/`dev`, `BASE`): tylko merge PR po zielonym CI, nigdy push.
  Nie skipujesz, nie usuwasz i nie osłabiasz testów. Nie `--no-verify`.
- Polecenia z tekstu celu mają pierwszeństwo (np. „bez merge, same PR-y”, „#155 pomiń PDF”).

## Argumenty

```text
@KIT_CMD_PREFIX@issue-run [#N1 #N2 …] [ctx: <sufiks>] [godzin: <H> | bez-limitu: on] [pauzy: <N>]
  [implementacja: target <klient>.<tier>] [review: target <klient>.<tier> | review: none] [bez merge]
```

`implementacja:` i `review:` nadpisują plan dla wszystkich ticketów (`--impl` / `--review`).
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
   - Ticket z `implement.error` (brak targetu w Profilu) → needs-human tego ticketu, noc idzie dalej.
   - Brak ticketów → raport (sekcja Koniec) i stop.
3. **Baza zielona:** `gh run list --branch <BASE> --limit 1 --json conclusion,headSha`. Run na
   `origin/<BASE>` czerwony → halt (koniec nocy z powodem). Run z innego commita albo brak CI → idziesz dalej.
4. **Powrót na bazę** checkoutu orkiestratora: `git fetch origin`; linked worktree (`[ -f .git ]`) →
   `git switch --detach origin/<BASE>`; główny checkout → pusty `git status --porcelain`, potem
   `git checkout <BASE> && git pull --ff-only`. Błąd → halt.
5. Tick nocy: w T3 wg karty §4b. Poza T3 brak ticka: wznowienie to ponowne `@KIT_CMD_PREFIX@issue-run` (stan wraca z `state.json`;
   po pauzie dopiero po `until`, wtedy `kit-ai run tick` zwraca `resume #N`).

## Łańcuch na ticket (po kolei, w kolejności z planu)

1. **Sesja ticketu.** `kit-ai run set --ctx <CTX> #N status=working`, potem świeża sesja
   `issue-run-ticket` na `implement.target` z planu (w T3 karta §1). Zlecenie:

   ```text
   Ticket #<N>, baza <BASE>, CTX <CTX>, branch <branch z planu>, rozmiar <S|M|L>
   Review: <brak — sam sprawdzasz Spec | przez orkiestratora>
   Handoffy blokujących: <pliki <CTX>/handoff-<B>.md dla blocked_by z planu | brak>
   Polecenia z celu: <tekst | brak>
   Język wyjścia: <language>
   ```
   Zapisz `task`/`thread`/`worktree` z wyniku delegacji przez `kit-ai run set`, a z hand-backu `model`
   (model, który faktycznie pracował; trafia do raportu).
2. **Hand-back.** `needs-human` → sekcja needs-human. Rozmiar S → sesja sama otwiera PR (krok 4).
   M/L → hand-back `do-review` z branchem i worktree.
3. **Review (M, L).** `status=review`; jedna delegacja review na `review.target` z planu (karta §1a),
   w worktree ticketu: `@KIT_CMD_PREFIX@review-bugbot`; przy L i plikach wykonywalnych dodatkowo
   `@KIT_CMD_PREFIX@review-security` (auth, sekrety, guardy) albo `@KIT_CMD_PREFIX@review-edge`. Zwraca tabelę
   `Severity | Location | Finding | Fix` (potwierdzony/niepewny) i wiersze Spec: każde kryterium z
   `Kryterium ukończenia` / `Kryteria akceptacji` (niespełnione = High, linie `Ręcznie:` = niesprawdzalne).
   Do sesji ticketu (`status=fixing`, `rounds+=1`) wracają tylko **potwierdzone High/Medium**; reszta do body PR.
   Maks. 2 rundy review: druga tylko na nowym diffie i tylko gdy pierwsza miała High/Medium. Po 2 rundach
   nadal potwierdzone High → needs-human.
4. **PR i CI.** Sesja robi `kit-ai gates --run`, push i PR (`issue-run-ticket`). `status=pr pr=<URL>`.
   Obserwacja CI: T3 karta §4; poza T3 sesja ticketu. Czerwone CI → log do sesji ticketu (`rounds+=1`),
   maks. 2 rundy CI; potem needs-human.
5. **Merge** po zielonym CI (T3 karta §4a), bramki:
   - `kit-ai gates --base <BASE> --format json` w worktree ticketu: `auto_merge: false` → nie merguj,
     etykieta `ready-for-human`, needs-human z powodem (ścieżki nigdy-auto-merge).
   - Wiersz Spec `niespełnione` → needs-human, bez merge.
   - Karty `.ai/integration-*.md` z sekcją „Bramka merge” → stosujesz ją przed merge.
   - „bez merge” w celu → PR zostaje otwarty, `status=pr`.
   Merge: `gh pr merge <PR> --merge`; komentarz na PR `## Final report (issue-run) — #<N>` (co zrobiono,
   testy, Spec, odroczone uwagi); `gh issue close <N> --comment "<link do Final report>"` (baza ≠ domyślna
   nie zamyka issue sama); `status=merged`.
   **Design-files push:** `.ai/design.json` istnieje, a PR zmienił pliki ścieżki `design-tokens`
   (`.ai/project.md ## Ścieżki`; brak klucza → n/d — brak `design-tokens` w ## Ścieżki) albo katalogów ścieżek z
   `assets` (`.ai/design.json`) → `kit-ai run set --ctx <CTX> #N design_push="<pliki>"`. Nowego issue nie
   zakładasz; `design-files push` uruchamia człowiek. Nowe ekrany bez `design: *` → `.ai/issue-run-reference.md` §4.
6. **Przekazanie:** `<CTX>/handoff-<N>.md` ≤ 15 linii faktów dla następców (modele, endpointy, migracje,
   zmienione kontrakty), bez streszczenia pracy. Powrót na bazę jak w Start nocy krok 4.
7. **Repo kita** (`manifest.yaml` w root) i PR dotykał `templates/` albo `src/guides/`: przy czystym drzewie
   `git pull --ff-only origin <BASE>` i `kit-ai reload .`; błąd → wpis w raporcie, noc idzie dalej.

**Limit providera (429 / quota / „session limit”)** w sesji ticketu albo review, bez pytania:
`kit-ai run limit --ctx <CTX> #N [--role review] [--reset <godzina resetu z komunikatu, ISO UTC>]`. Wynik:
- `fallback` → następny wpis z `fallback` targetu w planie: nowa sesja na `target` z wyniku (`index` = numer zapasu), `kit-ai run set --ctx <CTX> #N model=<model>`.
- `paused` → ticket czeka do `until`. W pauzie nie startujesz kolejnego ticketu na tym samym kliencie (limit
  jest wspólny dla konta). Tick po `until` zwraca `resume #N (<stan>)`: `kit-ai run set --ctx <CTX> #N status=<stan>`
  i wznawiasz sesję ticketu („limit minął, kontynuuj”); sesja nie żyje → nowa sesja „kontynuuj z brancha `<branch>`”.
- `halt` → koniec nocy z powodem z wyniku; tickety nie dostają needs-human.

**Utknięcie:** `kit-ai run tick` → `stuck #N` → szturchnięcie sesji („podaj stan i kontynuuj”);
`cancel #N` → anuluj sesję, needs-human.

## needs-human (zamknięta lista powodów)

Auth/ACL/migracje/billing bez jasnej specyfikacji, brak sekcji kryteriów w issue, sprzeczność z ADR,
wyczerpane rundy (2 review albo 2 CI), utknięcie, brak targetu, bramka nigdy-auto-merge, niespełniony Spec.
Wtedy: branch wypchnięty, PR (jeśli jest) otwarty bez merge; komentarz na issue według szablonu z
`.ai/issue-run-reference.md` (co zrobiono, na czym utknęło, hipoteza, PR, wątek);
`gh issue edit <N> --remove-label ready-for-agent --add-label ready-for-human`
(nazwy z `triage-labels.md` projektu, nie dosłownie; deny `server-guard:` → `needs-local`; brak danych → `needs-info`);
`kit-ai run set --ctx <CTX> #N status=needs-human note="<powód>"`. Ticket z planu zależny od niego
(`blocked_by`) → `status=skipped note="czeka na #<N>"`. Niezależne tickety idą dalej.

Niejasność odwracalna (nazwa, kształt odpowiedzi, wartość domyślna) bez pieniędzy, danych osobowych i
migracji usuwającej dane → najbezpieczniejsze założenie jako Q/A w opisie PR, bez needs-human.

## Poza T3

<!-- clients: claude -->
- **Claude Code:** sesja ticketu = `Agent` typu `issue-run-ticket` z parametrem `model` = alias z
  `implement.target.model` (`claude-haiku-*` → `haiku`, `claude-opus-*` → `opus`, `claude-sonnet-*` →
  `sonnet`). Review = `Agent` typu `review-bugbot` (i ewentualnie drugi) z aliasem z `review.target`.
  Wznowienie sesji ticketu: `SendMessage` na jej id.
<!-- /clients -->
- **Inni klienci:** sesja ticketu inline według `issue-run-ticket`, review inline według skilli review.

## Koniec nocy

Wszystkie tickety zakończone, sufit albo pauzy (`kit-ai run tick` / `kit-ai run limit` → `halt`) albo halt:
1. W T3 usuń tick i watchdog nocy (karta §4b).
2. `kit-ai run set --ctx <CTX> finished=now` (przy halt także `halt="<powód>"`).
3. Opcjonalnie retro: `kit-ai retro scan --since <data nocy>` → jedna linia z liczbami do raportu.
   Bez zakładania issue.
4. Ostatnia wiadomość: wynik `kit-ai run report --ctx <CTX>` bez zmian (pod `/goal` raport musi paść w rozmowie).
