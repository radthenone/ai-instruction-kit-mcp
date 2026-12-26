# Model choice comes from one Profile block, `targets`; the old model keys are not read

Which model each kit agent runs on, and which model and options a T3 Code delegation receives, is recorded in one block of the Workspace Profile: `targets.<client>.<model tier>`. Each entry holds `providerInstanceId`, `model` and `options`. Bootstrap reads the block when it writes agent files for Claude Code, and the T3 night-run card reads it when it delegates a task. The `models:` block and the `t3.targets` block are not read. A Profile that still has either one fails reload with a message that names the migration. Before this decision the same choice came from both, and the two already disagreed: the kit's standard tier ran on `sonnet`, while T3's ran on `claude-haiku-5-5`. Design discussion and implementation: #515.

The model tiers are `light`, `standard` and `heavy`, which agent templates already set through `model-tier:`. Since #814 a Profile may also use `tiny` and `ultra`; a Client without them falls back to `light` and `heavy`. A tier with no entry writes no `model:`, so Claude Code picks the model through its subagent model order: a `model` passed on the Agent call, then `CLAUDE_CODE_SUBAGENT_MODEL` when set, otherwise the model of the agent that started it (the session model for a top-level subagent). "Session model" below means this default.

For Claude, bootstrap writes `model:` and `effort:` into the frontmatter of `.claude/agents/*.md` (and `disallowedTools: Write, Edit, MultiEdit, NotebookEdit` when `readonly: true`). By contrast, the `kit-ai` plugin skills under `.claude/skills/kit-ai/skills/*/SKILL.md` run inside the caller's main session rather than as spawned subagents, so they intentionally omit `model:`, `effort:`, `readonly:` and `disallowedTools:` and inherit the active session model and effort. The exceptions are `issue-stats` and `pr-stats`: they need neither the conversation nor delegation, so they get `context: fork` with `background: false`, and `model:` and `effort:` from their tier. The fork runs in its own context, so the switch does not rewrite the thread's prompt cache. A forked skill cannot ask the user questions, so interactive commands and orchestrators stay in the main session. For OpenCode, bootstrap writes `model: <provider/model>#<variant>` into `.opencode/commands/kit-ai/*.md` (komendy kitu pod prefiksem `kit-ai`, #527), because OpenCode takes the variant as a suffix on the model name and has no separate key; without a `variant` option it writes the plain `model: <provider/model>`. Codex and Antigravity get no files; their targets are used only by T3 Code.

Options are written inline as `options: [{ id, value }]`, the shape T3 Code uses. The parser reads that without PyYAML, because bootstrap runs on the system Python.

Structural errors in the block stop reload with a message that names the entry: an unknown client or tier, a field other than `providerInstanceId`, `model` or `options`, an entry without `providerInstanceId`, an empty `model`, options written outside the inline form, and an agent in two tiers. The kit does not yet validate option values (for example the Claude `effort` level); a value is written as given. [ADR-0004](0004-unknown-decisions-are-reported-not-fatal.md) still covers unrecognised decisions elsewhere in the Profile.

[ADR-0013](0013-agent-classification-and-ponytail-matcher.md) is unchanged. It makes the agent `classification` a required field that fails bootstrap and reload when missing. Model tiers are optional, and a missing one has a safe default, the session model, so that stricter rule does not apply to them.

Takeover, retired in #778: a fourth tier, `takeover`, used to hold the model that took over a ticket after the headless executor hit its limit. After [ADR-0022](0022-issue-run-keeps-plan-and-state-in-code.md) nothing read it. On a provider limit `issue-run` takes the next entry of the ticket's target chain, and when the chain is empty or used up it pauses the ticket until the limit resets (`kit-ai run limit`). The parser skips a `targets.<client>.takeover` entry without an error, so an older Profile still reloads; the entry has no effect.

Another client first, added in #840: `issue-run --with <client>` starts implementation on `targets.<client>.<tier>` for any key of `targets` (`agy` means `antigravity`) and for every size. A tier the client does not have keeps the usual chain and adds one line to the plan and the report; a client missing from `targets` is a plan error. The code appends the chain the ticket would have had without the flag, so the Profile does not repeat Claude entries under other clients, and `sizes` still names tiers only. `--impl` wins over the flag. A provider limit belongs to an account, not to a session: `kit-ai run limit --reason limit` records it in `~/.cache/kit-ai/provider-limits.json`, keyed by `providerInstanceId` (for opencode also by the model's vendor, for Antigravity also by the model family, `gemini` or `3p`, because each has its own quota), and every run on that machine skips the matching entries until the limit ends. A chain that stays on one account therefore pauses on a limit instead of trying its next entry. In T3 Code, starting a run with `--with agy` also reads `t3 usage limits` once and records an exhausted Antigravity limit in the same file; when that read fails, the run starts without it.

Clean Slate, superseded by [ADR-0022](0022-issue-run-keeps-plan-and-state-in-code.md): the rest of this paragraph is kept as history. `night-run.clean-slate` stays a separate, explicit override outside `targets`. If its model is unavailable, the orchestrator uses the model from `targets.<client>.standard`, where `<client>` comes from clean-slate's `provider` through the provider table in the T3 card (`claudeAgent` → `claude`, and so on); a provider missing from that table makes the ticket needs-human. It keeps the effort set in clean-slate, and records the switch in the night report. If its provider is unavailable, the ticket becomes needs-human.

Naming follows [CONTEXT.md](../../CONTEXT.md): a **model tier** is not a **Tier** (the product layer), a **model alias** is a Claude Code name and not an **Alias**, and a **provider option** in `options` is not a **Variant**.

## Considered Options

Keeping the old keys as a fallback would keep two places a choice can come from. That is the argument [ADR-0007](0007-the-workspace-profile-is-the-only-configuration.md) makes against Presets, and it applies here too.

Reporting an old key as a notice and reading nothing from it was the first choice, and it was replaced. A repo could then run silently on the session model, or on a provider default, without anyone noticing. Reload now fails on an old key, with a message that names the migration. It fails in that one repo only, and it does not rewrite the Profile.

Rewriting old keys into `targets` on reload was rejected. The README says reload leaves the model block alone, and Profile changes go through `/kit-project-edit` with a preview.

Flat option keys such as `effort: low` were rejected. The inline `options` list maps one to one onto T3 Code's option shape.

A PyYAML parser was rejected. Bootstrap runs on the system Python, which may not have it.

## Consequences

A repo that still has `models:` or `t3.targets` fails reload until its Profile is migrated to `targets:` through `/kit-project-edit`. This is a visible change in behaviour, not a silent one. The kit's own repository is such a repo. Its Profile is migrated in the same change, through `/kit-project-edit`, so reload there does not fail.

The standard tier moves from `sonnet` to `claude-haiku-5-5` with effort `max`. Light agents get effort `low`. In the template defaults, the heavy agents, all `review-*` since #516, get effort `medium`, and `night-run` moved to the standard tier in #516. Existing Profiles with an `agents:` block keep their own assignments, so their `review-*` agents may still run on `standard` and their `night-run` on `heavy`. All of them previously inherited the session's effort.

`effort:` in agent frontmatter is documented, but the environment variable `CLAUDE_CODE_EFFORT_LEVEL` overrides it. Users who set that variable get its level instead of the Profile's.

In Claude Code, invoking a kit command as a subagent (`.claude/agents/*.md` via `Agent`) applies `model:`, `effort:` and (for `readonly: true` agents) `disallowedTools:`. Invoking it as a plugin skill (`.claude/skills/kit-ai/skills/*/SKILL.md` via `/kit-ai:<name>`) runs it in the main session with the session's model and effort, except the forked `issue-stats` and `pr-stats`, which use their tier.

The headless checker (#397) reads `targets.claude.light.model` from the Profile. Without that entry it is disabled, and the night report says so.
