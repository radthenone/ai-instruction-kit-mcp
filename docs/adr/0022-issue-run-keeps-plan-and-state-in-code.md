# issue-run keeps plan and state in code, size picks review

`night-run` grew into a ~123 KB procedure in prose that every orchestrator and ticket session re-read: queue order, skip rules, model routing, round limits, Clean Slate, watchdog and the report were all reasoned out by the model on every turn. Nights burned tokens on bookkeeping, and minor review findings became new issues, which became new fixes (fix-of-fix loops; 46% of kit commits were `fix`).

We replaced it with `issue-run` (`night-run` stays as an alias). Everything that can be computed lives in the CLI: `kit-ai run plan|start|show|set|tick|report` owns the queue (topological over `blocked_by`), skip reasons, model targets with fallback chains, the `state.json` of a run, stuck detection and the report; `kit-ai gates` maps changed paths to checks from the overlay section `## Bramki po ścieżkach` and decides whether auto-merge is allowed (the never-auto-merge globs of ADR 0021). The procedure in prose only says when to call them.

The `size: S|M|L` label picks review, never the implementation model: implementation always runs on tier `standard`, because a weaker model makes more turns and more mistakes; S has no review agent, M one review on `standard`, L review on `heavy`. A profile block `sizes:` overrides the mapping. Review and CI get at most two fix rounds each. Review findings never open new issues: confirmed High/Medium go back to the ticket session, everything else goes into the PR body.

Retired with it: Clean Slate, `watchdog.sh` with cron, `night-run --parallel` (covered by `wave-run`), and the headless takeover path inside the procedure. In T3 Code the night tick is a `schedule_task` bound to the orchestrator thread and PRs are followed with `watch_pull_request`; the host must stay awake.
