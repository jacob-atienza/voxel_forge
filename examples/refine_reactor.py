import json
from pathlib import Path

from voxel_forge.core.commands import command_adapter
from voxel_forge.core.snapshots import Workspace

root = Path(__file__).resolve().parents[1]
c = []


def add(n, lo, hi, p):
    c.append(
        dict(
            op="add",
            component=n,
            selection=dict(kind="box", minimum=lo, maximum=hi),
            palette=p,
            overlap="replace",
        )
    )


c.append(
    dict(
        op="remove",
        component="Pipe",
        selection=dict(kind="box", minimum=[0, 0, 0], maximum=[64, 48, 76]),
    )
)
c.append(
    dict(
        op="add",
        component="Pipe",
        selection=dict(
            kind="pipe",
            points=[
                [47, 32, 49],
                [47, 32, 64],
                [43, 32, 68],
                [33, 32, 68],
                [28, 32, 63],
                [28, 30, 59],
            ],
            radius=1.8,
            square=True,
        ),
        palette=0,
        overlap="replace",
    )
)
for z in (50, 59):
    add("Pipe", (44, 29, z), (50, 35, z + 2), 2)
for x, p in [(35, 2), (36, 3), (38, 2)]:
    add("Pipe", (x, 29, 65), (x + 1, 35, 71), p)
c.append(dict(op="create_component", name="RearServicePanel"))
add("RearServicePanel", (14, 42, 10), (35, 44, 18), 2)
add("RearServicePanel", (16, 44, 11), (33, 45, 17), 4)
for z in (12, 14):
    add("RearServicePanel", (18, 45, z), (31, 46, z + 1), 3)
for x in (15, 33):
    for z in (11, 16):
        add("RearServicePanel", (x, 44, z), (x + 1, 45, z + 1), 3)
add("RearServicePanel", (43, 42, 11), (52, 44, 17), 1)
for x in (45, 49):
    add("RearServicePanel", (x, 44, 12), (x + 1, 45, 16), 2)
# Tower side access plate, cooling slots, warning label and rotary valve.
add("ControlTower", (54, 28, 29), (55, 37, 39), 2)
for z in (30, 33, 36):
    add("ControlTower", (55, 30, z), (56, 35, z + 1), 3)
add("ControlTower", (42, 39, 28), (52, 40, 39), 2)
add("ControlTower", (43, 40, 29), (51, 41, 38), 4)
add("ControlTower", (44, 41, 34), (50, 42, 36), 8)
c.append(dict(op="create_component", name="Rotor", pivot=[47, 42, 31], animated=True))
add("Rotor", (45, 41, 30), (49, 43, 32), 3)
add("Rotor", (46, 42, 28), (48, 44, 34), 7)
add("ControlTower", (41, 24, 39), (42, 25, 41), 3)
# Lid handle is a purposeful raised bridge instead of two disconnected blocks.
add("Chamber", (18, 24, 61), (21, 28, 63), 3)
add("Chamber", (27, 24, 61), (30, 28, 63), 3)
add("Chamber", (18, 24, 63), (30, 28, 65), 2)
path = root / "examples/slime-reactor.refine-02.json"
path.write_text(json.dumps(c, indent=2) + "\n")
w = Workspace(root / "outputs/slime-reactor/model.voxel.json")
w.apply(command_adapter.validate_python(c))
w.snapshot("iteration-02")
w.snapshot("best")
