# Wkład w projekt

## Zanim zaczniesz

Dla nowego pomysłu najpierw issue (etykiety i zasady w
[`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md) oraz
[`docs/agents/triage-labels.md`](docs/agents/triage-labels.md)); lokalnie pomaga
`/create-task` (pomysł → karta issue). Niejasny scope warto najpierw przegrillować
(`/grill-me`) — oczywisty fix tego nie wymaga.

## Branchowanie

- Baza brancha to **`dev`** (nie `main`/`master`). Branch twórz z aktualnego `dev`
  komendą `/git-start` albo ręcznie: `git checkout dev && git pull && git checkout -b feat/<slug>`.
- Slug brancha i tytuł issue/PR: **po angielsku** (np. `feat/123-mcp-tool`).
  Prefiks Conventional Commits: `feat:`, `fix:`, `docs:`, `chore:`, `refactor:`,
  `test:`.

## Zmiany

- Identyfikatory w kodzie i nazwy testów: **EN**. Odpowiedzi, docstringi, body
  issue/PR i commity: **PL** (format repo: docstringi z sekcjami Args/Returns).
- Przed pierwszą edycją kodu przeczytaj `.ai/project.md` (overlay repo; działa
  też bez MCP) — struktura, komendy i odstępstwa są tam zebrane w jednym miejscu.
- Trzymaj diff minimalny i w odpowiedzialnej warstwie: `src/guides/` (serwer MCP
  i CLI), `modules/` (treść instrukcji), `templates/` (pliki instalowane w
  projektach), `scripts/` (bootstrap i helpery), `tests/`.
- Nowa logika dostaje test jednostkowy (nazwa pliku i testów EN).

## Testy: lokalnie vs CI

Pełna suita lokalnie trwa ~15–20 min (suity bash) — **nie uruchamiaj
`unittest discover -s tests` lokalnie ani w review**; pełną suitę weryfikuje CI na PR.

```bash
uv run --no-sync python scripts/test_changed.py                     # testy zmienionych plików
uv run --no-sync python -m unittest tests.test_resolver tests.test_manifest_mappings tests.test_mcp_compat   # szybki zestaw
uv run --no-sync python -m unittest tests.<nazwa_modułu>            # konkretny moduł, np. tests.test_wheel_install
```

Build koła: `uv build` (wheel musi zawierać `License` w `METADATA`).

## Commit i PR

1. `/git-commit` — Conventional Commit(s) z lokalnego diffa (prefiks EN, opis PL).
2. `/review-bugbot` + minimalny stack `review-*` przed pushem.
3. `/git-end` — push brancha + Pull Request do `dev` (tytuł EN, body PL).

## Wydanie (maintainer)

1. Podnieś `version` w `pyproject.toml` (jedyne źródło wersji) i dopisz w
   `CHANGELOG.md` sekcję `[X.Y.Z]` pod `[Unreleased]`.
2. Zmerguj do `dev`, scal `dev` do `master`, a potem utwórz tag `vX.Y.Z`
   na commicie wydania na `master` (`git tag vX.Y.Z && git push origin vX.Y.Z`).
3. Workflow `release.yml` buduje koło (`uv build`), sprawdza zgodność tagu
   z wersją w `pyproject.toml` i tworzy GitHub Release z artefaktami.
   Publikacji na PyPI nie ma — instalacja pozostaje przez
   `uv tool install git+…@vX.Y.Z`.

## Kodeks postępowania

Współpracę reguluje [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
