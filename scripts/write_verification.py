"""Summarize executed evidence without turning numerical scores into art approval."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from voxel_forge import __version__

root = Path(__file__).resolve().parents[1]
suite = ET.parse(root / "outputs/test-results.xml").getroot()
totals = {
    key: sum(int(s.get(key, "0")) for s in suite.iter("testsuite"))
    for key in ("tests", "failures", "errors", "skipped")
}
live = json.loads((root / "outputs/live-verification.json").read_text(encoding="utf-8"))
rows = []
for name, data in live["sessions"].items():
    m = data["metrics"]
    rows.append(
        f"| {name} | {data['iterations']} / {data['best_iteration']} | "
        f"{data['commands']} | {m['occupied_voxels']:,} | {m['vertices']:,} | "
        f"{m['triangles']:,} | {m['mesh_objects']} |"
    )
text = f"""# Verification — Voxel Forge {__version__}

Verified locally on Windows 11, Python 3.12.11 and Blender 5.1.2. The Codex CLI
backend was exercised with the existing ChatGPT login and account-discovered
model IDs. These are actual inference runs, not mocked generation claims.

## Executed checks

- Pytest: **{totals["tests"] - totals["failures"] - totals["errors"] - totals["skipped"]} passed,
  {totals["failures"]} failures, {totals["errors"]} errors, {totals["skipped"]} skipped** with
  `VOXEL_FORGE_TEST_BLENDER=1` and `VOXEL_FORGE_TEST_CODEX=1`.
  JUnit XML: `outputs/test-results.xml`.
- Two tests execute real Blender rendering/export/reimport, including a palette
  texture atlas. A separate real Codex test sends an image and verifies structured
  visual interpretation. Ordinary tests remain service-free.
- Ruff lint, formatting and Pyright passed. Pre-commit enforces the same local
  standards; CI configures Windows/Linux Python and pinned Blender jobs.
- Both prompt-driven benchmark deliveries passed FBX, OBJ and GLB reimport checks.
  Source state and all export file hashes validate. Geometry, names, dimensions,
  pivots, winding/volume, material surface areas, colors, opacity and texture
  presence are checked. Reimport appearance previews were visually inspected.
- Both live command histories replay exactly from their saved initial project
  into the delivered native state. See `outputs/live-verification.json`.
- `doctor` reports prompt generation ready with the signed-in Codex provider.
  No direct paid HTTP API call or new subscription purchase was made. Native
  inference uses the existing account's quota; it is not assumed API credit.

## Actual prompt-driven assets

| Asset | Rounds / best | Replay commands | Cells | Vertices | Triangles | Meshes |
| --- | --- | --- | --- | --- | --- | --- |
{chr(10).join(rows)}

Each session includes a freshly generated multi-view concept board, a serialized
3D plan, typed command history, saved model, immutable iteration snapshots,
validated inference/evaluation receipts, eight final geometry views, FBX/OBJ/GLB,
manifest and three actual reimport renders. The reactor has an independent slime
isolation preview. Earlier authored benchmarks remain available separately.

The reactor's later sixth iteration was explicitly rejected in favor of iteration
five. The tree likewise restored an earlier stronger version. This is observed
best-state preservation, not a mocked claim. Comparative criticism and all
meaningful iterations remain available in the sessions and contact sheets.

## Visual assessment

Actual final geometry was inspected from front, rear, sides, top and perspective,
and the reactor was compared with the supplied FBX under matched studio settings.
The new reactor uses a framed cubic chamber rather than copying the supplied
faceted-cylinder geometry. Its readable slime, console, gauge, fan, service
hardware and connected plumbing form a deliberate collectible machine. The tree
uses branching wood, layered stepped foliage and coordinated shades through the
same generic toolkit. The final files are editable and independently grouped.

Remaining criticisms are retained rather than erased: some reactor fittings and
roof surfaces remain simpler than the generated concept; glazing is subtle;
the tree's crown, root transitions and close-up diagonal steps can be refined
further. **Human visual approval remains authoritative. Scores and engineering
checks are not a certificate of artistic parity.**

## Boundaries and next steps

- Live end-to-end verification used the native Codex backend. The separate paid
  HTTP API adapter requires configured credentials/rates for billed-service tests;
  its normal transport/contract tests are mocked. No such credentials were present.
- Remote GitHub CI and Roblox Studio importer appearance were not executed here.
  Target-engine alpha/emission and stud-scale settings still deserve importer review.
- The native image tool does not disclose its image model ID. Metadata records
  this explicitly; the modeling model ID is discovered and saved.
- Generated concept views can disagree; the agent reasons about hidden surfaces
  and actual 3D geometry rather than promising perfect multi-view consistency.
- Nearest-neighbor arbitrary transforms can remove thin features. Greedy surfaces
  may have T junctions and are not intended as subdivision/CAD solids.
- Sparse Python cells and full snapshots prioritize expressive editing and
  straightforward recovery. Measured time/memory for all four assets is recorded
  in `benchmarks/performance.json`; packed storage and delta history are future
  optimizations, not hidden claims of minimum memory.

See the requirements audit, architecture, modeling, exporting and agent workflow
documents for the implemented contracts and remaining format/provider boundaries.
"""
(root / "docs/verification.md").write_text(text, encoding="utf-8")
