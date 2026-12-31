# Feeding lessons back into this skill

For the end of a Standard or Production job, and for anyone proposing a change to this skill. The rules here came from failures in real builds; this is how the next project's failures get in without the skill bloating.

## 1. Capture, during the job

Keep a LESSONS.md at the project root, updated at each hand-back or result. Each lesson says:

- what happened, with the evidence (paths, numbers, the check that showed it);
- what to do next time;
- **(pending)** or **(unconfirmed)** until a result confirms it.

A second section lists suggested skill changes, each naming its target topic file. Keep research reports in the repo (`research/<topic>/`) and link them from the lessons that used them.

## 2. Generalize, at the end of the job

Rewrite each confirmed lesson without the project: no part, file or branch names, no run IDs, no one-off numbers except as "for example" evidence. Give each:

- **the principle**, as a short imperative;
- **the trigger**: when it applies ("a subject under about 10 cm", "a look with variants");
- **the check** that proves it, ideally one seen red on the defect (`trusting-checks.md`);
- **the evidence count**: "seen once, cost a build round", "seen twice".

For example, "the bone was graded on the wrong rig" becomes "Grade materials under the delivery cameras and lights; a side rig drifted dE 8 in one project."

## 3. Gate what gets promoted

Promote a lesson into the skill only when it is:

1. confirmed by a result, not pending;
2. general, not a fact about one project;
3. seen twice (in one project or two), or costly once (a failed round or more).

Everything else goes to the candidates list (candidates.md at the root of the skill's repository, outside the skill folder so harnesses don't load it), with its evidence count and the result that would confirm it. A second project promotes it or drops it.

## 4. Promote research as recipes, not reports

A research pass that worked becomes a short recipe in the topic file: a node chain or code, parameter ranges in stated units, pitfalls, a source, and "tested in <version>, <date>" so stale recipes can be found. The full report stays in the project.

## 5. Grow without bloat

- Edit the most specific topic file an agent would already be reading (CONTRIBUTING.md). Create a new topic file only for a new kind of work, and add one routing line for it in `SKILL.md`.
- Merge into an existing rule before adding one; prefer one tight line to a paragraph.
- When newer evidence contradicts a rule, rewrite the rule and remove the old line.
- Blender errors go in `bpy-pitfalls.md` with the exact error text and the version.
- Run `scripts/check_configs.py` and the tests before proposing the change.

## Who does it

The main session, or the coordinator in a team run, keeps LESSONS.md. A separate pass at the end of the job generalizes and proposes the skill edits as a branch for the owner to review; it doesn't push or release on its own.
