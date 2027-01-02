#!/usr/bin/env bash
# Smoke: bootstrap --clients <jeden> vs all tworzy oczekiwane ścieżki, wycofani klienci pomijani.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

BOOT="$ROOT/scripts/bootstrap-project.sh"

RETIRED_DIRS=".cursor .vscode .kiro .kilocode .github"

"$BOOT" "$TMP/only-codex" --clients codex --from "$ROOT" --skip-agents >/dev/null
test -f "$TMP/only-codex/.codex/config.toml"
test -f "$TMP/only-codex/AGENTS.md"
test ! -e "$TMP/only-codex/.mcp.json"
# Ten przebieg leci z --skip-agents, więc jest zarazem dowodem, że flaga pomija skille.
test ! -e "$TMP/only-codex/.codex/skills/skill-authoring"
grep -q '"--clients", "codex"' "$TMP/only-codex/.codex/config.toml"
# Guardy ida ze wspolnego zrodla (templates/shared/guards).
test -f "$TMP/only-codex/.codex/hooks/git-guard.mjs"
test -f "$TMP/only-codex/.codex/hooks/sensitive-files-guard.mjs"
test -f "$TMP/only-codex/.codex/hooks/invoke-hook.js"
grep -q -- '--to codex' "$TMP/only-codex/.codex/hooks.json"
# Guardy tylko dla Claude nie trafiaja do innych klientow (#63).
test ! -e "$TMP/only-codex/.codex/hooks/bash-guard.mjs"
test ! -e "$TMP/only-codex/.codex/hooks/linters-guard.mjs"
test ! -e "$TMP/only-codex/.codex/hooks/rtk-check.mjs"
test ! -e "$TMP/only-codex/.claude/hooks"
echo "OK  --clients codex --skip-agents (+ guardy)"

"$BOOT" "$TMP/all" --clients all --from "$ROOT" --skip-agents >/dev/null
test -f "$TMP/all/.mcp.json"
test -f "$TMP/all/.codex/config.toml"
test -f "$TMP/all/.agents/mcp_config.json"
test -f "$TMP/all/opencode.json"
for d in $RETIRED_DIRS; do
  test ! -e "$TMP/all/$d" || { echo "FAIL --clients all tworzy $d" >&2; exit 1; }
done
grep -q '"--clients", "all"' "$TMP/all/.mcp.json"
echo "OK  --clients all (tylko aktywni klienci)"

# Wycofani klienci (#699): stara lista z .mcp.json projektu dziala, z ostrzezeniem.
out="$("$BOOT" "$TMP/legacy" --clients claude,codex,vscode,antigravity,opencode --from "$ROOT" --skip-agents 2>&1)"
grep -q 'vscode' <<<"$out" || { echo "FAIL brak ostrzezenia o vscode" >&2; exit 1; }
test -f "$TMP/legacy/.mcp.json"
test -f "$TMP/legacy/opencode.json"
test ! -e "$TMP/legacy/.vscode"
# Sami wycofani: pliki wspolne sa, aktywni klienci zostaja, pliki uzytkownika nietkniete.
mkdir -p "$TMP/legacy/.cursor/agents" "$TMP/legacy/.vscode"
echo "kopia" > "$TMP/legacy/.cursor/agents/git-start.md"
echo "{}" > "$TMP/legacy/.vscode/settings.json"
out="$("$BOOT" "$TMP/legacy" --clients cursor,kiro --from "$ROOT" --skip-agents 2>&1)"
grep -q 'nie zawiera żadnego aktywnego klienta' <<<"$out"
grep -q '\.cursor/agents/ ma pliki kita wycofanego klienta' <<<"$out"
test "$(cat "$TMP/legacy/.cursor/agents/git-start.md")" = "kopia"
test "$(cat "$TMP/legacy/.vscode/settings.json")" = "{}"
test -f "$TMP/legacy/.mcp.json"
test -f "$TMP/legacy/.claude/hooks/git-guard.mjs"
test -f "$TMP/legacy/AGENTS.md"
echo "OK  wycofani klienci pomijani z ostrzezeniem, bez kasowania"

"$BOOT" "$TMP/opencode" --clients opencode --from "$ROOT" >/dev/null
test -f "$TMP/opencode/opencode.json"
test -f "$TMP/opencode/.opencode/commands/kit-ai/cleanup.md"
grep -q '"--clients", "opencode"' "$TMP/opencode/opencode.json"
test -f "$TMP/opencode/.opencode/commands/kit-ai/goal.md"
test -f "$TMP/opencode/.opencode/commands/kit-ai/loop.md"
test ! -e "$TMP/opencode/.opencode/command"
test -f "$TMP/opencode/.opencode/plugins/kit-loop.js"
# Guardy kita (#166): plugin + adapter + guardy z jednego źródła.
test -f "$TMP/opencode/.opencode/plugins/kit-guards.js"
for g in invoke-hook.js git-guard.mjs sensitive-files-guard.mjs; do
  cmp -s "$ROOT/templates/shared/guards/$g" "$TMP/opencode/.opencode/hooks/$g" || { echo "FAIL .opencode/hooks/$g" >&2; exit 1; }
done
test ! -e "$TMP/opencode/.opencode/hooks/bash-guard.mjs"
echo "OK  --clients opencode (+ rendered commands, /kit-ai/goal /kit-ai/loop + plugin, guardy)"

"$BOOT" "$TMP/codex" --clients codex --from "$ROOT" >/dev/null
test -f "$TMP/codex/.codex/config.toml"
# Codex nie ma custom prompts (.codex/agents) — agenty i skille lądują w .codex/skills.
test -f "$TMP/codex/.codex/skills/git-start/SKILL.md"
test -f "$TMP/codex/.codex/skills/create-task/SKILL.md"
test -f "$TMP/codex/.codex/skills/skill-authoring/SKILL.md"
test ! -e "$TMP/codex/.codex/agents"
echo "OK  --clients codex (+ agenty jako skille)"

"$BOOT" "$TMP/claude" --clients claude --from "$ROOT" >/dev/null
test -f "$TMP/claude/.mcp.json"
test -d "$TMP/claude/.claude/agents"
test -f "$TMP/claude/.claude/skills/kit-ai/skills/cleanup/SKILL.md"
# Claude dostaje te same Guardy co Codex plus bash-guard, linters-guard, rtk-check.
test -f "$TMP/claude/.claude/hooks/git-guard.mjs"
test -f "$TMP/claude/.claude/hooks/sensitive-files-guard.mjs"
test -f "$TMP/claude/.claude/hooks/invoke-hook.js"
test -f "$TMP/claude/.claude/hooks/bash-guard.mjs"
test -f "$TMP/claude/.claude/hooks/linters-guard.mjs"
test -f "$TMP/claude/.claude/hooks/rtk-check.mjs"
grep -q 'PreToolUse' "$TMP/claude/.claude/settings.json"
grep -q 'PostToolUse' "$TMP/claude/.claude/settings.json"
grep -q 'SessionStart' "$TMP/claude/.claude/settings.json"
grep -q 'sensitive-files-guard.mjs' "$TMP/claude/.claude/settings.json"
if grep -q 'gate-' "$TMP/claude/.claude/settings.json"; then
  echo "FAIL .claude/settings.json nie powinien zawierac Guards v1" >&2
  exit 1
fi
# Claude nie tlumaczy kontraktu — dialekt polityki jest jego wlasnym.
if grep -q -- '--to ' "$TMP/claude/.claude/settings.json"; then
  echo "FAIL .claude/settings.json nie powinien tlumaczyc kontraktu" >&2
  exit 1
fi
echo "OK  --clients claude (+ agents, guardy)"

# Ta sama polityka u obu klientow: pliki musza byc identyczne ze zrodlem.
"$BOOT" "$TMP/both" --clients codex,claude --from "$ROOT" --skip-agents >/dev/null
cmp -s "$ROOT/templates/shared/guards/git-guard.mjs" "$TMP/both/.codex/hooks/git-guard.mjs"
cmp -s "$ROOT/templates/shared/guards/git-guard.mjs" "$TMP/both/.claude/hooks/git-guard.mjs"
cmp -s "$TMP/both/.codex/hooks/invoke-hook.js" "$TMP/both/.claude/hooks/invoke-hook.js"
echo "OK  --clients codex,claude (jedno zrodlo polityki)"

# Reinstalacja na Workspace z Guards v1 sprzata stare pliki i wpisy.
printf '#!/bin/sh\n' > "$TMP/both/.claude/hooks/gate-destructive.sh"
printf '#!/bin/sh\n' > "$TMP/both/.codex/hooks/gate-push.sh"
"$BOOT" "$TMP/both" --clients codex,claude --from "$ROOT" --skip-agents >/dev/null
test ! -e "$TMP/both/.claude/hooks/gate-destructive.sh"
test ! -e "$TMP/both/.codex/hooks/gate-push.sh"
echo "OK  reinstalacja kasuje Guards v1"

# Odznaczenie klienta sprzata jego hooki i wpisy w settings.json.
"$BOOT" "$TMP/both" --clients codex --from "$ROOT" --skip-agents >/dev/null
test ! -e "$TMP/both/.claude/hooks"
test ! -e "$TMP/both/.claude/settings.json"
test -f "$TMP/both/.codex/hooks/git-guard.mjs"
echo "OK  prune: claude odznaczony sprzata po sobie"

"$BOOT" "$TMP/skills" --clients all --from "$ROOT" >/dev/null
# Trzy klienty czytają skille natywnie — katalog skilla z zasobami, nie jeden plik.
test -f "$TMP/skills/.claude/skills/skill-authoring/SKILL.md"
test -f "$TMP/skills/.agents/skills/skill-authoring/SKILL.md"
# Codex czyta skille natywnie jak claude — katalog z zasobami.
test -f "$TMP/skills/.codex/skills/skill-authoring/SKILL.md"
# OpenCode dostaje ten sam skill jako komendę w swoim formacie.
test -f "$TMP/skills/.opencode/commands/kit-ai/skill-authoring.md"
# Skill /kit-retro (#372) idzie tą samą drogą: natywnie u trzech klientów, komenda w OpenCode.
test -f "$TMP/skills/.claude/skills/kit-retro/SKILL.md"
test -f "$TMP/skills/.agents/skills/kit-retro/SKILL.md"
test -f "$TMP/skills/.codex/skills/kit-retro/SKILL.md"
test -f "$TMP/skills/.opencode/commands/kit-ai/kit-retro.md"
echo "OK  shared skills u wszystkich klientów (3 natywnie, 1 przez degradację)"

# Kryterium #699: wyrenderowane pliki nie odsylaja do reguł, hooków ani komend wycofanych klientow.
for d in $RETIRED_DIRS; do
  test ! -e "$TMP/skills/$d" || { echo "FAIL --clients all tworzy $d" >&2; exit 1; }
done
if grep -rnE '\.cursor/rules/|gate-(push|destructive|commit)|w Cursor' "$TMP/skills" --include='*.md' --include='*.json' --include='*.toml'; then
  echo "FAIL martwe odwolania do wycofanych klientow" >&2
  exit 1
fi
echo "OK  brak odwolan do wycofanych klientow w plikach kita"

# Rename retro → kit-retro (#422): reload kasuje kitową kopię spod starej nazwy,
# cudzy skill `retro` (np. z mattpocock-skills) zostaje.
mkdir -p "$TMP/skills/.claude/skills/retro" "$TMP/skills/.codex/skills/retro"
echo 'Klasyfikacja znalezisk z wyniku skanu sesji agentów (`kit-ai retro scan`, stara kopia kita' > "$TMP/skills/.claude/skills/retro/SKILL.md"
echo "Conduct a retrospective on a coding session." > "$TMP/skills/.codex/skills/retro/SKILL.md"
echo 'Klasyfikacja znalezisk z wyniku skanu sesji agentów (`kit-ai retro scan`, stara kopia kita' > "$TMP/skills/.opencode/commands/kit-ai/retro.md"
"$BOOT" "$TMP/skills" --clients all --from "$ROOT" >/dev/null
test ! -e "$TMP/skills/.claude/skills/retro"
test ! -e "$TMP/skills/.opencode/commands/kit-ai/retro.md"
test -f "$TMP/skills/.codex/skills/retro/SKILL.md"
rm -rf "$TMP/skills/.codex/skills/retro"
test -f "$TMP/skills/.claude/skills/kit-retro/SKILL.md"
echo "OK  reload sprząta kitowy skill retro po zmianie nazwy, cudzy zostaje"

# night-run (#71): model pod /goal wywołuje go sam, więc musi trafić do każdego klienta,
# a frontmatter nie może mieć readonly ani disable-model-invocation.
for p in .claude/agents/night-run.md .claude/skills/kit-ai/skills/night-run/SKILL.md \
         .codex/skills/night-run/SKILL.md \
         .agents/skills/night-run/SKILL.md .opencode/commands/kit-ai/night-run.md; do
  test -f "$TMP/skills/$p" || { echo "FAIL brak $p" >&2; exit 1; }
done
# kit-project-begin / kit-project-edit / kit-check (#124, #914): konfiguracja projektu u każdego klienta.
for name in kit-project-begin kit-project-edit kit-check; do
  for p in .claude/agents/$name.md .claude/skills/kit-ai/skills/$name/SKILL.md \
           .codex/skills/$name/SKILL.md \
           .agents/skills/$name/SKILL.md .opencode/commands/kit-ai/$name.md; do
    test -f "$TMP/skills/$p" || { echo "FAIL brak $p" >&2; exit 1; }
  done
done
echo "OK  kit-project-begin/edit/check u wszystkich klientów"
# Plik u klienta, nie template — template ma jeszcze `model-tier:`, który wycina staging.
keys="$(awk '/^---$/{n++; next} n==1{print $1}' "$TMP/skills/.codex/skills/night-run/SKILL.md" | tr '\n' ' ')"
test "$keys" = "name: description: " || { echo "FAIL night-run frontmatter: $keys" >&2; exit 1; }
echo "OK  night-run u wszystkich klientów, frontmatter tylko name + description"

# agy nie zna workflow: stare .agents/workflows/<agent>.md znikają, cudze zostają.
mkdir -p "$TMP/skills/.agents/workflows"
echo "stary" > "$TMP/skills/.agents/workflows/git-start.md"
echo "moj" > "$TMP/skills/.agents/workflows/moj-workflow.md"
"$BOOT" "$TMP/skills" --clients all --from "$ROOT" >/dev/null
test ! -e "$TMP/skills/.agents/workflows/git-start.md"
test -f "$TMP/skills/.agents/workflows/moj-workflow.md"
echo "OK  antigravity: agenci jako skille, stare workflow kita sprzątnięte"

# Guardy kita Antigravity (#201): hooki w .agents/hooks/ + workspace'owy hooks.json
# (nazwany hook `kit-guards`, adapter --to antigravity).
test -f "$TMP/skills/.agents/hooks/git-guard.mjs"
test -f "$TMP/skills/.agents/hooks/server-guard.mjs"
test -f "$TMP/skills/.agents/hooks/sensitive-files-guard.mjs"
cmp -s "$ROOT/templates/shared/guards/git-guard.mjs" "$TMP/skills/.agents/hooks/git-guard.mjs"
cmp -s "$ROOT/templates/antigravity/hooks.json" "$TMP/skills/.agents/hooks.json"
grep -q -- '--to antigravity' "$TMP/skills/.agents/hooks.json"
grep -q 'kit-guards' "$TMP/skills/.agents/hooks.json"
test ! -e "$TMP/skills/.agents/hooks/bash-guard.mjs"
echo "OK  antigravity: guardy kita + hooks.json"

# Merge klucza kita z cudzym hookiem, prune zdejmuje tylko klucz kita (#201).
printf '{"moj-hook":{"PreToolUse":[{"matcher":"run_command","hooks":[{"command":"./moj.sh"}]}]}}' \
  > "$TMP/skills/.agents/hooks.json"
"$BOOT" "$TMP/skills" --clients all --from "$ROOT" >/dev/null
grep -q 'moj-hook' "$TMP/skills/.agents/hooks.json"
grep -q 'kit-guards' "$TMP/skills/.agents/hooks.json"
"$BOOT" "$TMP/skills" --clients claude --from "$ROOT" >/dev/null
grep -q 'moj-hook' "$TMP/skills/.agents/hooks.json"
if grep -q 'kit-guards' "$TMP/skills/.agents/hooks.json"; then
  echo "FAIL prune nie zdjął klucza kita z .agents/hooks.json" >&2
  exit 1
fi
echo "OK  antigravity: hooks.json scalony z cudzym, prune tylko klucz kita"

# .agents/skills i .claude/skills dzielimy ze skillami spoza kita — prune musi
# kasować po nazwach ze źródła, nie całym katalogiem.
mkdir -p "$TMP/skills/.agents/skills/obcy-skill"
echo "nie moj" > "$TMP/skills/.agents/skills/obcy-skill/SKILL.md"
"$BOOT" "$TMP/skills" --clients claude --from "$ROOT" >/dev/null
test -f "$TMP/skills/.agents/skills/obcy-skill/SKILL.md"
test ! -e "$TMP/skills/.agents/skills/skill-authoring"
test -f "$TMP/skills/.claude/skills/skill-authoring/SKILL.md"
echo "OK  prune kasuje kitowe skille, zostawia cudze"

# Odznaczony klient: kitowy skill spod starej nazwy (#422) też znika, cudzy zostaje.
"$BOOT" "$TMP/skills" --clients claude,opencode,codex --from "$ROOT" >/dev/null
mkdir -p "$TMP/skills/.codex/skills/retro" "$TMP/skills/.agents/skills/retro"
echo 'Klasyfikacja znalezisk z wyniku skanu sesji agentów (`kit-ai retro scan`, stara kopia kita' > "$TMP/skills/.codex/skills/retro/SKILL.md"
echo 'Klasyfikacja znalezisk z wyniku skanu sesji agentów (`kit-ai retro scan`, stara kopia kita' > "$TMP/skills/.opencode/commands/kit-ai/retro.md"
echo "Conduct a retrospective on a coding session." > "$TMP/skills/.agents/skills/retro/SKILL.md"
"$BOOT" "$TMP/skills" --clients claude --from "$ROOT" >/dev/null
test ! -e "$TMP/skills/.codex/skills/retro"
test ! -e "$TMP/skills/.opencode/commands/kit-ai/retro.md"
test -f "$TMP/skills/.agents/skills/retro/SKILL.md"
echo "OK  prune odznaczonego klienta sprząta kitowy skill retro, cudzy zostaje"

echo "All bootstrap --clients checks passed."
