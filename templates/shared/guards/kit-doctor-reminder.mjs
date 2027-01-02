#!/usr/bin/env node
/**
 * Hook SessionStart (#269): przypomnienie o otwartej partii doctora.
 *
 * `kit-ai reload` zapisuje zgłoszenia do naprawy w `.ai/.kit-doctor.json`, a `@KIT_CMD_PREFIX@kit-check`
 * albo tryb C `@KIT_CMD_PREFIX@kit-project-edit` po naprawie plik usuwa. Dopóki plik jest, agent dostaje
 * raz na sesję (SessionStart) jedną linię kontekstu z poleceniem naprawy. Bez pliku — cisza.
 * `manual_fix` / `has_kit_check` w pliku oznaczają brak komend naprawy w `commands:` Profilu (#866, #914).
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

let stateData = {};
try {
  stateData = JSON.parse(readFileSync(state, "utf8")) || {};
} catch {
  stateData = {};
}
const manual = stateData.manual_fix === true;
const hasCheck = stateData.has_kit_check === true || (!manual && stateData.has_kit_check !== false);

const cleanReq =
  "na czystym drzewie bez lokalnych commitów na bazie (zmiany: osobny branch → PR → merge → powrót na bazę i pull, albo je odłóż)";
let action;
if (hasCheck && !manual) {
  action =
    `zaproponuj użytkownikowi \`@KIT_CMD_PREFIX@kit-check\` ${cleanReq} (albo z podglądem: \`@KIT_CMD_PREFIX@kit-project-edit "napraw zgłoszenia doctora"\`; nie uruchamiaj \`kit-check\` sam — po naprawie plik znika).`;
} else if (hasCheck) {
  action =
    `zaproponuj użytkownikowi \`@KIT_CMD_PREFIX@kit-check\` ${cleanReq} (nie uruchamiaj \`kit-check\` sam — po naprawie plik znika).`;
} else if (!manual) {
  action = 'uruchom `@KIT_CMD_PREFIX@kit-project-edit "napraw zgłoszenia doctora"` (po naprawie plik znika).';
} else {
  action = "popraw wskazane pliki ręcznie i uruchom `kit-ai reload` (po naprawie plik znika).";
}

const context = "kit-doctor: otwarta partia zgłoszeń doctora w `.ai/.kit-doctor.json` → " + action;

process.stdout.write(
  JSON.stringify({ hookSpecificOutput: { hookEventName: "SessionStart", additionalContext: context } }) + "\n"
);
