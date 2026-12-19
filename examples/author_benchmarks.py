"""Author the benchmark command histories. These examples are data, not engine generators."""

import json
from pathlib import Path

from voxel_forge.core.commands import command_adapter
from voxel_forge.core.grid import Material, Project, save
from voxel_forge.core.snapshots import Workspace

ROOT = Path(__file__).resolve().parents[1]
PALETTE = [
    "#82BBA5",
    "#B5D8BE",
    "#F3EBD1",
    "#344B50",
    "#536B6F",
    "#A9D577",
    "#DBEEA4",
    "#EE9C88",
    "#E9C76B",
    "#8DBDC5",
    "#FFFFFF",
    "#7EAA65",
    "#A5734D",
    "#CD9A63",
    "#527D49",
    "#719C51",
    "#92B95E",
    "#B1CC77",
    "#405D38",
    "#DFB985",
]


def write(name, shape, build):
    path = ROOT / "outputs" / name / "model.voxel.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    model = Project(
        name=name,
        description=(
            "Bubbling Slime Vat: mint casing, framed transparent chamber, "
            "playful slime specimen, control tower, stepped transfer pipe "
            "and rear service hardware."
            if name == "slime-reactor"
            else "Stylized campus tree with a chunky branching wooden trunk, "
            "stepped cubic foliage, coordinated greens and articulated canopy components."
        ),
        shape=shape,
        palette=PALETTE,
        voxel_scale=0.1,
        materials={
            "matte": Material(name="Matte"),
            "glass": Material(name="Tinted glass", opacity=0.16, roughness=0.18),
            "glow": Material(name="Soft indicator", emission=0.3),
        },
        references=[
            "benchmarks/slime_reactor/references/campus-board.jpg",
            "benchmarks/slime_reactor/references/slime_vat_reference_1794884107499.jpg",
        ]
        if name == "slime-reactor"
        else ["benchmarks/slime_reactor/references/campus-board.jpg"],
    )
    save(model, ROOT / "examples" / f"{name}.initial.json")
    save(model, path)
    cmds = []

    def comp(n, p=(0, 0, 0), animated=False):
        cmds.append(dict(op="create_component", name=n, pivot=p, animated=animated))

    def add(n, s, p=0, m="matte", overlap="replace"):
        cmds.append(
            dict(op="add", component=n, selection=s, palette=p, material=m, overlap=overlap)
        )

    def box(n, lo, hi, p=0, bevel=0, wall=0, m="matte"):
        add(n, dict(kind="box", minimum=lo, maximum=hi, bevel=bevel, wall=wall), p, m)

    def cyl(n, c, r, a, b, p=0, wall=0, axis=2, m="matte"):
        add(
            n, dict(kind="cylinder", center=c, radius=r, start=a, end=b, wall=wall, axis=axis), p, m
        )

    def orb(n, c, r, p=0, m="matte"):
        add(n, dict(kind="ellipsoid", center=c, radii=r), p, m)

    def pipe(n, points, r, p=0, square=False):
        add(n, dict(kind="pipe", points=points, radius=r, square=square), p)

    build(comp, add, box, cyl, orb, pipe, cmds)
    command_adapter.validate_python(cmds)
    (ROOT / "examples" / f"{name}.commands.json").write_text(json.dumps(cmds, indent=2) + "\n")
    workspace = Workspace(path)
    workspace.apply(command_adapter.validate_python(cmds))
    workspace.snapshot("iteration-01")
    print(name, "commands", len(cmds))


def reactor(comp, add, box, cyl, orb, pipe, cmds):
    comp("StaticBody", (32, 24, 0))
    for x in (9, 47):
        for y in (10, 32):
            box("StaticBody", (x, y, 0), (x + 8, y + 8, 4), 3, 1)
            box("StaticBody", (x + 1, y + 1, 4), (x + 7, y + 7, 6), 4)
    box("StaticBody", (6, 7, 5), (58, 43, 8), 2, 1)
    box("StaticBody", (7, 8, 8), (57, 42, 20), 0, 1)
    box("StaticBody", (6, 7, 19), (58, 43, 22), 1, 1)
    box("StaticBody", (8, 9, 22), (56, 41, 23), 2, 1)
    # Broad front recessed service grille, framing and asymmetric status plate.
    box("StaticBody", (13, 6, 9), (38, 8, 18), 2)
    box("StaticBody", (15, 5, 10), (36, 7, 17), 3)
    for z in (11, 14):
        box("StaticBody", (17, 4, z), (34, 5, z + 1), 5)
    box("StaticBody", (42, 6, 10), (52, 8, 17), 1)
    for x in (44, 48):
        box("StaticBody", (x, 5, 12), (x + 2, 6, 16), 6, m="glow")
    for x in (9, 53):
        box("StaticBody", (x, 6, 6), (x + 2, 7, 8), 3)
        box("StaticBody", (x, 6, 19), (x + 2, 7, 21), 2)
    # Main chamber offset left. Hollow glass, independently named animated contents.
    comp("Chamber", (23, 26, 23))
    cyl("Chamber", (23, 26), 14, 23, 25, 3)
    cyl("Chamber", (23, 26), 15, 25, 28, 2)
    cyl("Chamber", (23, 26), 13, 28, 51, 9, wall=1, m="glass")
    cyl("Chamber", (23, 26), 15, 51, 54, 2)
    cyl("Chamber", (23, 26), 14, 54, 56, 1)
    cyl("Chamber", (23, 26), 12, 56, 59, 0)
    cyl("Chamber", (23, 26), 10, 59, 60, 1)
    for x, y in [(11, 19), (34, 19), (11, 32), (34, 32)]:
        box("Chamber", (x, y, 27), (x + 2, y + 2, 52), 2)
        box("Chamber", (x - 1, y - 1, 26), (x + 3, y + 3, 29), 3)
        box("Chamber", (x - 1, y - 1, 50), (x + 3, y + 3, 53), 3)
    # Lid clips and deliberately restrained highlights on glass edges.
    for x in (17, 27):
        box("Chamber", (x, 23, 60), (x + 3, 29, 61), 2)
    comp("Slime", (23, 26, 31), True)
    cyl("Slime", (23, 26), 10, 28, 32, 5)
    orb("Slime", (23, 26, 35), (10, 9, 8), 5)
    orb("Slime", (18, 24, 39), (4, 4, 5), 5)
    orb("Slime", (29, 27, 38), (3, 4, 4), 5)
    box("Slime", (18, 17, 34), (21, 19, 38), 3)
    box("Slime", (26, 17, 34), (29, 19, 38), 3)
    box("Slime", (19, 16, 36), (20, 17, 37), 10)
    box("Slime", (27, 16, 36), (28, 17, 37), 10)
    box("Slime", (22, 17, 32), (25, 18, 33), 3)
    box("Slime", (16, 18, 33), (18, 19, 34), 7)
    box("Slime", (29, 18, 33), (31, 19, 34), 7)
    comp("Bubbles", (23, 26, 40), True)
    for c, r in [
        ((17, 26, 46), (2, 2, 2)),
        ((28, 26, 47), (2, 2, 2)),
        ((25, 30, 43), (1.5, 1.5, 1.5)),
    ]:
        orb("Bubbles", c, r, 6)
    comp("ControlTower", (47, 31, 23))
    box("ControlTower", (40, 25, 23), (54, 39, 43), 0, 1)
    box("ControlTower", (39, 24, 42), (55, 40, 44), 1)
    box("ControlTower", (42, 27, 44), (52, 37, 47), 3)
    box("ControlTower", (41, 26, 47), (53, 38, 49), 2)
    # Forward console with a stepped sloping profile from a 2D mask.
    comp("ControlPanel", (47, 19, 23))
    add(
        "ControlPanel",
        dict(
            kind="mask",
            rows=[
                "......######",
                ".....#######",
                "....########",
                "...#########",
                "..##########",
                ".###########",
                "############",
            ],
            origin=(40, 12, 23),
            depth=11,
            axis=0,
        ),
        2,
    )
    box("ControlPanel", (41, 11, 24), (51, 13, 30), 3)
    box("ControlPanel", (42, 10, 26), (46, 11, 28), 9)
    box("ControlPanel", (42, 9, 26), (45, 10, 27), 6, m="glow")
    for x, p in [(47, 7), (49, 8)]:
        box("ControlPanel", (x, 10, 25), (x + 1, 11, 27), p)
    comp("GaugeNeedle", (47, 24, 37), True)
    box("ControlTower", (42, 24, 33), (52, 25, 41), 2)
    box("ControlTower", (43, 23, 34), (51, 24, 40), 3)
    box("ControlTower", (44, 22, 35), (50, 23, 39), 9)
    box("GaugeNeedle", (47, 21, 36), (48, 22, 39), 7)
    comp("IndicatorLights", (47, 24, 31), True)
    for x, p in [(42, 7), (46, 8), (50, 5)]:
        box("IndicatorLights", (x, 23, 30), (x + 2, 24, 32), p, m="glow")
    # Thick top pipe is connected at both ends and has intentional coupling bands.
    comp("Pipe", (47, 32, 49))
    pipe(
        "Pipe",
        [(47, 32, 49), (47, 32, 64), (43, 32, 68), (33, 32, 68), (28, 32, 63), (28, 30, 59)],
        2.5,
        0,
        True,
    )
    for z in (50, 59):
        box("Pipe", (43, 28, z), (51, 36, z + 2), 2, 1)
    box("Pipe", (36, 28, 64), (39, 36, 72), 3, 1)
    box("Pipe", (35, 28, 64), (36, 36, 72), 2, 1)
    box("Pipe", (39, 28, 64), (40, 36, 72), 2, 1)
    # Side coolant manifold; multiple ribs read at game scale.
    comp("CoolingManifold", (57, 30, 14))
    box("CoolingManifold", (57, 25, 10), (60, 38, 18), 3, 1)
    for y in (26, 30, 34):
        box("CoolingManifold", (60, y, 11), (61, y + 2, 17), 2)
    # Functional attachment metadata remains outside mesh geometry.
    for name, c, pos in [
        ("BaseNode", "StaticBody", (32, 24, 0)),
        ("OutputPoint", "Chamber", (23, 26, 62)),
        ("FXNode", "Slime", (23, 26, 43)),
        ("InteractionPoint", "ControlPanel", (47, 10, 27)),
    ]:
        cmds.append(dict(op="attach", name=name, attachment=dict(component=c, position=pos)))


def tree(comp, add, box, cyl, orb, pipe, cmds):
    comp("Trunk", (31, 27, 0))
    box("Trunk", (27, 23, 0), (36, 32, 31), 12, 1)
    box("Trunk", (28, 24, 30), (35, 31, 49), 12)
    # Buttress roots and split branches are placed intentionally, not randomly.
    for lo, hi in [
        ((22, 24, 0), (29, 30, 5)),
        ((34, 25, 0), (42, 31, 4)),
        ((28, 18, 0), (34, 25, 4)),
        ((29, 30, 0), (35, 37, 5)),
    ]:
        box("Trunk", lo, hi, 12, 1)
    pipe("Trunk", [(30, 27, 24), (23, 27, 31), (17, 27, 34), (17, 27, 44)], 2.5, 12, True)
    pipe("Trunk", [(33, 28, 29), (39, 28, 36), (45, 28, 38), (45, 28, 48)], 2.5, 12, True)
    pipe("Trunk", [(31, 28, 35), (31, 37, 41), (31, 39, 50)], 2, 12, True)
    # Broad clean grain marks, sparse enough to avoid texture noise.
    box("Trunk", (27, 22, 6), (29, 23, 17), 13)
    box("Trunk", (30, 22, 19), (31, 23, 26), 19)
    box("Trunk", (35, 25, 8), (36, 27, 22), 13)
    box("Trunk", (31, 22, 9), (34, 23, 12), 18)
    box("Trunk", (32, 21, 10), (33, 22, 11), 13)
    comp("Canopy", (31, 27, 43), True)
    # Asymmetric interlocking cubic leaf masses, each with stepped corners.
    for lo, hi, p in [
        ((8, 18, 36), (26, 37, 53), 14),
        ((10, 19, 52), (25, 35, 55), 15),
        ((36, 18, 39), (55, 36, 56), 15),
        ((38, 20, 55), (52, 34, 59), 16),
        ((20, 29, 44), (43, 49, 61), 14),
        ((21, 12, 46), (41, 31, 66), 15),
        ((23, 14, 65), (39, 29, 69), 16),
        ((19, 24, 56), (43, 43, 73), 16),
        ((23, 27, 72), (39, 40, 76), 17),
    ]:
        box("Canopy", lo, hi, p, 1)
    # Surface panels and descending leaf lobes reinforce cube structure.
    for lo, hi, p in [
        ((10, 16, 39), (18, 19, 48), 15),
        ((16, 17, 46), (23, 19, 53), 16),
        ((24, 10, 49), (33, 13, 58), 16),
        ((32, 11, 59), (39, 14, 64), 17),
        ((46, 16, 42), (53, 19, 49), 14),
        ((53, 23, 45), (57, 31, 53), 16),
        ((20, 39, 49), (26, 46, 56), 15),
        ((36, 42, 55), (43, 47, 62), 15),
    ]:
        box("Canopy", lo, hi, p, 1)
    comp("LeafTips", (31, 27, 45), True)
    box("LeafTips", (13, 25, 32), (19, 32, 37), 14, 1)
    box("LeafTips", (45, 25, 35), (51, 31, 40), 14, 1)
    for name, c, pos in [("BaseNode", "Trunk", (31, 27, 0)), ("FXNode", "Canopy", (31, 27, 65))]:
        cmds.append(dict(op="attach", name=name, attachment=dict(component=c, position=pos)))


if __name__ == "__main__":
    write("slime-reactor", (64, 48, 76), reactor)
    write("campus-tree", (64, 56, 80), tree)
