# Kit Copies are guarded by hashes in the Bootstrap Stamp, not by a sync branch

A Kit Copy changes only in the Kit; a hand edit in the Workspace is lost at the next Bootstrap and looks in the project's history like a local feature (#611). So the Bootstrap records in the Bootstrap Stamp the path and content hash of every Kit Copy it writes, with Project Blocks left out of the hash. The git Guard denies an agent's `git commit` when a staged Kit Copy differs from its recorded hash, with a message pointing to `ai-instruction-kit-mcp`, and `doctor` warns about the same difference by file name. The Guard allows when there is no Stamp or the file is not in it. The rule holds in the Kit's own repo too: edit `templates/`, then reload.

## Considered Options

- **A committed ownership file.** Rejected: a second list next to the Bootstrap's own output that every reload must keep in step; the Stamp already records what the Bootstrap wrote. The cost: the Stamp is gitignored, so a clone without a reload (CI, a colleague) has nothing to guard.
- **Live render at commit time.** Rejected: needs `kit-ai` on PATH, which the consuming repo does not guarantee (ADR-0011), and costs a render per commit.
- **Kit Copies allowed only on a `chore/*-sync-*kit*` branch.** Rejected: with hashes the branch adds nothing. A pure reload matches the Stamp on any branch; a hand edit does not match on any branch, the sync branch included.
- **A git pre-commit hook.** Rejected: outside the Guard's definition (it acts on the human, not the agent) and skipped by `--no-verify`. Every recorded hand edit (olivin-app, 2026-11-29) was an agent's commit.

## Consequences

- An unknown state allows, in line with ADR-0006: a deny without evidence would block every repo without the Kit.
- A pure reload passes the Guard, so keeping it out of a ticket's PR is the commit Command's job: it leaves changed Kit Copies unstaged, lists them and proposes a separate `chore: sync kit files` PR.
- The Guard reads the index (`git diff --cached`) and, for `git commit -a` or `git commit <paths>`, the tracked files in the working tree too.
- `doctor` also compares a differing Kit Copy with `HEAD` (#822); the Guard does not. A file that differs from `HEAD` gets its own warning. Files that match `HEAD` share one stale-Stamp warning that names up to five of them, because `doctor` cannot tell a reload committed from another worktree from a committed hand edit; it therefore says that a reload overwrites a hand edit.
- No "do not edit" header goes into Kit Copies (JSON and skill frontmatter take no comments): the Guard's deny message and `doctor` carry that information. Review Commands keep reading the whole `BUGBOT.md`: once hand edits are denied, its text outside Project Blocks is the Kit's.
- Machine-specific files (`.codex/config.toml`, `opencode.json`) are gitignored, so they never reach a commit and the Guard ignores them.
