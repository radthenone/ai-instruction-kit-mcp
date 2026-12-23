# Klienci AI

**Client** to narzędzie AI, które korzysta z kita. Klient decyduje tylko o tym, **gdzie** bootstrap zapisuje pliki i w jakim formacie. Treść instrukcji jest identyczna dla każdego klienta.

## Lista klientów

| Klient | Id w `--clients` | Plik MCP w projekcie | Klucz | Szablon |
|---|---|---|---|---|
| Claude Code | `claude` | `.mcp.json` (root) | `mcpServers` | `templates/claude/mcp.json` |
| Codex CLI | `codex` | `.codex/config.toml` | `[mcp_servers.x]` (TOML) | `templates/codex/config.toml` |
| Antigravity | `antigravity` | `.agents/mcp_config.json` | `mcpServers` | `templates/antigravity/mcp_config.json` |
| opencode | `opencode` | `opencode.json` (root) | `mcp.servers` (`type: "local"`, opencode 2) | `templates/opencode/opencode.json` |

Wiele klientów naraz: `--clients claude,codex` albo `--clients all`.

## Zmienna `--workspace` per klient

| Klient | Zmienna |
|---|---|
| Antigravity | `${workspaceFolder}` |
| Claude Code | `${CLAUDE_PROJECT_DIR:-.}` |
| Codex CLI, opencode | ścieżka absolutna, bo nie ma stabilnej zmiennej |

## Co zapisuje każdy klient

- **Claude Code**: plugin `kit-ai` w `.claude/skills/kit-ai/` z komendami `/kit-ai:<nazwa>`, subagenty w `.claude/agents/*.md`, hooki guardów.
- **Codex**: skille w `.codex/skills/<nazwa>/`, hooki w `.codex/hooks/`, `.codex/hooks.json`.
- **Antigravity**: skille w `.agents/skills/<nazwa>/SKILL.md`, hooki w `.agents/hooks.json`.
- **opencode**: komendy w `.opencode/commands/kit-ai/*.md` (wywołanie `/kit-ai/nazwa`), w tym `/kit-ai/goal` i `/kit-ai/loop`, plugin `.opencode/plugins/kit-guards.js`.

!!! note "Weryfikacja formatów"
    Formaty Antigravity i opencode oparte są na dokumentacji z sierpnia 2026. Jeśli komenda nie działa, zgłoś różnicę i popraw `scripts/render_agent_commands.py`.

## Wycofani klienci

Kit nie obsługuje już `vscode` (alias `copilot`), `kiro`, `kilo` ani `cursor`. Stare wpisy niczego nie psują:

- nazwa w `--clients`, w `clients:` Profilu albo w zmiennej środowiskowej jest pomijana z ostrzeżeniem; pozostali klienci działają normalnie,
- gdy po pominięciu lista jest pusta, serwer MCP startuje, a bootstrap zapisuje tylko pliki wspólne i nie sprząta innych klientów,
- `kit-ai reload` i `kit-ai remove` **nie kasują** plików w `.cursor/`, `.vscode/`, `.kiro/`, `.kilocode/` ani `.github/`. Gdy znajdą tam pliki kita, wypisują ostrzeżenie. Kopie te nie są już aktualizowane; usuń je ręcznie, jeśli ich nie używasz.

Z sekcji kita w `.gitignore` zniknęły reguły `.cursor/*`, więc ignorowane dotąd pliki z tego katalogu mogą pojawić się w `git status`. Konfiguracje MCP tych klientów pozostają ignorowane.

## Po zmianie klientów

- Declarative sync: bootstrap **usuwa** kitowe pliki klientów spoza `--clients`. Przełączenie z `all` na `claude` posprząta `.codex/`, `.agents/` i `.opencode/`. Flaga `--keep-unselected-clients` wyłącza to sprzątanie.
- Sprzątanie kasuje tylko pliki kita po nazwie. Własne agenty i hooki zostają.
- Po każdym bootstrapie **zrestartuj IDE albo CLI**. MCP i komendy ładują się przy starcie.

## Różnica między klientami w praktyce

Komendy działają tak samo w każdym kliencie, różni się prefiks wywołania. Pełna tabela: [Przegląd komend](../komendy/przeglad.md).
