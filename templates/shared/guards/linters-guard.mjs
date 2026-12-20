#!/usr/bin/env node
/**
 * Guard: format + lint edytowanego pliku (PostToolUse: Edit|Write|MultiEdit|NotebookEdit).
 *
 * Najpierw format (naprawia, co się da automatycznie), potem lint (zgłasza resztę).
 * Wynik lintu wraca do modelu jako `additionalContext`, więc kolejny krok agenta
 * widzi błędy i sam je naprawia. To feedback, nie bramka: PostToolUse nie cofnie
 * zapisu, więc exit zawsze 0 i nigdy nie blokujemy narzędzia.
 *
 * Opt-in per repo: narzędzie odpala się tylko, gdy w repo jest jego config
 * i binarka jest dostępna. Bez configu — cisza. Tylko edytowany plik.
 * Formatowanie wymaga, by repo je egzekwowało (#756): ruff format tylko przy
 * [tool.ruff.format] / [format] w ruff.toml / `ruff format` w CI; prettier tylko przy
 * configu, kluczu "prettier" w package.json albo `prettier --check` w CI lub skryptach.
 * Sam [tool.ruff] (lint) nie włącza formatu — inaczej edycja w niesformatowanym repo
 * przepisuje cały plik i zaśmieca diff.
 *
 *   .py                          ruff format  → ruff check     ruff.toml / .ruff.toml / [tool.ruff] (format: patrz niżej)
 *   .ts .tsx .js .jsx .mjs .cjs  prettier     → eslint         .prettierrc* / prettier.config.* ; eslint.config.* / .eslintrc*
 *   .css .scss .html .json .md   prettier                      .prettierrc* / prettier.config.*
 *   .yaml .yml                   prettier     → yamllint       (yamllint tylko gdy .yamllint*)
 *   .toml                        prettier                      tylko gdy config prettiera wspomina toml
 *   .sh .bash                                 → shellcheck     .shellcheckrc
 *   Dockerfile*                               → hadolint       .hadolint.yaml / .hadolint.yml
 *   .ipynb                       pomijamy
 *
 * Binarka: node_modules/.bin → .venv/Scripts | .venv/bin → PATH. Brak → pomiń cicho.
 * Stdout skrócony do `plik:linia: komunikat`, max 30 linii. Timeout 20 s łącznie.
 */
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { basename, dirname, extname, join, relative, resolve, sep } from "node:path";

const MAX_LINES = 30;
const TIMEOUT_MS = 20000;
const started = Date.now();

const read = (p) => {
  try {
    return readFileSync(p, "utf8");
  } catch {
    return "";
  }
};

function repoRoot(from) {
  let dir = from;
  for (;;) {
    if (existsSync(join(dir, ".git"))) return dir;
    const up = dirname(dir);
    if (up === dir) return null;
    dir = up;
  }
}

const anyExists = (root, names) => names.some((n) => existsSync(join(root, n)));
const anyGlob = (root, prefix) => {
  try {
    return readdirSync(root).some((n) => n.startsWith(prefix));
  } catch {
    return false;
  }
};

const PRETTIER_CFG = [".prettierrc", ".prettierrc.json", ".prettierrc.yaml", ".prettierrc.yml", ".prettierrc.js", ".prettierrc.cjs", ".prettierrc.mjs", ".prettierrc.toml", "prettier.config.js", "prettier.config.cjs", "prettier.config.mjs"];
const ESLINT_CFG = ["eslint.config.js", "eslint.config.mjs", "eslint.config.cjs", "eslint.config.ts", ".eslintrc", ".eslintrc.js", ".eslintrc.cjs", ".eslintrc.json", ".eslintrc.yaml", ".eslintrc.yml"];

function ciText(root) {
  const dir = join(root, ".github", "workflows");
  try {
    return readdirSync(dir).map((n) => read(join(dir, n))).join("\n");
  } catch {
    return "";
  }
}
function hasPrettier(root) {
  if (anyExists(root, PRETTIER_CFG)) return true;
  let pkg = {};
  try {
    pkg = JSON.parse(read(join(root, "package.json")) || "{}");
  } catch {
    pkg = {};
  }
  const scripts = Object.values(pkg.scripts || {}).join("\n");
  return Boolean(pkg.prettier) || /prettier\b[^\n]*(--check|\s-c\b)/.test(`${scripts}\n${ciText(root)}`);
}
function ruffFormats(root) {
  const ruffToml = read(join(root, "ruff.toml")) + read(join(root, ".ruff.toml"));
  return (
    read(join(root, "pyproject.toml")).includes("[tool.ruff.format]") ||
    /^\[format\]/m.test(ruffToml) ||
    /ruff\s+format/.test(ciText(root))
  );
}
function hasRuff(root) {
  return anyExists(root, ["ruff.toml", ".ruff.toml"]) || read(join(root, "pyproject.toml")).includes("[tool.ruff");
}

// Binarka: lokalna z repo przed globalną z PATH. Zwraca [cmd, prefixArgs] albo null.
function bin(root, name) {
  const win = process.platform === "win32";
  const candidates = [
    join(root, "node_modules", ".bin", win ? `${name}.cmd` : name),
    join(root, ".venv", "Scripts", `${name}.exe`),
    join(root, ".venv", "bin", name),
  ];
  for (const c of candidates) if (existsSync(c)) return [c, []];
  if (name === "ruff" && existsSync(join(root, "uv.lock"))) return ["uv", ["run", "--quiet", "ruff"]];
  return [name, []];
}

function run(root, name, args) {
  const left = TIMEOUT_MS - (Date.now() - started);
  if (left <= 0) return null;
  const [cmd, pre] = bin(root, name);
  try {
    return execFileSync(cmd, [...pre, ...args], {
      cwd: root,
      encoding: "utf8",
      timeout: left,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      shell: process.platform === "win32",
    });
  } catch (err) {
    // ENOENT = brak binarki → pomiń. Kod != 0 = lint znalazł problemy → wyjście jest wynikiem.
    if (err && err.code === "ENOENT") return null;
    if (err && (err.stdout || err.stderr)) return `${err.stdout || ""}${err.stderr || ""}`;
    return null;
  }
}

// `plik:linia: komunikat` — tylko linie z lokalizacją, żeby model dostał to, co da się naprawić.
function condense(text, file) {
  const rel = relative(process.cwd(), file) || basename(file);
  const out = [];
  for (const line of (text || "").split(/\r?\n/)) {
    const m = line.match(/^(.*?):(\d+)(?::(\d+))?[:\s-]+(.*)$/);
    if (m && m[4]) out.push(`${rel}:${m[2]}: ${m[4].trim()}`);
    else if (/^\s*\d+:\d+\s+(error|warning)/.test(line)) out.push(`${rel}:${line.trim()}`);
    else if (/^(In|Line) .*line \d+/.test(line)) out.push(`${rel}: ${line.trim()}`);
  }
  return out;
}

let input = "";
process.stdin.on("data", (c) => (input += c));
process.stdin.on("end", () => {
  try {
    const raw = JSON.parse(input || "{}")?.tool_input;
    const target = raw?.file_path || raw?.notebook_path;
    if (!target || !existsSync(target)) return;
    const file = resolve(target);
    const root = repoRoot(dirname(file));
    if (!root || !file.startsWith(root + sep)) return;

    const ext = extname(file).toLowerCase();
    const name = basename(file);
    const problems = [];
    const ran = [];

    if (ext === ".ipynb") return;

    if (ext === ".py" && hasRuff(root)) {
      if (ruffFormats(root)) {
        run(root, "ruff", ["format", "--quiet", file]);
        ran.push("ruff format");
      }
      const out = run(root, "ruff", ["check", "--output-format", "concise", "--no-fix", file]);
      ran.push("ruff check");
      problems.push(...condense(out, file));
    }

    const web = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"];
    const prettierOnly = [".css", ".scss", ".html", ".json", ".md", ".yaml", ".yml"];
    const wantsPrettier = web.includes(ext) || prettierOnly.includes(ext) || (ext === ".toml" && /toml/i.test(PRETTIER_CFG.map((f) => read(join(root, f))).join("")));

    if (wantsPrettier && hasPrettier(root)) {
      run(root, "prettier", ["--write", "--log-level", "warn", file]);
      ran.push("prettier");
    }
    if (web.includes(ext) && anyExists(root, ESLINT_CFG)) {
      const out = run(root, "eslint", ["--format", "unix", "--no-fix", file]);
      ran.push("eslint");
      problems.push(...condense(out, file));
    }
    if ((ext === ".yaml" || ext === ".yml") && anyGlob(root, ".yamllint")) {
      const out = run(root, "yamllint", ["-f", "parsable", file]);
      ran.push("yamllint");
      problems.push(...condense(out, file));
    }
    if ((ext === ".sh" || ext === ".bash") && existsSync(join(root, ".shellcheckrc"))) {
      const out = run(root, "shellcheck", ["-f", "gcc", file]);
      ran.push("shellcheck");
      problems.push(...condense(out, file));
    }
    if (/^Dockerfile/i.test(name) && anyExists(root, [".hadolint.yaml", ".hadolint.yml"])) {
      const out = run(root, "hadolint", ["--no-color", file]);
      ran.push("hadolint");
      problems.push(...condense(out, file));
    }

    if (!ran.length || !problems.length) return;

    const shown = problems.slice(0, MAX_LINES);
    const more = problems.length > shown.length ? `\n… i ${problems.length - shown.length} więcej` : "";
    const context = `linters-guard: ${problems.length} problem(ów) w ${relative(root, file)} (${ran.join(", ")}):\n${shown.join("\n")}${more}`;
    process.stdout.write(
      JSON.stringify({ hookSpecificOutput: { hookEventName: "PostToolUse", additionalContext: context } }) + "\n"
    );
  } catch {
    // Feedback jest best-effort — awaria hooka nie może przerwać sesji.
  }
});
