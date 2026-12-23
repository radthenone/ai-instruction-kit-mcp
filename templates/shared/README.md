# templates/shared

Kanon treści instrukcji (niezależny od IDE):

| Katalog | Rola |
|---------|------|
| `agents/*.md` | Slash/subagenci (`@KIT_CMD_PREFIX@git-*`, `@KIT_CMD_PREFIX@review-*`, `@KIT_CMD_PREFIX@subagent-*`) |
| `rules/brief-rules.md` | Reguły briefu MCP i `AGENTS.md` |
| `guards/*` | Polityka guardraili + adapter (hooki klienta) |
| `skills/<nazwa>/SKILL.md` | Skille — wiedza, którą model ładuje sam z `description` |

Adaptery (`templates/claude`, `codex`, `antigravity`, `opencode`) tylko formatują MCP i mapują te pliki na natywne ścieżki klienta.

Skille trafiają natywnie do `claude`, `codex` i `antigravity`; `opencode` dostaje
je jako komendę `/kit-ai/nazwa` — szczegóły degradacji w `scripts/install_shared_skills.py`
i w skillu `skill-authoring`.

Bootstrap: `scripts/bootstrap-project.sh --clients all|…`
