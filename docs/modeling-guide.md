# Modeling guide

Build silhouette and spatial relationships first, then intentional details. Inspect
all sides and target weak areas. Examples are authored data, not engine generators.

## Resolution and style conventions

Separate internal technical grid resolution (`64³`) from effective artistic
resolution (`32³`) configured in art profiles (`mutate-a-lab`, `generic`):

- **Chunky voxel art** (`chunky-voxel`, default for `mutate-a-lab`): Align major
  structural masses, trim, and curved forms to `major_alignment=2` increments using
  `"step": 2` on `cylinder`, `ellipsoid`, `pipe`, and rounded `box` selections.
  Reserve 1-voxel increments for `fine_detail_exceptions` (buttons, indicators,
  vents, gauge needles, facial features, fasteners, thin glass walls).
- **Rounded-cubic low-poly art** (`rounded-cubic-low-poly`): Broader chamfered or
  rounded transitions while keeping readable toy silhouettes.
- **High-resolution sculpted voxel art** (`high-res-sculpted-voxel`): Use `step=1`
  across primary curves only when the asset prompt explicitly calls for fine
  sculpting.

| Intent | Tool | Output |
| --- | --- | --- |
| Create model | CLI `create` | Persistent native project |
| Component | Batch `create_component` | Layer with name, pivot, animated flag |
| Box/cylinder/pipe/panel/voxels | `add` + typed selection (`step`, `panel`) | Bulk occupancy edit |
| Remove/subtract/clear | `remove`, `boolean`, `clear` | Targeted cut or component reset |
| Extrude mask/path | `add` + `mask`/`sweep` | Arbitrary cross section |
| Paint/remap | `paint`, `replace` | Palette/material updates |
| Translate/rotate/mirror/scale/duplicate | `transform` | Editable resampled cells |
| Model/component inspection | CLI `inspect [--component NAME]` | Compact bounds/counts |
| Slice/region inspection | `slice --axis 2 --index 24`, `query --minimum 1,1,1 --maximum 4,4,4` | Paginated cell/property rows |
| Geometry/isolation preview | `render [--component NAME]` | Saved real mesh views |
| History | `snapshot`, `restore`, `undo`, `redo` | Persistent restoration |
| Validate/export | `validate`, `export` | Reports, checksums, manifests |

Python entry points: `agent.tools.create_model`, `execute`, `inspect_model`,
`inspect_slice`, `core.commands.apply`, `Workspace`, `render.renderer.process`.
`voxel-forge schema` prints all fields, enums and defaults.

```json
[
  {"op":"create_component","name":"Body","pivot":[32,32,0]},
  {"op":"add","component":"Body","palette":0,
   "selection":{"kind":"box","minimum":[8,8,0],"maximum":[56,56,24],"wall":2,"step":2}},
  {"op":"add","component":"Body","palette":3,"overlap":"replace",
   "selection":{"kind":"panel","minimum":[20,8,4],"maximum":[44,10,20],
                "axis":1,"border":2,"slots":3,"slot_gap":1,"part":"slots"}},
  {"op":"create_component","name":"Glass","pivot":[32,32,24]},
  {"op":"add","component":"Glass","palette":1,"material":"glass",
   "selection":{"kind":"cylinder","center":[32,32],"radius":14,"start":24,"end":52,"wall":2,"step":2}}
]
```

Overlap defaults to `error`; `keep` fills empty space and `replace` transfers
ownership. `add` also supports `"clear_component": true`, and `{"op": "clear", "component": "Name", "selection": ...}`
clears either a whole component or a bounded region before targeted replacement.
Paint changes only explicitly supplied palette/material properties;
unspecified properties are preserved. Use `replace` for component-wide remapping.

## Selections

`box`: filled/hollow boxes, stepped bevels, controlled edge rounding (`rounding`), and optional `step` quantization.
`cylinder`: any principal axis, optional wall thickness, and `step` quantization for stepped circular silhouettes.
`ellipsoid`: arbitrary radii, spheres, shells, and `step` quantization.
`pipe`: arbitrary line paths, circular/square sections, hollow walls, and `step` quantization.
`panel`: axis-aligned framed plates, recesses, and slotted vents (`axis`, `border`, `part: frame|recess|slots`, `slots`, `slot_axis`, `slot_gap`).
`voxels`: direct coordinate import for unrestricted detail edits.

`mask`: top-to-bottom rows; the last row is the bottom of the extrusion plane.
`1`/`#` occupy cells; `0`/`.` leave them empty. `axis` chooses depth; remaining
axes in ascending order map columns/height. `sweep` stamps a mask along an integer
path with a fixed frame. It does not twist the section to follow the tangent;
combine oriented sweeps or rotate results for those shapes.

`combine` recursively unions, subtracts or intersects selections. `repeat` repeats
any selection by an integer offset, useful for ribs, vents and symmetrical details.
Component `boolean` accepts a selection or another component. Because ownership
is unique, cutters should generally be selections. Component unions consume source
occupancy. `hollow` retains a shell using six-neighbor erosion distance, optionally
limited to an arbitrary selection inside a component.

## Transforms and history

Pivots lie at grid vertices; transforms sample cell centers. Positive rotations
are right-handed. `quarter_turns` defaults to one; `angle_degrees` overrides it.
Orthogonal transforms are exact. Fractional scales/arbitrary angles use inverse
nearest-neighbor sampling and may remove thin details or change occupancy counts.
Inspect slices afterward. Pivots and attachment positions follow transforms;
attachment orientations compose full rotation matrices. Mirroring preserves
reflected forward/up directions and reconstructs a right-handed attachment frame.

`duplicate_as` retains the original. Transformed out-of-bounds bounds or overlapping
cells fail atomically by default; transforms accept explicit `overlap=replace`
or `keep`. Translate a duplicate into free space. Choose meaningful
animation pivots explicitly; the engine does not infer joints.

Keep `iteration-01`, `iteration-02` and `best` snapshots. Save explicit criticisms
tied to state hashes. Render all sides with consistent settings, apply targeted
edits and compare again. Blank rear surfaces are unfinished. Engineering checks
do not establish artistic acceptance.

## Overlap policies and batch preflight

Add commands default to `overlap="merge"`: overlapping cells in the same component
are retained with their existing palette/material. Incoming cells fill empty space.
Foreign component ownership remains a conflict. Use `paint` to recolor existing cells.
`keep` preserves all occupied cells, including foreign owners; `replace` explicitly
replaces attributes and transfers ownership; `error` is strict even within one
component. Transform operations retain their explicit error/keep/replace policies.

A complete command batch is simulated on a deep copy before any commit. Failed
preflight never updates project data, undo history or saved geometry. Diagnostics
use zero-based command index, deterministic coordinate order, target, existing
owners and actionable policies. There is no automatic cross-component replacement,
even if a refinement targets both owners. Animation flags/pivots/components persist;
explicit replace only transfers the selected occupied cells.

The saved Metal_Stand failure is retained in `tests/fixtures/overlap-failure`.
Command 7 adds Glass_Tube over Metal_Stand at (26,36,7); this is a real ownership
conflict, not a harmless same-component union. A caller must deliberately choose
keep, reshape/subtract the intersecting selection, or authorize replacement.
We do not silently damage the stand to make the plan pass.

## Plan coordinate frames

Initial ModelingPlan has one coordinate_frame for every operation and metadata:
`grid` uses nonnegative half-open grid coordinates; `centered_xy` is centered on
X/Y with ground Z=0; `centered_xyz` centers all axes. Conversion offsets are
floor(shape/2) on centered axes. Directions, rotations, radii, repeat steps and
translation vectors are not positions and are never shifted. Every selection type,
component bounds/pivot, transform pivot and attachment position is converted.

Legacy `auto` infers a centered frame from negative component bounds; otherwise it
uses grid. A plan that does not fit after this single global transform is rejected
as oversized or inconsistent. No per-part recentering, clamping, rescaling or
occupancy replacement is performed. Quantized selection steps require a compatible
translation to preserve raster geometry. Full command simulation still checks
intermediate transforms, materials and component ownership before commit.

The initial source plan is retained as `plan.source.json`; `plan.json` and replayable
command history use normalized grid coordinates. Session coordinate_conversion
records source/requested/target frame and offset. Refinement always uses the current
grid frame. A normalized plan declares grid, preventing repeated translation.

The saved 20261118-020349 failure is in tests/fixtures/centered-plan. Coordinate
preflight transforms the entire design by [32,32,0] and resolves command 5's bounds
error. Replay then correctly rejects a separate Content/Tube ownership overlap at
command 12; coordinate normalization does not authorize stealing animated geometry.

## Deterministic plan compiler (version 2; supersedes frame-offset conversion)

Initial plans are a signed design space, independent of storage-grid origin. Frame
labels are hints, not authority for adding half the grid to each axis. The compiler
collects conservative construction extents for every selection and intermediate
transform, then solves one shared translation. It centers X/Y and grounds Z where
possible. Already compiled grid plans stay in place, making compilation idempotent.
Repeat/translation displacements, angles and sizes are unchanged. The offset is
aligned to the common voxel-step lattice to preserve rasterized geometry.

For each axis every operation requires `-low <= offset <= grid_size-high`. The
compiler intersects these feasible intervals and chooses an aligned placement.
Empty intervals reject the design with an actionable diagnostic. No shape is
clipped, scaled, independently repositioned, or reassigned to another component.
Conservative bounds include all operands/intermediate construction, not only final
occupancy. Extremely large dimensions/counts are rejected before raster allocation.

All ten selection kinds, nested combinations, repeated patterns, component pivots,
transform pivots and attachment positions are translated consistently. Descriptive
component bounds do not control placement; after successful full simulation their
bounds are rebuilt from actual occupied cells. Ambiguous component relationships
and genuine ownership conflicts still require an explicit targeted correction.

Compilation is followed by complete transactional execution preflight before the
model/history commit. `plan.source.json` preserves the initial source;
`compilation.json` records placement/validation or a structured rejection. A failed
build with a saved plan requests indexed command replacements (PlanRepair), not a
fresh whole plan. Patch indexes must be unique/in range, and unchanged commands,
materials, palette and components are preserved. Invalid responses before a plan
can be validated may still need an initial structured response; they are not treated
as executable plans. Refinement continues solely in the saved grid coordinate frame.

Regression: the saved 20261118-024151 centered_xyz plan now compiles using [32,32,0]
and executes locally as four components/11,024 occupied voxels. The earlier signed
plan also compiles; its separate Content/Tube overlap remains rejected. Fixtures
cover both cases. No API requests were used to reproduce or fix either plan.
