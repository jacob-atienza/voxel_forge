import json
from pathlib import Path

from voxel_forge.core.commands import command_adapter
from voxel_forge.core.snapshots import Workspace

root = Path(__file__).resolve().parents[1]
c = []
for lo, hi, p in [
    ((22, 48, 49), (29, 50, 56), 15),
    ((32, 47, 54), (39, 50, 59), 16),
    ((17, 35, 41), (23, 38, 48), 16),
    ((40, 35, 44), (47, 38, 51), 14),
    ((29, 42, 65), (37, 44, 70), 17),
]:
    c.append(
        dict(
            op="add",
            component="Canopy",
            selection=dict(kind="box", minimum=lo, maximum=hi, bevel=1),
            palette=p,
            overlap="replace",
        )
    )
for lo, hi, p in [((28, 31, 9), (30, 33, 22), 13), ((33, 31, 24), (35, 32, 31), 19)]:
    c.append(
        dict(
            op="add",
            component="Trunk",
            selection=dict(kind="box", minimum=lo, maximum=hi),
            palette=p,
            overlap="replace",
        )
    )
(root / "examples/campus-tree.refine-02.json").write_text(json.dumps(c, indent=2) + "\n")
w = Workspace(root / "outputs/campus-tree/model.voxel.json")
w.apply(command_adapter.validate_python(c))
w.snapshot("iteration-02")
w.snapshot("best")
