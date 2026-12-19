# Supplied slime reactor investigation

The user identifies `slime_reactor.fbx` as the VoxAI quality target. It was found
in Downloads (131,964 bytes) and inspected through Blender's FBX importer, not
inferred from a screenshot. Raw measurements are in `inspection.json`; compact
scene data is in `summary.json`. No claim about VoxAI's internal software follows
from these observations.

## Observable geometry

| Metric | Imported result |
| --- | --- |
| Mesh objects | 95 |
| Vertices | 2,958, including split face vertices |
| Triangles | 1,620 |
| Overall XYZ dimensions | 3.369 × 2.205 × 4.420 Blender units |
| Bounding box | approximately (-1.719,-1.180,0) to (1.650,1.025,4.420) |
| Main chassis | 3.20 × 1.85 × 1.05 |
| Materials | 10 named materials |
| Imported FBX version | 7400 |

The broad low rectangular base supports an offset faceted reaction vessel and
narrow pump tower, joined by a stepped pipe. Independent objects include cream
sills, deck, feet, fasteners, a framed front vent, indicator plate, sloped console,
display bars, colored buttons, a lever, flanges, clamps, pipe collars, specimen
eyes/smile, floating cubes and an upper reactor neck. Names are descriptive.

Most small details are closed boxes (24 split vertices, 12 triangles); round
structures use faceted polygonal cylinders. Measurements are nonuniform and do
not establish a single underlying voxel lattice or source resolution. Apparent
detail width is often around 0.05–0.15 units, but this is design scale, not proof
of voxel size. It would be inaccurate to label the source a measured 32³/64³ grid.

The material palette is sage, light sage, ivory, charcoal, lime, dark display,
transparent green, coral, amber and green specimen. Imported glass alpha is 0.23,
roughness 0.15, transmission 0. The luminous-named material has no Principled
transmission; names alone do not establish physical emission. No image texture
nodes were present in the recorded material graphs. Core rendering uses matte
surfaces and restrained alpha shells rather than realistic noise.

The vessel contains a separate specimen mass, eyes/smile and floating cubes.
Closed primitives retain surfaces at many adjacent/interpenetrating joins; object
organization favors editability over aggressive global internal-face elimination.
This is not a clean proof of a voxel occupancy reconstruction. The rear chassis
is mostly blank; front-facing detail dominates the source. Preserve the useful
layering while improving multiple-angle completeness rather than copying vertices.

Slime, bubbles, lever, lights and needle-like controls are plausible animation
boundaries, but authored object origins are not automatically meaningful joints.
No skeletal animation is required for the new asset. Voxel Forge explicitly
groups moving geometry and records pivots and attachment metadata instead.

## References and rendered inspection

Relevant supplied local files were inspected: campus reference board, campus
plot/courtyard screenshots, previous demo screenshots, the smooth slime-vat
concept, and three earlier in-game mesh screenshots. The in-game screenshots show
different earlier implementations, not an exact screenshot match for this FBX.
The UI board informed no modeling mechanics. Unrelated UFO generated images were
excluded from art direction. `source-inventory.json` records provenance and hashes.

`previews/` holds the initial six-view geometry inspection. `previews/matched/`
contains eight actual-FBX views rendered with the same engine camera directions,
lighting, framing and resolution as final generated assets. The import payload
preserves actual vertices/faces and alpha; material RGB values are quantized to
8-bit palette values for the common studio renderer. It is not a voxelized copy.
See `outputs/comparisons/reactor-benchmark-comparison.jpg` for matched views.

To reproduce locally, put the supplied FBX in
`benchmarks/slime_reactor/references/slime_reactor.fbx`, then run:

```powershell
& 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe' -b --python scripts/inspect_benchmark.py
uv run python scripts/matched_reference.py
uv run python scripts/comparison_sheets.py
```

## Generated reactor and visual assessment

The new design mirrors the mass arrangement rather than the vertices: left
chamber, right control tower, readable slime face, framed transparent chamber,
cream structure, dark mechanical separations, buttons, gauge, lid handle, pipe
couplings, cooling ribs and a rear valve/access panel. It uses 12 mesh components,
54,532 cells and 4,700 triangles after greedy meshing. The higher triangle count
is a result of real voxel stair-stepping, not an arbitrary quality limit.

Iteration 01 criticism: the pipe was too dominant and the rear was unfinished.
Iteration 02 reduces the pipe radius, adds rear casing services/rotor and side
vents, and connects the lid handle. The revised model was inspected from all
eight saved views and compared with the actual benchmark side by side.

Remaining visual differences: cylinder/slime surfaces are more finely stepped
than the faceted source; the source's narrow upper reactor neck produces a
different silhouette; the new panel is more upright and its screen is smaller.
The isolated slime is more expressive, but dense stepping can reduce its clarity
behind glass at small scale. These are explicit review points, not proof of
artistic parity. Human visual approval remains pending.

## Fixture retention

Retain small authored example projects, command histories, plans, this report,
source hashes and measured JSON summaries for reproducible tests. Retain supplied
FBX/reference images locally only; they are ignored, not automatically committed.
Renders, Blender scenes and intermediate payloads are generated artifacts. Tests
do not need the proprietary reference FBX: they replay the authored histories and
validate independent generated geometry.
