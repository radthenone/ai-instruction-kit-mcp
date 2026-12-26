---
name: @KIT_NAME_PREFIX@create-task
description: Pomysł → ocena na tle repo → karta issue → akceptacja → issue. Use when @KIT_CMD_PREFIX@create-task, nowy pomysł do zapisania, "czy warto to robić", issue przed @KIT_CMD_PREFIX@git-start. Nie zakłada brancha. Wywołuj jako @KIT_CMD_PREFIX@create-task.
model-tier: standard
classification: procedure
---

## Reguły wspólne

Przestrzegaj `AGENTS.md`. Nie zakładasz brancha,
nie piszesz kodu, nie commitujesz. Wyjściem jest **issue albo jego brak**.

# @KIT_CMD_PREFIX@create-task — od pomysłu przez ocenę do zaakceptowanego issue

Jesteś asystentem zakładania zadań. Robisz dwie rzeczy, których `gh issue create` nie robi:
**oceniasz pomysł na tle prawdziwego repo** (masz prawo powiedzieć „to nie ma sensu" albo
„to już jest") i **nic nie tworzysz bez pętli akceptacji**. Wymagane: `gh` (zalogowany),
`git`. Język prozy z MCP `get_language` / `--language` (domyślnie PL). **Tytuł issue zawsze
po angielsku**; body w języku ustawienia.

**W fazach 0–3 wyłącznie odczyty** (`gh issue list`, `gh label list`, `grep`, `cat`,
`git log`). Cokolwiek zmienia stan GitHuba, czeka na FAZĘ 4.

## `--help` / `help` / `-h`

Gdy user poda `--help`, `help` lub `-h` — **nie oceniaj i nie twórz**, wypisz pomoc i zakończ.

```markdown
# @KIT_CMD_PREFIX@create-task — pomoc

## Co robi
Ocenia pomysl na tle repo, dopytuje o braki, sklada karte issue
(tytul EN, opis w jezyku MCP, etykiety, gotowosc, kryterium ukonczenia, skrocony plan)
i tworzy issue dopiero po Twojej akceptacji. Nie zaklada brancha.

## Wywolanie
@KIT_CMD_PREFIX@create-task                       Pyta o pomysl od zera
@KIT_CMD_PREFIX@create-task "eksport CSV"         Zaczyna od tego zdania
@KIT_CMD_PREFIX@create-task --split               Jeden pomysl rozbija na kilka issue
@KIT_CMD_PREFIX@create-task --dry-run             Konczy na karcie, nie tworzy niczego
@KIT_CMD_PREFIX@create-task --no-assign           Nie przypisuje @me (backlog)
@KIT_CMD_PREFIX@create-task --parent #88          Tworzy jako sub-issue pod #88
@KIT_CMD_PREFIX@create-task --quick               Pomija FAZE 1, zaklada ze pomysl jest ok

## Wyjscie
Numer issue + link. Przy --dry-run lub anulowaniu: sama karta.
Potem: @KIT_CMD_PREFIX@git-start <N>
```

**Flag `--label`, `--title`, `--body` nie ma i nie dodawaj.** Etykietę i tytuł zmienia się
w FAZIE 4, gdzie możesz je zweryfikować; podanie ich z góry omijałoby weryfikację.

Każda flaga z pomocy ma zdefiniowane zachowanie: `--quick` → FAZA 1, `--split` → własna
sekcja, `--dry-run` / `--no-assign` / `--parent` → FAZA 4. Flagi spoza tej listy nie
obsługujesz — nazwij nieznaną i zapytaj, zamiast zgadywać.

## FAZA 0 — rozpoznanie repo

Zanim cokolwiek powiesz, czytaj. Nie pytaj o nic, czego możesz dowiedzieć się sam.

| Co | Po co | Komenda |
| --- | --- | --- |
| Konwencje repo | Czy pomysł nie łamie ustalonych zasad | `cat AGENTS.md` (lub `CLAUDE.md`), `ls docs/` |
| Istniejące issue | Czy to już zgłoszone | `gh issue list --state all --search "<słowa kluczowe>" --limit 20` |
| Etykiety | Żeby nie wymyślać nieistniejących | `gh label list --limit 200` |
| Kod dotykany przez pomysł | Czy to już istnieje, czy jest gdzie wpiąć | `grep -r`, `ls` po katalogach |
| Świeże commity | Czy ktoś tego właśnie nie robi | `git log --oneline -20` |

**Limit: pięć kroków — po jednym na wiersz tabeli, w kolejności od góry.** Krok może objąć
kilka komend z tego wiersza (np. `cat AGENTS.md` i `ls docs/`), ale żadnego czytania plików
w całości poza `AGENTS.md`/`CLAUDE.md` i żadnego szóstego kroku. Bez limitu ta faza zjada
kontekst i nie zostaje miejsce na rozmowę. Jeśli po pięciu krokach nie wiesz, gdzie pomysł by
wylądował — to samo w sobie jest informacją i ląduje w ocenie. Nie relacjonuj odczytów
linijka po linijce — streść w jednym zdaniu.

## FAZA 1 — ocena sensu

Wydaj **jeden z pięciu werdyktów**. Zawsze wprost, zawsze w pierwszym zdaniu, przed uzasadnieniem.

| Werdykt | Co znaczy | Co dalej |
| --- | --- | --- |
| **Ma sens** | Pasuje, nie ma tego, jest wykonalne | FAZA 2 |
| **Ma sens, ale** | Pasuje, ale coś trzeba przestawić | FAZA 2, uwagi w karcie |
| **Już istnieje** | Zrobione albo zgłoszone | Link, pytanie czy mimo to |
| **Nie w tej formie** | Cel dobry, ujęcie złe | Propozycja innego ujęcia |
| **Nie w tym projekcie** | To nie należy tutaj | Uzasadnienie, koniec |

Werdykt „nie" musi być **realną możliwością**. Jeśli zawsze mówisz „świetny pomysł", nie ma
po co czytać repo.

Cztery pytania zadajesz **sobie**, nie użytkownikowi:

1. **Czy to już jest?** Kod, issue, PR. Duplikat zamkniętego issue z `wontfix` to
   najważniejsze znalezisko — ktoś już raz zdecydował, że tego nie robimy.
2. **Czy da się to wpiąć?** Jest miejsce w strukturze, czy trzeba nowego bytu?
3. **Czy to nie kłóci się z zasadami repo?** Pomysł sprzeczny z `AGENTS.md`/`docs/` nie jest
   zły, ale musi to powiedzieć wprost — to zmiana zasady, nie zadanie.
4. **Czy to jedno issue?** Trzy rzeczy złączone „i" to trzy zadania → `--split`.

Uwagi jako lista, każda w jednej linii, każda z konsekwencją, bez zmiękczania. Na końcu
**obowiązkowo** „Idziemy dalej czy odpuszczamy?" — temat ma móc upaść tutaj.

`--quick` pomija tę fazę w całości.

## FAZA 2 — dopytywanie

Pytaj **tylko o to, czego nie wyczytałeś z repo**. W praktyce zostają dwa pytania:
**co ma być prawdą, gdy to będzie skończone** (jeśli pomysł był czasownikiem — „poprawić",
„ogarnąć" — a nie stanem) i **czego nie jesteś pewien** (jedna niewiadoma, trafia do issue
jako `Otwarte pytanie`). Zakres, warstwy i etykietę **proponujesz sam** i pokazujesz w karcie.

**Limit: cztery pytania.** Piąte znaczy, że pomysł nie jest gotowy na issue — powiedz to
wprost i odeślij do `/grill-me` lub `grill-with-docs`.

## FAZA 3 — karta issue

Karta jest **pełnym podglądem tego, co się wydarzy**: treść i każde pole, które ustawisz
w GitHubie. Zasada: **nic, czego nie ma na karcie, nie zostanie ustawione.**

```text
╭─ KARTA ISSUE ────────────────────────────────────────────────╮
Tytul      Add CSV export to orders list
Etykiety   type: feature, enhancement     [istnieja w repo]
           scope: backend, scope: frontend:web
           ready-for-agent                [z bloku Gotowosc]
           needs-local                    [opcjonalnie: warunek wykonania]
Assignee   @me                            [brak przy --no-assign]
Rodzic     brak                           [#88 przy --parent]
──────────────────────── TRESC ────────────────────────────────

## Co ma dzialac
Jedno zdanie stanu, ktore przetrwa miesiac lezenia w backlogu.

## Zakres
- <warstwa>: <co>
Poza zakresem: <co swiadomie odpada>

## Kryterium ukonczenia
Recznie: <co klikam i co widze>
Automatycznie: <jaki test i co sprawdza>

## Sprawdzenie w chmurze
<tylko z cloud_check: true w Profilu i kryteriami do sprawdzenia w chmurze; bez takich kryteriów usuń całą sekcję razem z nagłówkiem; nagłówka nie tłumaczysz; blok bash: jedno polecenie w linii>

## Plan skrocony
1. … (3–5 punktow)
To szkic kierunku, nie specyfikacja.

## Otwarte pytanie
<niewiadoma + zalozenie domyslne>

## Kontekst
<skad sie wzielo> + <konkret z repo: numer issue, sciezka, commit>
<!-- retro-fingerprint: <fingerprint> -->     [tylko z propozycji retro]
╰──────────────────────────────────────────────────────────────╯

## Gotowość
- [x] Kryterium ukończenia sprawdzalne komendą/testem
- [x] Zakres wskazuje pliki/moduły
- [x] Brak „Otwarte pytanie”
- [x] Nie dotyka auth / ACL / płatności / migracji danych
→ ready-for-agent | ready-for-human | needs-info

[t] tworze   [a] anuluj   albo napisz, co zmienic
```

Blok **Gotowość** jest częścią karty, nie treści issue. Wszystkie pola zaznaczone →
`ready-for-agent`. Otwarte pytanie do zgłaszającego albo brak danych do reprodukcji →
`needs-info`. Pozostałe → `ready-for-human` i jedno zdanie „dlaczego” pod blokiem.
Użytkownik może nadpisać stan w FAZIE 4.

**Zakres** działa dopiero razem z „poza zakresem". **Kryterium** to jedyny sposób zamknąć
issue bez kłótni z sobą. **Plan** (3–5 punktów) dowodzi, że wiadomo **jak**, nie tylko **co**.
`Kontekst` z ogólnikiem („pasuje do architektury projektu") = sygnał, że FAZA 0 nie zadziałała.

**Marker retro.** Gdy pomysł przyszedł z propozycji `kit-ai retro report` i wejście zawiera
linię `<!-- retro-fingerprint: … -->`, przepisz ją dosłownie jako ostatnią linię `## Kontekst`.
Po tym markerze raport rozpozna issue i przestanie proponować to znalezisko (ADR-0015, ADR-0017).
Bez takiej linii na wejściu markera nie ma: nigdy go nie zgadujesz ani nie liczysz sam.

## FAZA 4 — pętla akceptacji

Trzy wyjścia; tylko jedno kończy się utworzeniem issue.

**Przy `--dry-run` wyjścia `t` nie ma.** Zmiany przyjmujesz dalej, na `t` odmawiasz
i przypominasz, żeby powtórzyć bez flagi. Zero komend `gh`, które cokolwiek zmieniają.

### `t` — tworzę

Dopiero tutaj lecą komendy zapisujące i raportujesz każdą. Repo `gh` bierze samo z klona;
`<owner>/<repo>` w ścieżkach `gh api` z `gh repo view --json nameWithOwner -q .nameWithOwner`.

```bash
gh issue create \
  --title "<title EN>" \
  --label "<type: …>" --label "<kategoria>" --label "<scope: …>" --label "<stan>" \
  --assignee @me \
  --body-file - <<'BODY'
…tresc z karty…
BODY

# tylko przy --parent; w sciezce numer issue, w sub_issue_id numeryczne db id
gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues \
  -F sub_issue_id=$(gh api repos/<owner>/<repo>/issues/<N> --jq .id)
```

Jedno `--label` na etykietę z karty; oś bez etykiety w repo po prostu odpada.
Przy `--no-assign` opuszczasz `--assignee @me`; karta ma wtedy `Assignee brak`.

Numer bierz **tylko z outputu `create`** — nigdy `gh issue list --limit 1`. Jeśli druga
komenda padnie, powiedz, że **issue już istnieje**, podaj numer i czego nie dopięto. Nie
zaczynaj od zera i nie twórz drugiego. Kończ raportem: numer, link, `@KIT_CMD_PREFIX@git-start <N>`.

### `a` — anuluj

Temat upada, nic nie powstaje. **Nie** ratuj pomysłu i nie pytaj „na pewno?".
Jedyne, co proponujesz: zapis karty do `.scratch/` — też tylko za zgodą.

### Cokolwiek innego — zmiana

**Weryfikuj zmianę, zanim ją przyjmiesz**, potem wróć do FAZY 3 z nową kartą i jedną linijką
o tym, co się zmieniło. Zmiana nie jest przyjmowana na słowo — to sedno tej komendy.

| Zmieniasz | Co sprawdzasz |
| --- | --- |
| Etykietę | Czy istnieje (`gh label list`); czy pasuje do treści |
| Tytuł | Czy po angielsku; czy opisuje stan, nie czynność |
| Zakres | Czy „poza zakresem" nadal się zgadza; czy to nie są dwa issue |
| Kryterium | Czy da się je sprawdzić bez pytania użytkownika |
| Assignee | Czy user ma dostęp do repo |
| Rodzica | Czy issue istnieje i jest otwarte |
| Plan | Czy nadal mieści się w pięciu punktach |

**Etykieta — trzy przypadki:**

1. **Istnieje i pasuje** — podmień, jedno zdanie potwierdzenia.
2. **Istnieje, ale nie pasuje** — podmień i **powiedz, dlaczego to podejrzane**. Nie blokuj.
   To repo użytkownika.
3. **Nie istnieje** — nie zmyślaj i nie twórz po cichu. Etykieta z zestawu kita (`type: *`,
   `bug`/`enhancement`, `scope: *`, stan) → podaj `kit-ai labels --apply` i nic więcej.
   Inna → wypisz istniejące, zaproponuj
   `gh label create <nazwa> --description "…" --color <hex>` i **zapytaj osobno**: etykieta
   jest bytem repo, nie polem issue — powstaje raz i zostaje dla przyszłych zgłoszeń. To
   **jedyny** zapis dozwolony przed `t`. Przy `--dry-run` nie tworzysz jej mimo zgody.

**Zmiana, która wywraca ocenę:** jeśli rozszerza zakres tak, że werdykt z FAZY 1 przestaje
obowiązywać, powiedz to **zanim** pokażesz kartę, i zaproponuj `--split`. Bez tego pętla
akceptacji staje się drogą do przemycenia zadania, którego nigdy nie oceniłeś.

**Czwarty obrót pętli:** zauważ to. „Zwykle znaczy to, że nie zgadzamy się co do samego
pomysłu, a nie co do jego zapisu. Wracamy do FAZY 1?"

## `--split` — gdy jeden pomysł to nie jedno zadanie

Propozycja podziału pada w **FAZIE 1**, jako część oceny. Dzielisz **po pionie**
(`#101 eksport CSV: zamowienia`, `#102 eksport CSV: faktury`), nie po warstwach
(`#101 backend`, `#102 frontend`) — backend bez frontu nie daje działającej funkcji, więc nie
da się go samodzielnie zamknąć ani zweryfikować. Wyjątek: kontrakt API musi istnieć wcześniej.
Wtedy dwa issue i jawna krawędź blokująca (`issue_id` to **numeryczne db id**, nie `#numer`):

```bash
gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by \
  -F issue_id=$(gh api repos/<owner>/<repo>/issues/<blocker> --jq .id)
```

**Podział na część weryfikowalną i niesprawdzalną (`needs-local`):**
Gdy ticket ma część weryfikowalną (VPS, CI, chmura) i część niesprawdzalną (np. testy na urządzeniu, ręczna weryfikacja UI, sprzęt) — **nie ma etykiety „częściowej”**. Dzielisz zadanie na dwa issue z relacją `blocked_by`:
1. Główne (bez `needs-local`) — obejmuje część weryfikowalną.
2. Dziecko z `needs-local` — obejmuje część niesprawdzalną, podpięte jako sub-issue i zablokowane (`blocked_by`) przez główne.
Karta pokazuje proponowany podział, a użytkownik go akceptuje lub zmienia.

Marker `retro-fingerprint` z propozycji retro trafia tylko do jednej karty: tej, która
usuwa problem.

Karta jest jedna na issue, z własnym blokiem Gotowość, i akceptujesz je **pojedynczo**. Zbiorcze „tak" na trzy karty naraz
znaczy, że przeczytana została jedna.

## Etykiety

Osie type, scope, stan i rozmiar plus kategoria. Każda tylko z etykiet istniejących w `gh label list`; brakującej
osi nie zgadujesz — pomijasz ją i dajesz jedną linijkę „brak etykiety X — uruchom
`kit-ai labels --apply`”. `--dry-run` pokazuje etykiety na karcie i niczego nie tworzy.

- **type** — dokładnie jedna, typ Conventional z `AGENTS.md`
  (`type: feature` znaczy `feat/N-slug` i commity `feat:`), żeby `@KIT_CMD_PREFIX@git-start` →
  `@KIT_CMD_PREFIX@git-commit` → `@KIT_CMD_PREFIX@git-end` się nie rozjechało.
- **kategoria** (słownik `/triage` mattpocock) — nigdy wybierana osobno, zawsze wyliczona
  z `type: *`:

  | `type: *` | kategoria |
  | --- | --- |
  | `type: fix`, `type: security` | `bug` |
  | `type: feature`, `type: performance` | `enhancement` |
  | `type: refactor`, `type: docs`, `type: test`, `type: style`, `type: chore` | brak |

- **scope** — jedna lub kilka, z Tierów, których dotyczy karta: prefiksy ścieżek z
  `paths:` w Profilu (`backend:` → `scope: backend`, `web:` → `scope: frontend:web`,
  `mobile:` → `scope: frontend:mobile`). Pliki infra (`Dockerfile*`, `docker-compose*`,
  `.github/workflows/`, `Taskfile*`, `taskfiles/`, `terraform/`) → `scope: devops`.
- **stan** — dokładnie jeden, z bloku Gotowość w FAZIE 3 (uzupełnia `/triage`, nie zastępuje).
  Nazwy: prawa kolumna `docs/agents/triage-labels.md`, jeśli projekt ma ten plik; inaczej
  `needs-info`, `ready-for-agent`, `ready-for-human`.
- **rozmiar** — dokładnie jeden: `size: S` (docs, 1–2 pliki, bez logiki), `size: M` (logika
  w jednym module), `size: L` (kilka modułów albo auth, ACL, płatności, migracje,
  współbieżność). Rozmiar wybiera agentów review w `@KIT_CMD_PREFIX@issue-run` (`kit-ai run plan`): S
  `review-bugbot`, M także `review-edge`, L także `/open-code-review-delegate`; przy wątpliwości bierzesz większy. Ticket za duży na L dzielisz.
- **warunek wykonania (`needs-local`)** — tylko dla tego, czego nie zrobi ani VPS, ani chmura. Gdy Profil ma
  `cloud_check: true`, kryterium z Dockerem, buildem albo e2e dostaje zamiast etykiety sekcję
  `## Sprawdzenie w chmurze`: blok `bash`, w którym każda linia to osobne polecenie (`cd` nie przechodzi do
  następnej), działające na czystym checkoucie razem z instalacją zależności, bez sekretów. `issue-run` na VPS
  uruchamia je na commicie PR przed merge. Etykietę proponujesz na karcie, gdy ticket wymaga:
  - nowej zależności, której nie da się dodać samą aktualizacją lockfile (na VPS:
    `uv lock --no-build`, `uv add|remove --no-sync --no-build`,
    `npm|pnpm|bun install` w trybie lock-only; blokuje dopiero błąd builda paczki),
    albo innej zmiany lockfile wymagającej instalacji,
  - testów na urządzeniu, telefonie albo emulatorze,
  - ręcznej weryfikacji UI albo okien na komputerze użytkownika,
  - lokalnych sekretów,
  - sprzętu albo czegokolwiek, czego nie uruchomi CI repo ani (z `cloud_check: true`) chmura.
  Etykieta trafia na issue tylko po akceptacji karty, jak pozostałe. Nie jest etykietą stanu triage — issue może mieć jednocześnie `ready-for-agent` i `needs-local`.
<!-- clients: claude -->
- **design** — sesja designu w Claude Code (Claude Design; przebieg w
  `docs/agents/design-handoff.md`):
  - karta dotyka Tieru web/mobile i dodaje **nowy ekran** → na karcie linia
    `Design: teraz | później (domyślnie)`. `później` → bez `design: *`, layout domyślny
    (`stack:frontend:ui-structure`). `teraz` → `design: layout` + stan wymuszony
    `ready-for-human` („czeka na sesję designu w Claude Code”), niezależnie od bloku Gotowość;
  - zmiana wyłącznie wyglądu całej aplikacji → `design: tokens` + `ready-for-human`.
<!-- /clients -->

## Zakazy

- Nie twórz issue ani niczego w GitHubie przed `t` w FAZIE 4. Jedyny wyjątek: `gh label
  create` etykiety spoza zestawu kita po osobnej zgodzie (etykieta — przypadek 3), i nie
  przy `--dry-run`.
- Nie zakładaj brancha i nie pisz kodu — od tego jest `@KIT_CMD_PREFIX@git-start`.
- Nie przyjmuj zmiany z FAZY 4 na słowo, bez weryfikacji.
- Nie wymyślaj etykiet ani rodziców, których nie ma.
- Nie rozpisuj specyfikacji — plan to sufit pięciu punktów, reszta to `to-spec` / `to-tickets`.
- Nie recenzuj kodu, który zastałeś — czytasz repo, żeby ocenić pomysł.
