# Changelog

Format na podstawie [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/),
a wersjonowanie — [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Wersja w tagu `vX.Y.Z` musi zgadzać się z polem `version` w `pyproject.toml`
(jedyne źródło wersji; patrz też `src/guides/__init__.py`).

## [Unreleased]

### Dodane

- Podstawowe pliki OSS: `LICENSE` (MIT), `SECURITY.md`, `CONTRIBUTING.md`
  i `CODE_OF_CONDUCT.md` (wykrywa je GitHub Community).
- Metadane licencji i projektu w `pyproject.toml` (`license`, `authors`,
  `urls`, `classifiers`) — zbudowane koło ma pole `License` w `METADATA`.
- Workflow `release.yml`: tag `v*` buduje koło i tworzy GitHub Release
  (bez publikacji na PyPI; instalacja: `uv tool install git+…@vX.Y.Z`).
- `issue-run` na VPS z `cloud_check: true` uruchamia przed merge polecenia z sekcji
  issue `## Sprawdzenie w chmurze`; bez zielonego wyniku nie ma merge (#873).
- `issue-run` i `wave-run` z `--with <klient>` oddają implementację klientowi
  z `targets`, a zwykły łańcuch zostaje zapasem. Zastępuje `--agy` (teraz
  `--with agy`), działa dla każdego rozmiaru (#840).
- `kit-ai run start --with agy` w T3 Code raz czyta `t3 usage limits`: wyczerpany
  limit Antigravity trafia do pamięci limitów, więc już pierwszy ticket rusza
  na zapasie (#840).
- Każdy przebieg `issue-run` / `wave-run` w T3 ma grupę wątków we własnym kolorze,
  a na końcu w kolorze wyniku: zielony, żółty (needs-human) albo czerwony. Po
  zmergowaniu wszystkich issue wątki grupy same przechodzą w settled (#907).

### Naprawione

- Watchdog nocy `issue-run` w T3 dołącza swój wątek do grupy runu (wcześniej
  zostawał poza grupą orkiestratora i sesji ticketów).
- Start serwera MCP z lokalnego klonu nie instaluje pakietu, więc nie pada na
  `guides-mcp.exe` trzymanym przez inną sesję (os error 32). Zależności klonu
  dogrywają `kit-ai install` i `kit-ai reload` (poza VPS). Istniejące projekty:
  uruchom `kit-ai reload` i zrestartuj klienta (#853).

## [0.1.0]

Pierwsze wydanie serwera MCP `kit-ai-mcp` i CLI `kit-ai`: modułowe instrukcje
per Tier (`backend`/`web`/`mobile`), bootstrap projektów klientów AI, guardy
hooków oraz procedury `git-*`/`review-*`.
