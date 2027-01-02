#!/usr/bin/env node
/**
 * Adapter kontraktu hooka dla OpenCode, Codexa i Antigravity.
 *
 * Guardy w templates/shared/guards/*.mjs mówią jednym dialektem — kontraktem
 * Claude Code (`hookSpecificOutput.permissionDecision`). Claude Code woła je
 * wprost (`node .claude/hooks/git-guard.mjs`). Ten plik jest jedynym miejscem,
 * które wie, że pozostali klienci mają własny kształt wejścia i wyjścia:
 *
 *   node .codex/hooks/invoke-hook.js git-guard.mjs --to codex
 *
 * OpenCode (`--to opencode`, woła go plugin `.opencode/plugins/kit-guards.js`):
 * wejście `{ tool, input }` z `tool.execute.before` (`input.command`, `input.filePath`),
 * wyjście `{ decision, reason }` — plugin przy deny rzuca błąd z powodem dla modelu.
 *
 * Codex (`--to codex`, `.codex/hooks.json` PreToolUse): wyjście jak Claude Code.
 * Wejście: narzędzie powłoki (`shell` / `local_shell` / `exec_command` / `Bash`) niesie
 * `command` jako string albo argv — sklejamy do stringa jako `Bash`. `apply_patch` nie ma
 * `file_path`: ścieżki z nagłówków `*** Add|Update|Delete File:` / `*** Move to:` idą
 * przez guard po kolei (pierwszy deny wygrywa); patch bez ścieżek = deny.
 *
 * Antigravity (`--to antigravity`, workspace `.agents/hooks.json`): wejście
 * `{ toolCall: { name, args } }`. Nazwy narzędzi runtime (`run_command`, `view_file`,
 * `read_file`, `write_to_file`, `write_file`, `replace_file_content`,
 * `multi_replace_file_content`, `edit_file`; MCP jednym narzędziem `call_mcp_tool` z
 * `ServerName`/`ToolName`/`Arguments`) i ich PascalCase-owe argumenty (`CommandLine`,
 * `AbsolutePath`, `TargetFile`, `Path`) sprowadzamy do kształtu guardów; narzędzie
 * plikowe bez ścieżki, `run_command` bez `CommandLine` albo `call_mcp_tool` bez
 * `ServerName`/`ToolName` = deny. Wyjście `{ decision, reason }`.
 * Sprawdzone na agy 1.3.0 (payloady z żywej sesji): `allow` nie omija polityki
 * uprawnień (w `-p` komenda dalej wymaga reguły `command(...)`), pusta decyzja = deny,
 * awaria/exit≠0 hooka = deny (fail-closed), deny działa też z `--dangerously-skip-permissions`.
 *
 * Po wypisaniu JSON zawsze exit 0. Awaria adaptera = deny (fail-closed).
 */
"use strict";

const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const CLAUDE = "claude";
const OPENCODE = "opencode";
const CODEX = "codex";
const ANTIGRAVITY = "antigravity";

const argv = process.argv.slice(2);
const scriptName = argv.shift();

let target = CLAUDE;
let toolName = "";
const scriptArgs = [];
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === "--to") {
    target = String(argv[++i] || CLAUDE).toLowerCase();
  } else if (argv[i].startsWith("--to=")) {
    target = argv[i].slice("--to=".length).toLowerCase();
  } else if (argv[i] === "--tool") {
    toolName = String(argv[++i] || "");
  } else if (argv[i].startsWith("--tool=")) {
    toolName = argv[i].slice("--tool=".length);
  } else {
    scriptArgs.push(argv[i]);
  }
}

function render(decision, reason) {
  if (target === OPENCODE) {
    return JSON.stringify({ decision, reason });
  }
  if (target === ANTIGRAVITY) {
    // `allow` tylko deleguje do kolejnego hooka / domyślnej polityki (nie auto-approve'uje),
    // więc nie grozi zdjęciem natywnych potwierdzeń. Deny niesie powód dla modelu.
    return decision === "allow"
      ? JSON.stringify({ decision: "allow" })
      : JSON.stringify({ decision, reason });
  }
  return JSON.stringify({
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: decision,
      permissionDecisionReason: reason,
    },
  });
}

function emitAndExit(decision, reason) {
  process.stdout.write(render(decision, reason));
  process.exit(0);
}

// Brak zastrzeżeń: Claude i Codex dostają ciszę (działa ich zwykła polityka uprawnień),
// OpenCode i Antigravity wymagają decyzji, a ich `allow` niczego nie zatwierdza.
function pass() {
  if (target === OPENCODE || target === ANTIGRAVITY) emitAndExit("allow", "guard bez zastrzeżeń");
  process.exit(0);
}

const emitDeny = (message) => emitAndExit("deny", `invoke-hook: ${String(message)}`);

if (!scriptName) {
  emitDeny("brak nazwy skryptu hooka");
}

const hookPath = path.join(__dirname, scriptName);
if (!fs.existsSync(hookPath)) {
  emitDeny(`brak pliku ${scriptName}`);
}

let stdin = "";
try {
  stdin = fs.readFileSync(0, "utf8");
} catch {
  stdin = "";
}
if (stdin.charCodeAt(0) === 0xfeff) {
  stdin = stdin.slice(1);
}

// OpenCode: `{ tool, input }` → kształt Claude Code. Nazwę narzędzia Claude podaje plugin
// w `--tool`; pole ścieżki to `path` (opencode 2.x) albo `filePath` (starsze). Brak pola,
// którego Guard potrzebuje, = deny — zmiana schematu narzędzi nie może przepuścić komendy.
if (target === OPENCODE) {
  let payload;
  try {
    payload = JSON.parse(stdin || "{}");
  } catch {
    emitDeny("nieczytelny payload opencode");
  }
  const input = payload.input || {};
  const name = toolName || String(payload.tool || "");
  // Narzędzia MCP (np. Playwright → server-guard) idą z wejściem bez zmian — guard
  // decyduje po samej nazwie narzędzia.
  const mcp = name.startsWith("mcp__");
  const toolInput = name === "Bash"
    ? { command: input.command }
    : mcp ? input : { file_path: input.path ?? input.filePath };
  if (!mcp && !Object.values(toolInput)[0]) {
    emitDeny(`brak ${name === "Bash" ? "command" : "path/filePath"} w wejściu narzędzia ${payload.tool || "?"}`);
  }
  stdin = JSON.stringify({ tool_name: name, tool_input: toolInput });
  toolName = "";
}

const runGuard = (input) => spawnSync(process.execPath, [hookPath, ...scriptArgs], {
  input,
  encoding: "utf8",
  windowsHide: true,
  shell: false,
});

// Ścieżki z nagłówków patcha `*** Add|Update|Delete File:` / `*** Move to:`.
const patchPaths = (text) => [...String(text || "").matchAll(/^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$/gm)]
  .map((m) => m[1].trim());

// Guard na każdej ścieżce po kolei (pierwszy deny wygrywa); brak ścieżek = deny.
function guardPaths(paths, label) {
  const files = [...new Set(paths)];
  if (!files.length) emitDeny(`${label} bez ścieżek plików`);
  for (const file of files) {
    const r = runGuard(JSON.stringify({ tool_name: "Write", tool_input: { file_path: file } }));
    if (r.status === 0 && !(r.stdout || "").trim()) continue;
    let d;
    try {
      d = JSON.parse((r.stdout || "").trim()).hookSpecificOutput;
    } catch {
      emitDeny(`niepoprawne wyjście guarda dla ${file}`);
    }
    if (!d || d.permissionDecision !== "allow") {
      emitAndExit(d?.permissionDecision || "deny", d?.permissionDecisionReason || `brak decyzji dla ${file}`);
    }
  }
  pass();
}

// Codex: powłoka → `Bash` z komendą-stringiem; `apply_patch` → guard na każdej ścieżce.
if (target === CODEX) {
  let payload;
  try {
    payload = JSON.parse(stdin || "{}");
  } catch {
    emitDeny("nieczytelny payload codex");
  }
  const name = String(payload.tool_name || "");
  const input = payload.tool_input || {};
  if (["Bash", "shell", "local_shell", "exec_command"].includes(name)) {
    const raw = input.command ?? input.cmd;
    const command = Array.isArray(raw) ? raw.join(" ") : String(raw || "");
    if (!command) emitDeny(`brak command w wejściu narzędzia ${name}`);
    stdin = JSON.stringify({ ...payload, tool_name: "Bash", tool_input: { command } });
  } else if (name === "apply_patch") {
    const text = Object.values(input).filter((v) => typeof v === "string").join("\n")
      || (typeof payload.tool_input === "string" ? payload.tool_input : "");
    guardPaths(patchPaths(text), "apply_patch");
  }
}

// Antigravity: `{ toolCall: { name, args } }` → kształt Claude Code. Nazwy runtime →
// Claude (`run_command`→Bash, `view_file`/`read_file`→Read, `write_to_file`/`write_file`→Write,
// `replace_file_content`/`multi_replace_file_content`/`edit_file`→Edit), argumenty PascalCase
// (`CommandLine`, `AbsolutePath`, `TargetFile`, `Path`) → `command`/`file_path`.
// `call_mcp_tool` → `mcp__<server>__<tool>` z `Arguments` — guard decyduje po nazwie.
// Brak pola, którego guard potrzebuje, = deny.
if (target === ANTIGRAVITY) {
  let payload;
  try {
    payload = JSON.parse(stdin || "{}");
  } catch {
    emitDeny("nieczytelny payload antigravity");
  }
  const toolCall = payload.toolCall && typeof payload.toolCall === "object" ? payload.toolCall : {};
  const sourceName = String(toolCall.name || "");
  const args = toolCall.args && typeof toolCall.args === "object" ? toolCall.args : {};
  const lower = sourceName.toLowerCase();
  let name;
  let toolInput;
  if (lower === "run_command") {
    name = "Bash";
    const raw = args.CommandLine ?? args.command ?? args.cmd;
    toolInput = { command: Array.isArray(raw) ? raw.join(" ") : String(raw ?? "") };
    if (!toolInput.command) emitDeny(`brak CommandLine w wejściu narzędzia ${sourceName || "?"}`);
  } else if (lower === "view_file" || lower === "read_file") {
    name = "Read";
    toolInput = { file_path: args.AbsolutePath ?? args.Path ?? args.file_path ?? args.path };
  } else if (lower === "write_to_file" || lower === "write_file") {
    name = "Write";
    toolInput = { file_path: args.TargetFile ?? args.Path ?? args.file_path ?? args.path };
  } else if (["replace_file_content", "multi_replace_file_content", "edit_file"].includes(lower)) {
    name = "Edit";
    toolInput = { file_path: args.TargetFile ?? args.Path ?? args.file_path ?? args.path };
  } else if (lower === "call_mcp_tool") {
    if (!args.ServerName || !args.ToolName) emitDeny("call_mcp_tool bez ServerName/ToolName");
    name = `mcp__${args.ServerName}__${args.ToolName}`;
    toolInput = args.Arguments && typeof args.Arguments === "object" ? args.Arguments : {};
  } else {
    // Nieznane narzędzia: guard wybiera po nazwie/polu.
    name = sourceName;
    toolInput = args;
  }
  if (["Read", "Write", "Edit"].includes(name) && !toolInput.file_path) {
    emitDeny(`brak TargetFile/AbsolutePath/Path w wejściu narzędzia ${sourceName || "?"}`);
  }
  stdin = JSON.stringify({ ...payload, tool_name: name, tool_input: toolInput });
}

// `--tool` dopisuje nazwę narzędzia, gdy payload klienta jej nie niesie.
if (toolName) {
  try {
    const payload = JSON.parse(stdin || "{}");
    if (!payload.tool_name) payload.tool_name = toolName;
    stdin = JSON.stringify(payload);
  } catch {
    // Nieczytelny payload przekazujemy dalej — Guard sam odpowie deny.
  }
}

const result = runGuard(stdin);

if (result.error) {
  emitDeny(result.error.message || "nie można uruchomić node");
}

const out = (result.stdout || "").trim();
// Pusty stdout przy exit 0 = brak zastrzeżeń; każda awaria guarda = deny.
if (result.status !== 0) {
  emitDeny((result.stderr || "").trim().slice(0, 160) || `guard zakończył się kodem ${result.status}`);
}
if (!out) pass();

if (target !== OPENCODE && target !== ANTIGRAVITY) {
  process.stdout.write(out);
  process.exit(0);
}

let decision;
try {
  decision = JSON.parse(out).hookSpecificOutput;
} catch {
  emitDeny(`niepoprawny JSON polityki: ${out.slice(0, 160)}`);
}
if (!decision || !decision.permissionDecision) {
  emitDeny(`brak permissionDecision w wyjsciu polityki: ${out.slice(0, 160)}`);
}

emitAndExit(decision.permissionDecision, decision.permissionDecisionReason || "bez powodu");
