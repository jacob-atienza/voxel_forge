import pytest

from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import Attachment, Material, Project
from voxel_forge.core.operations import Box, Repeat, Sweep, select
from voxel_forge.core.transforms import euler_matrix, multiply, transform_orientation
from voxel_forge.render.settings import RenderSettings


def make_model():
    return apply(
        Project(name="expressive"),
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "Body", "pivot": [8, 8, 8]},
                {
                    "op": "add",
                    "component": "Body",
                    "selection": {"kind": "box", "minimum": [6, 6, 6], "maximum": [10, 10, 10]},
                },
            ]
        ),
    )


def test_repeat_and_arbitrary_mask_sweep():
    shape = Repeat(selection=Box(minimum=(0, 0, 0), maximum=(2, 2, 2)), step=(3, 0, 0), count=3)
    assert len(select(shape)) == 24
    swept = select(Sweep(rows=["10", "11"], points=[(2, 2, 2), (2, 2, 6)], axis=2))
    assert len(swept) == 15 and (3, 3, 4) not in swept


def test_fractional_scale_rotation_and_attachments():
    model = make_model()
    model.attachments["A"] = Attachment(component="Body", position=(8, 8, 10))
    scaled = apply(
        model,
        command_adapter.validate_python(
            [
                {
                    "op": "transform",
                    "component": "Body",
                    "mode": "scale",
                    "pivot": [8, 8, 8],
                    "factor": 0.5,
                }
            ]
        ),
    )
    assert len(scaled.components["Body"].cells) == 8
    assert scaled.attachments["A"].position == (8, 8, 9)
    rotated = apply(
        model,
        command_adapter.validate_python(
            [
                {
                    "op": "transform",
                    "component": "Body",
                    "mode": "rotate",
                    "pivot": [8, 8, 8],
                    "axis": 0,
                    "angle_degrees": 90,
                }
            ]
        ),
    )
    assert rotated.attachments["A"].position == (8, 6, 8)
    assert rotated.attachments["A"].rotation == (90, 0, 0)
    assert len(rotated.components["Body"].cells) == 64
    tilted = apply(
        model,
        command_adapter.validate_python(
            [
                {
                    "op": "transform",
                    "component": "Body",
                    "mode": "rotate",
                    "pivot": [8, 8, 8],
                    "angle_degrees": 45,
                }
            ]
        ),
    )
    assert tilted.components["Body"].cells


def test_boolean_component_and_selection():
    m = make_model()
    m = apply(
        m,
        command_adapter.validate_python(
            [
                {
                    "op": "boolean",
                    "component": "Body",
                    "mode": "subtract",
                    "selection": {"kind": "box", "minimum": [7, 7, 7], "maximum": [9, 9, 9]},
                }
            ]
        ),
    )
    assert len(m.components["Body"].cells) == 56
    m = apply(
        m,
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "Other"},
                {
                    "op": "add",
                    "component": "Other",
                    "selection": {"kind": "voxels", "positions": [[0, 0, 0]]},
                },
                {"op": "boolean", "component": "Body", "mode": "union", "other": "Other"},
            ]
        ),
    )
    assert len(m.components["Body"].cells) == 57
    assert not m.components["Other"].cells


def test_render_settings_reject_unsafe_paths():
    with pytest.raises(ValueError):
        RenderSettings(views={"../escape": (1, 1, 1)})
    with pytest.raises(ValueError):
        RenderSettings(views={"front": (0, 0, 0)})


@pytest.mark.parametrize("resolution", [16, 32, 64, 128])
def test_supported_grid_resolutions(resolution):
    m = apply(
        Project(name="resolution", shape=(resolution,) * 3),
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "Detail"},
                {
                    "op": "add",
                    "component": "Detail",
                    "selection": {
                        "kind": "voxels",
                        "positions": [[resolution - 1, resolution - 1, resolution - 1]],
                    },
                },
            ]
        ),
    )
    assert len(m.components["Detail"].cells) == 1


def test_huge_invalid_extent_rejected_before_allocation():
    with pytest.raises(ValueError, match="out-of-bounds"):
        apply(
            make_model(),
            command_adapter.validate_python(
                [
                    {
                        "op": "add",
                        "component": "Body",
                        "selection": {
                            "kind": "box",
                            "minimum": [0, 0, 0],
                            "maximum": [1000000000] * 3,
                        },
                    }
                ]
            ),
        )


def test_palette_shrink_with_transactional_remap():
    model = make_model()
    model.palette.append("#FFFFFF")
    commands = command_adapter.validate_python(
        [
            {
                "op": "paint",
                "component": "Body",
                "palette": 1,
                "selection": {"kind": "box", "minimum": [6, 6, 6], "maximum": [10, 10, 10]},
            }
        ]
    )
    model = apply(model, commands)
    result = apply(
        model,
        command_adapter.validate_python(
            [
                {"op": "replace", "component": "Body", "palette_from": 1, "palette_to": 0},
                {"op": "define_palette", "colors": ["#AABBCC"]},
            ]
        ),
    )
    assert result.palette == ["#AABBCC"]
    assert all(c.palette == 0 for c in result.components["Body"].cells)


def test_compound_attachment_rotation_and_mirrored_frame():
    original = (20.0, 30.0, 40.0)
    result = transform_orientation(original, "rotate", 1, 90)
    expected = multiply(euler_matrix((0, 90, 0)), euler_matrix(original))
    actual = euler_matrix(result)
    assert max(abs(expected[i][j] - actual[i][j]) for i in range(3) for j in range(3)) < 1e-8
    mirrored = euler_matrix(transform_orientation(original, "mirror", 0, 0))
    source = euler_matrix(original)
    for axis in (1, 2):
        assert mirrored[0][axis] == pytest.approx(-source[0][axis])
        assert mirrored[1][axis] == pytest.approx(source[1][axis])
        assert mirrored[2][axis] == pytest.approx(source[2][axis])


def test_paint_preserves_unspecified_properties():
    model = make_model()
    model.palette.append("#ABCDEF")
    model.materials["glass"] = Material(name="Glass", opacity=0.2)
    model = apply(
        model,
        command_adapter.validate_python(
            [
                {
                    "op": "paint",
                    "component": "Body",
                    "material": "glass",
                    "selection": {"kind": "voxels", "positions": [[6, 6, 6]]},
                },
                {
                    "op": "paint",
                    "component": "Body",
                    "palette": 1,
                    "selection": {"kind": "voxels", "positions": [[6, 6, 6]]},
                },
            ]
        ),
    )
    cell = model.layers()["Body"][(6, 6, 6)]
    assert cell.palette == 1 and cell.material == "glass"


def test_rounding_and_explicit_transform_overlap():
    rounded = select(Box(minimum=(0, 0, 0), maximum=(8, 8, 8), rounding=3))
    assert (0, 0, 0) not in rounded and (4, 4, 0) in rounded
    model = make_model()
    model = apply(
        model,
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "Other"},
                {
                    "op": "add",
                    "component": "Other",
                    "selection": {"kind": "voxels", "positions": [[0, 0, 0]]},
                },
            ]
        ),
    )
    move = {"op": "transform", "component": "Other", "mode": "translate", "vector": [6, 6, 6]}
    with pytest.raises(ValueError, match="overlap"):
        apply(model, command_adapter.validate_python([move]))
    model = apply(model, command_adapter.validate_python([{**move, "overlap": "replace"}]))
    assert (6, 6, 6) in model.layers()["Other"] and (6, 6, 6) not in model.layers()["Body"]


def test_custom_profile_region_query_and_hollowing(tmp_path):
    from voxel_forge.agent.tools import inspect_region
    from voxel_forge.core.grid import save
    from voxel_forge.profiles.art import load_art_profile

    profile = tmp_path / "art.json"
    profile.write_text('{"name":"custom","style":"cubic", "preferred_resolution":128}')
    assert load_art_profile(str(profile))["preferred_resolution"] == 128
    model = apply(
        make_model(),
        command_adapter.validate_python(
            [
                {
                    "op": "hollow",
                    "component": "Body",
                    "selection": {"kind": "box", "minimum": [6, 6, 6], "maximum": [9, 9, 9]},
                }
            ]
        ),
    )
    assert len(model.components["Body"].cells) == 63
    path = tmp_path / "model.json"
    save(model, path)
    result = inspect_region(path, (6, 6, 6), (10, 10, 10), limit=1)
    assert result["total"] == 63 and len(result["cells"]) == 1 and result["next_offset"] == 1


def test_step_quantized_shapes_panel_and_clear():
    from voxel_forge.core.operations import Cylinder, Ellipsoid, Panel, Pipe
    from voxel_forge.profiles.art import load_art_profile

    # Art profile separates technical and artistic resolutions
    lab = load_art_profile("mutate-a-lab")
    assert lab["technical_resolution"] == 64
    assert lab["artistic_resolution"] == 32
    assert lab["major_alignment"] == 2
    assert lab["voxel_style"] == "chunky-voxel"
    assert sum(lab["evaluation_weights"].values()) == pytest.approx(1.0)

    # step=2 Cylinder aligns every occupied cross-section cell into full 2x2 blocks
    cyl = select(Cylinder(center=(16, 16), radius=6, start=4, end=8, step=2))
    assert cyl
    for x, y, z in cyl:
        bx, by = (x // 2) * 2, (y // 2) * 2
        assert all((bx + dx, by + dy, z) in cyl for dx in (0, 1) for dy in (0, 1))

    # step=2 Ellipsoid aligns cells into 2x2x2 blocks
    ell = select(Ellipsoid(center=(16, 16, 16), radii=(6, 6, 6), step=2))
    assert ell
    for x, y, z in ell:
        bx, by, bz = (x // 2) * 2, (y // 2) * 2, (z // 2) * 2
        assert all(
            (bx + dx, by + dy, bz + dz) in ell for dx in (0, 1) for dy in (0, 1) for dz in (0, 1)
        )

    # step=2 Pipe keeps 2x2x2 chunky bend steps
    pipe_pts = select(Pipe(points=[(8, 8, 8), (16, 8, 8), (16, 16, 8)], radius=2.5, step=2))
    assert pipe_pts
    for x, y, z in pipe_pts:
        bx, by, bz = (x // 2) * 2, (y // 2) * 2, (z // 2) * 2
        assert all(
            (bx + dx, by + dy, bz + dz) in pipe_pts
            for dx in (0, 1)
            for dy in (0, 1)
            for dz in (0, 1)
        )

    # Panel selection constructs frame, recess, and evenly spaced slots
    frame = select(Panel(minimum=(4, 0, 4), maximum=(16, 2, 16), axis=1, border=2, part="frame"))
    recess = select(Panel(minimum=(4, 0, 4), maximum=(16, 2, 16), axis=1, border=2, part="recess"))
    slots = select(
        Panel(
            minimum=(4, 0, 4),
            maximum=(16, 2, 16),
            axis=1,
            border=2,
            slots=3,
            slot_gap=1,
            part="slots",
        )
    )
    assert frame and recess and slots
    assert frame.isdisjoint(recess)
    assert slots <= recess

    # Clear command and clear_component=True on add
    model = make_model()
    cleared = apply(model, command_adapter.validate_python([{"op": "clear", "component": "Body"}]))
    assert len(cleared.components["Body"].cells) == 0
    replaced = apply(
        model,
        command_adapter.validate_python(
            [
                {
                    "op": "add",
                    "component": "Body",
                    "clear_component": True,
                    "selection": {"kind": "box", "minimum": [0, 0, 0], "maximum": [2, 2, 2]},
                }
            ]
        ),
    )
    assert len(replaced.components["Body"].cells) == 8
