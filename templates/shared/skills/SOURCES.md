# Źródła zewnętrznych skilli w `templates/shared/skills/`

Spis skilli dołączonych do `ai-instruction-kit-mcp` z repozytoriów zewnętrznych (przypięte commity,
licencje obok każdego skilla, lista zmian zgodnie z warunkami licencji, w tym Apache 2.0 pkt 4(b)).

| Skill | Domena | Repozytorium i ścieżka | Commit | Licencja | Pliki licencji obok skilla | Zmiany wprowadzone przez kit |
|---|---|---|---|---|---|---|
| `scripting-blender-scenes` | `gamedev` | [`aaddrick/scripting-blender-scenes`](https://github.com/aaddrick/scripting-blender-scenes/tree/cc5b5365da2aa162f5bf6586e506ab36255962be/skills/scripting-blender-scenes) | `cc5b5365da2aa162f5bf6586e506ab36255962be` | MIT | `LICENSE` | Brak (kopia bez zmian treści; normalizacja LF). |
| `gd-economy-balance` | `gamedev` | [`minh190902/gd-skills`](https://github.com/minh190902/gd-skills/tree/3e6bdee582390939274bb7561177f9bd7c61dc68/skills/gd-economy-balance) | `3e6bdee582390939274bb7561177f9bd7c61dc68` | MIT (metoda: CC BY 4.0 — szczegóły w `NOTICE.md`) | `LICENSE`, `NOTICE.md` | `SKILL.md`: usunięte odsyłacze do nieinstalowanych skilli (`gd-pacing-progression`, `gd-ux-audit`, `/gd-playtest`, `gd-prototype`, `gd-design-review`) i `system_map.py`; `PROJECT.md` → dokumentacja projektu (`.ai/project.md` / `docs/`); `DECISIONS.md` → log decyzji / ADR (`docs/adr/`); odwołania do playtestu w przeglądarce wskazują `web-game-playtest`. `references/genre-levers.md`: usunięte `(see gd-pacing-progression)`. |
| `web-game-playtest` | `gamedev` | [`gamedev-skills/awesome-gamedev-agent-skills`](https://github.com/gamedev-skills/awesome-gamedev-agent-skills/tree/2edd54a2af7234030770e862b155057df79988be/skills/web-engines/web-game-playtest) | `2edd54a2af7234030770e862b155057df79988be` | Apache License 2.0 | `LICENSE`, `NOTICE` | `SKILL.md`: usunięte odsyłacze do nieinstalowanych skilli (`game-loop`, `phaser-arcade-physics`) z pola `description` oraz dodany komentarz z informacją o modyfikacji na końcu pliku (wymóg Apache 2.0 pkt 4(b)). |
| `isometric-ops` | `gamedev` | [`0xDarkMatter/claude-mods`](https://github.com/0xDarkMatter/claude-mods/tree/d15079fc3345d228f916de98cd7b9e1be68ce5f9/skills/isometric-ops) | `d15079fc3345d228f916de98cd7b9e1be68ce5f9` | MIT | `LICENSE` | `SKILL.md`: usunięte `related-skills` z frontmattera oraz odsyłacze/martwe linki do nieinstalowanych skilli (`genart-ops`, `threejs-ops`, `color-ops`, `frontend-design`, `playwright-ops`) i `../../docs/SKILL-RESOURCE-PROTOCOL.md`; dodana zasada pierwszeństwa rzutu, kąta i rozmiaru kafelka z `docs/` projektu; sekcja `Related skills` wskazuje `scripting-blender-scenes` i `web-game-playtest`; normalizacja LF. |

## Przegląd skryptów przed dołączeniem (2026-12-31)

- `gd-economy-balance/scripts/economy_sim.py` — czysty Python stdlib (`argparse`, `json`, `math`, `random`, `statistics`, `sys`), brak sieci, podprocesów i zapisów; sprawdzony `py_compile` oraz uruchomieniem na `examples/sample_model.json` (kod 0).
- `web-game-playtest/scripts/playtest.mjs` — Node 22+, wymaga `playwright` lub `@playwright/test` w projekcie (kit ich nie instaluje); plany traktuje jako dane (bez `eval`); sprawdzony `node --check` (kod 0).
- `isometric-ops/scripts/iso-math.py` — czysty Python stdlib, brak sieci i podprocesów; sprawdzony `py_compile` i `constants --projection true --json` (kod 0).
- `isometric-ops/scripts/tile-validate.py`, `sheet-pack.py` — skrypty z metadanymi PEP 723 dla Pillow (`uv run`); brak sieci i podprocesów; sprawdzone `py_compile` (kod 0).
- `isometric-ops/scripts/check-iso-facts.py` — `--offline` bez sieci (kod 0 po naszych zmianach w `SKILL.md`); `--live` używa `curl` tylko przy jawnym wywołaniu użytkownika.
- `isometric-ops/assets/blender-iso-rig.py` — uruchamiany wewnątrz Blendera (poza Blenderem kod wyjścia 5 z instrukcją); kit nie instaluje Blendera; sprawdzony `py_compile` (kod 0).
- `isometric-ops/tests/run.sh` — test offline z tymczasowym katalogiem (`mktemp -d`, sprzątanie w `trap`).
