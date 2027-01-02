# issue-run

`/kit-ai:issue-run` przerabia listę issue bez człowieka, w nocy albo w dzień. Orkiestrator w głównym wątku deleguje każdy ticket do świeżej sesji `issue-run-ticket`, robi review zależne od rozmiaru, merguje po zielonym CI i kończy raportem `ISSUE-RUN REPORT`. `/kit-ai:night-run` to dawna nazwa i działa jako alias.

Wszystko, co da się policzyć (kolejka, pominięcia, rozmiar, model, stan, wybudzenia, raport, bramki), liczy CLI `kit-ai run` i `kit-ai gates`. Procedura w prozie zostaje krótka, więc każda tura agenta jest tania i przewidywalna.

## Przykłady

```text
/kit-ai:issue-run #150 #151 #152
/kit-ai:issue-run                                  # kolejka ready-for-agent
/kit-ai:issue-run #150 #151 bez merge              # same PR-y, merge robisz Ty
/kit-ai:issue-run #150 review: target claude.heavy # mocniejsze review dla wszystkich
/kit-ai:issue-run #696 #699 #727 #699 implementacja: target claude.heavy #727 review: target codex.heavy
/kit-ai:issue-run #150 #151 #151 implementacja: target claude:claude-opus-5-6@medium
/kit-ai:issue-run #150 #151 --with agy             # implementacja najpierw na Antigravity, zwykły łańcuch jako zapas
/kit-ai:issue-run --parallel #150 #151 #152 równolegle: 3   # niezależne tickety naraz (T3 Code)
/kit-ai:issue-run #150 #151 ctx: b                 # druga, równoległa noc w tym samym repo
/kit-ai:issue-run #150 godzin: 4                   # sufit 4 h zamiast 8 h
```

| Argument | Działanie |
| --- | --- |
| `#N …` | lista issue; bez listy kolejka `ready-for-agent` |
| `implementacja: target <ref>` | model implementacji dla wszystkich ticketów (`--impl <ref>`) |
| `review: target <ref>` / `review: none` | model każdego agenta review albo brak review, dla wszystkich ticketów (`--review <ref>`) |
| `#N implementacja: …` / `#N review: …` | nadpisanie tylko dla ticketu N (`--impl N=<ref>`, `--review N=none`); wygrywa z globalnym |
| `--with <klient>` | implementacja najpierw na `targets.<klient>.<tier>`, np. `--with opencode`; `agy` = `antigravity`; review bez zmian |
| `--parallel` | niezależne tickety naraz, falami; tylko T3 Code, domyślnie wyłączone (zob. [Fale równoległe](#fale-rownolegle)) |
| `równolegle: <k>` | ile sesji ticketów naraz przy `--parallel` (`--sessions <k>`, domyślnie 2) |
| `ctx: <sufiks>` | osobny katalog i stan dla równoległej nocy |
| `godzin: <H>` / `bez-limitu: on` | sufit nocy (domyślnie 8 h) |
| `pauzy: <N>` | ile pauz po limicie providera zniesie noc (domyślnie 3, `--pauses`) |
| `bez merge` | PR-y zostają otwarte |

`<ref>` to `<klient>.<tier>` z Profilu albo jawny model `<klient>:<model>[@<effort>]`, np. `claude:claude-opus-5-6@medium`. Jawny model idzie pierwszy, a łańcuch tieru tego klienta (tier z rozmiaru ticketu) zostaje zapasem. Flagi `--impl` i `--review` są powtarzalne. Plan zapisuje źródło targetu (`profil`, `argument globalny`, `argument #N`, `--with <klient>`) w `implement.source` i `reviews[].source`, a raport pokazuje je obok modelu.

Walidacja na starcie: nieznany ref daje `implement.error` albo `reviews[].error` i `needs-human` tego ticketu, bez cichej zamiany. Jawny model spoza `orchestrator_capabilities` też kończy się `needs-human`, nie przejściem na zapas. Numer `#N` spoza listy nocy to błąd `kit-ai run start`.

Z `--with <klient>` ticket każdego rozmiaru startuje na `targets.<klient>.<tier>` (tier z `sizes`). `<klient>` to dowolny klucz `targets` z Profilu. Zapasem są kolejne wpisy tego tieru, a za nimi cały łańcuch, który ticket miałby bez flagi. Dokłada go kod, więc w Profilu nie powtarzasz wpisów Claude. `implementacja:` wygrywa z `--with`. Gdy klient nie ma targetu dla tieru, ticket idzie zwykłym łańcuchem, a plan i raport mają linię, np. `#151: brak targets.opencode.heavy, zwykły łańcuch`. Klient, którego w ogóle nie ma w `targets`, to błąd planu z listą dostępnych. Gdy klienta nie ma w `orchestrator_capabilities`, ticket przechodzi na zapas.

Wolny tekst celu ma pierwszeństwo przed procedurą, np. `#155 bez PDF`.

## Fale równoległe {#fale-rownolegle}

Domyślnie tickety idą po kolei. Z `--parallel` noc dzieli je na fale tym samym kodem co `kit-ai issue waves`: w jednej fali są tickety bez wzajemnych zależności i bez wspólnych ścieżek w `## Zakres`, a ticket bez ścieżek dostaje osobną falę. Tickety wykluczone z planu fal trafiają do raportu z powodem.

- Naraz pracuje najwyżej `k` sesji (domyślnie 2). Większa fala startuje partiami.
- Merge jest szeregowy: jeden PR naraz, w kolejności planu, po dociągnięciu bazy i nowym CI.
- Następna fala rusza dopiero, gdy każdy ticket poprzedniej jest zmergowany, pominięty albo `needs-human`. Ticket zależny od niezmergowanego jest pomijany z notą `czeka na #N`.
- Pauza po limicie providera wstrzymuje starty w całej nocy i liczy się raz, nawet gdy zatrzymała kilka sesji.
- Fale i kolejka wynikają ze `state.json`, więc po restarcie noc idzie dalej z tego samego miejsca. Bieżący krok pokazuje `kit-ai run next --ctx <katalog>`, a podgląd bez zmian w stanie `kit-ai run show`.

Noc trwa krócej, ale nie zużywa mniej tokenów: kilka sesji naraz szybciej wyczerpuje limit subskrypcji. Aby włączyć tryb na stałe, ustaw w Profilu `parallel: <k>`; ta liczba jest też sufitem dla `równolegle:`. Poza T3 Code noc idzie po kolei, a raport ma linię `Tryb: --parallel niedostępny poza T3 — szeregowo`.

## Rozmiar ticketu

Etykieta `size:` (nadaje ją `create-task`) wybiera zestaw agentów review. Review dostaje każdy ticket, także `S`: fix, który w trakcie urośnie poza rozmiar z karty, nie wchodzi bez przeglądu. Model implementacji nie słabnie dla małych ticketów, bo słabszy model robi więcej tur i więcej błędów.

| `size:` | Implementacja | Agenci review |
| --- | --- | --- |
| `S` | `targets.<klient>.standard` | `review-bugbot` |
| `M` | `targets.<klient>.standard` | `review-bugbot`, `review-edge` |
| `L` | `targets.<klient>.standard` | `review-bugbot`, `review-edge`, `/open-code-review-delegate` |

Model agenta review to jego klasa w bloku `agents:` Profilu ([modele agentów](../konfiguracja/modele-agentow.md)), więc plan daje każdemu agentowi osobny `ref` = `<klient>.<klasa agenta>`. Domyślnie `review-bugbot` i `review-edge` są na `standard`, a `/open-code-review-delegate` i `review-security` na `heavy`. Agent spoza `agents:` (np. skill zewnętrzny) jedzie na `heavy`. Orkiestrator deleguje każdego agenta osobno: `kit-ai run brief … --role review --agent <agent>`, a porażka jednego przesuwa tylko jego łańcuch (`kit-ai run limit … --role review --agent <agent>`).

Bez etykiety: auth/ACL/płatności/migracje/bezpieczeństwo w tytule, ścieżka chroniona w body (`merge.protected`, bez bloku `merge:` lista domyślna — niżej) albo >4 kryteria → `L`; docs/chore/test/style z ≤2 kryteriami → `S`; reszta `M`. Etykieta `size:` spoza S/M/L trafia do `warnings` planu, a rozmiar liczy heurystyka. Mapowanie zmienia blok `sizes:` w Profilu (pola `implement`, `review` i `reviews`; `review: <tier>` nadpisuje klasę wszystkich agentów review rozmiaru):

```yaml
sizes:
  L: { implement: heavy, review: ultra, reviews: [review-bugbot, review-edge, review-security] }
  S: { implement: heavy, reviews: none }
```

Nieznany rozmiar (np. `m:`, `XL:`) albo nieznane pole to błąd `kit-ai run plan` z nazwą klucza.

## Łańcuch na ticket

1. `kit-ai run start` — plan (baza, host, kolejność po `blocked_by`, pominięcia z powodem, model i zapasowy łańcuch z `targets`) i katalog stanu `~/.cache/issue-run-<repo>-<data>/`.
2. Sesja ticketu: branch `<typ>/<N>-<slug>`, test-first, commit po każdym zielonym kroku, tabela Spec z kryteriów issue, `kit-ai gates --run`.
3. Review (każdy agent z `reviews` na swoim modelu): do sesji wracają tylko potwierdzone High/Medium. Low, niepewne i spoza zakresu idą do body PR. **Z uwag review nie powstają nowe issue.** Diff ze ścieżkami chronionymi (`protected` z `kit-ai gates`) przy `merge.protected_mode: review` dostaje dodatkowo `review-security` na tierze `ultra`, a bez wpisu `ultra` na `heavy` (`required_reviews`), także przy `review: none`.
4. PR i CI: maks. 2 rundy poprawek po review i 2 po czerwonym CI. Ticket ze [sprawdzeniem w chmurze](#sprawdzenie-w-chmurze) po każdym pushu uruchamia je na commicie PR.
5. Merge po zielonym CI, gdy `kit-ai gates` pozwala na auto-merge i żaden wiersz Spec nie jest `niespełnione`. Ścieżki chronione nie zatrzymują nocy: w trybie `review` (domyślnym) merge idzie po `review-security`, w trybie `human` PR czeka na człowieka (`ready-for-human`). Komentarz `## Final report (issue-run) — #N` na PR, zamknięcie issue.
6. Na końcu `kit-ai run report` jako ostatnia wiadomość. Raport wymienia PR-y z plikami chronionymi w obu trybach (linia `Ścieżki chronione (<tryb>)`).

`needs-human` dostaje issue tylko z zamkniętej listy powodów: niejasna specyfikacja, auth/ACL/migracje bez jasnego kryterium, wyczerpane rundy, utknięcie, brak targetu, ścieżki chronione przy `protected_mode: human`, niespełniony Spec. Etykieta przechodzi z `ready-for-agent` na `ready-for-human`, zależne tickety są pomijane, niezależne idą dalej. Limit providera nie jest na tej liście.

## Sprawdzenie w chmurze

Kryterium z Dockerem, buildem albo e2e nie musi mieć etykiety `needs-local`. Wpisz polecenia w treści issue, każde w osobnej linii:

````markdown
## Sprawdzenie w chmurze

```bash
npm ci && npm run build
docker build -t app .
```
````

Sekcja działa na hoście `vps` z [`cloud_check: true`](../konfiguracja/profil.md) w Profilu. Bez klucza i na hoście `local` plan jej nie czyta.

- Polecenia startują w sesji chmury na czystym checkoucie, więc same instalują zależności. `cd` nie przechodzi do następnej linii. Długie polecenie łamiesz znakiem `\`. Nie wpisuj sekretów.
- Sesja ticketu po każdym pushu uruchamia [`kit-ai cloud run`](../hosty/linux-vps.md#sprawdzenie-w-chmurze-kit-ai-cloud-run), a zielony wynik wpisuje w komentarzu na PR.
- Nieudane polecenie: poprawka i ponowne sprawdzenie, najwyżej dwa razy. Przekroczony czas albo brak startu: `needs-human`, PR bez merge.
- `kit-ai gates --ctx` zwraca `auto_merge: false`, dopóki ostatni commit nie ma zielonego wyniku. Powód odróżnia sprawdzenie w toku (orkiestrator czeka) od nieudanego (`needs-human`). Merge bierze dokładnie sprawdzony commit (`head_sha`).
- Nagłówka nie tłumacz. Może mieć dopisek, np. `(VPS)`, i podnagłówki. Liczą się bloki `bash`, `sh`, `shell` i bez języka.
- Sekcja bez poleceń pomija ticket z powodem w planie.

## Porażka wykonawcy

Sesja ticketu albo review może paść na kilka sposobów. Orkiestrator woła `kit-ai run limit --ctx <katalog> #N [--role review] --reason <powód> [--reset <ISO albo czas, np. 4h5m19s>]` z jednym z powodów:

- `limit`: 429, quota, „session limit” (domyślny powód);
- `provider`: błąd providera, np. 5xx, odrzucony model albo przerwana sesja;
- `no-handback`: sesja skończyła się bez hand-backu;
- `stuck`: tick zwrócił `cancel #N` i sesja została anulowana;
- `unavailable`: modelu nie ma w `orchestrator_capabilities`. Orkiestrator sprawdza każdy wpis łańcucha przed startem sesji, więc niedostępny wpis jest pomijany, a ticket startuje na następnym.

Wynik mówi, co dalej:

- `fallback`: następny wpis łańcucha targetu z planu ([modele agentów](../konfiguracja/modele-agentow.md)). Stan zapisuje przejście (`<model-1> → <model-2> (powód)`) i nowy `model`. Zapas pracuje w worktree i na branchu poprzedniej sesji (`isolation: "shared"` z `kit-ai run brief --role fallback`), więc commity i WIP zostają: najpierw testy i commit WIP, potem dalej. Nie zaczyna od nowa w czystym worktree;
- `needs-human`: łańcuch się skończył przy powodzie innym niż `limit`;
- `paused`: w łańcuchu nie ma już wpisu bez aktywnego limitu, więc ticket czeka do najwcześniejszego resetu plus 5 min (limit bez godziny resetu: 30 min). W tym czasie na tym samym kliencie nie startuje żaden kolejny ticket, bo limit jest wspólny dla konta. Tick po `until` zwraca `resume #N (<stan>)` i orkiestrator wznawia sesję ticketu albo, gdy sesja nie żyje, startuje nową, która kontynuuje z brancha;
- `halt`: czwarta pauza nocy (sufit zmienia `pauzy: <N>`) albo reset po suficie nocy. Noc kończy się raportem z powodem, a tickety nie dostają `needs-human`.

### Pamięć limitów

Limit dotyczy konta, nie sesji. `--reason limit` zapisuje go w `~/.cache/kit-ai/provider-limits.json` (klucz `providerInstanceId`, godzina końca, powód), wspólnym dla wszystkich nocy na tym komputerze. Dopóki limit trwa:

- wpisy tego konta są pomijane bez próby, w tej nocy i w następnych, a raport ma jedną linię, np. `antigravity/gemini pominięty: limit do 19:33Z`;
- łańcuch z samych wpisów jednego konta (np. Opus, potem Haiku na `claudeAgent`) od razu przechodzi w pauzę, bo drugi model ma ten sam limit;
- w opencode limit dotyczy dostawcy modelu (`opencode/nvidia`), bo jedna instancja obsługuje wielu dostawców;
- w Antigravity limit dotyczy rodziny modelu: `antigravity/gemini` albo `antigravity/3p` (pozostałe modele). Wyczerpany Gemini nie blokuje ticketu na modelu spoza Gemini i odwrotnie.

Przy starcie nowej nocy w T3 Code z `--with agy` kit raz czyta `t3 usage limits` (pamięć podręczna T3, bez uruchamiania modelu). Wyczerpany limit Antigravity trafia do tego samego pliku, więc już pierwszy ticket rusza na następnym wpisie łańcucha. Liczą się tylko okna rodziny modelu z Profilu (Gemini osobno, pozostałe modele osobno), a przy kilku kontach Antigravity wszystkie muszą być wyczerpane. Gdy T3 nie ma tej komendy, nie odpowie w 20 s albo zwróci nieznany format, start idzie dalej bez komunikatu, a limit wykryje pierwsza sesja.

Po godzinie końca provider wraca sam. Ticket, który przejął Claude, zostaje u Claude; wraca do wcześniejszego wpisu tylko wtedy, gdy Claude też trafi na limit, a tamten limit już minął. Reset dalszy niż 31 dni jest odrzucany jako błąd odczytu. Inne powody (`provider`, `no-handback`, `stuck`, `unavailable`) niczego w tym pliku nie zapisują, a brak pliku albo uszkodzony plik oznacza brak limitów.

Raport pokazuje liczbę pauz nocy w nagłówku, a w kolumnie Uwagi pauzy ticketu i łańcuch przejść (`przejścia: opencode/a → nvidia/b (limit); …`).

## `kit-ai run` i `kit-ai gates`

```text
kit-ai run plan #150 #151 [--client claude] [--impl claude.heavy] [--impl 151=claude:claude-opus-5-6@medium] [--review none] [--with <klient>]   # plan w JSON, nic nie zapisuje
kit-ai run start #150 #151 [--ctx b] [--hours 8] [--pauses 3] [--with <klient>]               # start albo wznowienie (inne numery na trwającej nocy = błąd)
kit-ai run start #150 --local-env <environmentId>                                    # T3 na VPS: ticket needs-local w połączonym środowisku local (także `plan`)
kit-ai run show --ctx <katalog>                                                     # state.json
kit-ai run set --ctx <katalog> #150 status=merged pr=<URL>                          # zmiana stanu; rounds+=1, now, null
kit-ai run limit --ctx <katalog> #150 [--role review] [--reason <powód>] [--reset <ISO|4h5m19s>]  # porażka wykonawcy: fallback / needs-human / paused / halt
kit-ai run brief --ctx <katalog> #150 --role implement|review|fallback|resume       # pola delegate_task / Agent: title, clientRequestId, isolation, target, alias, task
kit-ai run brief --ctx <katalog> --role tick|watchdog                               # T3: pola schedule_task ticku i watchdoga
kit-ai run brief --ctx <katalog> --role group [--taken blue,teal]                   # T3: pola t3_thread_group (grupa wątków runu); --taken = kolory innych grup
kit-ai run tick --ctx <katalog>                                                     # ok / resume #N / stuck #N / cancel #N / halt / koniec
kit-ai run watchdog --ctx <katalog> --status <thread.status>                        # T3: ok / resume (n/3) / halt / koniec
kit-ai run report --ctx <katalog>                                                   # ISSUE-RUN REPORT
kit-ai gates [--run] [--format json]                                                # bramki po zmienionych ścieżkach, ścieżki chronione, auto-merge
```

Ścieżki chronione i bramki po ścieżkach opisujesz w Profilu (`.ai/project.profile.yaml`):

```yaml
merge:
  protected:                     # zastępuje listę domyślną w całości
    - "backend/src/apps/accounts/**"
    - "**/migrations/**"
  protected_mode: review         # review (domyślnie): review-security na ultra (bez wpisu: heavy) + Spec, potem auto-merge
                                 # human: PR czeka na człowieka (ready-for-human)
gates:
  - paths: ["backend/**/*.py"]
    run: "uv run --no-sync pytest backend -x -q"
  - paths: ["frontend/**"]
    run: "bun run --cwd frontend typecheck"
```

Bez `merge.protected` działa lista domyślna: `**/auth/**`, `**/acl/**`, `**/permissions/**`, `**/payments/**`, `**/stripe/**`, `**/migrations/**`, `.github/workflows/**`, `.env*`. Pusty `gates:` daje bramki wyprowadzone z `## Komendy` overlayu i kroków CI dla każdej zmiany, z ostrzeżeniem; to ten sam wynik, który pokazuje linia „Bramki szybkie” w `context.md` nocy. Stara sekcja overlayu `## Bramki po ścieżkach` działa jeszcze jedno wydanie z ostrzeżeniem (`kit-ai gates` i doctor: `deprecated-overlay-gates`). Błędny typ, pusty glob, nieznany tryb, host albo pole to błąd `kit-ai gates` i ostrzeżenie doctora `invalid-gates-config` z nazwą klucza.

`kit-ai gates --format json` zwraca m.in. `checks`, `skipped` (bramki innego hosta z powodem), `protected` (pliki), `protected_mode`, `required_reviews`, `auto_merge` i `warnings`. Zmiana samego `.ai/project.profile.yaml` jest zawsze chroniona, a rename liczy obie ścieżki. Orkiestrator woła `kit-ai gates --ctx <CTX> --ticket N`: wtedy wynik ma też `head_sha` (jedyny commit do merge), `protected` trafia do stanu nocy (raport), a `auto_merge` zostaje `false` z powodem „brak review”, dopóki `kit-ai run brief --role review --agent review-security` nie zapisze tego review w stanie ticketu. Błąd gita (np. brak `origin/<BASE>`) albo nieczytelny Profil kończą `kit-ai gates` błędem zamiast pustej listy plików.

### Bramka tylko na jednym hoście

Klucz `host: local` albo `host: vps` ogranicza bramkę do hosta, który zwraca `kit-ai host`. Tak dodasz runtime smoke, czyli postawienie backendu i sprawdzenie `/health/`, którego nie uruchamiasz na VPS:

```yaml
gates:
  - paths: ["backend/**"]
    run: "task backend:run && curl -fsS http://127.0.0.1:8020/health/"
    host: local
```

Na hoście `local` to zwykła bramka: czerwona zatrzymuje push. Na `vps` komenda nie startuje, a `kit-ai gates` pokazuje ją jako `pominięte: … — tylko host local, weryfikuje CI` (w JSON: `skipped`), więc odpowiednik smoke musi być w CI. Bez `host` bramka działa wszędzie.

Komenda musi się sama zakończyć: usługę uruchom w tle i poczekaj, aż wstanie. Sprzątanie kontenerów i konflikty portów między równoległymi sesjami są po stronie projektu.

## W T3 Code

Transport opisuje karta `.ai/issue-run-t3.md` (instalowana przy `t3code` w `integrations:` Profilu):

- sesja ticketu = `delegate_task` z `isolation: worktree`; `title` (nazwa brancha), `clientRequestId` per ticket (z sufiksem `-zapas-<i>`, po pauzie `-zapas-<i>-<k>`, albo `-wznowienie-<k>`), `target` i treść zlecenia daje `kit-ai run brief`;
- review = osobny `delegate_task` z `role: review`, `mode: wait` na każdego agenta z `reviews` ticketu, w worktree ticketu; zlecenie (skill agenta, tabela findingów, wiersze Spec) i `target` z `kit-ai run brief --role review --agent <agent>`;
- przed zapasem orkiestrator zamyka starą sesję: `task_cancel` (także po `failed`, bo T3 może sam wznowić run po resecie limitu), sprawdzenie `task_status` i dopiero nowe `delegate_task`. Spóźniony wynik starej sesji nie zmienia stanu ticketu;
- wątki runu (orkiestrator, tickety, review, zapas, wznowienia) trafiają do jednej grupy w sidebarze, np. `issue-run #150 #151`; id i nazwa z `kit-ai run brief --role group` są stałe przez cały run. Wątek z innej grupy przechodzi do grupy runu, a błąd grupowania nie zatrzymuje runu;
- kolor grupy w trakcie pracy jest losowany (inny niż w pozostałych niezamkniętych grupach) i zapisany w stanie, więc wznowienie go nie zmienia. Na końcu grupa dostaje kolor wyniku: zielony, gdy wszystkie issue są zmergowane, żółty, gdy któreś czeka na człowieka (`needs-human`), czerwony w pozostałych przypadkach. Tylko po zmergowaniu wszystkich issue wątki grupy przechodzą w settled;
- PR obserwuje wątek główny (`link_pull_request`, `watch_pull_request`): T3 budzi go przy checkach, komentarzach, konflikcie i merge; dziecko nigdy nie obserwuje PR;
- noc na hoście `vps` może oddać tickety `needs-local` połączonemu komputerowi (`t3_environment_links`): `--local-env <environmentId>` wpisuje je do planu z polem `env`, a `brief` daje `target.environmentId`. Sesja zaczyna od `kit-ai host` i przy wyniku `vps` wraca z `needs-human`. PR i merge zostają w wątku orkiestratora, a raport pokazuje `host wykonania: local (<environmentId>)`. Połączenie zakłada wcześniej człowiek; bez niego tickety są pomijane;
- tick nocy = cykliczne `schedule_task` co 60 min związane z wątkiem orkiestratora, uruchamia `kit-ai run tick`. Ticket bez postępu przez jedno okno dostaje szturchnięcie (`stuck #N`), przez dwa: anulowanie i następny wpis łańcucha (`cancel #N`, potem `kit-ai run limit --reason stuck`; po wyczerpaniu `needs-human`). Postęp to zmiana w worktree (commity, diff, także treść nowych plików), a przed pojawieniem się ścieżki worktree zmiana stanu ticketu;
- watchdog = osobne `schedule_task` co 30 min, bez wiązania z wątkiem i ze świeżą sesją. Czyta stan wątku orkiestratora i po Stop albo błędzie wysyła „wznów noc”, bo tick związany z przerwanym wątkiem go nie budzi. Po 3 kolejnych wznowieniach noc dostaje halt;
- przed merge świeży odczyt head (`--match-head-commit`), bo T3 odrzuca merge po przesunięciu head.

### Chudy zestaw MCP i pluginów nocy

Każda sesja nocy startowała z pełnym zestawem serwerów MCP i pluginów użytkownika (około 80K tokenów kontekstu od drugiego wywołania modelu, #737). Kit instaluje plik `.claude/issue-run-settings.json` z zestawem nocy:

- `deniedMcpServers`: `mikrus`, `wmux`, `headroom` i `claude-artifacts`, których noc nie używa, oraz `context7` i `github` na poziomie użytkownika. Te dwa noc ma też jako pluginy (`context7@claude-plugins-official`, `github@claude-plugins-official`), a na VPS wyłącznie jako pluginy, więc zostaje wariant pluginu i każdy serwer ładuje się raz;
- `disableClaudeAiConnectors: true`: bez konektorów claude.ai (np. Claude Docs);
- `enabledPlugins` z wartością `false`: pluginy, których procedura nie woła. `caveman` i `ponytail` wstrzykują przy starcie każdej sesji własny styl odpowiedzi i kodu, a `frontend-design`, `skill-creator`, `code-simplifier`, `claude-md-management`, `code-review` i `playwright` dokładają skille, agentów albo serwer MCP. Review robią agenci `review-*` kita, a e2e uruchamia runner z repo albo CI.

`superpowers` zostaje, bo procedura korzysta z jego skilli (TDD, debugowanie). Jego hooka `SessionStart` nie da się pominąć osobno: `disableAllHooks` wyłącza też guardy kita. Wyłączenie dotyczy tylko sesji nocy, pluginy zostają zainstalowane, a ustawienia użytkownika w `~/.claude/settings.json` się nie zmieniają. Jeśli Twój projekt potrzebuje któregoś z tych pluginów w nocy, włącz go po `kit-ai run start` w `.claude/settings.local.json` głównego checkoutu (stamtąd trafia do nowych worktree).

Lista zakazanych, a nie dozwolonych: `allowedMcpServers` blokuje też serwery pluginów, a ich nazw (`plugin:…`) nie da się wpisać na listę. Serwery, których używa procedura (`kit-ai-mcp`, `t3-code`, `codegraph`), ładują się bez zmian. Plik jest kopią kita: `kit-ai reload` nadpisuje ręczne zmiany.

`kit-ai run start` uruchomiony w T3 (zmienna `T3CODE_THREAD_ID`) dopisuje ten zestaw do `.claude/settings.local.json` w checkoucie orkiestratora i w głównym checkoucie repo. Z głównego checkoutu T3 kopiuje ten plik do każdego nowego worktree, a każda tura i delegacja w T3 to nowy proces Claude Code. Dlatego zestaw obejmuje sesje ticketu, review i kolejne tury orkiestratora, choć ścieżki worktree są za każdym razem inne. `kit-ai run set --ctx <CTX> finished=now` przywraca klucze sprzed nocy. Klucz, który zmieniłeś w trakcie nocy, zostaje bez zmian. W `enabledPlugins` dotyczy to każdego pluginu osobno.

Skutki uboczne:

- zwykła sesja, którą otworzysz w tym repo w trakcie nocy, też dostaje chudy zestaw. Po `finished` wraca pełny;
- worktree utworzony w trakcie nocy zachowuje kopię chudego zestawu. Worktree ticketów noc usuwa po merge'u. W pozostałych (np. po needs-human) usuń te klucze z `.claude/settings.local.json` ręcznie;
- noc przerwana bez `finished` zostawia zestaw w ustawieniach. Wznów ją albo zakończ przez `kit-ai run set --ctx <CTX> finished=now`;
- poza T3 `kit-ai run start` niczego nie dopisuje: subagenci `Agent` dziedziczą serwery sesji głównej.

Komputer z T3 musi działać przez całą noc: wyłączony albo uśpiony host zatrzymuje wybudzenia, a noc kończy się na suficie.

Poza T3 (Claude Code CLI, Codex) nie ma ticku ani watchdoga. Przerwaną noc wznawiasz ręcznie: `/kit-ai:issue-run` bez numerów wraca do trwającej nocy, a raport ma wtedy linię `Wznowienie: ręczne`. `kit-ai run start` z innymi numerami na trwającej nocy kończy się błędem z podpowiedzią: `ctx: <sufiks>` dla równoległej nocy albo `kit-ai run set --ctx <katalog> finished=now`.

## Bez `issue-run`: ten sam łańcuch ręcznie

1. **Branch.** `/kit-ai:git-start #150`
2. **Kod.** `/implement` albo `/tdd` — test-first, commit po każdym zielonym kroku.
3. **Commit.** `/kit-ai:git-commit`
4. **Review.** `/kit-ai:review-bugbot` (dla `size: S` możesz pominąć)
5. **PR.** `/kit-ai:git-end`: przed pushem sam uruchamia bramki (`kit-ai gates --run`); czerwona zatrzymuje push.
6. **Merge.** po zielonym CI: `gh pr merge <PR> --merge --match-head-commit <head_sha z bramek>`

Samo `kit-ai gates` (bez `--run`) warto uruchomić w terminalu, gdy chcesz wcześniej zobaczyć, które bramki obejmą zmianę i czy przejdzie auto-merge.

Cały proces od pomysłu, w jednej wiadomości do wątku T3: [Proces od issue do merge](proces-od-issue-do-merge.md). Równolegle za dnia: [`wave-run`](wave-run.md).
