# Scope, then research

For the start of a Standard or Production job, and for any defect that comes back. Read the always-rules in `SKILL.md` first.

Research is cheap next to a failed build round. In one project a research pass cost about 5 minutes and 100k tokens per topic; a failed build round cost 30–60 minutes and 150–250k. About 15 builds of the hardest part went by across two runs before anyone asked which method suits it, and that one pass named an approach none of the builds had tried. Several findings from research that arrived after two build rounds (a unit trap, detail sized to the pixel, a new Blender node) would have changed the first round.

## Scoping questions

1. What in the reference defines the object (its identity: a face, a silhouette) and what is detail? Identity gets the first gate (`SKILL.md`, "Settle identity before polish").
2. List the sub-problems: each hard shape, each material, lighting, camera, delivery. Which are novel, with no recipe in these files or the project?
3. What would a failed round cost on each, against a research pass?
4. What measurement will decide each one, and does the reference support it? Plan the measurement photos now if it doesn't (`checks.md`, "Shape against a photo reference").

## The research brief

Run one agent per novel sub-problem, in parallel, ideally while the GPU renders something else. Each brief states:

- the goal and the reference images;
- the Blender version;
- the scene's unit facts and the **live** file paths, with an instruction to read sizes from `obj.dimensions` on a fresh build (one agent read a stale copy of a parameter file and reported the wrong size);
- what has been tried and why it failed;
- the output path, in the repo (`research/<topic>/`), so later agents read it instead of redoing it;
- "recipes first, ranked by payoff per hour: node chains for this Blender version, parameter ranges in the scene's units, licences, pitfalls, sources";
- a size limit, and no installs.

Five parallel research agents (4–6 minutes each) returned ranked, sourced recipes and caught a unit assumption, a stale file and a GPL component that must stay out of the product.

## Recipe, then probe, then build

A researched recipe is a hypothesis, not a result. Probe the top one on a single test piece or a matched crop beside the reference, with a pass/fail written before you look, and only then build on it. A thin-film tarnish recipe from research came back the wrong hue at two thicknesses against the photo and shipped switched off. A normals-from-photos method that research ranked first failed its calibration gate on known renders (`checks.md`, item 8). Both probes were cheap; both would have cost a round if built on directly.

Keep the failed recipe behind a switch with its probe result, so it can be revisited.

## When to research again

- A defect has come back twice.
- Before switching method.
- A builder says "I don't know how to do X".
- Matched scores show no signal (`checks.md`, item 5): the problem is bigger than the detail being tuned.
