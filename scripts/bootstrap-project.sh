#!/usr/bin/env bash
# Bootstrap instruction-kit w repo aplikacji (multi-client).
#
# Użycie:
#   ./scripts/bootstrap-project.sh /sciezka/do/projektu [--from PATH|URL]
#   ./scripts/bootstrap-project.sh ../app --clients claude
#   ./scripts/bootstrap-project.sh ../app --clients all
#
# Profil z Tierami (`.ai/project.profile.yaml`) zapisywany, gdy go brak — jedyne
# miejsce konfiguracji (ADR-0007). Na co dzień: `kit-ai install` / `kit-ai reload`.
# Domyślni klienci: all.
# Agenci: templates/shared/agents → natywne ścieżki klienta.
# Skille: templates/shared/skills → katalog skilli klienta (claude/codex/antigravity)
#         albo komenda /nazwa w OpenCode (patrz scripts/install_shared_skills.py).

set -euo pipefail
# Windows: bez tego Pythony piszą stdout w cp1250 (reguły briefu mają znaki spoza niego).
export PYTHONUTF8=1

usage() {
  cat <<'EOF'
Użycie: bootstrap-project.sh TARGET_DIR [opcje]

Opcje:
  --language LANG     Język prozy instrukcji: pl|en (domyślnie: pl). Tytuły issue/PR zawsze EN
  --clients LIST      all | claude | codex | antigravity | opencode (lista po przecinku).
                      Domyślnie: all. Wycofani klienci (cursor, vscode, kiro, kilo)
                      są pomijani z ostrzeżeniem, a ich pliki w repo zostają
  --from SOURCE       Źródło uvx: ścieżka lokalna lub git+https://… (domyślnie: placeholder GitHub)
  --with-overlay      Skopiuj templates/project.md → .ai/project.md (jeśli brak)
  --skip-agents       Nie kopiuj agentów (/kit-ai:git-*, /kit-ai:review-*, /kit-ai:subagent-*) ani skilli
                      z templates/shared/skills/
  --with-plugins      Best-effort doinstaluj zewnętrzne pluginy (mattpocock skills i open-code-review przez npx;
                      Superpowers tylko instrukcja — to marketplace pluginów Claude,
                      nie da się zainstalować z skryptu). Wymaga npx w PATH (Node.js)
  --keep-unselected-clients
                      Nie usuwaj plików klientów spoza --clients (domyślnie: sprzątane —
                      declarative sync, np. --clients claude usuwa kitowe pliki .codex/.opencode/…)
  --remove            Usuń z TARGET pliki kita wszystkich klientów, wpisy kita w .gitignore
                      i .claude/settings.json, Profil i stamp. Zostają .ai/project.md,
                      pliki użytkownika oraz AGENTS.md / BUGBOT.md / .gitattributes,
                      jeśli różnią się od szablonu kita
  -h, --help          Ta pomoc

Przykład (tylko Claude Code):
  ./scripts/bootstrap-project.sh ../moj-projekt \
    --clients claude \
    --from /m/projects/ai-instruction-kit-mcp \
    --with-overlay

Przykład (profil z Tierami, wszyscy klienci):
  ./scripts/bootstrap-project.sh ../moj-projekt \
    --clients all \
    --from /m/projects/ai-instruction-kit-mcp
  # potem w ../moj-projekt/.ai/project.profile.yaml wybierz Stacki (backend/web/mobile)
EOF
}

TARGET=""
LANGUAGE="pl"
CLIENTS_RAW="all"
FROM_SRC="git+https://github.com/radthenone/ai-instruction-kit-mcp.git"
WITH_OVERLAY=0
SKIP_AGENTS=0
WITH_PLUGINS=0
PRUNE_CLIENTS=1

KIT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SHARED_AGENTS="$KIT_ROOT/templates/shared/agents"
# Komplet agentów (SHARED_AGENTS jest niżej podmieniane na zestaw po filtrze Tierów).
ALL_AGENTS="$SHARED_AGENTS"
# Kopie z dawnych instalacji zostają u użytkowników.
LEGACY_COMMAND_NAMES=(review-backend review-frontend review-ui subagent-backend subagent-frontend teacher-backend teacher-frontend)
PROFILE_TIERS=""
REMOVE=0
SHARED_GUARDS="$KIT_ROOT/templates/shared/guards"
SHARED_SKILLS="$KIT_ROOT/templates/shared/skills"
# Komplet skilli (SHARED_SKILLS jest niżej podmieniane na zestaw z `commands:` Profilu).
ALL_SKILLS="$SHARED_SKILLS"
# Komendy z `commands:` Profilu, po spacji (#866). Puste = wszystkie.
SELECTED_COMMANDS=""
# Skille z `domain_skills` w manifeście zablokowane brakiem domeny w Profilu, po spacji (#868).
BLOCKED_DOMAIN_SKILLS=""
# Wszystkie nazwy skilli z `domain_skills` (do ochrony w `kit-ai remove` i `prune_client`).
ALL_DOMAIN_SKILLS=""
# Pliki z `domain_skills` wyliczone jednym wywołaniem Pythona jako niezweryfikowane znacznikiem / treścią.
UNVERIFIED_DOMAIN_FILES=""
# Tymczasowy plik z listą ścieżek skilli pominiętych przez kolizję (do zachowania wpisów w stampie).
SKIPPED_DOMAIN_PATHS=""
# Wybrane komendy, które naprawdę się instalują (bez pominiętych przez Tier i klientów). Ważne tylko
# przy niepustym SELECTED_COMMANDS; wtedy puste = żadna.
INSTALLED_COMMANDS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --preset|--profile|--with-profile|--codegen)
      echo "Opcja $1 została usunięta — Stacki i codegen są w .ai/project.profile.yaml." >&2
      echo "Odśwież istniejący projekt: kit-ai reload <ścieżka> (migruje starą konfigurację)." >&2
      exit 1
      ;;
    --language)
      LANGUAGE="$(echo "${2:?}" | tr '[:upper:]' '[:lower:]')"
      if [[ "$LANGUAGE" != "pl" && "$LANGUAGE" != "en" ]]; then
        echo "Nieprawidłowy --language: $LANGUAGE (dozwolone: pl, en)" >&2
        exit 1
      fi
      shift 2
      ;;
    --clients) CLIENTS_RAW="${2:?}"; shift 2 ;;
    --from) FROM_SRC="${2:?}"; shift 2 ;;
    --with-overlay) WITH_OVERLAY=1; shift ;;
    --skip-agents) SKIP_AGENTS=1; shift ;;
    --with-plugins) WITH_PLUGINS=1; shift ;;
    --keep-unselected-clients) PRUNE_CLIENTS=0; shift ;;
    --remove) REMOVE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*)
      echo "Nieznana opcja: $1" >&2
      usage
      exit 1
      ;;
    *)
      if [[ -z "$TARGET" ]]; then
        TARGET="$1"
        shift
      else
        echo "Za dużo argumentów pozycyjnych" >&2
        exit 1
      fi
      ;;
  esac
done

if [[ -z "$TARGET" ]]; then
  usage
  exit 1
fi

mkdir -p "$TARGET"
TARGET="$(cd "$TARGET" && pwd)"

# Ścieżka Workspace'u wpisywana do konfiguracji (Codex, opencode) i repo, z którego
# czytamy Taskfile / package.json. Dry-run (`plan_bootstrap`) leci na sandboxie
# i podaje tu prawdziwe repo przez KIT_WORKSPACE — wtedy plan widzi te same bajty,
# które zapisałby prawdziwy reload, w tej samej postaci ścieżki co `pwd` (#279).
WORKSPACE_PATH="$TARGET"
if [[ -n "${KIT_WORKSPACE:-}" ]]; then
  WORKSPACE_PATH="$(cd "$KIT_WORKSPACE" 2>/dev/null && pwd)" || {
    echo "KIT_WORKSPACE nie istnieje: $KIT_WORKSPACE" >&2
    exit 1
  }
fi

if [[ -d "$FROM_SRC" ]]; then
  FROM_SRC="$(cd "$FROM_SRC" && pwd)"
fi

# python3 (Linux/macOS) albo python (Windows / pyenv) — bez twardego `python`.
# `kit-ai` / serwer MCP podają własny interpreter (KIT_PYTHON): przy instalacji z koła
# (`uv tool install`) tylko on widzi pakiet `guides` — klonu z `src/` nie ma.
if [[ -n "${KIT_PYTHON:-}" ]]; then
  PYTHON_BIN="$KIT_PYTHON"
elif command -v python3 >/dev/null 2>&1 && python3 -c 'import sys' >/dev/null 2>&1; then
  PYTHON_BIN=python3
elif command -v python >/dev/null 2>&1 && python -c 'import sys' >/dev/null 2>&1; then
  PYTHON_BIN=python
else
  echo "Brak interpretera Python (python3 lub python) w PATH" >&2
  exit 1
fi

# Shim (np. pyenv-win) psuje wielolinijkowe `-c` — od tej chwili prawdziwy interpreter (#420).
if [[ -z "${KIT_PYTHON:-}" ]]; then
  REAL_PYTHON="$("$PYTHON_BIN" -c 'import sys; print(sys.executable)' 2>/dev/null || true)"
  if [[ -n "$REAL_PYTHON" ]]; then
    PYTHON_BIN="${REAL_PYTHON//\\//}"
  fi
fi

# Kopia szablonu do celu z podstawieniem @KIT_CMD_PREFIX@ / @KIT_NAME_PREFIX@ (#525).
# Wartości z manifest.yaml (command_prefixes); pliki bez placeholderów idą bajt w bajt jak cp.
copy_prefixed() {
  "$PYTHON_BIN" "$KIT_ROOT/scripts/command_prefix.py" copy "$KIT_ROOT/manifest.yaml" "$@"
}

# Bootstrap wymaga Pythona 3 (f-stringi / pathlib / type hints w guides.clients).
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info[0] == 3 else 1)' >/dev/null 2>&1; then
  echo "Wymagany Python 3 (znaleziono: $($PYTHON_BIN --version 2>&1))" >&2
  exit 1
fi

# --- Parse --clients (Python = jedno źródło prawdy z guides.clients) ---
CLIENTS_PARSE="$(
  CLIENTS_RAW="$CLIENTS_RAW" PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" - <<'PY'
import os
from guides.clients import expand_clients, format_clients_arg, parse_clients

try:
    parsed = parse_clients(os.environ.get("CLIENTS_RAW"))
except ValueError as exc:
    raise SystemExit(str(exc)) from exc
print(format_clients_arg(parsed))
for cid in expand_clients(parsed):
    print(cid)
PY
)" || {
  echo "Nieprawidłowy --clients: $CLIENTS_RAW" >&2
  echo "$CLIENTS_PARSE" >&2
  exit 1
}

CLIENTS_ARG="${CLIENTS_PARSE%%$'\n'*}"
CLIENTS_ARG="${CLIENTS_ARG//$'\r'/}"
CLIENTS_LIST=()
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line//$'\r'/}"
  [[ -z "$line" ]] && continue
  CLIENTS_LIST+=("$line")
done < <(echo "$CLIENTS_PARSE" | tail -n +2)

client_enabled() {
  local want="$1" c
  for c in ${CLIENTS_LIST[@]+"${CLIENTS_LIST[@]}"}; do
    [[ "$c" == "$want" ]] && return 0
  done
  return 1
}

# Pliki kita jednego klienta = to, co install_<id> kładzie w pustym katalogu. Lista
# pochodzi z tych samych funkcji co instalacja (agenci wg `clients:`, bez filtra Tierów), więc
# prune i `--remove` nie trzymają drugiej, rozjeżdżającej się mapy ścieżek.
# `.claude/settings.json` i `settings.local.json` pomijamy — należą do użytkownika, wpisy kita
# zdejmują `claude_settings.py prune` i `prune-local` (#809). Tak samo `.agents/hooks.json` Antigravity: workspace'owy
# plik hooków użytkownika, klucz kita zdejmuje `antigravity_hooks.py prune`.
# Pełny render klienta: wszystkie Tiery, komendy i skille, bez wyboru z Profilu.
render_full_client() {
  local id="$1" sandbox="$2" staged="$3"
  ( SELECTED_COMMANDS=""; BLOCKED_DOMAIN_SKILLS=""; SHARED_AGENTS="$ALL_AGENTS"; PROFILE_TIERS="backend client"; HEADLESS=1; CLIENTS_LIST=("$id"); stage_shared_agents "$staged" ) >/dev/null 2>&1 \
    && ( SELECTED_COMMANDS=""; BLOCKED_DOMAIN_SKILLS=""; TARGET="$sandbox" SHARED_AGENTS="$staged" SHARED_SKILLS="$ALL_SKILLS" SKIP_AGENTS=0; "install_$id" ) >/dev/null 2>&1
}

kit_files() {
  local id="$1" sandbox staged
  sandbox="$(mktemp -d)"
  staged="$(mktemp -d)"
  # Agenci wg `clients:` tego klienta, wszystkie Tiery (bez filtra Tierów): prune nie rusza
  # plików agentów, których klient nie dostaje (np. design-files tylko dla claude, #659).
  if ! render_full_client "$id" "$sandbox" "$staged"; then
    rm -rf "$sandbox" "$staged"
    echo "Nie udało się ustalić plików kita klienta $id" >&2
    return 1
  fi
  (cd "$sandbox" && find . -type f ! -path ./.claude/settings.json ! -path ./.claude/settings.local.json ! -path ./.agents/hooks.json | sed 's|^\./||' | sort)
  rm -rf "$sandbox" "$staged"
}

# Czy katalog (ścieżka względem $TARGET) po rozwiązaniu dowiązań i junctionów leży
# w $TARGET (#566). `pwd -P` rozwiązuje też junction w Git Bash. Brak katalogu = nie.
dir_in_target() {
  local real root
  real="$(cd -P "$TARGET/$1" 2>/dev/null && pwd -P)" || return 1
  root="$(cd -P "$TARGET" && pwd -P)"
  [[ "$real" == "$root" || "$real" == "$root"/* ]]
}

# Czy ścieżka (względem $TARGET) to plik komendy albo skilla odznaczonego w `commands:` (#866).
# O takich plikach decyduje treść (`prune_deselected_commands`), nie nazwa: to, co tam zostało,
# należy do użytkownika. Mapa ścieżek 1:1 z `_FILE_SURFACES` i `_DIR_SURFACES` w command_selection.py.
deselected_command_file() {
  local rel="$1" name
  [[ -n "$SELECTED_COMMANDS" || -n "$BLOCKED_DOMAIN_SKILLS" ]] || return 1
  case "$rel" in
    .opencode/plugins/kit-loop.js) ! command_selected goal loop; return ;;
    .claude/skills/kit-ai/skills/*/*) name="${rel#.claude/skills/kit-ai/skills/}" ;;
    .claude/skills/*/* | .codex/skills/*/* | .agents/skills/*/*) name="${rel#*/skills/}" ;;
    .claude/agents/*.md | .claude/commands/*.md | .agents/workflows/*.md | \
      .opencode/commands/kit-ai/*.md | .opencode/command/*.md | .codex/agents/*.toml)
      name="${rel##*/}"
      name="${name%.*}"
      ;;
    *) return 1 ;;
  esac
  name="${name%%/*}"
  [[ -f "$ALL_AGENTS/$name.md" || -d "$ALL_SKILLS/$name" \
    || -f "$KIT_ROOT/templates/opencode/commands/kit-ai/$name.md" ]] || return 1
  ! domain_skill_allowed "$name" || ! command_selected "$name"
}

# Usuń jeden plik kita (ścieżka względem $TARGET) i puste katalogi nad nim, aż do $TARGET.
# Cudzy plik w tym samym katalogu blokuje rmdir, więc katalog zostaje razem z nim.
# Katalog nadrzędny wskazujący poza workspace (dowiązanie, junction) — nic nie kasujemy.
# Plik pod nazwą komendy odznaczonej w `commands:` też zostaje (`deselected_command_file`).
kit_rm() {
  local rel="$1" dir
  [[ -e "$TARGET/$rel" || -L "$TARGET/$rel" ]] || return 0
  dir_in_target "$(dirname "$rel")" || return 0
  if deselected_command_file "$rel"; then return 0; fi
  if domain_skill_file_unverified "$rel"; then
    echo "  ! $rel zostaje: kolizja lub zmieniony plik (skill z domain_skills)"
    return 0
  fi
  rm -f "$TARGET/$rel"
  echo "  - $rel"
  dir="$(dirname "$rel")"
  while [[ "$dir" != "." ]] && rmdir "$TARGET/$dir" 2>/dev/null; do
    dir="$(dirname "$dir")"
  done
}

# Ścieżki, po których poznać, że klient w ogóle jest w repo. Bez nich nie ma czego
# sprzątać — i nie płacimy za render listy przy każdym bootstrapie.
client_present() {
  local rel
  case "$1" in
    claude) set -- .claude .mcp.json ;;
    codex) set -- .codex ;;
    antigravity) set -- .agents ;;
    opencode) set -- .opencode opencode.json ;;
  esac
  for rel in "$@"; do
    [[ -e "$TARGET/$rel" ]] && return 0
  done
  return 1
}

# Usuwa TYLKO pliki, które bootstrap sam kładzie dla danego klienta — po nazwie, nigdy
# całego katalogu. Własne agenty, komendy, hooki i skille użytkownika obok zostają.
# Plik użytkownika o nazwie identycznej z plikiem kita też zniknie (README), chyba że ta
# komenda jest odznaczona w `commands:` (`deselected_command_file`).
prune_legacy_claude_commands() {
  local name
  for name in "$ALL_AGENTS"/*.md; do
    kit_rm ".claude/commands/${name##*/}"
  done
  for name in "${LEGACY_COMMAND_NAMES[@]}"; do
    kit_rm ".claude/commands/${name}.md"
  done
  rmdir "$TARGET/.claude/commands" 2>/dev/null || true
}

# Komendy kita spod starej ścieżki OpenCode (#527): przed #527 agentów, skille i
# /kit-ai:headless renderowaliśmy do `.opencode/command/<nazwa>.md` (wywołanie `/<nazwa>`).
# Teraz to `.opencode/commands/kit-ai/<nazwa>.md` (`/kit-ai/<nazwa>`). Od #567 także
# `/goal` i `/loop` (`/kit-ai/goal`, `/kit-ai/loop`), więc ich płaskie pliki też znikają.
prune_legacy_opencode_commands() {
  local name
  for name in goal loop; do
    kit_rm ".opencode/command/${name}.md"
  done
  for name in "$ALL_AGENTS"/*.md; do
    kit_rm ".opencode/command/${name##*/}"
  done
  for name in "${LEGACY_COMMAND_NAMES[@]}"; do
    kit_rm ".opencode/command/${name}.md"
  done
  load_all_domain_skills
  if compgen -G "$SHARED_SKILLS/*/SKILL.md" >/dev/null; then
    local skill_name
    for name in "$SHARED_SKILLS"/*/; do
      skill_name="$(basename "$name")"
      [[ " $ALL_DOMAIN_SKILLS " == *" $skill_name "* ]] && continue
      kit_rm ".opencode/command/${skill_name}.md"
    done
  fi
  # Skill sprzed zmiany nazwy (`retro` → `kit-retro`, #422) znika tylko z markerem kita.
  if [[ -d "$TARGET/.opencode/command" ]]; then
    "$PYTHON_BIN" "$KIT_ROOT/scripts/install_shared_skills.py" prune-renamed opencode "$TARGET/.opencode/command" "$TARGET"
  fi
}

prune_client() {
  local id="$1" files rel name
  client_present "$id" || return 0
  local ref_dir="" ref_staged=""
  load_all_domain_skills
  files="$(kit_files "$id")"
  if [[ -n "$files" ]]; then
    ref_dir="$(mktemp -d)"
    ref_staged="$(mktemp -d)"
    render_full_client "$id" "$ref_dir" "$ref_staged" || true
    rm -rf "$ref_staged"
    if ! UNVERIFIED_DOMAIN_FILES="$(printf '%s\n' "$files" | PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection unverified-domain-files "$KIT_ROOT" "$TARGET" "$ref_dir")"; then
      rm -rf "$ref_dir"
      echo "Nie udało się zweryfikować plików skilli domenowych — przerywam." >&2
      exit 1
    fi
    UNVERIFIED_DOMAIN_FILES="${UNVERIFIED_DOMAIN_FILES//$'\r'/}"
    rm -rf "$ref_dir"
  else
    UNVERIFIED_DOMAIN_FILES=""
  fi
  while IFS= read -r rel; do
    [[ -n "$rel" ]] || continue
    kit_rm "$rel"
  done <<< "$files"
  UNVERIFIED_DOMAIN_FILES=""
  # Kitowe skille spod nazw sprzed zmiany (#422) — lista wyżej zna tylko nowe nazwy.
  # Mapa katalogów 1:1 z wywołaniami copy_shared_skills.
  local skills_dir=""
  case "$id" in
    claude) skills_dir=".claude/skills" ;;
    codex) skills_dir=".codex/skills" ;;
    antigravity) skills_dir=".agents/skills" ;;
    opencode) skills_dir=".opencode/commands/kit-ai" ;;
  esac
  if [[ -d "$TARGET/$skills_dir" ]]; then
    "$PYTHON_BIN" "$KIT_ROOT/scripts/install_shared_skills.py" prune-renamed "$id" "$TARGET/$skills_dir" "$TARGET"
    rmdir "$TARGET/$skills_dir" 2>/dev/null && rmdir "$TARGET/$(dirname "$skills_dir")" 2>/dev/null || true
  fi
  # Pozostałości starszych wersji kita, których dzisiejsza instalacja już nie kładzie.
  case "$id" in
    claude)
      for name in gate-push.sh gate-destructive.sh gate-file-writes.mjs; do
        kit_rm ".$id/hooks/$name"
      done
      ;;
    codex)
      for name in "$ALL_AGENTS"/*.md backend-reviewer frontend-reviewer; do
        name="${name##*/}"
        kit_rm ".codex/agents/${name%.md}.toml"
      done
      prune_shared_skills "$TARGET/.codex/agents"
      rmdir "$TARGET/.codex" 2>/dev/null || true
      ;;
    antigravity)
      for name in "$ALL_AGENTS"/*.md; do
        kit_rm ".agents/workflows/${name##*/}"
      done
      # `.agents/hooks.json` należy do użytkownika — zdejmujemy tylko klucz kita
      # (`kit-guards`); plik z cudzymi hookami zostaje, pusty znika.
      if [[ -f "$TARGET/.agents/hooks.json" ]]; then
        "$PYTHON_BIN" "$KIT_ROOT/scripts/antigravity_hooks.py" prune "$TARGET/.agents/hooks.json"
      fi
      rmdir "$TARGET/.agents" 2>/dev/null || true
      ;;
  esac
  # Płaskie komendy kita sprzątamy też dla odznaczonego klienta (#533), jak dla Claude.
  if [[ "$id" == "claude" ]]; then
    prune_legacy_claude_commands
  fi
  if [[ "$id" == "opencode" ]]; then
    prune_legacy_opencode_commands
  fi
  if [[ "$id" == "claude" && -f "$TARGET/.claude/settings.json" ]]; then
    "$PYTHON_BIN" "$KIT_ROOT/scripts/claude_settings.py" prune "$TARGET/.claude/settings.json"
  fi
  if [[ "$id" == "claude" ]]; then
    "$PYTHON_BIN" "$KIT_ROOT/scripts/claude_settings.py" prune-local "$TARGET/.claude/settings.local.json"
    rmdir "$TARGET/.claude" 2>/dev/null || true
  fi
}

# Klienci wycofani z kita (#699): ich plików nie kasujemy, bo to katalogi użytkownika
# i nie wiemy, czy z nich korzysta. Znacznik = agent, którego kładł tylko kit.
warn_retired_clients() {
  local rel
  for rel in .cursor/agents/git-start.md .github/prompts/git-start.prompt.md \
    .kiro/agents/git-start.md .kilocode/workflows/git-start.md; do
    [[ -f "$TARGET/$rel" ]] || continue
    echo "  ! $(dirname "$rel")/ ma pliki kita wycofanego klienta — kit ich już nie odświeża ani nie usuwa; zbędne skasuj ręcznie" >&2
  done
}

prune_unselected_clients() {
  local id
  for id in claude codex antigravity opencode; do
    if ! client_enabled "$id"; then
      prune_client "$id"
    fi
  done
}

# Wypełnij szablon MCP (JSON/TOML): from, language, clients, opcjonalnie workspace.
# Tiery i codegen czyta serwer z `.ai/project.profile.yaml` w --workspace (ADR-0007),
# więc zmiana Stacka w profilu nie zmienia konfiguracji klienta.
fill_mcp() {
  local src="$1" dest="$2" workspace_repl="${3:-}"
  mkdir -p "$(dirname "$dest")"
  KIT_ROOT="$KIT_ROOT" FROM_SRC="$FROM_SRC" LANGUAGE="$LANGUAGE" \
  CLIENTS_ARG="$CLIENTS_ARG" \
  WORKSPACE_REPL="$workspace_repl" SRC="$src" DEST="$dest" "$PYTHON_BIN" - <<'PY'
import os
import sys
from pathlib import Path

src_dir = Path(os.environ["KIT_ROOT"]) / "src"
if src_dir.is_dir():
    sys.path.insert(0, str(src_dir))
from guides.bootstrap import sync_mcp_file

warning = sync_mcp_file(
    Path(os.environ["SRC"]),
    Path(os.environ["DEST"]),
    from_src=os.environ["FROM_SRC"],
    language=os.environ["LANGUAGE"],
    clients_arg=os.environ["CLIENTS_ARG"],
    workspace_repl=os.environ.get("WORKSPACE_REPL", ""),
)
if warning:
    print(warning)
PY
}

# Wstaw (albo odśwież) sekcję kita w .gitignore repo aplikacji.
#
# Bootstrap instaluje kilkadziesiąt plików konfiguracji AI, ale to repo konsumenta
# decyduje, co trafia do gita — a typowy .gitignore ma `.claude/` wpisane hurtem, więc
# hooki bezpieczeństwa i komendy zostają tylko na maszynie, gdzie odpalono bootstrap.
#
# Sekcja jest ograniczona markerami i podmieniana w całości, więc kolejne przebiegi
# nie duplikują wpisów, a reguły spoza markerów zostają nietknięte. Marker końcowy
# jest wymagany: bez niego nie wiemy, gdzie kończy się nasza sekcja, więc wtedy
# dopisujemy nową na końcu, zamiast zgadywać i skasować cudze reguły.
GITIGNORE_BEGIN="# >>> instruction-kit >>>"
GITIGNORE_END="# <<< instruction-kit <<<"

# Pliki, które bootstrap renderuje ze ścieżką TEJ maszyny: `fill_mcp` wstawia do konfigów
# MCP lokalny klon kita (`uv run --no-sync --project`, `--kit-root`) i absolutny `--workspace`,
# stamp zapisuje `kit_from`. Zacommitowane z jednej maszyny psują serwer MCP na każdej
# innej, więc idą do .gitignore (sekcja kita) i są sprawdzane w indeksie po instalacji.
# Ścieżki względem $TARGET, w składni .gitignore (wiodący `/` = tylko root repo).
# Konfigi klientów wycofanych (#699) zostają: kit już ich nie tworzy, ale stare kopie
# nadal mają ścieżki tej maszyny i nie mogą wypaść spod .gitignore.
MACHINE_FILES=(
  "/.mcp.json"
  "/.cursor/mcp.json"
  "/.vscode/mcp.json"
  "/.codex/config.toml"
  "/.kiro/settings/mcp.json"
  "/.kilocode/mcp.json"
  "/.agents/mcp_config.json"
  "/opencode.json"
  "/.ai/.kit-bootstrap.json"
  "/.ai/.kit-doctor.json"
)

sync_gitignore_section() {
  local target_file="$TARGET/.gitignore"
  local template="$KIT_ROOT/templates/gitignore-kit.txt"
  [[ -f "$template" ]] || return 0

  KIT_ROOT="$KIT_ROOT" BEGIN_MARK="$GITIGNORE_BEGIN" END_MARK="$GITIGNORE_END" \
  SHARED_SKILLS="$SHARED_SKILLS" SHARED_AGENTS="$SHARED_AGENTS" \
  MACHINE_FILES="$(printf '%s\n' "${MACHINE_FILES[@]#/}")" \
  TEMPLATE="$template" DEST="$target_file" "$PYTHON_BIN" - <<'PY'
import os
import sys
from pathlib import Path

src_dir = Path(os.environ["KIT_ROOT"]) / "src"
if src_dir.is_dir():
    sys.path.insert(0, str(src_dir))
from guides.bootstrap import sync_gitignore_file

action = sync_gitignore_file(
    dest=Path(os.environ["DEST"]),
    template_path=Path(os.environ["TEMPLATE"]),
    shared_skills_dir=os.environ["SHARED_SKILLS"],
    shared_agents_dir=os.environ["SHARED_AGENTS"],
    machine_files=os.environ["MACHINE_FILES"].splitlines(),
    begin=os.environ["BEGIN_MARK"],
    end=os.environ["END_MARK"],
)
if action:
    print(f"  + .gitignore ({action} sekcję instruction-kit)")
PY
}

# Wpis w .gitignore nie odśledza pliku, który już siedzi w indeksie — repo zbootstrapowane
# zanim konfigi MCP trafiły do MACHINE_FILES mają je zacommitowane. Podajemy gotową
# komendę, ale indeksu nie ruszamy: co wypada z repo, decyduje użytkownik, nie instalator.
warn_tracked_machine_files() {
  git -C "$TARGET" rev-parse --is-inside-work-tree >/dev/null 2>&1 || return 0
  local tracked
  tracked="$(git -C "$TARGET" ls-files -- "${MACHINE_FILES[@]#/}" 2>/dev/null | tr '\n' ' ')"
  tracked="${tracked% }"
  [[ -n "$tracked" ]] || return 0
  echo ""
  echo "UWAGA: pliki per maszyna są wciąż śledzone przez git (zacommitowane przed tą wersją kita)."
  echo "Na innych maszynach psują serwer MCP. Odśledź je (zostają na dysku) i zacommituj:"
  echo "  git -C \"$TARGET\" rm --cached $tracked"
}

# Tiery z Profilu: `backend` gdy Tier backend wybrany, `client` gdy web lub mobile.
# Bez PyYAML (bootstrap leci na systemowym Pythonie) — Profil ma płaskie klucze Tierów.
# Legacy `stacks:` liczy się do Tierów tak jak w resolverze (`_filled_tiers`).
profile_tiers() {
  KIT_ROOT="$KIT_ROOT" "$PYTHON_BIN" - "$TARGET/.ai/project.profile.yaml" <<'PY'
import os
import sys
from pathlib import Path

src_dir = Path(os.environ["KIT_ROOT"]) / "src"
if src_dir.is_dir():
    sys.path.insert(0, str(src_dir))
from guides.bootstrap import detect_profile_tiers

path = Path(sys.argv[1])
profile_text = path.read_text(encoding="utf-8") if path.is_file() else ""
print(" ".join(detect_profile_tiers(profile_text)))
PY
}

# Agenci z `tier:` we frontmatterze trafiają do klienta tylko przy wybranym Tierze
# (`backend` / `client` = web lub mobile). Bloki `<!-- clients: a,b -->…<!-- /clients -->`
# zostają (bez znaczników) tylko, gdy któryś z wymienionych klientów jest w `--clients`
# projektu (#189). Staging w katalogu tymczasowym, bez linii `tier:` — wszystkie
# instalatory niżej czytają już przefiltrowany zestaw. Na stdout: nazwy pominiętych
# agentów (do sprzątnięcia z poprzedniego Bootstrapu).
stage_shared_agents() {
  local dest="$1"
  KIT_ROOT="$KIT_ROOT" SRC="$SHARED_AGENTS" DEST="$dest" TIERS="$PROFILE_TIERS" HEADLESS="$HEADLESS" \
    SELECTED="$SELECTED_COMMANDS" CLIENTS="${CLIENTS_LIST[*]-}" "$PYTHON_BIN" - <<'PY'
import os
import sys
from pathlib import Path

src_dir = Path(os.environ["KIT_ROOT"]) / "src"
if src_dir.is_dir():
    sys.path.insert(0, str(src_dir))
from guides.bootstrap import stage_shared_agents

try:
    skipped = stage_shared_agents(
        src_dir=Path(os.environ["SRC"]),
        dest_dir=Path(os.environ["DEST"]),
        tiers=set(os.environ["TIERS"].split()),
        clients=set(os.environ["CLIENTS"].split()),
        headless_enabled=os.environ["HEADLESS"] == "1",
        preserve_client_blocks=True,
        selected=set(os.environ["SELECTED"].split()) or None,
    )
except ValueError as exc:
    raise SystemExit(str(exc)) from exc
for name in skipped:
    print(name)
PY
}

# Dokument przekazania sesji designu (#189) — plik kita jak agenci: nadpisywany przy
# każdym bootstrapie, tylko z `claude` w `--clients` i Tierem web/mobile. Bez Tieru
# znika; bez `claude` znika razem z resztą plików claude (nie przy --keep-unselected-clients).
DESIGN_HANDOFF=docs/agents/design-handoff.md
install_design_handoff() {
  if [[ " ${CLIENTS_LIST[*]-} " == *" claude "* ]]; then
    if [[ " $PROFILE_TIERS " == *" client "* ]]; then
      mkdir -p "$TARGET/docs/agents"
      # Cel claude (#658): plik tylko dla Claude, komendy z prefiksem /kit-ai:, nie neutralne /.
      copy_prefixed claude "$KIT_ROOT/templates/shared/docs/design-handoff.md" "$TARGET/$DESIGN_HANDOFF"
      echo "  + $DESIGN_HANDOFF (sesja designu: Claude Code)"
    else
      kit_rm "$DESIGN_HANDOFF"
    fi
  elif [[ "$PRUNE_CLIENTS" -eq 1 ]]; then
    kit_rm "$DESIGN_HANDOFF"
  fi
}

# /kit-ai:headless (#169): wrapper wspólny dla hostów + `@KIT_HOST@` w pliku agenta każdego
# klienta, żeby wrapper wiedział, kto woła (wykonawca != host). Wykonawcy = klienci
# z trybem headless i guardami kita — ta sama lista co EXECUTORS w headless.mjs.
HEADLESS_EXECUTORS="claude opencode antigravity"

headless_enabled() {
  local c n=0
  for c in ${CLIENTS_LIST[@]+"${CLIENTS_LIST[@]}"}; do
    [[ " $HEADLESS_EXECUTORS " == *" $c "* ]] && n=$((n + 1))
  done
  [[ "$n" -ge 2 && "$SKIP_AGENTS" -eq 0 ]] && command_selected headless
}


install_worktree() {
  mkdir -p "$TARGET/.ai"
  copy_prefixed shared "$KIT_ROOT/templates/shared/worktree/worktree.mjs" "$TARGET/.ai/worktree.mjs"
  chmod +x "$TARGET/.ai/worktree.mjs" 2>/dev/null || true
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_worktree.py" \
    "$TARGET" "$TARGET/.ai/project.profile.yaml" || echo "  ! worktree.json nie wyrenderowany" >&2
}

install_integrations() {
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_integrations.py" \
    "$TARGET" "$TARGET/.ai/project.profile.yaml" "$KIT_ROOT" || echo "  ! błąd renderowania integracji" >&2
}

# Host w kartach headless jednego klienta: `@KIT_HOST@` → klient (względem $TARGET).
set_headless_host() {
  local c="$1" rel
  case "$c" in
    claude) set -- .claude/agents/headless.md .claude/skills/kit-ai/skills/headless/SKILL.md ;;
    codex) set -- .codex/skills/headless/SKILL.md ;;
    antigravity) set -- .agents/skills/headless/SKILL.md ;;
    opencode) set -- .opencode/commands/kit-ai/headless.md ;;
  esac
  for rel in "$@"; do
    [[ -f "$TARGET/$rel" ]] || continue
    # Bez `sed -i` — GNU i BSD różnią się składnią.
    sed "s/@KIT_HOST@/$c/g" "$TARGET/$rel" > "$TARGET/$rel.tmp" && mv "$TARGET/$rel.tmp" "$TARGET/$rel"
  done
}

install_headless() {
  local c
  # Pusta lista (sami wycofani klienci) nie wyłącza headless zainstalowanego wcześniej.
  [[ "${#CLIENTS_LIST[@]}" -gt 0 ]] || return 0
  if [[ "$HEADLESS" != "1" ]]; then
    kit_rm .ai/headless.mjs
    return 0
  fi
  copy_prefixed shared "$KIT_ROOT/templates/shared/headless/headless.mjs" "$TARGET/.ai/headless.mjs"
  for c in ${CLIENTS_LIST[@]+"${CLIENTS_LIST[@]}"}; do
    set_headless_host "$c"
  done
  echo "  + .ai/headless.mjs (/kit-ai:headless — wykonawcy: $HEADLESS_EXECUTORS)"
}

# Materiały referencyjne procedury /kit-ai:issue-run (wszyscy klienci, #701, #755).
# Stara nazwa .ai/night-run-reference.md jest sprzątana przy reloadzie.
install_night_run_reference() {
  kit_rm .ai/night-run-reference.md
  if [[ "$SKIP_AGENTS" -ne 0 ]] || ! command_selected issue-run issue-run-ticket wave-run; then
    kit_rm .ai/issue-run-reference.md
    kit_rm .ai/issue-run-cloud.md
    return 0
  fi
  copy_prefixed shared "$KIT_ROOT/templates/shared/issue-run/reference.md" "$TARGET/.ai/issue-run-reference.md"
  local ref_client="non-claude"
  if client_enabled claude; then
    ref_client="claude"
  fi
  local ref_win="$TARGET/.ai/issue-run-reference.md"
  if command -v cygpath >/dev/null 2>&1; then
    ref_win="$(cygpath -m "$ref_win")"
  fi
  (cd "$KIT_ROOT/scripts" && "$PYTHON_BIN" -c '
import sys
from pathlib import Path
from command_prefix import filter_client_blocks
p = Path(sys.argv[1])
p.write_text(filter_client_blocks(p.read_text(encoding="utf-8"), sys.argv[2]), encoding="utf-8", newline="\n")
' "$ref_win" "$ref_client")
  echo "  + .ai/issue-run-reference.md (referencje /kit-ai:issue-run)"
  copy_prefixed shared "$KIT_ROOT/templates/shared/issue-run/cloud.md" "$TARGET/.ai/issue-run-cloud.md"
  echo "  + .ai/issue-run-cloud.md (ścieżka REST chmury Claude)"
}

# Watchdog bash nocy (#249) zastąpił `kit-ai run tick` (#753): reload sprząta stary plik.
install_night_run_watchdog() {
  kit_rm .ai/night-run-watchdog.sh
}

# Karta transportu T3 Code dla /kit-ai:issue-run (#474, #755) — instalowana jako .ai/issue-run-t3.md
# (stara nazwa .ai/night-run-t3.md sprzątana przy reloadzie)
# tylko gdy Profil ma `t3code` w `integrations:` (#514). Obok niej karta komend designu
# .ai/design-t3.md (#624), na tym samym warunku. Bez agentów (--skip-agents) albo bez
# `t3code` obie karty są usuwane przy reloadzie. Profil nieczytelny, niejednoznaczny lub bez PyYAML: stan karty bez zmian.
install_night_run_t3() {
  local rc=0
  kit_rm .ai/night-run-t3.md
  if [[ "$SKIP_AGENTS" -ne 0 ]]; then
    kit_rm .ai/issue-run-t3.md
    kit_rm .ai/design-t3.md
    return 0
  fi
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_integrations.py" \
    --has t3code "$TARGET" "$TARGET/.ai/project.profile.yaml" "$KIT_ROOT" || rc=$?
  case "$rc" in
    0) ;;
    3) kit_rm .ai/issue-run-t3.md; kit_rm .ai/design-t3.md; return 0 ;;
    2) return 0 ;;  # Profil nieczytelny, niejednoznaczny lub bez PyYAML: karta bez zmian (ostrzeżenie wypisał Python)
    *) echo "  ! nie ustalono t3code (kod $rc) — karta T3 bez zmian" >&2; return 0 ;;
  esac
  if command_selected issue-run issue-run-ticket wave-run; then
    copy_prefixed shared "$KIT_ROOT/templates/shared/issue-run/t3.md" "$TARGET/.ai/issue-run-t3.md"
    echo "  + .ai/issue-run-t3.md (karta transportu T3 /kit-ai:issue-run)"
  else
    kit_rm .ai/issue-run-t3.md
  fi
  if command_selected design-link design-audit design-spec design-files; then
    # Cel claude (#658): karta komend designu tylko dla Claude.
    copy_prefixed claude "$KIT_ROOT/templates/shared/design/t3.md" "$TARGET/.ai/design-t3.md"
    echo "  + .ai/design-t3.md (karta transportu T3 komend designu)"
  else
    kit_rm .ai/design-t3.md
  fi
}

# Karty integracji review (.ai/integration-<nazwa>.md): instalowane tylko dla integracji z `integrations:`
# w Profilu, żeby procedury nie niosły treści wyłączonych integracji. Brak integracji albo --skip-agents →
# karta usuwana przy reloadzie. Profil nieczytelny: stan karty bez zmian.
install_integration_cards() {
  local name rc
  local -a names=(coderabbit)  # kolejne integracje z kartą dopisujesz tutaj
  for name in "${names[@]}"; do
    if [[ "$SKIP_AGENTS" -ne 0 ]]; then
      kit_rm ".ai/integration-$name.md"
      continue
    fi
    rc=0
    PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_integrations.py" \
      --has "$name" "$TARGET" "$TARGET/.ai/project.profile.yaml" "$KIT_ROOT" || rc=$?
    case "$rc" in
      0)
        copy_prefixed shared "$KIT_ROOT/templates/shared/integrations/$name.md" "$TARGET/.ai/integration-$name.md"
        echo "  + .ai/integration-$name.md (karta integracji)"
        ;;
      3) kit_rm ".ai/integration-$name.md" ;;
      2) ;;
      *) echo "  ! nie ustalono $name (kod $rc) — karta integracji bez zmian" >&2 ;;
    esac
  done
}

# Usuwa katalog skilla kita, gdy zawiera samo SKILL.md. Drugi argument 1 = agent wyłączony Tierem:
# przy dodatkowych plikach usuwa tylko SKILL.md (komenda znika z pluginu), zasoby zostają z komunikatem.
prune_kit_skill_dir() {
  local dir="$1" drop_skill_md="${2:-0}"
  [[ -d "$dir" ]] || return 0
  # Dowiązanie to cudzy skill; find go nie przejdzie, a rm -rf skasowałby sam link.
  if [[ -L "$dir" ]]; then
    echo "  ! $dir zostaje: dowiązanie"
    return 0
  fi
  if [[ -z "$(find "$dir" -mindepth 1 ! -name SKILL.md)" ]]; then
    rm -rf "$dir"
    echo "  - $dir (usunięto)"
  elif [[ "$drop_skill_md" == 1 && -f "$dir/SKILL.md" ]]; then
    rm -f "$dir/SKILL.md"
    echo "  - $dir/SKILL.md (usunięto, zasoby zostają)"
  else
    echo "  ! $dir zostaje: ma pliki spoza SKILL.md"
  fi
}

# Pliki agentów pominiętych przez Tier — po nazwie, we wszystkich formatach klientów
# (mapa 1:1 z copy_shared_agents / render_agent_commands / install_codex_agents).
# Tier zmieniony na `none` = agenci znikają przy reload. RETIRED_AGENTS: agenci wycofani z szablonów
# (#755: night-run-ticket → issue-run-ticket) — ich stare kopie też znikają.
RETIRED_AGENTS="night-run-ticket"
prune_tier_agents() {
  local name
  for name in $SKIPPED_AGENTS $RETIRED_AGENTS; do
    rm -f "$TARGET/.claude/agents/$name.md" \
      "$TARGET/.agents/workflows/$name.md" "$TARGET/.opencode/commands/kit-ai/$name.md"
    prune_kit_skill_dir "$TARGET/.claude/skills/kit-ai/skills/$name" 1
    rm -rf "${TARGET:?}/.codex/skills/$name" "${TARGET:?}/.agents/skills/$name"
  done
}

# Czy choć jedna z podanych komend jest wybrana w `commands:` (#866). Brak klucza = tak.
command_selected() {
  local name
  [[ -n "$SELECTED_COMMANDS" ]] || return 0
  for name in "$@"; do
    [[ " $SELECTED_COMMANDS " == *" $name "* ]] && return 0
  done
  return 1
}

# Czy plik `rel` został oznaczony przez `unverified-domain-files` jako niezweryfikowany stampem (#868).
domain_skill_file_unverified() {
  local rel="$1"
  [[ -n "$UNVERIFIED_DOMAIN_FILES" ]] || return 1
  [[ $'\n'"$UNVERIFIED_DOMAIN_FILES"$'\n' == *$'\n'"$rel"$'\n'* ]]
}

# Załaduj wszystkie nazwy z `domain_skills` do ochrony przy usuwaniu plików po nazwie (#868).
load_all_domain_skills() {
  [[ -z "$ALL_DOMAIN_SKILLS" ]] || return 0
  if ! ALL_DOMAIN_SKILLS="$(PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection domain-all "$KIT_ROOT")"; then
    echo "Nie udało się odczytać domain_skills z manifest.yaml — przerywam." >&2
    exit 1
  fi
  ALL_DOMAIN_SKILLS="${ALL_DOMAIN_SKILLS//$'\r'/}"
  ALL_DOMAIN_SKILLS="${ALL_DOMAIN_SKILLS//$'\n'/ }"
}

# Czy skill nie jest zablokowany warunkiem domeny (`domain_skills` w manifeście, #868).
domain_skill_allowed() {
  local name="$1"
  [[ -n "$BLOCKED_DOMAIN_SKILLS" ]] || return 0
  [[ " $BLOCKED_DOMAIN_SKILLS " != *" $name "* ]]
}

# Skille z `commands:` i domen do katalogu przejściowego — z niego czytają instalator i .gitignore.
stage_shared_skills() {
  local dest="$1" skill name
  for skill in "$ALL_SKILLS"/*/; do
    [[ -d "$skill" ]] || continue
    name="$(basename "$skill")"
    domain_skill_allowed "$name" && command_selected "$name" || continue
    cp -R "$skill" "$dest/"
  done
}

# Pliki komend odznaczonych w `commands:` (#866). Usuwamy tylko to, co kit sam zapisał: treść zgodną
# ze stampem albo z bieżącym renderem. Skill użytkownika pod tą samą nazwą zostaje.
# Wzorzec renderujemy z Profilu sprzed sync `agents:` ($1): po nim odznaczony agent traci swój tier,
# więc kopia z własnym modelem nie zgadzałaby się z wzorcem (świeży klon nie ma stampu).
prune_deselected_commands() {
  local profile_before="$1" reference id staged rc=0
  [[ -n "$SELECTED_COMMANDS" || -n "$BLOCKED_DOMAIN_SKILLS" ]] || return 0
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection has-deselected \
    "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml" "$TARGET" || return 0
  reference="$(mktemp -d)"
  mkdir -p "$reference/.ai"
  cp "$profile_before" "$reference/.ai/project.profile.yaml"
  for id in claude codex antigravity opencode; do
    client_present "$id" || continue
    staged="$(mktemp -d)"
    { render_full_client "$id" "$reference" "$staged" && ( TARGET="$reference"; set_headless_host "$id" ); } \
      || echo "  ! render wzorcowy klienta $id nieudany — kopie kita rozpoznaję tylko po stampie"
    rm -rf "$staged"
  done
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection prune \
    "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml" "$TARGET" "$reference" || rc=$?
  rm -rf "$reference"
  return "$rc"
}

# Sekcje `<!-- tier:X -->…<!-- /tier:X -->` w BUGBOT.md zostają tylko dla wybranych Tierów.
# Reszta pliku odświeża się z szablonu przy każdym reloadzie, ale blok
# `<!-- project:rules -->…<!-- /project:rules -->` przechodzi bez zmian (reguły projektu).
# Plik dostosowany przed wprowadzeniem bloku jest migrowany po historii szablonu (#240);
# gdy migracja jest niepewna, plik zostaje, a reload wypisuje jedną linię z trybem naprawy (#266).
# Na stdout: komunikat migracji albo ostrzeżenie (ścieżka „utworzono” należy do bash).
copy_bugbot_md() {
  local src="$KIT_ROOT/templates/BUGBOT.md" script="$KIT_ROOT/scripts/bugbot_md.py"
  SRC="$src" \
    DEST="$1" \
    LABEL="BUGBOT.md" \
    TIERS="$PROFILE_TIERS" \
    KIT_ROOT="$KIT_ROOT" \
    PROFILE="$TARGET/.ai/project.profile.yaml" \
    OVERLAY="$TARGET/.ai/project.md" \
    CHECK_ONLY="${CHECK_ONLY:-}" \
    "$PYTHON_BIN" "$script"
}

# Exit 0, gdy plik to nietknięty render BUGBOT.md kita — wtedy wolno go usunąć.
bugbot_pristine() {
  CHECK_ONLY=1 copy_bugbot_md "$1" >/dev/null
}

# `model:` i `effort:` z `targets.claude.<tier>` Profilu dla agentów kita (#168, ADR-0018).
# Bez wpisu pliki zostają jak z template — agent dziedziczy model sesji.
apply_model_tiers() {
  [[ "$SKIP_AGENTS" -eq 0 ]] || return 0
  "$PYTHON_BIN" "$KIT_ROOT/scripts/model_tiers.py" apply "$1" "$TARGET/.ai/project.profile.yaml" "$2"
}

copy_shared_agents() {
  local dest_dir="$1" target="$2"
  if [[ "$SKIP_AGENTS" -ne 0 ]]; then
    return 0
  fi
  if [[ ! -d "$SHARED_AGENTS" ]]; then
    echo "Brak $SHARED_AGENTS — nie skopiowano agentów" >&2
    exit 1
  fi
  mkdir -p "$dest_dir"
  local src
  local pairs=() dests=()
  # Agenty tylko dla tego klienta (`clients:` we frontmatter) leżą w `<klient>/` (#659).
  for src in "$SHARED_AGENTS/"*.md "$SHARED_AGENTS/$target/"*.md; do
    [[ -f "$src" ]] || continue
    dests+=("$dest_dir/${src##*/}")
    pairs+=("$src" "$dest_dir/${src##*/}")
  done
  # Jedno wywołanie na klienta: start procesu w Git Bash jest drogi (#852).
  if [[ ${#dests[@]} -gt 0 ]]; then
    copy_prefixed "$target" "${pairs[@]}"
    # Kopie Claude: opis cytowany, bo " #" i ": " w nim ucinają albo psują YAML (#547).
    if [[ "$target" == claude ]]; then
      "$PYTHON_BIN" "$KIT_ROOT/scripts/quote_agent_description.py" "${dests[@]}"
    fi
  fi
  echo "  + $dest_dir (shared agents)"
}

# Skille ze wspólnego źródła. Trzy klienty mają natywny katalog skilli, pozostałe
# dostają je jako komendę `/nazwa` — mapę i degradację trzyma install_shared_skills.py,
# tutaj zostaje tylko decyzja "czy w ogóle" i dokąd.
copy_shared_skills() {
  local client="$1" dest_dir="$2"
  if [[ "$SKIP_AGENTS" -ne 0 ]]; then
    return 0
  fi
  # Puste źródło to poprawny stan (kit bez skilli) — inaczej niż przy agentach,
  # gdzie brak katalogu znaczy uszkodzony kit.
  if ! compgen -G "$SHARED_SKILLS/*/SKILL.md" >/dev/null; then
    return 0
  fi
  local extra_args=()
  [[ -n "$SKIPPED_DOMAIN_PATHS" ]] && extra_args=(--skip-log "$SKIPPED_DOMAIN_PATHS")
  "$PYTHON_BIN" "$KIT_ROOT/scripts/install_shared_skills.py" \
    "$client" "$SHARED_SKILLS" "$dest_dir" "$TARGET" ${extra_args[@]+"${extra_args[@]}"} 2>&1
  echo "  + $dest_dir (shared skills, $client)"
}

# Kitowe skille w katalogu, który dzielimy z użytkownikiem (.claude/skills,
# .agents/skills — tam lądują też skille instalowane spoza kita). Kasujemy więc
# po nazwach ze źródła, nigdy całego katalogu.
prune_shared_skills() {
  local dest_dir="$1" skill skill_name
  [[ -d "$dest_dir" ]] || return 0
  load_all_domain_skills
  for skill in "$SHARED_SKILLS"/*/; do
    [[ -d "$skill" ]] || continue
    skill_name="$(basename "$skill")"
    [[ " $ALL_DOMAIN_SKILLS " == *" $skill_name "* ]] && continue
    rm -rf "${dest_dir:?}/$skill_name"
  done
  rmdir "$dest_dir" 2>/dev/null || true
}

# AGENTS.md tym samym modelem co BUGBOT.md (#269): część kita z szablonu przy każdym
# reloadzie, treść projektu w bloku `<!-- project:agents -->`; plik sprzed bloku migrowany
# po historii `templates/AGENTS.md`, a niepewna migracja to jedna linia z trybem C.
# Blok `kit:brief` (#307) dostaje brief wyrenderowany z Profilu i overlayu — ten sam,
# który serwer MCP wkłada w swoje instructions. Sekcja `tier:design` (#749) wchodzi tylko
# przy `.ai/design.json`; ścieżkę przewodnika daje `paths.design-guide` Profilu.
install_agenty_md_once() {
  local existed=0 src="$KIT_ROOT/templates/AGENTS.md" script="$KIT_ROOT/scripts/bugbot_md.py"
  local sections=""
  [[ -f "$TARGET/.ai/design.json" ]] && sections="design"
  [[ -f "$TARGET/AGENTS.md" ]] && existed=1
  SRC="$src" \
    DEST="$TARGET/AGENTS.md" \
    LABEL="AGENTS.md" \
    BLOCK="agents" \
    TIERS="$sections" \
    PROFILE="$TARGET/.ai/project.profile.yaml" \
    OVERLAY="$TARGET/.ai/project.md" \
    CLIENTS="$CLIENTS_ARG" \
    KIT_ROOT="$KIT_ROOT" \
    BRIEF="${BRIEF_FILE:-}" \
    BRIEF_RULES="${BRIEF_RULES_FILE:-}" \
    "$PYTHON_BIN" "$script"
  if [[ "$existed" -eq 0 ]]; then
    echo "  + AGENTS.md"
  fi
}

# Exit 0, gdy AGENTS.md to nietknięty render szablonu kita (brief dowolny) — wolno go usunąć.
agents_pristine() {
  local src="$KIT_ROOT/templates/AGENTS.md" script="$KIT_ROOT/scripts/bugbot_md.py"
  SRC="$src" \
    DEST="$TARGET/AGENTS.md" \
    BLOCK="agents" \
    PROFILE="$TARGET/.ai/project.profile.yaml" \
    KIT_ROOT="$KIT_ROOT" \
    CHECK_ONLY=1 \
    "$PYTHON_BIN" "$script" >/dev/null
}

# Brief projektu (#307): jedno źródło z resolverem — czyta Profil i overlay, a wynik
# trafia do bloku `kit:brief` w AGENTS.md (Claude widzi go przez import `@AGENTS.md`
# w CLAUDE.md). Ścieżkę workspace'u podajemy przez KIT_WORKSPACE w dry-runie.
render_project_brief() {
  WORKSPACE="$WORKSPACE_PATH" LANGUAGE="$LANGUAGE" \
    "$PYTHON_BIN" "$KIT_ROOT/scripts/project_brief.py"
}

# Reguły briefu (#355, ADR-0010): renderowane z wariantu językowego Profilu.
render_brief_rules() {
  LANGUAGE="$LANGUAGE" KIT_ROOT="$KIT_ROOT" "$PYTHON_BIN" -c '
import os, sys
from pathlib import Path
kit_root = Path(os.environ["KIT_ROOT"])
sys.path.insert(0, str(kit_root / "src"))
from guides.brief_rules import get_brief_rules
lang = os.environ.get("LANGUAGE", "pl")
sys.stdout.write(get_brief_rules(lang).strip() + "\n")
'
}


# Kontrakt skilli Matta (#241): brakujące `docs/agents/*` z ziaren setupu Matta,
# blok `## Agent skills` w AGENTS.md i `CODING_STANDARDS.md` (indeks źródeł standardów).
# Wołane po AGENTS.md/BUGBOT.md/overlay, bo indeks wymienia tylko istniejące pliki.
# Brak `skills-lock.json` z `mattpocock/skills` albo ziaren = krok pomijany bez błędu.
install_matt_contract() {
  "$PYTHON_BIN" "$KIT_ROOT/scripts/matt_contract.py" "$TARGET" "$KIT_ROOT"
}

# BUGBOT.md w root — niezależnie od --clients, bo /kit-ai:review-bugbot (manualny odpowiednik)
# ma działać dla wszystkich klientów.
install_bugbot_md_once() {
  local existed=0
  [[ -f "$TARGET/BUGBOT.md" ]] && existed=1
  copy_bugbot_md "$TARGET/BUGBOT.md"
  if [[ "$existed" -eq 0 ]]; then
    echo "  + BUGBOT.md (root — dla /kit-ai:review-bugbot wszystkich klientów)"
  fi
}

# Guardraile maja jedno zrodlo (templates/shared/guards) i trafiaja do katalogu
# hooków wybranego klienta. Kontrakt tlumaczy invoke-hook.js, wiec pliki sa te same.
install_guards() {
  local dest="$1"
  local target_client="${2:-shared}"
  mkdir -p "$dest"
  # Guards v1 (gate-*) kasowane po nazwie — reinstalacja na Workspace sprzed v2
  # ma zostawic wylacznie nowy zestaw.
  rm -f "$dest/gate-destructive.sh" "$dest/gate-push.sh" "$dest/gate-file-writes.mjs"
  copy_prefixed "$target_client" "$SHARED_GUARDS/git-guard.mjs" "$dest/git-guard.mjs"
  copy_prefixed "$target_client" "$SHARED_GUARDS/sensitive-files-guard.mjs" "$dest/sensitive-files-guard.mjs"
  copy_prefixed "$target_client" "$SHARED_GUARDS/server-guard.mjs" "$dest/server-guard.mjs"
  # Wspólna detekcja hosta importowana przez server-guard i language-reminder (ADR-0011).
  copy_prefixed "$target_client" "$SHARED_GUARDS/host-profile.mjs" "$dest/host-profile.mjs"
  copy_prefixed "$target_client" "$SHARED_GUARDS/invoke-hook.js" "$dest/invoke-hook.js"
  # Lista deny kita + rozwinięte wrappery (Taskfile / package.json / turbo) + sekcja
  # `server:` z Profilu → server-guard.json obok guarda. Guard bez reloadu działa
  # na starej liście wrapperów. Render nigdy nie wywala bootstrapu (ADR-0004).
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_server_guard.py" \
    "$WORKSPACE_PATH" "$dest" "$TARGET/.ai/project.profile.yaml" || echo "  ! server-guard.json nie wyrenderowany — guard działa na wbudowanej liście kita" >&2
}

install_claude() {
  fill_mcp "$KIT_ROOT/templates/claude/mcp.json" "$TARGET/.mcp.json"
  echo "  + .mcp.json (Claude Code)"

  install_guards "$TARGET/.claude/hooks" claude
  # Tylko Claude Code.
  copy_prefixed claude "$SHARED_GUARDS/bash-guard.mjs" "$TARGET/.claude/hooks/bash-guard.mjs"
  copy_prefixed claude "$SHARED_GUARDS/linters-guard.mjs" "$TARGET/.claude/hooks/linters-guard.mjs"
  copy_prefixed claude "$SHARED_GUARDS/rtk-check.mjs" "$TARGET/.claude/hooks/rtk-check.mjs"
  # Przypomnienie o otwartej partii doctora (#269) — SessionStart, też Codex.
  copy_prefixed claude "$SHARED_GUARDS/kit-doctor-reminder.mjs" "$TARGET/.claude/hooks/kit-doctor-reminder.mjs"
  # Skaner sesji po jej zakończeniu (#371): SessionEnd, tylko Claude Code.
  copy_prefixed claude "$SHARED_GUARDS/retro-session-end.mjs" "$TARGET/.claude/hooks/retro-session-end.mjs"
  # Blokada narzędzi zdalnej sesji dla subagentów (#403): przestrzeń istnieje tylko w Claude Code.
  copy_prefixed claude "$SHARED_GUARDS/subagent-remote-guard.mjs" "$TARGET/.claude/hooks/subagent-remote-guard.mjs"
  # Odczyt dużego pliku bez zakresu (#785): Read istnieje jako osobne narzędzie tylko tu.
  copy_prefixed claude "$SHARED_GUARDS/read-range-guard.mjs" "$TARGET/.claude/hooks/read-range-guard.mjs"
  # Przypomnienie języka (#248, #356): hook UserPromptSubmit dla każdego języka (ADR 0010).
  cp "$KIT_ROOT/templates/claude/language-reminder.mjs" "$TARGET/.claude/hooks/language-reminder.mjs"
  SETTINGS_TEMPLATE="$(mktemp)"
  "$PYTHON_BIN" -c 'import json,sys
t = json.load(open(sys.argv[1], encoding="utf-8"))
t["hooks"]["UserPromptSubmit"] = json.load(open(sys.argv[2], encoding="utf-8"))["hooks"]["UserPromptSubmit"]
print(json.dumps(t))' "$KIT_ROOT/templates/claude/settings.json" "$KIT_ROOT/templates/claude/settings.language.json" > "$SETTINGS_TEMPLATE"
  # settings.json nalezy do uzytkownika — scalamy tylko wpisy kita.
  "$PYTHON_BIN" "$KIT_ROOT/scripts/claude_settings.py" install     "$TARGET/.claude/settings.json" "$SETTINGS_TEMPLATE"
  rm -f "$SETTINGS_TEMPLATE"
  # Matcher ponytaila poza gitem: lista agentów zależy od wersji kita (#316).
  "$PYTHON_BIN" "$KIT_ROOT/scripts/claude_settings.py" sync-local  "$TARGET/.claude/settings.local.json"
  # Chudy zestaw MCP nocy w T3 (#783): `kit-ai run start` dopisuje go do settings.local.json, `finished` zdejmuje.
  cp "$KIT_ROOT/templates/claude/issue-run-settings.json" "$TARGET/.claude/issue-run-settings.json"
  # Claude Code czyta CLAUDE.md, nie AGENTS.md: import, żeby reguła języka była w kontekście.
  if [[ ! -f "$TARGET/CLAUDE.md" ]]; then
    printf '@AGENTS.md\n' > "$TARGET/CLAUDE.md"
    echo "  + CLAUDE.md (import @AGENTS.md)"
  fi
  echo "  + .claude/hooks/ + wpisy hookow kita w .claude/settings.json"

  copy_shared_agents "$TARGET/.claude/agents" claude
  apply_model_tiers claude "$TARGET/.claude/agents"
  if [[ "$SKIP_AGENTS" -eq 0 ]]; then
    # Komendy od #526 to plugin skills-dir: `.claude/skills/kit-ai/` + `/kit-ai:<nazwa>`.
    # Stare płaskie `.claude/commands/*.md` z poprzednich wersji kita znikają przy reloadzie.
    prune_legacy_claude_commands
    render_agent_commands claude "$TARGET/.claude/skills/kit-ai"
    apply_model_tiers claude "$TARGET/.claude/skills/kit-ai"
  fi
  copy_shared_skills claude "$TARGET/.claude/skills"
}

# Agenci z templates/shared/agents/*.md → skille Codexa w .codex/skills/<nazwa>/.
# Codex nie ma formatu TOML-agentów od wycofania custom prompts; natywny format
# to katalog skilla z SKILL.md. Curated TOML-e z templates/codex/agents/ są
# przestarzałe — źródłem prawdy pozostaje templates/shared/agents/.
install_codex_agents() {
  "$PYTHON_BIN" "$KIT_ROOT/scripts/install_agent_skills.py" "$SHARED_AGENTS" "$TARGET/.codex/skills" codex
  echo "  + .codex/skills/ (agenty jako natywne skille Codexa)"
}

install_codex() {
  fill_mcp "$KIT_ROOT/templates/codex/config.toml" "$TARGET/.codex/config.toml" "$WORKSPACE_PATH"
  echo "  + .codex/config.toml"
  # Guardy kita (git-guard, sensitive-files-guard, server-guard) przed każdym
  # narzędziem Codexa — PreToolUse woła invoke-hook.js --to codex, deny działa
  # tak samo jak w Claude Code.
  install_guards "$TARGET/.codex/hooks" codex
  copy_prefixed codex "$SHARED_GUARDS/kit-doctor-reminder.mjs" "$TARGET/.codex/hooks/kit-doctor-reminder.mjs"
  cp "$KIT_ROOT/templates/codex/hooks.json" "$TARGET/.codex/hooks.json"
  echo "  + .codex/hooks/ + .codex/hooks.json (guardy kita PreToolUse, przypomnienie doctora SessionStart)"
  if [[ "$SKIP_AGENTS" -eq 0 ]]; then
    # Codex czyta skille natywnie (.agents/skills i .codex/skills) — agenci i
    # skille z kita lądują jako katalogi SKILL.md, nie jako TOML-prompts
    # (custom prompts zostały wycofane w Codex CLI).
    install_codex_agents
    copy_shared_skills codex "$TARGET/.codex/skills"
  fi
}

render_agent_commands() {
  local fmt="$1" dest_dir="$2"
  if [[ "$SKIP_AGENTS" -ne 0 ]]; then
    return 0
  fi
  if [[ ! -d "$SHARED_AGENTS" ]]; then
    echo "Brak $SHARED_AGENTS — nie wyrenderowano komend ($fmt)" >&2
    exit 1
  fi
  if [[ "$fmt" == "claude" && -d "$dest_dir/skills" ]]; then
    local orphan_dir orphan_name
    for orphan_dir in "$dest_dir/skills"/*; do
      [[ -d "$orphan_dir" ]] || continue
      orphan_name="${orphan_dir##*/}"
      if [[ ! -f "$ALL_AGENTS/$orphan_name.md" ]]; then
        prune_kit_skill_dir "$orphan_dir"
      fi
    done
  fi
  "$PYTHON_BIN" "$KIT_ROOT/scripts/render_agent_commands.py" "$fmt" "$SHARED_AGENTS" "$dest_dir"
  # Agenty tylko dla tego klienta (`clients:` we frontmatter) z podkatalogu `<klient>/` (#659).
  if [[ -d "$SHARED_AGENTS/$fmt" ]]; then
    "$PYTHON_BIN" "$KIT_ROOT/scripts/render_agent_commands.py" "$fmt" "$SHARED_AGENTS/$fmt" "$dest_dir"
  fi
  echo "  + $dest_dir ($fmt slash commands)"
}

install_antigravity() {
  mkdir -p "$TARGET/.agents"
  fill_mcp "$KIT_ROOT/templates/antigravity/mcp_config.json" "$TARGET/.agents/mcp_config.json"
  echo "  + .agents/mcp_config.json"
  # Guardy kita przed każdym narzędziem Antigravity: workspace'owy `.agents/hooks.json`
  # (nazwany hook `kit-guards`, PreToolUse) woła invoke-hook.js --to antigravity.
  # Plik dzielimy z użytkownikiem — scalamy wyłącznie klucz kita (`kit-guards`).
  install_guards "$TARGET/.agents/hooks" antigravity
  "$PYTHON_BIN" "$KIT_ROOT/scripts/antigravity_hooks.py" install \
    "$TARGET/.agents/hooks.json" "$KIT_ROOT/templates/antigravity/hooks.json"
  echo "  + .agents/hooks/ + .agents/hooks.json (guardy kita, PreToolUse)"
  if [[ "$SKIP_AGENTS" -eq 0 ]]; then
    # agy (Antigravity CLI) nie zna workflow — tylko skille .agents/skills/<nazwa>/SKILL.md.
    "$PYTHON_BIN" "$KIT_ROOT/scripts/install_agent_skills.py" "$SHARED_AGENTS" "$TARGET/.agents/skills" antigravity
    echo "  + .agents/skills/ (agenty jako skille Antigravity)"
    # Workflow ze starszych wersji kita — po nazwie, cudze zostają.
    for name in "$ALL_AGENTS"/*.md; do
      kit_rm ".agents/workflows/${name##*/}"
    done
  fi
  copy_shared_skills antigravity "$TARGET/.agents/skills"
}

# `model` z globalnego configu opencode, gdy projektowy `opencode.json` go nie ma (#167).
# Katalog jak w opencode: `$XDG_CONFIG_HOME` albo `<home>/.config` (home z Pythona — na
# Windows USERPROFILE, nie `$HOME` Git Basha); pliki `config.json`, `opencode.json`,
# `opencode.jsonc`, ostatni z `model` wygrywa. Własny `model` projektu wygrywa; brak
# configu, pola albo nieczytelny plik = brak pola, bez błędu.
inherit_opencode_model() {
  KIT_ROOT="$KIT_ROOT" DEST="$TARGET/opencode.json" "$PYTHON_BIN" - <<'PY'
import os
import sys
from pathlib import Path

src_dir = Path(os.environ["KIT_ROOT"]) / "src"
if src_dir.is_dir():
    sys.path.insert(0, str(src_dir))
from guides.bootstrap import inherit_opencode_model

inherited = inherit_opencode_model(Path(os.environ["DEST"]))
if inherited is not None:
    model, source = inherited
    print(f"  + opencode.json: model {model} (z {source})")
PY
}

install_opencode() {
  mkdir -p "$TARGET/.opencode"
  fill_mcp "$KIT_ROOT/templates/opencode/opencode.json" "$TARGET/opencode.json" "$WORKSPACE_PATH"
  echo "  + opencode.json"
  inherit_opencode_model
  if [[ "$SKIP_AGENTS" -eq 0 ]]; then
    # Komendy kitu od #527 to plugin commands-dir: `.opencode/commands/kit-ai/` +
    # `/kit-ai:<nazwa>`. Stare `.opencode/command/<nazwa>.md` z poprzednich wersji znikają.
    prune_legacy_opencode_commands
  fi
  render_agent_commands opencode "$TARGET/.opencode/commands/kit-ai"
  apply_model_tiers opencode "$TARGET/.opencode/commands/kit-ai"
  copy_shared_skills opencode "$TARGET/.opencode/commands/kit-ai"
  # /kit-ai/goal i /kit-ai/loop (#567) — pętlę prowadzi plugin kit-loop.js, który rozpoznaje te formy.
  mkdir -p "$TARGET/.opencode/commands/kit-ai" "$TARGET/.opencode/plugins"
  local loop_command
  for loop_command in "$KIT_ROOT/templates/opencode/commands/kit-ai/"*.md; do
    command_selected "$(basename "$loop_command" .md)" || continue
    cp "$loop_command" "$TARGET/.opencode/commands/kit-ai/"
  done
  if command_selected goal loop; then
    cp "$KIT_ROOT/templates/opencode/plugins/kit-loop.js" "$TARGET/.opencode/plugins/kit-loop.js"
    echo "  + .opencode/commands/kit-ai/ (komendy kitu, w tym goal i loop) + .opencode/plugins/kit-loop.js"
  else
    echo "  + .opencode/commands/kit-ai/ (komendy kitu z commands:)"
  fi
  # Guardy kita (git-guard, sensitive-files-guard) przed każdym narzędziem — plugin woła
  # adapter `invoke-hook.js --to opencode`, deny działa także przy `allow` w permission.
  install_guards "$TARGET/.opencode/hooks" opencode
  cp "$KIT_ROOT/templates/opencode/plugins/kit-guards.js" "$TARGET/.opencode/plugins/kit-guards.js"
  echo "  + .opencode/plugins/kit-guards.js + .opencode/hooks/ (guardy kita)"
}

install_plugins() {
  echo ""
  echo "== --with-plugins =="
  # Kreator `npx skills add` jest interaktywny — bez terminala zawiesiłby bootstrap.
  if command -v npx >/dev/null 2>&1 && [[ -t 0 ]]; then
    echo "  -> mattpocock/skills (npx skills@latest add mattpocock/skills)"
    (cd "$TARGET" && npx --yes skills@latest add mattpocock/skills) || \
      echo "  ! npx skills add nie powiodło się — doinstaluj ręcznie w $TARGET" >&2
    echo "  -> alibaba/open-code-review (npx skills@latest add alibaba/open-code-review; w kreatorze wybierz Global)"
    (cd "$TARGET" && npx --yes skills@latest add alibaba/open-code-review) || \
      echo "  ! npx skills add open-code-review nie powiodło się — doinstaluj ręcznie w $TARGET" >&2
  else
    echo "  ! brak npx w PATH albo terminala (kreator npx skills jest interaktywny) — doinstaluj ręcznie:" >&2
    echo "      cd $TARGET && npx skills@latest add mattpocock/skills" >&2
    echo "      cd $TARGET && npx skills@latest add alibaba/open-code-review" >&2
  fi
  cat <<'EOF'
  -> Superpowers (Claude Code plugin marketplace) — bez CLI, ręcznie w Claude Code:
       /plugin marketplace add obra/superpowers-marketplace
       /plugin install superpowers@superpowers-marketplace
  -> open-code-review: CLI `ocr` (domyślny review nocy /open-code-review-delegate, provider LLM tylko dla trybu natywnego /open-code-review), ręcznie:
       npm install -g @alibaba-group/open-code-review
       ocr config provider      # opcjonalnie, tylko dla trybu natywnego
       ocr llm test             # opcjonalnie, tylko dla trybu natywnego
  Wszystko powyżej to zewnętrzne narzędzia, nie ten kit — zob. dokumentację kita
  „Narzędzia zewnętrzne”.
EOF
}

# Sekcja kita w .gitignore — wycięta razem z pustą linią, którą dokłada sync.
# Plik, w którym poza sekcją nic nie było, znika.
strip_gitignore_section() {
  [[ -f "$TARGET/.gitignore" ]] || return 0
  BEGIN_MARK="$GITIGNORE_BEGIN" END_MARK="$GITIGNORE_END" DEST="$TARGET/.gitignore" \
    "$PYTHON_BIN" - <<'PY'
import os
from pathlib import Path

begin, end = os.environ["BEGIN_MARK"], os.environ["END_MARK"]
dest = Path(os.environ["DEST"])
text = dest.read_text(encoding="utf-8")
if begin in text and end in text:
    head, _, rest = text.partition(begin)
    _, _, tail = rest.partition(end)
    kept = (head.rstrip("\n") + "\n" if head.strip() else "") + tail.lstrip("\n")
    if kept.strip():
        dest.write_text(kept, encoding="utf-8", newline="\n")
        print("  - .gitignore (sekcja instruction-kit)")
    else:
        dest.unlink()
        print("  - .gitignore")
PY
}

# `--remove`: repo ma wyglądać jak przed kitem — poza plikami z treścią użytkownika.
# Kit nie robi kopii, więc niczego nie przywraca; usuwa tylko to, co sam położył.
remove_kit() {
  local id
  echo "Usuwanie instruction-kit → $TARGET"
  # Kontrakt Matta i indeks standardów — tylko gdy to nietknięty render kita (#241).
  # Przed porównaniem AGENTS.md z szablonem: zdejmujemy blok `## Agent skills`, żeby
  # plik utworzony przez kit znów był identyczny z szablonem. Przed prune_client,
  # żeby porównanie z renderem widziało repo (ziarna, źródła indeksu) jak przy reloadzie.
  "$PYTHON_BIN" "$KIT_ROOT/scripts/matt_contract.py" "$TARGET" "$KIT_ROOT" --remove
  for id in claude codex antigravity opencode; do
    prune_client "$id"
  done
  warn_retired_clients
  # Pliki tworzone raz: tylko gdy identyczne z szablonem — zmienione należą do użytkownika.
  # AGENTS.md niesie brief z Profilu (#307), więc nie `cmp`: nietknięty = render szablonu
  # z dowolną treścią bloku `kit:brief` (ta sama reguła co BUGBOT.md).
  if [[ -f "$TARGET/AGENTS.md" ]] && agents_pristine; then
    kit_rm AGENTS.md
  fi
  if bugbot_pristine "$TARGET/BUGBOT.md"; then
    kit_rm BUGBOT.md
  fi
  if [[ -f "$TARGET/.gitattributes" ]] \
     && cmp -s "$TARGET/.gitattributes" "$KIT_ROOT/templates/gitattributes.txt"; then
    kit_rm .gitattributes
  fi
  strip_gitignore_section
  kit_rm .ai/project.profile.yaml
  kit_rm .ai/.kit-bootstrap.json
  kit_rm .ai/.kit-doctor.json
  kit_rm .ai/headless.mjs
  kit_rm .ai/worktree.mjs
  kit_rm .ai/worktree.json
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_worktree.py" \
    --remove-hook "$TARGET" || true
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_integrations.py" \
    --remove "$TARGET" "$TARGET/.ai/project.profile.yaml" "$KIT_ROOT" || true
  kit_rm .ai/issue-run-reference.md
  kit_rm .ai/issue-run-cloud.md
  kit_rm .ai/night-run-watchdog.sh
  kit_rm .ai/night-run-t3.md
  kit_rm .ai/night-run-reference.md
  kit_rm .ai/issue-run-t3.md
  kit_rm .ai/design-t3.md
  kit_rm .ai/integration-coderabbit.md
  kit_rm "$DESIGN_HANDOFF"
  echo ""
  echo "Gotowe. Zostały: .ai/project.md, CONTEXT.md, docs/adr/ i pliki zmienione przez Ciebie."
}

if [[ "$REMOVE" -eq 1 ]]; then
  remove_kit
  exit 0
fi

echo "Bootstrap instruction-kit → $TARGET"
echo "  language=$LANGUAGE"
echo "  clients=$CLIENTS_ARG"
echo "  from=$FROM_SRC"

mkdir -p "$TARGET/.ai"
# Profil przed wszystkim innym — z niego biorą się Tiery (agenci, BUGBOT.md).
if [[ ! -f "$TARGET/.ai/project.profile.yaml" ]]; then
  TMP_PROFILE="$(mktemp)"
  trap 'rm -f "$TMP_PROFILE"' EXIT
  copy_prefixed shared "$KIT_ROOT/templates/project.profile.yaml" "$TMP_PROFILE"
  sed -e "s/^name: my-project$/name: $(basename "$TARGET")/" \
    -e "s/^language: .*/language: $LANGUAGE/" \
    -e "s/^clients: .*/clients: $CLIENTS_ARG/" \
    "$TMP_PROFILE" > "$TARGET/.ai/project.profile.yaml"
  rm -f "$TMP_PROFILE"
  trap - EXIT
  echo "  + .ai/project.profile.yaml (Tiery: backend/web/mobile = none — wybierz Stacki)"
fi

# `cloud_check` inny niż bool zatrzymuje reload, zanim cokolwiek zapisze (#872).
PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" "$KIT_ROOT/scripts/render_server_guard.py" \
  --check "$TARGET/.ai/project.profile.yaml"

# Nieznana nazwa w `commands:` albo niepełny zestaw issue-run też zatrzymuje reload przed zapisami (#866).
SELECTED_COMMANDS="$(PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection names \
  "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml")"
SELECTED_COMMANDS="${SELECTED_COMMANDS//$'\r'/}"
SELECTED_COMMANDS="${SELECTED_COMMANDS//$'\n'/ }"
BLOCKED_DOMAIN_SKILLS="$(PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection domain-blocked \
  "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml")"
BLOCKED_DOMAIN_SKILLS="${BLOCKED_DOMAIN_SKILLS//$'\r'/}"
BLOCKED_DOMAIN_SKILLS="${BLOCKED_DOMAIN_SKILLS//$'\n'/ }"

# Overlay przed migracją ścieżek i renderem briefu: oba go czytają, więc `install` daje
# od razu końcowy `AGENTS.md` (#918). Istniejącego pliku nie ruszamy.
if [[ "$WITH_OVERLAY" -eq 1 ]]; then
  if [[ ! -f "$TARGET/.ai/project.md" ]]; then
    copy_prefixed shared "$KIT_ROOT/templates/project.md" "$TARGET/.ai/project.md"
    if [[ -n "$SELECTED_COMMANDS" ]]; then
      PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection filter \
        "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml" "$TARGET/.ai/project.md" "$CLIENTS_ARG"
    fi
    echo "  + .ai/project.md"
  fi
fi

# Ścieżki projektu żyją w `paths:` Profilu (#777): stara sekcja `## Ścieżki` overlayu
# przechodzi tam raz, przed renderem `BUGBOT.md`. Niepoprawne `paths:` zatrzymuje reload.
PROFILE="$TARGET/.ai/project.profile.yaml" OVERLAY="$TARGET/.ai/project.md" \
  "$PYTHON_BIN" "$KIT_ROOT/scripts/migrate_paths.py"

PROFILE_BEFORE="$(mktemp)"
trap 'rm -f "$PROFILE_BEFORE"' EXIT
cp "$TARGET/.ai/project.profile.yaml" "$PROFILE_BEFORE"
SYNC_SELECTED=()
if [[ -n "$SELECTED_COMMANDS" ]]; then
  # Tier `none` albo brak klienta pomija wybraną komendę: pierwsza linia to nazwy, dalej ostrzeżenia.
  INSTALLED_COMMANDS="$(PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection installed \
    "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml" "$CLIENTS_ARG")"
  INSTALLED_COMMANDS="${INSTALLED_COMMANDS//$'\r'/}"
  if [[ "$INSTALLED_COMMANDS" == *$'\n'* ]]; then
    printf '%s\n' "${INSTALLED_COMMANDS#*$'\n'}"
    INSTALLED_COMMANDS="${INSTALLED_COMMANDS%%$'\n'*}"
  fi
  SYNC_SELECTED=("$INSTALLED_COMMANDS")
fi
if [[ "$SKIP_AGENTS" -eq 0 ]]; then
  # Blok `agents:` (model tiers, #168) — walidacja i dopisanie agentów kita przed renderem.
  "$PYTHON_BIN" "$KIT_ROOT/scripts/model_tiers.py" sync "$TARGET/.ai/project.profile.yaml" "$SHARED_AGENTS" \
    ${SYNC_SELECTED[@]+"${SYNC_SELECTED[@]}"}
fi
PROFILE_TIERS="$(profile_tiers)"
HEADLESS=0
if headless_enabled; then HEADLESS=1; fi
STAGED_AGENTS="$(mktemp -d)"
STAGED_SKILLS="$(mktemp -d)"
BRIEF_FILE="$(mktemp)"
BRIEF_RULES_FILE="$(mktemp)"
# Znacznik startu przebiegu: stamp bierze Kit Copy z plików przepisanych po jego założeniu (#613).
KIT_RUN_MARK="$(mktemp "$TARGET/.ai/.kit-run.XXXXXX")"
SKIPPED_DOMAIN_PATHS="$(mktemp)"
trap 'rm -rf "$PROFILE_BEFORE" "$STAGED_AGENTS" "$STAGED_SKILLS" "$BRIEF_FILE" "$BRIEF_RULES_FILE" "$KIT_RUN_MARK" "$SKIPPED_DOMAIN_PATHS"' EXIT
SKIPPED_AGENTS="$(stage_shared_agents "$STAGED_AGENTS")"
# Python na Windowsie kończy linie `\r\n` — `\r` przykleja się do nazwy i `rm -f` chybia.
SKIPPED_AGENTS="${SKIPPED_AGENTS//$'\r'/}"
SHARED_AGENTS="$STAGED_AGENTS"
if [[ -n "$SELECTED_COMMANDS" || -n "$BLOCKED_DOMAIN_SKILLS" ]]; then
  stage_shared_skills "$STAGED_SKILLS"
  SHARED_SKILLS="$STAGED_SKILLS"
fi
if [[ -n "$SELECTED_COMMANDS" ]]; then
  echo "  commands=${INSTALLED_COMMANDS:-brak}"
fi
echo "  tiers=${PROFILE_TIERS:-brak} (agenci Tierów: backend → *-backend, client → *-frontend, review-ui)"

# Brief to dodatek: błąd renderowania (uszkodzony Profil, manifest) nie zatrzymuje instalacji.
render_project_brief > "$BRIEF_FILE" || { echo "  ! brief nie wyrenderowany" >&2; : > "$BRIEF_FILE"; }
render_brief_rules > "$BRIEF_RULES_FILE" || { echo "  ! reguły briefu nie wyrenderowane" >&2; : > "$BRIEF_RULES_FILE"; }
if [[ -n "$SELECTED_COMMANDS" && -s "$BRIEF_RULES_FILE" ]]; then
  PYTHONPATH="$KIT_ROOT/src" "$PYTHON_BIN" -m guides.command_selection filter \
    "$KIT_ROOT" "$TARGET/.ai/project.profile.yaml" "$BRIEF_RULES_FILE" "$CLIENTS_ARG"
fi
install_agenty_md_once
install_bugbot_md_once

warn_retired_clients
if [[ "${#CLIENTS_LIST[@]}" -eq 0 ]]; then
  # Lista samych wycofanych klientów to nie prośba o usunięcie pozostałych.
  PRUNE_CLIENTS=0
  echo "  ! --clients nie zawiera żadnego aktywnego klienta — instaluję tylko pliki wspólne" >&2
else
  prune_tier_agents
  prune_deselected_commands "$PROFILE_BEFORE"
fi
if [[ "$PRUNE_CLIENTS" -eq 1 ]]; then
  prune_unselected_clients
  echo "  (sprzątnięto kitowe pliki klientów spoza --clients ${CLIENTS_ARG}; wyłącz: --keep-unselected-clients)"
fi

for c in ${CLIENTS_LIST[@]+"${CLIENTS_LIST[@]}"}; do
  case "$c" in
    claude) install_claude ;;
    codex) install_codex ;;
    antigravity) install_antigravity ;;
    opencode) install_opencode ;;
    *)
      echo "Nieobsługiwany klient po expand: $c" >&2
      exit 1
      ;;
  esac
done

install_headless
install_night_run_reference
install_night_run_watchdog
install_night_run_t3
install_integration_cards
install_design_handoff

# Po overlay: CODING_STANDARDS.md wymienia tylko źródła, które naprawdę są w repo.
install_matt_contract

sync_gitignore_section

# Końce linii: bez `* ... eol=lf` Windows z core.autocrlf=true trzyma CRLF na dysku
# i ten sam branch jest czysty na Linuksie, a "zmieniony" na Windowsie.
# Własnego .gitattributes projektu nie ruszamy — tylko ostrzeżenie.
if [[ ! -f "$TARGET/.gitattributes" ]]; then
  cp "$KIT_ROOT/templates/gitattributes.txt" "$TARGET/.gitattributes"
  echo "  + .gitattributes (LF, CRLF tylko dla .bat/.cmd/.ps1)"
elif ! grep -qE '^\*[[:space:]].*eol=lf' "$TARGET/.gitattributes"; then
  echo "  ! .gitattributes bez reguły LF — dopisz na górze: * text=auto eol=lf" >&2
fi

if [[ "$WITH_PLUGINS" -eq 1 ]]; then
  install_plugins
fi

# Stamp — commit kita w momencie bootstrapu, do taniego "czy trzeba re-bootstrapować"
# (MCP tool check_kit_status). Pusty kit_commit gdy --from to zdalny URL / nie-git.
# Z koła (`uv tool install git+…`) nie ma `.git` — commit podaje `kit-ai` z metadanych
# instalacji (KIT_COMMIT). Bez `.git` nie pytamy gita: `_data` w `.venv` repo aplikacji
# zwróciłoby HEAD aplikacji, nie kita.
if [[ -e "$KIT_ROOT/.git" ]]; then
  KIT_COMMIT="$(git -C "$KIT_ROOT" rev-parse HEAD 2>/dev/null || true)"
else
  KIT_COMMIT="${KIT_COMMIT:-}"
fi
BOOTSTRAPPED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
mkdir -p "$TARGET/.ai"

# Błąd kopiowania w install_worktree (set -e) kończy przebieg przed stampem: zostaje stary stamp,
# więc doctor porówna przepisane pliki z jego hashami, dopóki bootstrap się nie uda.
install_worktree
install_integrations

# Stamp zapisujemy po wszystkich zapisach (worktree i integracje piszą jako ostatnie).
# Hashe Kit Copy liczy guides.kit_copies z plików przepisanych od znacznika KIT_RUN_MARK
# (ADR-0020, #613). Błąd liczenia nie blokuje bootstrapu: stamp zapisuje się bez hashy.
KIT_COPIES_JSON="$(KIT_WORKSPACE="$WORKSPACE_PATH" PYTHONPATH="$KIT_ROOT/src" \
  "$PYTHON_BIN" -m guides.kit_copies stamp "$TARGET" "$KIT_RUN_MARK")" || KIT_COPIES_JSON="{}"
rm -f "$KIT_RUN_MARK"
KIT_COMMIT="$KIT_COMMIT" \
FROM_SRC="$FROM_SRC" \
KIT_VERSION="${KIT_VERSION:-}" \
BOOTSTRAPPED_AT="$BOOTSTRAPPED_AT" \
LANGUAGE="$LANGUAGE" \
CLIENTS_ARG="$CLIENTS_ARG" \
KIT_COPIES_JSON="$KIT_COPIES_JSON" \
SKIPPED_DOMAIN_PATHS="$SKIPPED_DOMAIN_PATHS" \
"$PYTHON_BIN" - "$TARGET/.ai/.kit-bootstrap.json" "$TARGET" <<'PY'
import json
import os
import sys
from pathlib import Path

stamp_path = Path(sys.argv[1])
target_root = Path(sys.argv[2])
try:
    copies = json.loads(os.environ.get("KIT_COPIES_JSON") or "{}")
except json.JSONDecodeError:
    copies = {}
if not isinstance(copies, dict):
    copies = {}
skip_file = os.environ.get("SKIPPED_DOMAIN_PATHS") or ""
if skip_file and Path(skip_file).is_file() and stamp_path.is_file():
    skipped = [line.strip() for line in Path(skip_file).read_text(encoding="utf-8").splitlines() if line.strip()]
    if skipped:
        try:
            old_copies = json.loads(stamp_path.read_text(encoding="utf-8")).get("copies") or {}
        except (OSError, ValueError, AttributeError):
            old_copies = {}
        if isinstance(old_copies, dict):
            for rel, digest in old_copies.items():
                if rel in copies:
                    continue
                if any(rel == s or rel.startswith(s + "/") for s in skipped) and (target_root / rel).is_file():
                    copies[rel] = digest

stamp = {
    "kit_commit": os.environ["KIT_COMMIT"],
    "kit_from": os.environ["FROM_SRC"],
    "kit_version": os.environ["KIT_VERSION"],
    "bootstrapped_at": os.environ["BOOTSTRAPPED_AT"],
    "language": os.environ["LANGUAGE"],
    "clients": os.environ["CLIENTS_ARG"],
    "copies": copies,
}
Path(sys.argv[1]).write_text(
    json.dumps(stamp, indent=2, ensure_ascii=False) + "\n",
    encoding="utf-8",
    newline="\n",
)
PY
echo "  + .ai/.kit-bootstrap.json (stamp dla check_kit_status)"

warn_tracked_machine_files

echo ""
echo "Gotowe. Zrestartuj IDE w $TARGET."
echo "Clients: ${CLIENTS_ARG}"
if [[ -n "$SELECTED_COMMANDS" ]]; then
  if [[ -n "$INSTALLED_COMMANDS" ]]; then
    echo "Slash: /kit-ai:${INSTALLED_COMMANDS// /, /kit-ai:}"
  else
    echo "Slash: brak"
  fi
else
  echo "Slash: /kit-ai:git-start, /kit-ai:git-check, /kit-ai:git-commit, /kit-ai:git-end, /kit-ai:review-*, /kit-ai:subagent-*, /kit-ai:teacher-*"
fi
echo "MCP: --language ${LANGUAGE} --clients ${CLIENTS_ARG} --workspace …"
