# Praca nocna i headless

Za dnia grillujesz issue (kryteria akceptacji, relacje blocked-by, rozmiar `size:`). Potem [`/kit-ai:issue-run`](issue-run.md) przerabia listę sam: w nocy albo w dzień. Za dnia, z Tobą w wątku, falę równolegle prowadzi [`/kit-ai:wave-run`](wave-run.md). Cały proces od pomysłu do merge: [Proces od issue do merge](proces-od-issue-do-merge.md).

## `issue-run`

Na każdy ticket: branch → test-first → `kit-ai gates --run` → review wg rozmiaru → PR → CI → merge → raport. Problem zamiast pytania kończy się komentarzem `needs-human` na issue, a praca idzie dalej. `night-run` to dawna nazwa i działa jako alias.

### Kto jest kim

- **Orchestrator** (główna sesja) nie czyta kodu. Plan, stan, wybudzenia i raport liczy `kit-ai run`; orchestrator tylko deleguje i decyduje.
- **Sesja ticketu** (`issue-run-ticket`) robi jedno issue od brancha do PR.
- **Review** robi osobna delegacja na diffie, tylko dla rozmiarów M i L.

### Rozmiar wybiera review

| `size:` | Implementacja | Agenci review | Przykład |
| --- | --- | --- | --- |
| `S` | tier `standard` | `review-bugbot` | docs, 1–2 pliki bez logiki |
| `M` | tier `standard` | `review-bugbot`, `review-edge` | logika w jednym module |
| `L` | tier `standard` | `review-bugbot`, `review-edge`, `/open-code-review-delegate` | kilka modułów, auth, migracje |

Model agenta review to jego klasa w `agents:` Profilu (domyślnie bugbot i edge na `standard`, reszta na `heavy`).

Bez etykiety rozmiar liczy heurystyka (`kit-ai run plan` pokazuje źródło). Mapowanie zmieniasz blokiem `sizes:` w Profilu.

### Stan i koszt

- Stan nocy: `~/.cache/issue-run-<repo>-<data>/state.json` (zapis i odczyt przez `kit-ai run set` / `show`). Wznowienie po restarcie: ponowne `/kit-ai:issue-run` z tymi samymi numerami.
- Uwagi Low/Minor z review idą do body PR. Z review nie powstają nowe issue.
- Maks. 2 rundy poprawek po review i 2 po czerwonym CI; potem `needs-human`.

### Na VPS

Kroki odrzucone przez server guard idą jako „tylko CI”. Brak checków CI oznacza brak merge. Zob. [Server guard](../hosty/server-guard.md).

## `headless`

Z dowolnego klienta kitu (hosta) zlecasz zadanie innemu klientowi, uruchomionemu bez interfejsu (wykonawcy). Host czeka, wrapper sprząta procesy, host streszcza wynik.

```text
/kit-ai:headless <wykonawca> [--model <id>] [--timeout <min>] [--heartbeat <min>] [--ctx <katalog>] "<treść>"
```

| Flaga | Znaczenie |
|---|---|
| `--model <id>` | model wykonawcy w jego formacie, np. `haiku` albo `anthropic/claude-haiku-5-5` |
| `--timeout <min>` | jawny twardy limit, bez przedłużania. Po nim drzewo procesów jest zabijane (kod `124`), chyba że wrapper wykrył limit dostawcy: wtedy wynik to `75` i klasa `LIMIT`. Bez flagi termin to 60 min, przedłużany przy postępie do 120 min |
| `--heartbeat <min>` | co ile minut linia stanu w logu, domyślnie 10 |
| `--ctx <katalog>` | katalog nocy, podawany przez `issue-run` |

Wykonawca dostaje treść dosłownie, plus stałą stopkę. Stopka wymaga planu 5–10 kroków przy większym zadaniu, test-first z commitem po każdym zielonym kroku, zakazu `git stash`, `git checkout` i `git reset` oraz lokalnych testów tylko dotkniętych zmianą. Na końcu raport z sekcjami `## Zmiany`, `## Testy` i `## Problemy`.

Push i PR robi host przez `git-end`, po review commitów.

### Termin i postęp

Bez `--timeout` termin to 60 minut. Co 10 minut wrapper sprawdza postęp: nowe bajty wyjścia, zmianę `HEAD` albo `git status`, wzrost CPU procesów potomnych. Jeśli był postęp, termin przedłuża się o 10 minut, najwyżej do 120 minut. Brak postępu przy terminie kończy się zrzutem procesów i klasą `HANG`.

Jawny `--timeout` to twardy limit bez przedłużania. Limit dotyczy jednej próby. Po `LIMIT` (kod `75`) albo `HANG` wrapper może uruchomić kolejny model albo zastępcę z nowym limitem, więc całe wywołanie może trwać dłużej. Kod i klasa wyniku pochodzą wtedy z ostatniej próby.

### Pętla

Gdy to samo wywołanie narzędzia powtarza się 5 razy przy niezmienionym repo, wrapper zabija drzewo procesów przed limitem. Raport dostaje wpis `## pętla: <N>× <linia>`. Nie dotyczy wykonawcy `claude`: `claude -p` drukuje tylko finalny tekst, bez wywołań narzędzi, więc wykrywanie pętli jest dla niego wyłączone, a próba trwa do terminu albo `--timeout`.

### Klasy wyniku

| Klasa | Znaczenie |
|---|---|
| `OK` | zakończone bez problemów |
| `LIMIT` | limit dostawcy, kod `75`, pauza |
| `HANG` | brak postępu albo timeout, kod `124` |
| `ERROR` | kod różny od zera albo błąd wywołania |
| `MODEL` | nieznany model |
| `SUSPECT` | exit 0 bez zmian w repo |
| `POLITYKA` | wpis stasha albo commit bez trailera `Co-Authored-By` |

Logi leżą poza projektem, w `~/.cache/kit-ai/headless/<repo>/`. Wiersz wywołania to jedna linia JSON na końcu wyjścia.

## Przykłady

`headless` przyjmuje listę modeli po przecinku w `--model`. Kolejne modele tego samego wykonawcy są zapasem po limicie albo `HANG`, zanim wykonawca się zmieni.

```text
/kit-ai:headless opencode --model nvidia/moonshotai/kimi-k3.1-pro,nvidia/qwen/qwen4-35b-a3b "napraw test X"
```

Noc bierze łańcuch z tieru `targets` w Profilu (lista wpisów, zob. [Modele agentów](../konfiguracja/modele-agentow.md)), gdy cel nie podaje modelu. Jawny model z celu idzie wtedy na początek.
