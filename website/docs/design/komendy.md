# Komendy

Cztery komendy kita i jedna wbudowana w Claude Code. Komendy kita instalują się w projekcie z Tierem `web` albo `mobile`. Wywołujesz je przedrostkiem klienta, np. `/kit-ai:design-link` w Claude Code, zob. [Przegląd komend](../komendy/przeglad.md).

| Komenda | Co robi | Zapisuje |
|---|---|---|
| `/kit-ai:design-link` | łączy repo z design systemem i canvasami; podpina istniejące spece | `artifacts`, `assets`, `screens`; `spec` tylko przy podpięciu istniejącego speca |
| `/kit-ai:design-audit` | porównuje kod z artefaktami: trzy listy z akcjami | `docs/design/audit.md`, `decisions`, różnice w `project/HANDOFF.md` |
| `/kit-ai:design-spec <N>` | zamienia planszę i widok w spec layoutu | `docs/design/<N>.md`, `screens.*.spec`, pytania w `project/HANDOFF.md` |
| `/kit-ai:design-files push`, `pull` | synchronizuje tokeny, fonty i assety między repo a design systemem | push: DS (paczka tokenów, fonty, assety) i kopie w canvasach; pull: pliki w repo i `assets` (PR) |
| `/design-sync` | wbudowana w Claude Code, tylko człowiek | paczka tokenów → design system |

Zmiany w repo każda komenda prowadzi zwykłą ścieżką: `/kit-ai:git-start`, `/kit-ai:git-commit`, review, `/kit-ai:git-end`. Żadna nie commituje na gałąź bazową.

## design-link

```text
/kit-ai:design-link <slug-ds> <slug-canvasu> …
/kit-ai:design-link
```

Z linku `claude.ai/…/artifact/<slug>` bierze slug. Bez argumentów pyta o slugi. Czyta `project/canvas.json`, pokazuje kartę ekranów (`<ekran>-<tier>`) i zapisuje dopiero po akceptacji. O `visual` pyta raz, przy pierwszym zapisie. Paruje assety DS z plikami repo po `source_sha256`; kierunek jak w `arch:design-link`: źródłem assetów jest repo. Na koniec pyta osobno, czy dopisać linię „Repo: `<owner>/<repo>`, `.ai/design.json`” w README design systemu i w notatce na canvasie. Przy `"editing": "code"` README pomija i pyta tylko o notatkę na canvasie.

Podpina istniejące spece: w `docs/design/*.md` szuka pliku z linią `- Plansza:` pasującą do planszy i widoku ekranu i proponuje `+ screens.<ekran>.spec: N`. Nie nadpisuje istniejącego `spec`. Stan issue (otwarte albo zamknięte) nie blokuje podpięcia. Nowego speca pisze `/kit-ai:design-spec`.

## design-audit

```text
/kit-ai:design-audit
```

Najpierw sprawdza świeżość: czy slugi się otwierają, czy kopia design systemu w canvasie jest aktualna i czy po ostatnim `/design-sync` zmienił się kod tokenów albo komponentów (DS edytowany ręcznie: tokeny porównuje z `project/tokens.json`). Potem daje trzy listy. Assety porównuje osobno po `source_sha256` w czterech listach: tylko w DS, tylko w repo, różny sha256 oraz „Tylko na planszy”. Ta ostatnia zbiera `/_blob/<id>` użyte w planszy, których nie ma w `assetGroups` DS. Taki asset po zgodzie kopiuje do DS przez `copy_asset`; wpis w `assetGroups` dopisuje po akceptacji karty, a potem idzie zwykłą ścieżką, czyli `design-files pull`. Plansza dalej wskazuje stary id, więc podmianę robi człowiek. Każda pozycja ma dowód i akcję: notatkę na planszy (po zgodzie), issue przez `/kit-ai:create-task` albo decyzję `D<n>` po grillowaniu. Raport `docs/design/audit.md` ma też tabelę stanów ekranów i listę „Do polishu”.

## design-spec

```text
/kit-ai:design-spec <N>
/kit-ai:design-spec <N> <ekran>
```

Wymaga issue z etykietą `design: layout`. Zamknięte issue odrzuca. Bez argumentu `<ekran>` bierze ekran ze `spec == N`, a przy braku albo kilku takich ekranach pyta. Ekran ze specem innego issue: pyta przed nadpisaniem. Tokeny spoza paczki wpisuje do sekcji „Nowe / zmienione tokeny” z odwołaniem do issue `design: tokens`. Element planszy bez backendu idzie do „Poza zakresem”. Commit: `docs(design): layout spec for #<N>`. Po merge przełącza issue na `ready-for-agent`. Gdy PR czeka na człowieka, w hand-backu daje gotową komendę `gh issue edit` na po merge.

## design-files

```text
/kit-ai:design-files push
/kit-ai:design-files pull
```

`push` (repo → DS) re-syncuje według `from-code.md` (sekcja Re-sync): paczkę tokenów z klucza `paths.design-tokens` w `.ai/project.profile.yaml`, fonty, które paczka deklaruje, oraz assety z katalogów z `assets` w `.ai/design.json` i nowe pliki z tych katalogów. Najpierw pokazuje kartę z inwentarzem, zapisuje po akceptacji. Przy `visual: design` push nie nadpisuje tokenu zmienionego w DS po ostatnim syncu: pokazuje go na karcie z wartościami DS, bazą i repo i odsyła do `/kit-ai:design-files pull`, bo w tej fazie design wyznacza wygląd. Zapis ustawia `meta.ref` w `project/tokens.json`, więc DS przechodzi w stan „sync z repo”. README i grupa `Pliki` zostają. Osobno, po zgodzie, odświeża kopię DS w każdym canvasie: `project/ds/<folder>/tokens.json` i `tokens.css`, a rekord `designSystems` dostaje nową wersję i datę kopii.

`pull` (DS → repo) przenosi assety bajt w bajt do ścieżek z `assets`; asset bez wpisu dostaje propozycję ścieżki na karcie. Przenosi też fonty z `type.fonts` i tokeny do paczki `design-tokens` w jej formacie. Zawsze idzie PR-em kita (`/kit-ai:git-start`, `/kit-ai:git-commit`, review, `/kit-ai:git-end`), a w tym samym PR dopisuje pary do `assets`. Gdy `.ai/project.md` ma klucz `design-tokens-build` w sekcji „## Komendy”, `pull` po zapisie paczki uruchamia tę komendę i dokłada zmienione pliki pochodne do tego samego PR-a. Bez klucza zostaje w hand-backu „pliki pochodne: brak komendy `design-tokens-build`”. Gdy komenda padnie, PR zostaje z samą paczką, w body PR jest „pliki pochodne nieodświeżone: <pierwsza linia błędu>”, a PR dostaje etykietę `needs-local`.

Kierunek jak w `arch:design-link`: źródłem assetów jest repo. Przy `"editing": "code"` w indeksie DS obie komendy odmawiają i wskazują `/design-sync`.

Po nocy: gdy zmergowany PR zmienił paczkę `design-tokens` albo pliki w katalogach ścieżek z `assets`, raport issue-run ma linię „wymaga design-files push” z numerem PR i plikami. Issue nie powstaje; `push` uruchamia człowiek.

## /design-sync

Komenda wbudowana w Claude Code, nie kita. Uruchamia ją tylko człowiek: narzędzie DesignSync działa wyłącznie w jego sesji. Agent nigdy jej nie woła, najwyżej mówi, że trzeba ją uruchomić. Jeśli `.design-sync/artifact.json` jest zacommitowany, `design-audit` liczy od niego zmiany po ostatnim syncu; bez niego liczy od `meta.ref` w `project/tokens.json`.

## Bramki issue-run

`/kit-ai:issue-run` sprawdza etykiety designu u każdego klienta, także przy `ready-for-agent`:

| Stan issue | Wynik |
|---|---|
| `design: layout` bez `docs/design/<N>.md` na bazie | `skipped: design spec missing` |
| `design: tokens` | `skipped: design: tokens` |
| `design: layout`, spec odwołuje się do otwartego issue tokenów `#M` | `skipped: design tokens pending (#M)` |
| `design: layout`, spec bez otwartych issue tokenów | ticket wchodzi do nocy |

Subagent ticketu robi układ wyłącznie według `docs/design/<N>.md`. Rozbieżność kończy się `needs-human`. Po nocy ticket bez `design: *`, który dodał nowy ekran, dostaje follow-up `design: layout`.

## review-ui i polish

Przy istniejącym `.ai/design.json` `review-ui` dodaje do tabeli:

- `info` dla dotkniętego komponentu bez `polish` i dla dotkniętego ekranu w stanie `draft`, `spec` albo `implemented`;
- `medium`, gdy PR deklaruje polish, a nie ustawia `components.<Komponent>.polish` albo wpis ma zły format.

## Ograniczenia klientów

- Odczyt i zapis artefaktów wymaga MCP artefaktów claude.ai, czyli klienta Claude.
- `/kit-ai:design-link` i `/kit-ai:design-spec` bez MCP artefaktów kończą się hand-backiem „wymaga klienta Claude z MCP artefaktów”.
- `/kit-ai:design-audit` bez MCP artefaktów działa w degradacji: raport obejmuje kod, spece i `decisions`, z linią „design nieczytany”.
- Inni providerzy implementują wyłącznie ze speców w repo.
- Nikt poza człowiekiem nie udostępnia ani nie publikuje artefaktów.
