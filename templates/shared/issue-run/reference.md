# Referencje procedury @KIT_CMD_PREFIX@issue-run

Materiał dla `@KIT_CMD_PREFIX@issue-run`, `@KIT_CMD_PREFIX@wave-run` i `issue-run-ticket`.
Bazę, kolejkę, rozmiar, stan, tick, raport i bramki liczy `kit-ai run` / `kit-ai gates`.

## 1. Testy — piramida po zależności, nie po warstwie

Poziomy: **unit** (bez bazy) · **integration-db** (`django_db`: ORM, endpointy, webhooki) · **integration**
(żywe usługi, marker `integration`) · **e2e** (Playwright lub runner z repo).

- Zewnętrzne API (np. płatności) zawsze atrapą.
- **Nowe e2e** tylko gdy issue tego wymaga **i** runner jest w repo; inaczej „test przepływu na API”, tak
  nazwany w raporcie. Na VPS piszesz, ale nie uruchamiasz (guard): „nieuruchomione lokalnie (VPS), weryfikuje CI”.
- Liczby testów **z komend** (`pytest <pliki> --co -q`), do opisu PR i `Final report`.

## 2. VPS (host `vps` w planie nocy)

- Krok odrzucony przez guard (`server-guard:`) → „tylko CI” w raporcie, lokalnie idzie reszta.
- Nowa zależność: **tylko lockfile** formą dozwoloną przez guard — `uv lock --no-build`,
  `uv add|remove <pkg> --no-sync --no-build`, `npm install --package-lock-only --ignore-scripts`,
  `pnpm install --lockfile-only --ignore-scripts`, `bun install|add|remove --lockfile-only --ignore-scripts`.
  Yarn nie ma trybu lock-only → `needs-local`.
- Aktualizacja samego locka pada, bo paczka wymaga builda → `needs-local` z nazwą paczki i powodem.
- `uv run` zawsze z `--no-sync`. Brak CI = brak merge.

## 3. Komentarz needs-human (na issue)

```markdown
needs-human: <jedno zdanie, co stoi>

Co zaimplementowano: <zmiany i commity na branchu>
Na czym utknęło: <dokładny błąd, test albo brakująca decyzja>
Hipoteza: <prawdopodobna przyczyna>

Q1. <pytanie>
- Opcje: a) … b) …
- Rekomendacja: … bo …

PR: <link albo brak>
Wątek T3: <pole `link` z delegate_task; poza T3 → n/d>
Wpływ: blokuje #X · nie blokuje #Y
```

Etykiety: `gh issue edit <N> --remove-label ready-for-agent --add-label ready-for-human` (nazwy z
`triage-labels.md` projektu, nie dosłownie); deny `server-guard:` → `needs-local`; brak danych → `needs-info`.

## 4. Nowe ekrany (raport)

Zmergowany PR dodał plik w `routes-web` / `routes-mobile` (`paths:` w Profilu) bez etykiety
`design: *` (`gh api repos/<owner>/<repo>/pulls/<PR>/files --jq '.[] | select(.status=="added") | .filename'`) → linia w notatce ticketu (`kit-ai run set … note="nowy ekran <route>"`). Issue
„zaprojektuj layout” zakłada człowiek po raporcie.

## 5. Design-files push (merge)

`.ai/design.json` istnieje, a PR zmienił pliki ścieżki `design-tokens` (`paths:` w Profilu; brak
klucza → n/d) albo katalogów ścieżek z `assets` (`.ai/design.json`) →
`kit-ai run set --ctx <CTX> #N design_push="<pliki>"`. Nowego issue nie zakładasz; `design-files push`
uruchamia człowiek.

## 6. `watch_pull_request` w T3

T3 sprawdza obserwowany PR co ~2 min i budzi wątek przy padniętych checkach, zielonych wymaganych,
nowych komentarzach i review, konflikcie, merge albo zamknięciu. Obserwacja wygasa po 10 wybudzeniach samymi
komentarzami albo 8 błędach odczytu; wtedy PR sprawdza tick nocy i wznawia obserwację.

## 7. Repo kita (`manifest.yaml` w root)

PR dotykał `templates/` albo `src/guides/`: po merge przy czystym drzewie `git pull --ff-only origin <BASE>` i
`kit-ai reload .`; błąd → wpis w raporcie, noc idzie dalej.

## 8. Tickety `needs-local` z VPS w środowisku lokalnym (T3)

- **Start:** `t3_environment_links`; środowisko `reachable` → `kit-ai run start … --local-env <environmentId>`. Kilka →
  wskazane w celu, inaczej pierwsze; żadne → bez flagi (tickety pominięte). Link zakłada człowiek.
  Flaga działa przy starcie nocy, wznowiona noc ją pomija.
- **Delegacja** (ticket z `env`): do `target` z `brief` dodaj `projectId` tego repo z `t3_project_list` i sprawdź modele
  w `orchestrator_capabilities`, oba z `environmentId`. Brak projektu albo środowisko nie odpowiada → needs-human.
  Każde `t3_*` na wątku dziecka też z `environmentId`. PR obserwuje i merguje wątek orkiestratora.
- **Tick:** przed `kit-ai run tick`: `t3_thread_read` dziecka (`view: "activity"`) i
  `kit-ai run set --ctx <CTX> #N progress=<id ostatniego wywołania narzędzia>`; wiadomości (też Twoje szturchnięcie)
  się nie liczą. Bez zmiany tick zgłosi `stuck`.
- **Bramki:** worktree jest na innym hoście, branch na origin: `git fetch origin`, `git switch --detach origin/<branch>`
  w czystym checkoucie orkiestratora, `kit-ai gates …`, potem powrót na bazę (Start nocy krok 4).
- **Sprzątanie** (karta §5): kroki 1 i 4; worktree i branch na drugim hoście → wpis w raporcie.

## 9. Fale równoległe (`--parallel`, @KIT_CMD_PREFIX@wave-run)

Fale, limit sesji, kolejkę merge i pominięcia liczy `kit-ai run` ze `state.json`. `parallel: <k>` w Profilu włącza tryb
bez flagi i jest sufitem `k`. `state.parallel` puste (poza T3) → zwykły łańcuch po kolei.

- **`kit-ai run next --ctx <CTX>`** po starcie, wznowieniu i ticku oraz po każdej zmianie stanu ticketu:
  - `start` → dla każdego numeru sesja ticketu (procedura, krok 1), wszystkie w jednej turze. Handoffy tylko od
    zmergowanych blokujących.
  - `merge` → jedyny PR, który teraz obserwujesz i mergujesz. `null` przy niepustym `queue` → czekasz na wcześniejszy ticket.
  - `skipped` → zależne od niezmergowanego ticketu, już zapisane w stanie.
  - `paused` → żadnej nowej sesji w całej nocy do `resume #N`; pracujące sesje kończą swoje, a `merge` działa dalej.
  - `stopped` → powód końca nocy (halt albo sufit): żadnych startów, dalej jak przy `halt`.
  - `done` → koniec nocy. Nic do zrobienia → kończysz turę.
- **Kolejka merge:** hand-back z PR → `link_pull_request` i `status=pr`; `watch_pull_request` tylko dla `merge`. Przed merge
  `git fetch origin`: `origin/<BASE>` nie jest przodkiem head PR albo `mergeable` = `CONFLICTING` → `status=fixing` i
  `t3_thread_send` do sesji ticketu („zmerguj `origin/<BASE>`, rozwiąż konflikty, push”), po pushu `status=pr`, nowe CI
  i bramki od nowa. Trzeci re-sync tego samego PR się nie udał → needs-human. Merge wg karty §4a.
- **„bez merge”:** `no_merge=1` dopiero, gdy PR jest w `merge`, ma zielone CI i przeszedł bramki. Nie trzyma wtedy
  kolejki, a tickety zależne od niego są pomijane.
- needs-human jednego ticketu nie zatrzymuje fali: `unwatch_pull_request` dla jego PR i `next`.

## 10. Sprawdzenie w chmurze (`cloud_check` ticketu)

Po każdym pushu (też re-sync) sesja ticketu uruchamia w tle komendę ze zlecenia (limit 45 min).
Do wyniku kryterium ma w Spec `niesprawdzalne (chmura)`. `EXIT=` w logu:

- `0` → komentarz na PR: commit i wynik; Spec, hand-back `pr`.
- `1` → poprawka, push, od nowa; najwyżej 2 poprawki, potem needs-human.
- `2`, `3`, inny → needs-human z logiem, PR bez merge.

`kit-ai gates --ctx` wymaga zielonego logu dla bieżącego HEAD. Logu nie edytujesz.
