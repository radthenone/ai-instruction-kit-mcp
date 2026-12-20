# Referencje procedury @KIT_CMD_PREFIX@issue-run

Materiał pomocniczy dla `@KIT_CMD_PREFIX@issue-run`, `@KIT_CMD_PREFIX@wave-run` i `issue-run-ticket`.
Bazę, kolejkę, rozmiar, stan, tick, raport i bramki liczy `kit-ai run` / `kit-ai gates`.

## 1. Testy — piramida po zależności, nie po warstwie

Poziomy: **unit** (bez bazy) · **integration-db** (`django_db`: ORM, endpointy, webhooki) · **integration**
(żywe usługi, marker `integration`) · **e2e** (Playwright lub runner z repo).

- Zewnętrzne API płatności i podobne zawsze atrapą.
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

## 4. Nowe ekrany (raport)

Zmergowany PR dodał plik w `routes-web` / `routes-mobile` (`.ai/project.md ## Ścieżki`) bez etykiety
`design: *` (`gh api repos/<owner>/<repo>/pulls/<PR>/files --jq '.[] | select(.status=="added") | .filename'`) → linia w notatce ticketu (`kit-ai run set … note="nowy ekran <route>"`). Issue
„zaprojektuj layout” zakłada człowiek po raporcie.
