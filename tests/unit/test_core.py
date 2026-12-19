import json

import pytest
from pydantic import ValidationError

from voxel_forge.agent.tools import inspect_slice
from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import Cell, Component, Material, Project, load, save
from voxel_forge.core.operations import (
    Box,
    Combine,
    Cylinder,
    Ellipsoid,
    Mask,
    Pipe,
    Voxels,
    select,
)
from voxel_forge.core.snapshots import Workspace


def commands(*items):
    return command_adapter.validate_python(list(items))


def initial():
    return apply(
        Project(name="test", shape=(16, 16, 16)),
        commands(
            {"op": "create_component", "name": "Body"},
            {
                "op": "add",
                "component": "Body",
                "selection": {"kind": "box", "minimum": [2, 2, 2], "maximum": [5, 5, 5]},
            },
        ),
    )


def test_half_open_hollow_beveled_boxes():
    assert len(select(Box(minimum=(0, 0, 0), maximum=(3, 3, 3)))) == 27
    assert len(select(Box(minimum=(0, 0, 0), maximum=(3, 3, 3), wall=1))) == 26
    cut = select(Box(minimum=(0, 0, 0), maximum=(5, 5, 5), bevel=1))
    assert (0, 0, 0) not in cut and (2, 2, 0) in cut


@pytest.mark.parametrize(
    "shape",
    [
        Ellipsoid(center=(5, 5, 5), radii=(3, 2, 3)),
        Cylinder(center=(5, 5), radius=3, start=2, end=7),
        Pipe(points=[(2, 2, 2), (8, 2, 2), (8, 7, 2)], radius=1.5),
        Pipe(points=[(3, 3, 3), (3, 3, 3)], radius=1),
    ],
)
def test_selections_deterministic(shape):
    assert select(shape) and select(shape) == select(shape)


def test_hollow_cylinder_and_ellipsoid():
    assert (5, 5, 3) not in select(Cylinder(center=(5, 5), radius=3, start=2, end=5, wall=1))
    assert (5, 5, 5) not in select(Ellipsoid(center=(5, 5, 5), radii=(3, 3, 3), wall=1))


def test_mask_axes():
    mask = Mask(rows=["10", "11"], origin=(2, 3, 4), depth=2, axis=1)
    pts = select(mask)
    assert len(pts) == 6 and (2, 3, 5) in pts and (3, 3, 5) not in pts


@pytest.mark.parametrize("mode,count", [("union", 3), ("subtract", 1), ("intersect", 1)])
def test_boolean_selection(mode, count):
    a = Voxels(positions=[(1, 1, 1), (2, 1, 1)])
    b = Voxels(positions=[(2, 1, 1), (3, 1, 1)])
    assert len(select(Combine(mode=mode, selections=[a, b]))) == count


def test_paint_remove_replay_and_serialize(tmp_path):
    model = initial()
    edits = commands(
        {
            "op": "paint",
            "component": "Body",
            "selection": {"kind": "voxels", "positions": [[2, 2, 2]]},
            "material": "glass",
        },
        {
            "op": "remove",
            "component": "Body",
            "selection": {"kind": "voxels", "positions": [[3, 3, 3]]},
        },
    )
    model.materials["glass"] = Material(name="Glass", opacity=0.2)
    a = apply(model, edits)
    b = apply(model, commands(*json.loads(json.dumps([c.model_dump() for c in edits]))))
    assert a.digest() == b.digest()
    assert len(a.components["Body"].cells) == 26
    assert a.layers()["Body"][(2, 2, 2)].material == "glass"
    path = tmp_path / "model.json"
    save(a, path)
    assert load(path) == a


@pytest.mark.parametrize("position", [(-1, 0, 0), (16, 0, 0), (0, 16, 0), (0, 0, 16)])
def test_out_of_bounds_rolls_back(position):
    model = initial()
    before = model.digest()
    with pytest.raises(ValueError, match="out-of-bounds"):
        apply(
            model,
            commands(
                {
                    "op": "add",
                    "component": "Body",
                    "selection": {"kind": "voxels", "positions": [position]},
                }
            ),
        )
    assert model.digest() == before


def test_overlap_policies():
    m = initial()
    edit = {
        "op": "add",
        "component": "Other",
        "selection": {"kind": "voxels", "positions": [[2, 2, 2]]},
    }
    with pytest.raises(ValueError, match="overlap"):
        apply(m, commands({"op": "create_component", "name": "Other"}, edit))
    m = apply(m, commands({"op": "create_component", "name": "Other"}, {**edit, "overlap": "keep"}))
    assert len(m.components["Other"].cells) == 0
    m = apply(m, commands({**edit, "overlap": "replace"}))
    assert len(m.components["Body"].cells) == 26 and len(m.components["Other"].cells) == 1


def test_transform_rotation_mirror_translation_scale():
    m = initial()
    rotated = apply(
        m,
        commands(
            {
                "op": "transform",
                "component": "Body",
                "mode": "rotate",
                "pivot": [8, 8, 8],
                "quarter_turns": 4,
            }
        ),
    )
    assert rotated == m
    mirrored = apply(
        m,
        commands(
            {
                "op": "transform",
                "component": "Body",
                "mode": "mirror",
                "pivot": [8, 8, 8],
                "axis": 0,
            }
        ),
    )
    assert (13, 2, 2) in mirrored.layers()["Body"]
    translated = apply(
        m,
        commands(
            {
                "op": "transform",
                "component": "Body",
                "mode": "translate",
                "vector": [3, 0, 0],
                "duplicate_as": "Twin",
            }
        ),
    )
    assert len(translated.components) == 2
    scaled = apply(
        m, commands({"op": "transform", "component": "Body", "mode": "scale", "factor": 2})
    )
    assert len(scaled.components["Body"].cells) == 27 * 8


def test_hollow_material_replacement():
    m = initial()
    m = apply(
        m,
        commands(
            {"op": "hollow", "component": "Body"},
            {"op": "replace", "component": "Body", "material_to": "matte", "palette_to": 0},
        ),
    )
    assert len(m.components["Body"].cells) == 26


def test_snapshots_undo_redo(tmp_path):
    path = tmp_path / "model.json"
    save(initial(), path)
    w = Workspace(path)
    before = load(path).digest()
    w.snapshot("before")
    w.apply(
        commands(
            {
                "op": "remove",
                "component": "Body",
                "selection": {"kind": "voxels", "positions": [[2, 2, 2]]},
            }
        )
    )
    after = load(path).digest()
    assert after != before
    assert w.travel("undo").digest() == before
    assert w.travel("redo").digest() == after
    assert w.restore("before").digest() == before
    with pytest.raises(ValueError):
        w.snapshot("../escape")
    with pytest.raises(ValueError):
        w.restore("missing")


def test_schema_rejects_unknown_malformed_and_missing():
    for item in [
        {"op": "nonsense"},
        {"op": "add", "component": "Body"},
        {"op": "create_component", "name": "Body", "garbage": 1},
    ]:
        with pytest.raises(ValidationError):
            commands(item)
    with pytest.raises(ValueError):
        Box(minimum=(3, 3, 3), maximum=(0, 0, 0))
    with pytest.raises(ValueError):
        Mask(rows=["11", "1"], origin=(0, 0, 0), depth=1)
    with pytest.raises(ValueError):
        Project(name="x", palette=["red"])
    with pytest.raises(ValueError):
        Project(name="x", voxel_scale=float("inf"))
    with pytest.raises(ValueError):
        Project(
            name="x",
            components={"A": Component(name="A", cells=[Cell(position=(0, 0, 0), palette=3)])},
        )


def test_slice_inspection(tmp_path):
    path = tmp_path / "m.json"
    save(initial(), path)
    assert len(inspect_slice(path, 2, 2)["cells"]) == 9
    with pytest.raises(ValueError):
        inspect_slice(path, 3, 0)
