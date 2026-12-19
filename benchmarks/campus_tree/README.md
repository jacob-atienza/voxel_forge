# Campus tree generalizability benchmark

Visual reference: the supplied campus board's broad cubic foliage, chunky wood,
clean matte green surfaces and compact toy proportions. No special tree generator
exists in the engine. `examples/campus-tree.commands.json` uses the same generic
boxes, bevels, pipes, replacement semantics and component system as the reactor.

The initial model contains a rooted trunk, split branches reaching separate cubic
leaf clusters, a stepped crown, several coordinated green shades, descending leaf
lobes and sparse grain details. Trunk, Canopy and LeafTips are separate meshes with
explicit pivots. BaseNode and FXNode are metadata attachments.

The first render exposed a comparatively blank rear. The second history adds
rear leaf panels and bark accents without rebuilding the trunk or canopy.
Both iterations are preserved. Final front, rear, sides, top and quarter views
were inspected in a contact sheet. The result is 35,905 occupied cells, 3 mesh
objects, 1,160 vertices and 1,762 triangles. It uses the same meshing, rendering,
FBX/OBJ/GLB export and reimport checks as the reactor.

Remaining visual review: foliage is intentionally more layered than the simple
reference board tree, while the trunk's diagonal steps are visible at close range.
Some internal branches are naturally occluded by the canopy. Judge the silhouette
and color grouping in the intended game context; engineering success does not
constitute human artistic approval.

Portable fixtures are the initial native project, plan, original JSON history and
refinement history in `examples/`. Outputs, previews and hidden history snapshots
are local deliverables, not automatically committed fixtures.
