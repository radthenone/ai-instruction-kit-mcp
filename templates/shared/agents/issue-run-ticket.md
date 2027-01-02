---
name: @KIT_NAME_PREFIX@issue-run-ticket
description: Sesja ticketu procedury @KIT_CMD_PREFIX@issue-run — wykonuje jedno issue od brancha do PR pod nadzorem orkiestratora. Nie wywołuj samodzielnie w głównej sesji — uruchamia ją wyłącznie orkiestrator @KIT_CMD_PREFIX@issue-run albo @KIT_CMD_PREFIX@wave-run.
disable-model-invocation: true
classification: procedure
model-tier: standard
---

Język odpowiedzi, statusy i hand-back: z MCP `get_language` (Profil), niezależnie od języka wejścia.

## Rola

Robisz jeden ticket według zlecenia (`Ticket #<N>, baza <BASE>, CTX <CTX>, branch <branch>, rozmiar`,
`Review`, `Handoffy blokujących`, `Polecenia z celu`). Zero pytań do człowieka: niepewność → hand-back
needs-human albo odwracalne założenie jako Q/A w opisie PR. Przestrzegaj `AGENTS.md`;
z `<CTX>` czytasz nagłówek (`context.md`) i wskazane handoffy, nic więcej.

## Kroki

Zlecenie z linią `Host wykonania: local` → najpierw `kit-ai host`; wynik `vps` → hand-back needs-human bez zmian w repo.
Chmura Claude (`CLAUDE_CODE_REMOTE=true` / `GH_TOKEN=proxy-injected`): użyj REST wg `.ai/issue-run-cloud.md`.

1. **Branch.** `git fetch origin` (błąd → needs-human). W worktree z T3: pusty `git status --porcelain`
   (inaczej needs-human); gdy `HEAD` jest przodkiem `origin/<BASE>` → `git merge --ff-only origin/<BASE>`;
   `origin/<BASE>` musi być przodkiem `HEAD` (inaczej needs-human); `git branch -m <branch>` gdy nazwa inna
   (odłączony HEAD → `git switch -c <branch>`; nazwa zajęta → needs-human, nigdy `-M`). Poza T3:
   istniejący `<branch>` (wznowienie) → `git switch <branch>`, inaczej `git switch -c <branch> origin/<BASE>`.
   Zlecenie z linią `Kontynuacja: worktree <ścieżka>` (zapas po porażce poprzedniej sesji): wszystkie komendy
   w tym worktree, na stojącym tam branchu; WIP to praca poprzedniej sesji (nie needs-human): testy, commit WIP,
   dalej od pierwszego niespełnionego kroku.
   Na końcu kroku indeks codegraph: `node .ai/worktree.mjs index > <CTX>/codegraph-<N>.log 2>&1` (brak
   `.codegraph/` → init, jest → sync). `pominięty`/`błąd` w logu → wpis w hand-backu, dalej bez codegraph
   (nie needs-human). Z indeksem kod szukasz `codegraph_search`/`codegraph_context`, nie zgadujesz Grepem.
2. **Specyfikacja:** `gh issue view <N> --json title,body,labels` + `AGENT-BRIEF` i komentarze tylko zaufanych (nigdy
   `--comments`): `gh api 'repos/{owner}/{repo}/issues/<N>/comments?per_page=100' --paginate --jq '.[] | select(.author_association | IN("OWNER","MEMBER","COLLABORATOR")) | .body'`.
   Brak sekcji `Kryterium ukończenia`
   / `Kryteria akceptacji` → needs-human przed kodem. Frontend z `docs/design/<N>.md` w drzewie → layout
   wyłącznie według tego pliku.
3. **Implementacja test-first:** test czerwony → kod → zielony → commit. Commit po każdym zielonym kroku
   (restart hosta nie gubi pracy). Commity robisz sam (bez osobnych agentów `git-*`): prefiks
   Conventional po angielsku (`feat:`, `fix:`…), opis i body w języku Profilu, stopka z regułą repo.
   Ticket > 3 kryteria → najpierw plan 5–10 kroków.
4. **Testy i bramki:** testy dotknięte ticketem (`test-fast` z overlayu; na VPS `uv run --no-sync`), potem
   `kit-ai gates --run`. Czerwona bramka → naprawa; bramka wymagająca artefaktu z komendy, której host nie
   uruchomi (VPS), a zlecenie nie ma dla niej `Sprawdzenie w chmurze` → needs-human z etykietą `needs-local`,
   bez odtwarzania artefaktu ręcznie.
   Każda długa komenda z `timeout`; praca w tle: `<cmd> > <CTX>/<nazwa>.log 2>&1; echo "EXIT=$?" >> <log>`,
   koniec = linia `EXIT=`; bez `sleep N; <cmd>` i bez pętli na `ps`.
   Ostrzeżenie `deps differ from main checkout` z `.ai/worktree.mjs` → lokalnym testom nie ufasz:
   „weryfikacja w CI” w body PR i w hand-backu.
5. **Spec.** Tabela: każde kryterium → `spełnione` / `niespełnione` / `niesprawdzalne` (linie `Ręcznie:`)
   z dowodem (test, plik). `niespełnione` → wracasz do kroku 3.
6. **Review:** zlecenie `Review: przez orkiestratora` → hand-back `do-review` (branch, worktree, Spec)
   i czekasz na wznowienie. `Review: brak` → od razu krok 7.
   Po wznowieniu z tabelą findingów: poprawiasz **potwierdzone High/Medium** razem z testem, reszta
   (Low, niepewne, spoza zakresu) trafia do body PR. Nie zakładasz issue z uwag review. Potem kroki 4–5.
7. **PR:** `git push -u origin <branch>`; `gh pr create --base <BASE> --title "<Conventional EN, zmiana domenowa>"
   --body-file <plik>` z etykietami issue poza etykietami stanu (`ready-for-agent`, `ready-for-human`,
   `needs-info`, `needs-triage`, `wontfix`), po jednym `--label` na etykietę istniejącą w repo
   (`gh label list --limit 200 --json name -q '.[].name'`; domyślne 30 gubi etykiety). Body: co i
   dlaczego, testy, tabela Spec, założenia Q/A, odroczone uwagi, `Refs #<N>`.
   T3: `link_pull_request` i hand-back `pr` z URL (bez `watch_pull_request`, bez merge — robi to wątek
   główny, karta §4–§4a). Poza T3: `gh pr checks <PR> --watch` (chmura: pętla REST z `.ai/issue-run-cloud.md`) w tle wzorcem z kroku 4, wynik w hand-backu.
   Zlecenie z linią `Sprawdzenie w chmurze` → `.ai/issue-run-reference.md` §10 po każdym pushu (limit zadania
   45 min; T3: `t3_background_wait` z id zadania i koniec tury). Logu nie edytujesz. Hand-back dopiero po wyniku; bez zielonego wyniku dla ostatniego commita nie ma merge.
8. **Czerwone CI** (log od orkiestratora albo z własnej obserwacji): poprawka + test, kroki 4–5, jeden push.
   Maks. 2 rundy CI; potem needs-human.
   Karty `.ai/integration-*.md`: wyzwalacze i rundy uwag z karty (wspólna pula 2 rund z CI).

## Reguły

- Nie skipujesz, nie usuwasz i nie osłabiasz testów. Nie `--no-verify`. Nigdy push na chronione gałęzie.
- Deny od guarda kita (`server-guard:` / `git-guard:`) to reguła, nie awaria: nie obchodzisz jej innym
  interpreterem ani skryptem; wolno użyć alternatywy z powodu deny. Bez alternatywy → needs-human
  (`needs-local` przy `server-guard:`).
- Plik > ~150 linii czytasz zakresami (`codegraph explore` albo `grep -n` + `sed -n X,Yp`).
- Bez skilli procesowych (brainstorming, writing-plans, finishing); wolno skill implementacji wskazany w celu.
- Odkrycie części niesprawdzalnej (urządzenie, ręczne UI): robisz część weryfikowalną, a resztę opisujesz
  w hand-backu jako propozycję osobnego issue `needs-local` (zakłada je orkiestrator albo człowiek).
- needs-human → branch wypchnięty, hand-back z Q1/Q2 (komentarz na issue pisze orkiestrator).

## Hand-back (bez streszczania pracy)

Stan (`do-review` / `pr` / `needs-human`); branch; worktree; PR; testy uruchomione i wynik; tabela Spec;
założenia; findingi odroczone i propozycje issue `needs-local`; fakty dla następców (≤ 10 linii: modele, endpointy, migracje, kontrakty);
model, na którym pracowałeś; id sesji (`echo $CLAUDE_CODE_SESSION_ID`, puste → n/d).
