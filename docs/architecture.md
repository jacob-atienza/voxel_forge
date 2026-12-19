# Architecture and decisions

The durable boundary is a versioned Pydantic voxel project, not a Blender scene.
Core coordinates are right-handed X-right, Y-back, Z-up; front is -Y. A cell at
`(x,y,z)` occupies `[x,x+1] × [y,y+1] × [z,z+1]`. Selection bounds are half-open.
World units per cell are configurable.

| Layer | Responsibility | Independent of |
| --- | --- | --- |
| `core/grid.py` | Palette, materials, ownership, attachments, compact summary, native JSON | Blender, providers, game logic |
| `core/operations.py` | Composable raster selections, `step` quantization, `panel` detailing | Example asset layouts |
| `core/commands.py` | Validated atomic edit batches (`add`, `clear`, `transform`, `boolean`) | CLI, services |
| `core/transforms.py` | Orthogonal transforms and affine resampling | Exporters |
| `core/snapshots.py` | Disk history, snapshots, recovery | Providers |
| `mesh` | Exposed faces, greedy merging, winding, integrity | Blender |
| `render` | Saved geometry payload, subprocess, settings | APIs |
| `render/blender/worker.py` | Blender scenes, flat-shaded previews, glass shadow control, export/reimport | Package runtime imports |
| `export` | Target profiles, origins, scale, manifests | Gameplay |
| `profiles` | Technical/artistic resolution, voxel styles, weighted eval criteria | Engine meshing |
| `concept` | Manual references or explicit image provider | Geometry rendering |
| `agent` | Design contracts, adaptive lifecycle, hard ceilings, reconciled telemetry | Game-specific code |
| `config.py` | `AppConfig` (`development`/`testing`/`production`) policy & Blender discovery | Provider secrets |
| `security.py` | Auth (`LocalDevAuthProvider`, `SignedTokenAuthProvider`), tenant isolation, rate limits, upload validation, error sanitization | Storage backends |
| `storage` | `SessionStore`, `ArtifactStore`, `JobQueue` interfaces & local durable implementations | Cloud vendors |
| `billing` | `PlanTier`/`Entitlements`, idempotent `LocalLedgerBillingProvider`, inactive `StripeBillingAdapter` stub | Core modeling |
| `web` | HTTP/SSE API, job runner, Three.js GLB viewport, gated Production vs Developer UI | Inference providers |

The suggested module list was consolidated where a common implementation serves
several formats. Blender export/reimport shares one worker; selections share one
raster module. There are no placeholder forwarding modules.

## Representation

Cells serialize in sorted coordinate order; batches edit sparse coordinate maps.
A cell carries palette/material IDs and belongs to one component. Unique global
occupancy rejects accidental overlaps. Add chooses `error`, `keep`, or `replace`;
replacement explicitly transfers ownership. Transparent layers are spatial shells
rather than intersecting solid layers.

Sparse maps favor arbitrary editing and moderate benchmark occupancy, not minimum
memory. Python object overhead is substantial. Full 128³ solids are a scaling
concern. `scripts/measure_core.py` records benchmark memory/time and meshing
reduction. A packed hybrid is future optimization if measured workloads justify
it. Artistic component/polygon restrictions are not built into the core.

## Persistence

Pydantic discriminated unions reject unknown fields and malformed commands. Batches
edit a deep copy and validate the whole model before commit. Workspace history
stores content-addressed before/after states and serialized command batches.
A write-ahead pending record recovers interrupted model/history commits on the
next workspace operation, or detects divergent external changes. Files use atomic
same-directory replacement. Use one writer per model; concurrent/distributed
editing is not supported. Full snapshots trade disk space for simple recovery.

## Geometry and resolution separation

Art profiles (`src/voxel_forge/profiles/`) separate `technical_resolution` (internal
grid size, e.g. `64³`) from `artistic_resolution` (`32³`), `minimum_feature_size`,
`major_alignment` (`2`), `fine_detail_exceptions`, and `voxel_style`
(`chunky-voxel`, `rounded-cubic-low-poly`, or `high-res-sculpted-voxel`).
Selections (`Box`, `Cylinder`, `Ellipsoid`, `Pipe`) accept an integer `step`
quantization parameter (`step=2` aligns curved geometry cleanly to 2-voxel chunky
increments without restricting 1-voxel focal details), and `Panel` builds inset
frames, recesses, and slotted vents compactly.

Interior faces within a component are removed. Opaque surfaces facing transparent
cells remain visible. Component interfaces remain for independent animation.
Greedy merging respects palette, material, plane, orientation and ownership.
There is one mesh per nonempty component, not per voxel. Flat shading
(`polygon.use_smooth = False` in Blender and `flatShading = true` in the WebGL
viewport) preserves the stepped appearance, while transparent-only components
disable Cycles shadow casting so glass shells do not darken interior geometry.

Greedy rectangles can produce T junctions. Surfaces are spatially continuous but
are not guaranteed manifold for subdivision/sculpting. Real reimports compare
world vertices, surface material areas, signed volume/winding, dimensions, names
and pivots. This is a game asset pipeline, not a CAD solid kernel.

## Provenance and security

Each output contains native source, state hash, mesh payload, settings, Blender
version and report. Previews/exports derive from the same geometry. Scale overrides
save a separate effective export source. Base-centered origins are recorded as an
offset, so integer grid data stays editable.

Credentials live in environment-backed SecretStr configuration. Raw responses,
authorization headers and provider error bodies are not persisted. Session files
store validated plans, evaluations, model IDs, usage reservations, preview pointers
and phase state. No Mutate a Lab gameplay code or dependency is imported.
