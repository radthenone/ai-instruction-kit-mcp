# Triage Labels

The skills speak in terms of five canonical triage roles. This file maps those roles to the actual label strings used in this repo's issue tracker.

| Label in mattpocock/skills | Label in our tracker | Meaning                                  |
| -------------------------- | -------------------- | ---------------------------------------- |
| `needs-triage`             | `needs-triage`       | Maintainer needs to evaluate this issue  |
| `needs-info`               | `needs-info`         | Waiting on reporter for more information |
| `ready-for-agent`          | `ready-for-agent`    | Fully specified, ready for an AFK agent  |
| `ready-for-human`          | `ready-for-human`    | Requires human implementation            |
| `wontfix`                  | `wontfix`            | Will not be actioned                     |

When a skill mentions a role (e.g. "apply the AFK-ready triage label"), use the corresponding label string from this table.

Edit the right-hand column to match whatever vocabulary you actually use.

## Execution Condition Labels

Execution condition labels (`needs-local`) are distinct from triage state labels. A ticket can have both `ready-for-agent` and `needs-local` simultaneously (warunek wykonania, nie stan triage).

- `needs-local`: The ticket requires something neither the VPS nor the cloud can do: a device or emulator, manual UI checks, windows on the user's computer, hardware, local secrets, or a dependency/lockfile update that cannot be done on VPS.
  - On `Host: vps`, `/kit-ai:issue-run` skips this ticket (`skipped: needs-local`), unless it runs in T3 Code with `--local-env <environmentId>` (a linked local environment takes the ticket).
  - On `Host: local`, `/kit-ai:issue-run` processes it normally.
  - **Removal by user / zdjęcie etykiety przez użytkownika**: The user can instruct the agent to remove `needs-local` (or run `gh issue edit <N> --remove-label needs-local`). The next run on VPS will then pick up the ticket.
- **Cloud check instead of the label**: with `cloud_check: true` in the Profile, a criterion that needs Docker, a build or e2e does not need `needs-local`. Put the commands in the issue body, one per line, no secrets, and keep the heading in Polish (the plan looks for it):

  ````markdown
  ## Sprawdzenie w chmurze

  ```bash
  docker compose up -d db && uv run pytest -m integration
  ```
  ````

  On `Host: vps`, `/kit-ai:issue-run` runs them with `kit-ai cloud run` on the last PR commit and does not merge without a green result. On `Host: local`, or without the key, the section has no effect.
