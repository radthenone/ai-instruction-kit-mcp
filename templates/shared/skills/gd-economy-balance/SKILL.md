---
name: gd-economy-balance
description: Economy and balance - sources and sinks, currency flow, cost and tier curves, stat scaling, dominant strategies - with economy_sim.py (Monte Carlo per stage, x1.2 curve check). Use when changing gameplay numbers in data, designing a currency, cost or reward, or asking whether something is too easy, too hard or too strong. Not for when each system unlocks or difficulty pacing across chapters.
---

# GD Economy & Balance

Balance is *"making every choice worth considering"*: a dynamic equilibrium that depends on perception and changes over time. The goal is not to make everything equal. Read the project's docs (e.g. `.ai/project.md` or `docs/`) for the design intent, e.g. a "harsh" or "generous" economy, because that is the yardstick for judging the numbers.

## When not to use
- When content and systems appear over time (unlock order, difficulty *shape* across chapters) — handle pacing/progression separately.
- Whether players notice or understand the numbers — run UX review or playtesting (`web-game-playtest` for browser builds).
- Whether the game is fun at all — prototype and playtest first; balance cannot fix a flat loop.

## Tools
`<skill_dir>` is the directory containing this skill.
```bash
python -I <skill_dir>/scripts/economy_sim.py sim <model.json> --runs 2000   # Monte Carlo: sources → pool → sinks, per stage
python -I <skill_dir>/scripts/economy_sim.py curve 150 200 250 300 350       # compare growth between tiers against the ×1.2 rule
python -I <skill_dir>/scripts/economy_sim.py curve 10 20 45 --band 1.5 3     # another band (e.g. rare purchases)
python -I <skill_dir>/scripts/economy_sim.py growth --base 10 --rate 1.15 --levels 50   # exponential cost curve: doubling, explosion
```
Every command takes `--json` (for scripts) and `--strict` (exit 1 when a flag is raised); bad input exits 2.
Model format: see the script's docstring and [examples/sample_model.json](examples/sample_model.json). That example is for illustration only; **always use numbers taken from the real code**. Save the project's model under `<game_root>/docs/balance/` so it can be rerun later.

## Workflow

### 1. Define the balance question
Write it as one sentence, e.g. "In the mid-game, does the player have to drop one expense every stage?" or "Is a rare unit always better than 2 common units?". Pick the **balance type**: mathematical, perceived, strategic, or experiential.

### 2. Take real numbers from code, don't guess
Find every source, sink and formula in data/Resources and code. Record them as a **Source · Pool · Sink · Scarcity type** table, each number with its file:line. Search the codebase for every system that reads or changes the currency.

### 3. Model it
- **Economy:** write a JSON model and run `sim`. Read 3 metrics:
  - `deficit%`: the rate of being unable to pay mandatory costs.
  - `optional%`: the rate of being able to afford optional sinks.
  - The amount of currency carried into the next stage (p50).

  Starting point for a "harsh but fair" economy: deficit 5–20% on hard stages, optional 30–70%, and carry-over that does not grow steadily across every stage. This is a starting point for playtesting, not the truth.
- **Curves:** run `curve` for each tier sequence (rewards, prices, HP, power). The rule of thumb is roughly ×1.2 growth per tier. Jumps larger than ×1.3 should only be intentional (new chapter, boss encounter).
- **Power and choice:** write formulas and a tier table with columns cost · power · efficiency (power/cost). See [references/balance-math.md](references/balance-math.md) for diminishing returns, soft caps, sources/sinks, feedback loops.
- **Genre levers:** the usual knobs and failure signs for tower defense, RPG stats, roguelike loot, card games, survival/crafting and idle/prestige loops are in [references/genre-levers.md](references/genre-levers.md).
- **Bots on the real rules** (once the game has playable code): a JSON model drifts from the code; a bot harness does not. Run scripted strategies (an optimizer, a newcomer who makes common mistakes, a random player) through the real game logic on many fixed seeds, write one result table per run to a file, and compare before/after tables for every change. Bots find dominant strategies, death spirals and pacing numbers; they cannot tell you whether it is fun (playtesting; for browser builds use `web-game-playtest`).

### 4. Check for dominant strategies
- **Compare two competing options:** for each option, note power, limits and playstyle. Is any option practically mandatory? Is any option useless?
- List **positive feedback** loops (rich get richer) and **negative feedback** loops (catch-up mechanics). Flag any loop that could spiral out of control or be exploited.
- Prefer soft counters over hard blocks.

### 5. Propose changes
Build a table: Parameter · Old value · New value · File · Reason · Sim result before/after. **Change only one parameter group at a time** so the impact is measurable. Rerun the sim to prove the change hits the goal. Write to `<game_root>/docs/balance/<YYYY-MM-DD>-<topic>.md`. Record major balance decisions in the project's decision log / ADRs (e.g. `docs/adr/`).

### 6. Validate
Spreadsheet numbers are only hypotheses. Playtesting is needed to confirm them (focus on balance; for browser builds use `web-game-playtest`). If a formula changes, add or update tests.

## Checklist
- [ ] Every core option is worth choosing in *some context*
- [ ] No option is mandatory
- [ ] Can be countered with skill or planning
- [ ] Rewards are proportional to effort
- [ ] Still fair when the player fails (there is a way out of a losing spiral)
- [ ] Every source has a matching sink; carry-over does not inflate
- [ ] Numbers come from code with file:line, and the sim was rerun after changes
- [ ] Monetization does not break pillars: no pay-to-win, odds are disclosed

<!-- instruction-kit:managed domain-skill -->
