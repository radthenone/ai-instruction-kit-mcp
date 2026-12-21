#!/usr/bin/env node
/**
 * Guard: duży plik tekstowy czytasz zakresem (PreToolUse: Read).
 *
 * Reguła „duży plik czytasz zakresami” była tylko prozą w karcie ticketu i model ją
 * pomijał (#785): całe pliki po kilkaset linii przez Read bez `offset`/`limit` zostają
 * w kontekście i są czytane ponownie z cache przy każdym kolejnym wywołaniu do końca
 * sesji. rtk tego nie łapie, bo narzędzie Read omija hook Bash.
 *
 * Deny, gdy plik ma więcej niż `MAX_LINES` linii, a wywołanie nie ma ani `offset`,
 * ani `limit`. Powód podpowiada drogę: codegraph albo `grep -n`, potem zakres.
 * W nocy nikt nie odpowie na pytanie, więc deny z podpowiedzią, nie `ask` (ADR 0006).
 *
 * Bez decyzji (pusty stdout, nie `allow` — jawne allow zatwierdzałoby odczyt z
 * pominięciem pytania o zgodę): odczyt z zakresem, plik do progu, obrazy, PDF,
 * notebooki, pliki binarne (bajt NUL), brak pliku, katalog. Liczenie linii kończy
 * się po przekroczeniu progu, więc koszt nie rośnie z rozmiarem pliku.
 * Działa tak samo na każdym Hoście — to tylko odczyt kilkudziesięciu KB.
 *
 * Próg jest stałą: Profil nie ma miejsca na ustawienia guardów poza `server:`.
 *
 * Kontrakt: Claude Code. Wejście: `.tool_input.file_path`, `.offset`, `.limit`.
 */
import { closeSync, fstatSync, openSync, readFileSync, readSync } from "node:fs";
import { extname, resolve } from "node:path";

const MAX_LINES = 400;
const CHUNK = 64 * 1024;
// Read obsługuje je osobno (obraz, strony PDF, komórki notebooka) — nie liczymy linii.
const NON_TEXT = new Set([
  ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff", ".heic",
  ".pdf", ".ipynb",
]);

const deny = (reason) => {
  process.stdout.write(
    JSON.stringify({
      hookSpecificOutput: {
        hookEventName: "PreToolUse",
        permissionDecision: "deny",
        permissionDecisionReason: `read-range-guard: ${reason}`,
      },
    }) + "\n"
  );
  process.exit(0);
};

/**
 * Policz linie pliku, przerywając po przekroczeniu `cap`.
 *
 * Args:
 *   path: Ścieżka pliku.
 *   cap: Próg; wynik większy od niego oznacza „ponad próg”.
 *
 * Returns:
 *   number | null: Liczba linii (najwyżej `cap + 1`) albo null dla katalogu,
 *   pliku binarnego lub błędu odczytu.
 */
const countLines = (path, cap) => {
  let fd;
  try {
    fd = openSync(path, "r");
    if (!fstatSync(fd).isFile()) return null;
    const buf = Buffer.alloc(CHUNK);
    let newlines = 0;
    let last = -1;
    for (;;) {
      const n = readSync(fd, buf, 0, CHUNK, null);
      if (n === 0) break;
      const view = buf.subarray(0, n);
      if (view.includes(0)) return null;
      for (let i = view.indexOf(10); i !== -1; i = view.indexOf(10, i + 1)) newlines++;
      last = view[n - 1];
      if (newlines > cap) return cap + 1;
    }
    return newlines + (last !== -1 && last !== 10 ? 1 : 0);
  } catch {
    return null;
  } finally {
    if (fd !== undefined) closeSync(fd);
  }
};

let raw = "";
try {
  raw = readFileSync(0, "utf8");
} catch {
  raw = "";
}
if (raw.charCodeAt(0) === 0xfeff) raw = raw.slice(1);

let payload;
try {
  payload = JSON.parse(raw || "{}");
} catch {
  deny("nieczytelny payload hooka");
}

const input = payload.tool_input || {};
const filePath = String(input.file_path || "");
const ranged = input.offset != null || input.limit != null;

if (filePath && !ranged && !NON_TEXT.has(extname(filePath).toLowerCase())) {
  const lines = countLines(resolve(filePath), MAX_LINES);
  if (lines !== null && lines > MAX_LINES) {
    deny(
      `plik ma ponad ${MAX_LINES} linii — czytaj zakresem (\`offset\`/\`limit\`). ` +
        "Najpierw znajdź miejsce: `codegraph_context` / `codegraph_explore` albo `grep -n`, potem Read z zakresem."
    );
  }
}
