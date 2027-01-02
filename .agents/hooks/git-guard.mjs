#!/usr/bin/env node
/**
 * Guard: destrukcyjne komendy gita i shella (PreToolUse: Bash).
 *
 * Polityka zna tylko dwie odpowiedzi — allow albo deny. Nigdy `ask`: w auto mode
 * `ask` z hooka blokuje tak samo jak prompt, więc bramka, która pyta, nie jest
 * automatyczna. Co nie jest na liście deny, przechodzi. ADR 0006.
 *
 * Deny:
 *   - git reset --hard
 *   - git clean z flagą -f
 *   - force push na main/master/dev (--force, --force-with-lease, -f, +refspec)
 *   - git push (bez force) na main/master/dev — workflow to PR
 *   - git branch -D
 *   - git checkout .  /  git checkout -- <cokolwiek>
 *   - git commit z Kit Copy, której hash różni się od Bootstrap Stamp (ręczna edycja, ADR-0020)
 *   - rekursywne rm na szerokiej ścieżce (~, /, .., katalog domowy, goły dysk)
 *   - mutacja, sed -i albo redirect z celem w katalogu systemowym
 *     (~/.ssh, C:\Windows, Program Files, /etc, ~/.claude/settings*.json)
 *
 * Allow (świadomie): git stash, git restore, git commit --no-verify, find -delete,
 * rm -rf wewnątrz repo, każda inna mutacja poza repo — git odzyska to, co w repo,
 * a poza repo pilnujemy tylko katalogów systemowych i sekretów (sensitive-files-guard).
 *
 * Kontrakt: Claude Code (`hookSpecificOutput.permissionDecision`). Pozostali
 * klienci przez `invoke-hook.js --to <klient>`. Wejście: `.tool_input.command` albo `.command`.
 */
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join, posix, resolve } from "node:path";

const emit = (permissionDecision, permissionDecisionReason) => {
  process.stdout.write(
    JSON.stringify({
      hookSpecificOutput: { hookEventName: "PreToolUse", permissionDecision, permissionDecisionReason },
    }) + "\n"
  );
  process.exit(0);
};
const deny = (reason) => emit("deny", `git-guard: ${reason}`);
// Brak dopasowania = cisza: jawne `allow` pomija w Claude Code pytanie o uprawnienia (ADR-0006).
const allow = () => process.exit(0);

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
  // Nieczytelny payload: nie wiemy, co byśmy przepuścili. Fail-closed.
  deny("nieczytelny payload hooka");
}

const command = String(payload.command || (payload.tool_input || {}).command || "");
if (!command.trim()) allow();

// Jedna spacja między tokenami — wzorce niżej zakładają `[ ]`, nie `\s+`.
const collapse = (text) => text.replace(/[\r\n\t]+/g, " ").replace(/ {2,}/g, " ").trim();
// Powłoka czytająca heredoc wykonuje jego treść, nawet przy `<<'EOF'`.
const SHELL_WORD = /(^|[\s;&|(])(bash|sh|zsh|dash|ksh|ssh|eval)(\s|$)/;

// Treść, której bash nie wykonuje, to dane (#206): ciało heredoca z cytowanym
// ogranicznikiem i pojedyncze apostrofy. Dlatego wzorce komend gita liczymy na `code`.
// `cmd` (bez ciała heredoca) zostaje dla celów mutacji: ścieżka w apostrofach to dalej
// ścieżka. Skrypty `bash -c '…'` / `eval '…'` są wykonywane — dokładamy je do `code`.
const commandNoHeredoc = stripHeredocs(command);
const executed = [commandNoHeredoc, ...shellScripts(commandNoHeredoc)].map(stripSingleQuotes);
const code = collapse(executed.flatMap((s) => [expandBackticks(s, ""), expandBackticks(s, " ")]).join(" ; "));
const cmd = collapse(commandNoHeredoc);
const cmdBackticks = [" ", ""].map((pad) => collapse(expandBackticks(commandNoHeredoc, pad)));
const has = (re) => new RegExp(re, "i").test(cmd);

// Granica tokenu komendy: początek, spacja albo separator shella. `rtk git push`
// też łapie — prefiks rtk jest przed `git`, nie w środku.
const B = "(^|[ ;&|(])";

// Usuń ciało heredoca z cytowanym ogranicznikiem (`<<'EOF'`, `<<"EOF"`, `<<-'EOF'`),
// gdy nie czyta go powłoka — bash nie wykonuje go jako komend (#206). Ciało bez
// cytatu zostaje, bo bash wykonuje w nim `$( … )` i backticki; apostrofy w nim to
// zwykłe znaki, więc je gasimy. `<<` liczymy tylko poza cudzysłowami.
function stripHeredocs(text) {
  const HEREDOC = /^<<(-?)[ \t]*(['"]?)([A-Za-z_][A-Za-z0-9_]*)\2/;
  let out = "";
  let quote = "";
  let lineStart = 0;
  let pending = [];
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (quote) {
      out += c;
      if (c === "\\" && quote !== "'" && i + 1 < text.length) {
        out += text[i + 1];
        i += 2;
        continue;
      }
      if (c === quote.slice(-1)) quote = "";
      i += 1;
      continue;
    }
    if (c === "\\" && i + 1 < text.length) {
      out += text.slice(i, i + 2);
      i += 2;
      continue;
    }
    if (c === "$" && text[i + 1] === "'") {
      quote = "$'";
      out += "$'";
      i += 2;
      continue;
    }
    if (c === "'" || c === '"') {
      quote = c;
      out += c;
      i += 1;
      continue;
    }
    const h = text.startsWith("<<", i) && text[i + 2] !== "<" ? HEREDOC.exec(text.slice(i)) : null;
    if (h) {
      const lineEnd = text.indexOf("\n", i);
      const line = text.slice(lineStart, lineEnd < 0 ? text.length : lineEnd);
      pending.push({ tabs: h[1] === "-", delim: h[3], quoted: h[2] !== "", shell: SHELL_WORD.test(line) });
      out += h[0];
      i += h[0].length;
      continue;
    }
    out += c;
    i += 1;
    if (c !== "\n") continue;
    for (const p of pending) {
      while (i < text.length) {
        const end = text.indexOf("\n", i);
        const next = end < 0 ? text.length : end + 1;
        const line = text.slice(i, next);
        if (p.shell) out += line;
        else if (!p.quoted) out += line.replace(/['"]/g, " ");
        i = next;
        const bare = line.replace(/\r?\n$/, "");
        if ((p.tabs ? bare.replace(/^\t+/, "") : bare) === p.delim) break;
      }
    }
    pending = [];
    lineStart = i;
  }
  return out;
}

// Skrypty przekazane powłoce w apostrofach albo cudzysłowach (`bash -c '…'`,
// `eval "…"`) — wykonywane, więc sprawdzamy je jak zwykłą komendę.
function shellScripts(text) {
  const re = /(?:^|[\s;&|(])(?:(?:ba|z|da|k)?sh(?:\s+-[A-Za-z]+)*\s+-[A-Za-z]*c[A-Za-z]*|eval)\s+(?:'([^']*)'|"((?:[^"\\]|\\.)*)")/g;
  return [...text.matchAll(re)].map((m) => m[1] ?? m[2]);
}

// Podstawienie backticków (#349): bash zastępuje `…` jego treścią. Liczymy dwa warianty:
// bez odstępu (`r\`\`m` skleja się w `rm`) i z odstępem (przy `\\\`` przed słowem zostaje
// śmieć, więc `git` nie ma spacji przed sobą). Apostrofów nie ruszamy — w nich bash nie
// podstawia. Backticka nie robimy separatorem, bo rozciąłby zewnętrzną komendę.
function expandBackticks(text, pad) {
  return text.replace(/'[^']*'|`([^`]*)`/g, (m, body) => (body === undefined ? m : `${pad}${body}${pad}`));
}

// Zamień treść pojedynczych apostrofów (także `$'…'`) na spację — bash nie wykonuje
// w nich komend ani podstawień, więc zawarty tam tekst nie jest komendą (#206).
// Wyjątek: pojedyncze słowo (`'master'`) to zwykły argument — zostaje bez apostrofów,
// żeby `git push origin 'master'` dalej był pushem na master.
// Podwójne cudzysłowy zostają: bash wykonuje w nich `$( … )` i backticki.
function stripSingleQuotes(text) {
  let out = "";
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (c === '"') {
      let j = i + 1;
      while (j < text.length && text[j] !== '"') j += text[j] === "\\" ? 2 : 1;
      out += text.slice(i, j + 1);
      i = j + 1;
      continue;
    }
    if (c === "$" && text[i + 1] === "'") {
      let j = i + 2;
      while (j < text.length && text[j] !== "'") j += text[j] === "\\" ? 2 : 1;
      out += " ";
      i = j + 1;
      continue;
    }
    if (c === "'") {
      let j = text.indexOf("'", i + 1);
      if (j < 0) j = text.length;
      const inner = text.slice(i + 1, j);
      out += /^[A-Za-z0-9_.\/:@+=,-]*$/.test(inner) ? inner : " ";
      i = j + 1;
      continue;
    }
    if (c === "\\" && i + 1 < text.length) {
      out += text.slice(i, i + 2);
      i += 2;
      continue;
    }
    out += c;
    i += 1;
  }
  return out;
}

// --- git push ----------------------------------------------------------------

// Reguły push sprawdzamy per segment komendy — `git log origin/master` albo
// `rm -f` obok pusha na feature branch to nie push na master ani force.
const segments = code.split(/&&|\|\||[;&|()]/).map((s) => s.trim());
// Gałąź z payloadu albo GIT_BRANCH (replay retro), inaczej z gita w `cwd` hooka — żywy hook
// i replay decydują wtedy tak samo (#409). Git tylko przy zwykłym pushu; błąd = brak gałęzi.
let branchCache;
function currentBranch() {
  if (branchCache !== undefined) return branchCache;
  const given = String(payload.branch || process.env.GIT_BRANCH || "").trim();
  if (given) return (branchCache = given);
  const r = spawnSync("git", ["branch", "--show-current"], {
    cwd: payload.cwd || process.cwd(),
    encoding: "utf8",
    timeout: 3000,
    windowsHide: true,
  });
  return (branchCache = r.status === 0 ? String(r.stdout || "").trim() : "");
}

function targetsProtectedRef(has, seg) {
  const checks = [
    "origin[ ]+\\+?(main|master|dev)([ ]|$|:)",
    "origin/\\+?(main|master|dev)([ ]|$|:)",
    "upstream[ ]+\\+?(main|master|dev)([ ]|$|:)",
    "(^|[ ])\\+(main|master|dev)([ ]|$|:)",
    "(^|[ ])\\+refs/heads/(main|master|dev)([ ]|$|:)",
    "HEAD:\\+?(main|master|dev)([ ]|$)",
    "\\+[^ ]+:(main|master|dev)([ ]|$)",
    "refs/heads/\\+?(main|master|dev)([ ]|$|:)",
    "[^/+]:(main|master|dev)([ ]|$)",
    // `git push main` / `git push <remote-or-url> main` — ostatni refspec.
    "git[ ]+push([ ]+-[^ ]+)*[ ]+\\+?(main|master)[ ]*$",
    "git[ ]+push([ ]+-[^ ]+)*[ ]+[^ ]+[ ]+\\+?(main|master)[ ]*$",
    // `dev` jako ostatni refspec tylko po origin/upstream albo URL — gołe
    // `git push dev` to remote o nazwie dev, nie branch.
    "git[ ]+push([ ]+-[^ ]+)*[ ]+(origin|upstream)[ ]+\\+?dev[ ]*$",
    "git[ ]+push([ ]+-[^ ]+)*[ ]+[^ ]+[/:][^ ]*[ ]+\\+?dev[ ]*$",
  ];
  if (checks.some(has)) return true;
  const m = seg.match(/(?:^|[ ])git[ ]+push\b(.*)$/i);
  if (!m || !["main", "master", "dev"].includes(currentBranch())) return false;
  const tokens = m[1].trim().split(/\s+/).filter((t) => t && !t.startsWith("-"));
  // `git push` / `git push <remote>` wypycha bieżącą gałąź; dalej liczy się pierwszy refspec.
  if (tokens.length <= 1) return true;
  const ref = tokens[1];
  return ["main", "master", "dev"].some((p) => ref === p || ref.endsWith("/" + p) || ref.endsWith(":" + p));
}

for (const seg of segments) {
  const hasIn = (re) => new RegExp(re, "i").test(seg);
  if (!hasIn(`${B}git[ ]+push([ ]|$)`) || !targetsProtectedRef(hasIn, seg)) continue;
  const isForcePush =
    hasIn("--force([ =]|$)|--force-with-lease") ||
    hasIn("(^|[ ])-f([ ]|$)") ||
    // Plus-refspec musi być osobnym tokenem — URL git+https:// nie jest force.
    hasIn("(^|[ ])\\+[A-Za-z0-9_./:@-]+");
  deny(isForcePush ? "force push na main/master/dev" : "push na main/master/dev — otwórz PR z feature brancha");
}

// --- git: nieodwracalne ---------------------------------------------------------

const hasCode = (re) => new RegExp(re, "i").test(code);
// Token z podstawienia (`true`) może stać między `reset` a `--hard`.
if (hasCode(`${B}git[ ]+reset([ ]+[^ ]+)*[ ]+--hard`)) deny("git reset --hard — nieodwracalne, użyj git stash albo nowego brancha");
if (hasCode(`${B}git[ ]+clean[ ].*-[a-zA-Z]*f`)) deny("git clean -f — kasuje nieśledzone pliki bez odzysku");
// Wielkość litery ma znaczenie: -d kasuje tylko zmergowane, -D wszystko.
if (new RegExp(`${B}git[ ]+branch([ ]+[^ ]+)*[ ]+-D([ ]|$)`).test(code)) deny("git branch -D — użyj -d (tylko zmergowane)");
// Globalne opcje gita (`-C dir`, `--no-pager`, `-c k=v`) przed `checkout` nie omijają
// reguły. Argument opcji zaczynający się od `-` traktujemy jak kolejną opcję — bez tej
// granicy łańcuch samych flag dawał wykładniczy backtracking.
const checkoutDiscards = (seg) =>
  new RegExp(`(^|[ ])git( +-[^ ]+( +("[^"]*"|[^-][^ ]*))?)* +checkout[ ]+([^ ]+[ ]+)*(\\.|--)([ ]|$)`, "i").test(seg);
if (segments.some(checkoutDiscards)) {
  deny("git checkout . / checkout -- <ścieżka> — kasuje niezacommitowane zmiany; użyj git stash");
}

// --- git commit: ręcznie zmieniona Kit Copy (ADR-0020) --------------------------------

// Hash jak `copy_hash` w src/guides/kit_copies.py: CRLF → LF, treść Project Block poza hashem.
// Latin-1 przenosi bajty 1:1, a znaczniki są ASCII, więc hash liczy się na tych samych bajtach.
const PROJECT_BLOCK = /(<!-- project:[\w-]+ -->)[\s\S]*?(<!-- \/project:[\w-]+ -->)/g;
const copyHash = (bytes) =>
  createHash("sha256")
    .update(Buffer.from(bytes.toString("latin1").replace(/\r\n/g, "\n").replace(PROJECT_BLOCK, "$1$2"), "latin1"))
    .digest("hex");

const GIT_OPTS = String.raw`( +-[^ ]+( +("[^"]*"|[^-][^ ]*))?)*`;
const GIT_COMMIT = new RegExp(`${B}git${GIT_OPTS} +commit([ ]|$)`, "i");
const GIT_ADD = new RegExp(`${B}git${GIT_OPTS} +add([ ]|$)`, "i");
// Separatory komend; `>&` i `&>` to przekierowania, a nie separator `&`.
const COMMAND_SEP = /&&|\|\||(?<![<>])&(?!>)|[;|()\r\n]/;
// Opcje z wartością: krótka litera w klastrze (`-qm msg`) albo długa bez `=` (`--message x`).
const SHORT_WITH_VALUE = "mFCct";
const LONG_WITH_VALUE = new Set([
  "--message", "--file", "--author", "--date", "--template", "--cleanup", "--trailer", "--fixup",
  "--squash", "--reuse-message", "--reedit-message", "--chmod", "--pathspec-from-file",
]);
const unquote = (s) => s.replace(/^["']|["']$/g, "");
// Git w katalogu `cwd` bez powłoki, z limitem czasu.
const gitRun = (cwd, args) => spawnSync("git", args, { cwd, timeout: 5000, windowsHide: true, maxBuffer: 1 << 26 });

// Stamp: `copies` = {ścieżka: hash}. Brak albo zły plik to nieznany stan → brak wpisów → allow (ADR-0006).
function stampCopies(root) {
  try {
    const { copies } = JSON.parse(readFileSync(join(root, ".ai", ".kit-bootstrap.json"), "utf8"));
    return copies && typeof copies === "object" && !Array.isArray(copies) ? copies : {};
  } catch {
    return {};
  }
}

// Argumenty po `commit` albo `add`: flagi zakresu i pathspecy. Przekierowania pominięte, cytaty zdjęte.
function parseGitArgs(rest) {
  const text = rest
    .replace(/(^|\s)\d*&?[<>]+&?\S*/g, " ")
    .replace(/'([^']*)'|"([^"]*)"/g, (_, single, double) => {
      const quoted = single ?? double;
      return /^\S+$/.test(quoted) ? quoted : " Q ";
    });
  const tokens = text.trim().split(/ +/).filter(Boolean);
  const out = { all: false, update: false, fromFile: false, specs: [] };
  for (let i = 0; i < tokens.length; i++) {
    const t = tokens[i];
    if (t === "--") {
      out.specs.push(...tokens.slice(i + 1));
      break;
    }
    if (t.startsWith("--")) {
      const name = t.split("=")[0];
      if (LONG_WITH_VALUE.has(name) && !t.includes("=")) i++;
      if (name === "--pathspec-from-file") out.fromFile = true;
      if (name === "--all") out.all = true;
      if (name === "--update") out.update = true;
    } else if (t.startsWith("-") && t.length > 1) {
      for (let k = 1; k < t.length; k++) {
        if (SHORT_WITH_VALUE.includes(t[k])) {
          if (k === t.length - 1) i++;
          break;
        }
        if (t[k] === "a") out.all = true;
        if (t[k] === "u") out.update = true;
      }
    } else {
      out.specs.push(t);
    }
  }
  return out;
}

// Pathspec z komendy (względem katalogu z `cd` / `git -C`) → ścieżka względem korzenia repo.
// `null` = dopasuj wszystko: korzeń (`.`), `:/`, pathspec magiczny albo glob (konserwatywnie).
function rootSpec(prefix, spec) {
  if (/[*?[\]]/.test(spec) || spec.startsWith(":")) return null;
  const path = posix.normalize(posix.join(prefix, spec)).replace(/\/+$/, "");
  return path === "" || path === "." ? null : path;
}
const specMatches = (rel, spec) => spec === null || rel === spec || rel.startsWith(`${spec}/`);

// Ścieżki Kit Copy, których hash różni się od Stampu, a treść trafi do tego commita. Z indeksu:
// pliki zastage'owane, których commit nie zastępuje. Z drzewa roboczego: pliki wybrane przez
// `commit -a`, pathspec commita albo `git add` w tej samej komendzie (także nieśledzone).
function handEditedKitCopies(ctx, commit, adds) {
  const copies = stampCopies(ctx.root);
  if (Object.keys(copies).length === 0) return [];
  const listed = (args) => {
    const r = gitRun(ctx.root, args);
    return r.status === 0 ? r.stdout.toString("utf8").split("\0").filter(Boolean) : [];
  };
  const tracked = listed(["diff", "--name-only", "-z"]);
  const untracked = listed(["ls-files", "--others", "--exclude-standard", "-z"]);
  const wanted = new Set();
  const pick = (pool, specs) => {
    for (const rel of pool) if (specs.some((spec) => specMatches(rel, spec))) wanted.add(rel);
  };
  if (commit.all || commit.fromFile) pick(tracked, [null]);
  pick(tracked, commit.specs);
  for (const add of adds) {
    const pool = add.update ? tracked : [...tracked, ...untracked];
    pick(pool, add.fromFile || add.specs.length === 0 ? [null] : add.specs);
  }
  const mismatch = (rel, bytes) => typeof copies[rel] === "string" && copyHash(bytes) !== copies[rel];
  const bad = [];
  for (const rel of listed(["diff", "--cached", "--name-only", "-z"])) {
    if (wanted.has(rel) || !Object.hasOwn(copies, rel)) continue;
    const blob = gitRun(ctx.root, ["cat-file", "blob", `:${rel}`]);
    if (blob.status === 0 && mismatch(rel, blob.stdout)) bad.push(rel);
  }
  for (const rel of wanted) {
    if (!Object.hasOwn(copies, rel)) continue;
    try {
      if (mismatch(rel, readFileSync(join(ctx.root, rel)))) bad.push(rel);
    } catch {
      // Usunięty w drzewie roboczym plik nie trafi do commita jako treść.
    }
  }
  return [...new Set(bad)];
}

// Repo i prefiks bieżącego katalogu (`docs/` w podkatalogu), zapamiętane per katalog.
const contextCache = new Map();
function contextAt(dir) {
  if (!contextCache.has(dir)) {
    const r = gitRun(dir, ["rev-parse", "--show-toplevel", "--show-prefix"]);
    const [root = "", prefix = ""] = r.status === 0 ? r.stdout.toString("utf8").split("\n").map((l) => l.trim()) : [];
    contextCache.set(dir, root ? { root, prefix } : null);
  }
  return contextCache.get(dir);
}

// Każdy `git commit` i `git add` w komendzie z katalogiem z jego `cd` / `git -C`. Źródła (komenda,
// `bash -c`, backticki) liczone osobno: `cd` z jednego źródła nie przechodzi do drugiego.
const adds = [];
const commits = [];
for (const source of [commandNoHeredoc, ...shellScripts(commandNoHeredoc), ...cmdBackticks]) {
  let here = payload.cwd || process.cwd();
  for (const raw of source.split(COMMAND_SEP)) {
    const seg = collapse(raw).trim();
    const cd = seg.match(/^cd +("[^"]*"|'[^']*'|[^ ]+)/);
    if (cd) {
      here = resolve(here, unquote(cd[1]));
      continue;
    }
    for (const [re, list] of [
      [GIT_ADD, adds],
      [GIT_COMMIT, commits],
    ]) {
      const m = re.exec(seg);
      if (!m) continue;
      const head = seg.slice(0, m.index + m[0].length);
      const dashC = head.match(/(^| )-C +("[^"]*"|'[^']*'|[^ ]+)/);
      const ctx = contextAt(dashC ? resolve(here, unquote(dashC[2])) : here);
      if (!ctx) continue;
      const args = parseGitArgs(seg.slice(head.length));
      list.push({ ...args, specs: args.specs.map((spec) => rootSpec(ctx.prefix, spec)), ctx });
    }
  }
}

// Każdy commit sprawdzany osobno; `add` z tego samego repo zmienia indeks przed nim, więc wchodzi do wyboru.
const checked = new Set();
for (const commit of commits) {
  const sameRepo = adds.filter((add) => add.ctx.root === commit.ctx.root);
  const key = JSON.stringify([commit.ctx.root, commit.all, commit.fromFile, commit.specs, sameRepo.map((a) => [a.update, a.fromFile, a.specs])]);
  if (checked.has(key)) continue;
  checked.add(key);
  const bad = handEditedKitCopies(commit.ctx, commit, sameRepo);
  if (bad.length) {
    deny(`Kit Copy ${bad.join(", ")}: ręczna zmiana, hash różny od Bootstrap Stamp — zmień w ai-instruction-kit-mcp, potem kit-ai reload.`);
  }
}

// --- rm rekursywne na szerokiej ścieżce -------------------------------------------

function broadPath(text) {
  const test = (re) => new RegExp(re, "i").test(text);
  return (
    test("(\\.\\.|/home/|/Users/|[$]HOME|~/)") ||
    test("[A-Za-z]:[\\\\/]+(Users|Windows|Program)") ||
    test("[ ][A-Za-z]:[\\\\/]*[ ]*$") ||
    test("[ ]/[ ]*$") ||
    test("(^|[ ])~([ ]|$)")
  );
}
const RM_RECURSIVE = `${B}rm[ ]+-[a-zA-Z]*r`;
if ([cmd, ...cmdBackticks].some((text) => new RegExp(RM_RECURSIVE, "i").test(text) && broadPath(text))) {
  deny("rekursywne kasowanie na szerokiej ścieżce (katalog domowy, dysk, ..)");
}

// --- mutacje w katalogach systemowych -----------------------------------------------

// Bezpieczne przekierowania: do /dev/null lub duplikacja deskryptora (2>&1, 1>&2, >&-).
// Nie modyfikują systemu plików (#331).
// Operator przekierowania: >, >>, >|, >&, 2>, 2>>, &>, &>> (wspólny dla trzech regexów).
const REDIRECT_OP = "(?:[0-9]+|&)?>[>|&]?";
const SAFE_REDIRECTS = new RegExp(
  `${REDIRECT_OP}[ ]*["']?/dev/null["']?(?=[ ]|[;&|)]|$)|[0-9]*>&(?:[0-9]+|-)(?=[ ]|[;&|)]|$)`,
  "gi",
);
const cmdClean = cmd.replace(SAFE_REDIRECTS, " ").replace(/ {2,}/g, " ").trim();
const hasClean = (re) => new RegExp(re, "i").test(cmdClean);

const MUTATING = `${B}(rm|mv|cp|install|ln|dd|shred|truncate|touch|mkdir|rmdir|chmod|chown|chgrp|tee|unlink)([ ]|$)`;
// Przekierowanie zapisu do ścieżki:
const REDIRECT_WRITE = `${REDIRECT_OP}[ ]*["']?[~/A-Za-z]`;
const mutates =
  hasClean(MUTATING) ||
  hasClean(`${B}sed[ ]+(-[a-zA-Z]*i|--in-place)`) ||
  hasClean(REDIRECT_WRITE);

if (mutates) {
  const home = (process.env.HOME || process.env.USERPROFILE || homedir() || "").replace(/\\/g, "/");
  const fold = (p) => (process.platform === "win32" ? p.toLowerCase() : p);
  const norm = (p) => {
    let s = p.replace(/^["']|["']$/g, "").replace(/\\/g, "/");
    if (s.startsWith("~")) s = home + s.slice(1);
    s = s.replace(/^\$HOME/, home).replace(/^\$\{HOME\}/, home);
    return fold(s.replace(/\/+$/, ""));
  };
  const winRoot = (process.env.SystemDrive || "C:").replace(/\\/g, "/");
  const protectedPrefixes = [
    `${home}/.ssh`,
    `${home}/.claude/settings.json`,
    `${home}/.claude/settings.local.json`,
    "/etc",
    `${winRoot}/windows`,
    `${winRoot}/program files`,
    `${winRoot}/program files (x86)`,
    (process.env.ProgramFiles || "").replace(/\\/g, "/"),
    (process.env["ProgramFiles(x86)"] || "").replace(/\\/g, "/"),
    (process.env.SystemRoot || "").replace(/\\/g, "/"),
  ]
    .filter(Boolean)
    .map(fold);

  for (const rawTok of cmdClean.split(" ")) {
    const tok = rawTok.replace(new RegExp(`^${REDIRECT_OP}`), "");
    if (tok.startsWith("-")) continue;
    // Tylko tokeny wyglądające na ścieżkę — reszta to argumenty, nie cele.
    if (!/^["']?([~/]|[A-Za-z]:[\\/]|\$\{?HOME)/.test(tok)) continue;
    const t = norm(tok);
    if (protectedPrefixes.some((p) => t === p || t.startsWith(p + "/"))) {
      deny(`zmiana w katalogu systemowym: ${tok}`);
    }
  }
}

allow();
