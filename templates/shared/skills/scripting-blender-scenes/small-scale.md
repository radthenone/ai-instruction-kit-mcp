# Small subjects: jewellery, miniatures, macro

For subjects under about 10 cm, usually built in millimetres. Blender's defaults assume metres, and several settings ignore the scene's unit scale, so values that look right are off by 1000×. Read the always-rules in `SKILL.md` and the lighting rules in `lighting.md` first.

## Know what a Blender unit is

Write down, in the project map, what one Blender unit (BU) means in this build, for example "1 BU = 1 mm, `scale_length` 0.001". `scale_length` changes how lengths display; it doesn't change what Cycles does with the settings below.

| Setting | What happens | Fix | How to verify |
|---|---|---|---|
| **Camera f-stop** | Cycles computes the aperture radius as `lens × 1e-3 / (2 × fstop)` in BU, with no unit term (verified in the Cycles source). In a 1 BU = 1 mm scene depth of field is effectively off; it cost one project a look round before anyone measured it. | `fstop = N_real × (metres per BU)`: f/16 becomes 0.016 at 1 BU = 1 mm. The UI's soft minimum is 0.1, so set it from Python. (Derived from the source; render-tested only at 1 BU = 1 mm.) | Measure the edge blur in pixels at the delivery resolution on a plane behind focus; compare against the thin-lens prediction. |
| **Light power** | Watts have no unit term (verified in the Cycles source). Distances are in BU, so a light 50 BU away is 50 mm away. | Keep power/distance² constant when moving lights; set brightness with Exposure. | Measure the subject's mean value under the final view transform (`lighting.md`, rule 3). |
| **Subsurface radius** | In BU. A radius of 2.1 meant 2.1 mm and washed out a carved relief. | Use the real scatter distance in mm (bone and ivory about 0.1–0.5 mm). | Read the radius back from the built file. |
| **Bump distance, displacement scale** | In BU (unverified beyond reading the values). | Convert from the recipe's units. | Compare a matte render with and without the effect. |
| **Geometry Nodes inputs** | Plain numbers in BU. A build step that scales the mesh afterwards doesn't touch them (below). | Size them in the space they run in. | `obj.dimensions` of the affected detail on a fresh build. |

## Size detail to the pixel footprint

Before building wear or micro-detail, compute millimetres per pixel for each delivery camera at the focus distance: field width = sensor width × distance / focal length, divided by the image width in pixels. An 85 mm lens at 84 mm on a 36 mm sensor gives about 0.033 mm/px at 1080 px.

Size the **visible** part of every feature (the stain halo, the chip, the rounded rim) to at least 2 px there. Crack cores of 0.01–0.02 mm at 0.026 mm/px read as faint streaks; a 0.05–0.15 mm stain halo around each crack is what made them show. Measured real-world amplitudes (0.12–0.17 mm bevels, 20–80 µm dust, a 1° tilt) were honest and still invisible at the hero framing. Measure amplitudes on the reference itself, at the delivery framing, and spend effort where the pixel budget is.

## A size step at the end doesn't scale everything

A build that models at a nominal size and scales the mesh to its real size at the end scales the mesh data, but not Geometry Nodes inputs, modifier distances or material distances added before that step. Decide for each detail whether it lives before or after the size step, size it in that space, and check it with `obj.dimensions` on a fresh build.

## Briefing agents on a small subject

Put the unit facts and the live file paths in every brief, and tell the agent to read sizes from `obj.dimensions` on a fresh build. A research agent that read a stale copy of a parameter file reported the wrong size for the main part (`research.md`).

## Scale cues

Heavy depth of field makes a big object read as a miniature (`lighting.md`, rule 6). For a small product the usual look is the whole object sharp with the surroundings soft. That reading is from the perception literature (Held et al., 2010), not yet confirmed in a project here, so prove it with a blind read before relying on it.

## Red flags

| Thought | Reality |
|---|---|
| "f/2.8, so there's plenty of blur" | In a 1 BU = 1 mm scene Cycles reads that as f/2800. Measure the edge blur. |
| "The bevel radius matches the real object" | At the delivery framing it may be under a pixel. Compute mm per pixel first. |
| "The scale step at the end fixes all sizes" | It doesn't touch Geometry Nodes inputs. Check `obj.dimensions` of the detail. |
