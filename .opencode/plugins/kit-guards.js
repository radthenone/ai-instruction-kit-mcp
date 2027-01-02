// Guardy kita w opencode V2 — odpowiednik hooków PreToolUse z Claude Code.
// Przed narzędziem woła `node .opencode/hooks/invoke-hook.js <guard> --to opencode --tool <X>`;
// deny = rzucony błąd, który opencode oddaje modelowi jako wynik narzędzia. Działa
// niezależnie od `permission` w opencode.json, także przy `allow` na bash i edycje.
//
// Nazwy narzędzi sprawdzone na opencode 2.0.24 (`shell`, `read`/`write`/`edit` z `path`,
// `patch` z `patchText`); `bash`, `multiedit` i `filePath` to starsze nazwy z dokumentacji.
// Awaria guarda albo adaptera = deny (fail-closed).

// Bez importu @opencode/plugin — patrz kit-loop.js.
import { spawnSync } from "node:child_process"
import { fileURLToPath } from "node:url"

const ADAPTER = fileURLToPath(new URL("../hooks/invoke-hook.js", import.meta.url))
const GIT = ["git-guard.mjs", "Bash"]
const SERVER = ["server-guard.mjs", "Bash"]
const FILES = "sensitive-files-guard.mjs"
const FILES_BASH = [FILES, "Bash"]
// narzędzie opencode → lista [guard, nazwa narzędzia Claude, którą rozumie guard]
// (shell przechodzi przez git-guard, server-guard i sensitive-files-guard — RTK
// przepisuje `cat .env` na `rtk read .env`, więc Bash też musi widzieć sekrety;
// narzędzia Playwright MCP tylko przez server-guard — przeglądarka to setki MB
// na instancję, e2e tylko w CI)
const GUARDS = {
  shell: [GIT, SERVER, FILES_BASH],
  bash: [GIT, SERVER, FILES_BASH],
  read: [[FILES, "Read"]],
  edit: [[FILES, "Edit"]],
  multiedit: [[FILES, "Edit"]],
  write: [[FILES, "Write"]],
  patch: [[FILES, "Write"]],
}
const PLAYWRIGHT_TOOL = /playwright/i

function check(tool, input) {
  // Nazwa w stylu Claude (`mcp__playwright__…`) — po niej server-guard rozpoznaje narzędzie.
  const guards = GUARDS[tool] || (PLAYWRIGHT_TOOL.test(tool) ? [["server-guard.mjs", `mcp__playwright__${tool}`]] : null)
  if (!guards) return
  for (const [guard, claudeTool] of guards) {
    // `node`, nie process.execPath — opencode działa na Bunie, guardy to skrypty Node.
    const result = spawnSync("node", [ADAPTER, guard, "--to", "opencode", "--tool", claudeTool], {
      input: JSON.stringify({ tool, input }),
      encoding: "utf8",
      timeout: 10000,
      windowsHide: true,
    })
    let verdict
    try {
      verdict = JSON.parse(result.stdout || "")
    } catch {
      verdict = { decision: "deny", reason: `${guard}: brak odpowiedzi (${result.error?.message || result.stderr || "pusty stdout"})` }
    }
    if (verdict.decision !== "allow") {
      throw new Error(`Zablokowane przez guard kita — ${verdict.reason || guard}`)
    }
  }
}

// Patch dotyka wielu plików — każdy (także cel `Move to`) idzie przez guard osobno.
const patchPaths = (text) =>
  [...String(text || "").matchAll(/^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$/gm)].map((m) => m[1].trim()).filter(Boolean)

export default {
  id: "kit-guards",
  async setup(ctx) {
    await ctx.tool.hook("execute.before", async (event) => {
      const input = event.input || {}
      const known = GUARDS[event.tool] || PLAYWRIGHT_TOOL.test(event.tool)
      if (!known) return
      if (event.tool !== "patch") return check(event.tool, input)
      const paths = patchPaths(input.patchText)
      // Bez ścieżki żaden guard nie sprawdziłby edycji — deny zamiast cichego allow.
      if (!paths.length) {
        throw new Error("Zablokowane przez guard kita — patch: nie odczytano żadnej ścieżki z `patchText`")
      }
      for (const path of paths) check("patch", { path })
    })
  },
}
