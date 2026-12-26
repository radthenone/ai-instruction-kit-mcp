#!/usr/bin/env node
/**
 * Hook SessionStart (#269): przypomnienie o otwartej partii doctora.
 *
 * `kit-ai reload` zapisuje zgłoszenia do naprawy w `.ai/.kit-doctor.json`, a tryb C
 * `@KIT_CMD_PREFIX@kit-project-edit` po naprawie plik usuwa. Dopóki plik jest, agent dostaje raz na
 * sesję (SessionStart) jedną linię kontekstu z poleceniem trybu C. Bez pliku — cisza.
 * `manual_fix` w pliku = komenda trybu C nie jest wybrana w `commands:` Profilu (#866).
 *
 * Katalog projektu: `CLAUDE_PROJECT_DIR` (Claude Code), potem `cwd` z wejścia hooka
 * (Codex), na końcu katalog procesu. Format wyjścia jak w Claude Code.
 */
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

let cwd = "";
try {
  cwd = JSON.parse(readFileSync(0, "utf8") || "{}").cwd || "";
} catch {
  cwd = "";
}
const root = process.env.CLAUDE_PROJECT_DIR || cwd || process.cwd();

const state = join(root, ".ai", ".kit-doctor.json");
if (!existsSync(state)) process.exit(0);

let manual = false;
try {
  manual = JSON.parse(readFileSync(state, "utf8")).manual_fix === true;
} catch {
  manual = false;
}

const context =
  "kit-doctor: otwarta partia zgłoszeń doctora w `.ai/.kit-doctor.json` → " +
  (manual
    ? "popraw wskazane pliki ręcznie i uruchom `kit-ai reload` (po naprawie plik znika)."
    : 'uruchom `@KIT_CMD_PREFIX@kit-project-edit "napraw zgłoszenia doctora"` (po naprawie plik znika).');

process.stdout.write(
  JSON.stringify({ hookSpecificOutput: { hookEventName: "SessionStart", additionalContext: context } }) + "\n"
);
