# The measurement catalogue

Use this to pick the measurement for a defect class. Each check caught a real defect that renders, the spec, or a builder's self-check had missed. Limits in the table (10%, 1 cm) are the source production's examples; set yours from the subject's size and the brief. Which tool implements each check in your project is in the project map; how to make a check trustworthy is in `trusting-checks.md`.

| Check | Catches | Measure | Known failure mode |
|---|---|---|---|
| **Clash sweep** | A held prop 0.41 m inside the torso on every frame of a shot; fingers 0.1–0.4 m into held props; kitbash 0.30 m into a palm | A shared signed-penetration library over **every** frame of the animation (or every k-th, then every frame around hits), with a declared exceptions list | Rest pose or a few sampled frames only (a layer showed 0 at rest and 41 swept) |
| **Camera visibility** | Which clashes and props the audience actually sees | Ray-test each hit to the shot camera, with occlusion; report pixel size per frame ("46/378 frames, specks ≤5 px") | A 2D mask test that ignores depth, so an object behind the subject counts as overlapping it |
| **Extent regression** | A hollowing cut collapsed 46 parts (one shell 5.1 m → 1.65 m), symmetrically on both sides | Per-part bbox per axis, volume and vertex count against the last good build; flag loss beyond your tolerance on any axis (10% in the source production). Build a control with the suspect step off to find the cause | "Manifold" alone; a mirror check alone (symmetric collapse passes it) |
| **L/R mirror and side** | A right housing built as a 0.08 m plate vs the left's 0.71 m; right-side parts parented to `.L` bones; a 0.2 m knuckle offset | Pair every `.L` with its `.R`, compare mirrored bbox and volume; assert each part's bone side, name side and geometric side agree | Name-suffix parsing that misreads dotted or unsided names |
| **Shape gate** | "Rounded/cast" briefs returned as chamfered boxes 3–4 times | Silhouette IoU against a reference form in 3 views, plus flat-face area share and crown radius; a self-test that must FAIL boxes and crates | Eyeballing thumbnails; a reviewer retracted a claim after misreading one |
| **Likeness shape gate** | A carved face judged by ~18 taste reads and unproven metrics; its one numeric guard carried 5–10% parallax, and a shading score couldn't see a feature lowered 30% | Silhouettes, limbs and profile curves per calibrated camera, plus 3D landmarks with uncertainty, in the object frame; each metric proven against a plant set (below) | Points marked on soft forms; references traced from casual photos; scores never shown to fail |
| **Contact / support** | A get-up passed 9/9 poses on the spec and failed 8/9 on the mesh; guards floating 25–33 cm | Every part meant to bear load is within tolerance of the ground, and the centre of mass is inside the support polygon of the parts **actually** touching | Lowest-vertex check (one part touching proves nothing about the rest) |
| **Grip / contact fit** | A hand 0.4 cm from a grip that was open and flat | Per-finger wrap test plus close-ups from two angles | Distance alone; a smooth proxy cylinder instead of the real grip mesh |
| **Rig integrity** | Joint flips, hyperextension, a 3 cm foot slide, a part 0.3 m off its bone, a socket at 0.5 influence | Integrity checks over the animation; a self-test plants each defect and all must be caught | Checking the rig at rest only |
| **Rig contract and axis convention** | Built rig limits differing from the spec; DOF sign conventions disagreeing between modeller and checker | Contract checker (bones, limits, controls, IK, drivers vs contract); each DOF posed both ways and compared | Silent fallback to an older contract |
| **Joint range sweep** | Actuator clips of 35 cm, then 8.6 cm; actuators assumed static that actually swing | Sweep every DOF and multi-DOF corner across its full range, respecting the spec's coupled limits | Bind pose only; ignoring coupled limits gives false FAILs |
| **Temporal / kinematic** | A slash double-pump, a 45° one-frame joint step, an arm whip at 1.5–3 m/frame | Per-frame tip position, speed, acceleration and joint deltas; flag direction reversals and outliers vs neighbours | Testing one quantity that happens to be monotonic (swing angle) while another pumps (tip height) |
| **Physical plausibility** | A recoil at 10.9 g on a 550 t machine read as a springy toy | Root acceleration ceiling; Froude-scaled tempo; inverse dynamics (for example MuJoCo) for torque and ZMP | Raising numbers for readability instead of moving the camera |
| **Sliding / resting penetration** | Planted feet that drift; props, debris or parts sunk into the floor or floating above it | For everything meant to rest or be planted: horizontal drift during contact frames (share sliding, distance), and signed gap to the support (share of frames past your tolerance, worst depth). `contact.md` for one object | Lowest-vertex height; checking only the rest pose; checking that a fix moved it, not where it ended up |
| **Coplanar faces (z-fighting)** | Shade and housing sharing a plane; flicker in EEVEE, speckle in Cycles | Faces of A within a small distance of a near-parallel face of B; `contact.md` | Looking at one frame from one angle; EEVEE flicker depends on `clip_start` |
| **Spatial constraint scores** | "Sits on", "centred over" and "clears by" relations that drift | Each relation as a 0–1 function on the built scene; loop on the unmet ones (SceneCraft) | Asking a vision model whether it "looks aligned" |
| **Bake coverage and UV area** | A dense atlas packed to zero area at 512 px and baked blank, with every operator returning success | Share of texels written per baked map; UV area, texel density and UVs outside 0–1 after every pack (`baking.md`) | File listings; a test resolution too low for the island count |
| **Game export round trip** | Modifiers dropped by `export_apply=False`; wrong bones or actions | Re-import the exported file; compare triangles, bones, actions and materials (`game-assets.md`) | Checking the scene instead of the file |
| **Sim start state** | Bricks overlapping at frame 1, so the wall explodes | Box separating-axis depth on every nearby pair (`simulation.md`) | `BVHTree.overlap`, which misses aligned contacts |
| **Boolean operand gate** | Manifold solver returning nothing; booleans on inside-out shells | Every edge has 2 faces, `bm.calc_volume() > 0`, unit scale applied, before each cut; `mesh.validate()` returns False afterwards | Checking only the result, not the operands |
| **Material value range** | Pure-black paint, dark metals, values that read as plastic | Non-metal albedo sRGB 50–240, metal base colour about 180–250; compare against physicallybased.info | Judging finish from a render under one light |
| **Exposure under the final transform** | Clipping that AgX hides in a PNG; an exposure fix that crushed 27.7% of pixels and hid the scale props | Linear EXR values above 1.0; a False Color render; clipped and crushed share per region | Measuring a PNG made through a different view transform; passing the one region you fixed |
| **Edit ran and stayed in scope** | Edits that didn't execute, or touched the wrong objects | Exit code under `--python-exit-code 1` with a timeout; scene-hash diff limited to the intended objects | Going straight to a visual review |
| **Determinism** | `PYTHONHASHSEED` silently ignored; 0.4 mm nudges invisible to the first hash | Build twice and compare scene-hash digests; mutation-test the hash itself (material change, light colour, vertex swap, 0.4 mm nudge must all change it) | A hash that never went red on a known mutation |
| **Ownership / contract** | The build silently used a fixture body; a module wrote into another module's collection | The build snapshots collections a module doesn't own and fails on change; the spec reader hard-fails on missing keys | Silent fallbacks (`skip + log` instead of `KeyError`) |

## Sweep cost

A clash sweep doesn't need a rebuild per frame. Build once, then read only world matrices for rigid parts on each frame, so a full 640-frame sweep is cheap next to a several-minute build.

If you must go coarse, use a step shorter than the shortest clash you care about; an arm whip lasted 4 frames. Then go to every frame within ±step of any hit. The final verification of a claimed range is every frame.

## Choosing a cheap enough check

Iterate on numbers and on Workbench or 960×540 previews; the final render tier is for a few frames only. A check that takes longer than a fix round won't be run in the loop. Two detail layers skipped their fix rounds because builds took 8–9 minutes. For shape iterations, use the flat matte spot render below.

## Shape against a photo reference (likeness)

For organic or sculpted forms whose reference exists only in photos: a face, a carving, a likeness. Forms built from a spec use the shape gate above. In one project the hardest part, a carved face, drifted to taste reads and metrics nobody had seen fail, while the rest of the build was gated by mutation-tested scripts; about 18 faces were judged that way. Hold likeness to the same standard as everything else.

1. **Plan the measurement photos with the test.** Profile and silhouette views, raking light, a scale in the plane, a plain background. A crease-line check traced from casual phone photos picked up bezel edges, stains and cracks, so planted errors scored as well as the truth. It still worked as a regression test against a pinned build. (Seen once; cost a full check suite.)
2. **Write down which frame each reference measurement lives in** (image, rectified plane, object), and project into one frame before comparing. On a raised surface, rectifying to a base plane shifts each mark by about h·tanθ. That is height, not noise: on a relief 5–7 mm above its rim, photos 27° and 37° off axis moved landmarks 5% and 10% of the object's width, within 0.2% of the h·tanθ prediction. A guard built on those marks carried about 4% parallax against a 5% tolerance.
3. **Prove the cameras' depth scale before reading heights.** Triangulate a feature of known height (a rim, a stone crown) first. Cameras solved from near-planar features can't tell a depth-scale bias from a real height error; one set read 25–30% compressed.
4. **Prefer curves, silhouettes and limbs over points on soft forms.** Three markers disagreed by 27–89 px on a soft nose tip. If you must use points, take 2–3 independent markers on sharp, well-separated views and carry the spread as uncertainty.
5. **Large forms before detail.** Check scale, offset and silhouette in the obliques before any detail pass. If matched-camera scores show no signal anywhere (shading correlation −0.18 to +0.21 in every region), the large forms are wrong, and a detail pass can only move them at the margin.
6. **A metric must rank planted errors below the truth before it scores a candidate.** This is `trusting-checks.md` test 1 applied to scores. A plant set: scale ±15%, one feature lowered 30%, a shift of the size you care about, a raised feature, a mirror, and a null that must stay green. A low-pass shading correlation ranked "feature lowered 30%" above the truth on 6 of 6 views; a metric that fails this is UNMEASURED, not a FAIL of the candidate. Plant every axis: two crease-line checks caught scale, shift, raised features and mirroring but were blind to a lowered feature, which a relief-height check caught.
7. **Give the deciding check a second implementation that shares no code,** and require both to agree on the plants.
8. **Calibrate any ML estimator on renders with known truth before trusting it on photos.** Monocular depth, normals, delighting: score it on your own renders (angle error and slope of recovered detail against truth), plus a planted-detail recovery test. Three monocular normal models read 11–23° off with 0.1–0.5 of the true detail slope, and recovered a planted ±0.1 mm bump at about 16%, against a gate of ≤8° and 0.5–1.2. The gate stopped them cheaply, before they shipped noise as shape. Earlier, single-photo depth recessed a nose, and shape-from-shading read stains as shape.
9. **Declare the keep rule before reading the scores,** for example "keep a region only if it improves in both the matte and the final material". Report the corrections the rule rejected, including ones you preferred by eye.
10. **Spot-check shape with flat matte renders at the matched cameras;** render the final material only after the shape gate passes. Flat renders take seconds and keep the material's own lines out of the judgement. A defect that shows only in the final material is a material fix: crease grime outlined every concavity, and soft brows read as "wire" whatever the shape. Workbench recipe (tested in 5.2.2, about 2 s at 256 px):
   ```python
   sc.render.engine = 'BLENDER_WORKBENCH'
   sh = sc.display.shading
   sh.light = 'STUDIO'; sh.color_type = 'SINGLE'; sh.single_color = (0.8, 0.8, 0.8)
   sh.show_cavity = False; sh.show_specular_highlight = False
   sc.view_settings.view_transform = 'Standard'; sc.view_settings.exposure = 0.0
   ```

### Blind A/B reads (advisory)

Taste reads by people or vision models are advisory once a numeric gate exists; they never decide alone. Run them so a pattern can't answer for the reader:

- **Balance sides near 50/50 and shuffle the rows.** With the new candidate on the left in 5 of 6 rows, three fresh readers picked left in every row, including the one row where left was the old version, and then described the right panel's feature as the left's.
- **Add one catch row with identical renders.** A reader who prefers one side there is reading position, not shape.
- **Ask for a description of each side's feature before the choice.** Check any unanimous one-sided result against the key and the crops.
- **Two conditions, not one: "closer" and "no new defect or change of character".** Three candidates were closer to the reference yet lost because the face read sterner.
- Ask in both orders (`trusting-checks.md`, "Visual verdicts from a model").
