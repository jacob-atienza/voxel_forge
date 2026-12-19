import os

import pytest

from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import Project, atomic_json
from voxel_forge.export.manifest import manifest
from voxel_forge.render.renderer import process


@pytest.mark.blender
@pytest.mark.skipif(
    os.environ.get("VOXEL_FORGE_TEST_BLENDER") != "1",
    reason="explicit Blender test opt-in required",
)
def test_real_render_export_reimport(tmp_path):
    model = apply(
        Project(name="roundtrip"),
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "StaticBody", "pivot": [4, 4, 0]},
                {
                    "op": "add",
                    "component": "StaticBody",
                    "selection": {"kind": "box", "minimum": [1, 1, 0], "maximum": [8, 8, 4]},
                },
                {"op": "create_component", "name": "Rotor", "pivot": [4, 4, 5], "animated": True},
                {
                    "op": "add",
                    "component": "Rotor",
                    "selection": {"kind": "box", "minimum": [3, 3, 5], "maximum": [5, 5, 7]},
                },
            ]
        ),
    )
    report = process(model, tmp_path, formats=["fbx", "obj", "glb"], resolution=64, samples=1)
    assert all(e["passed"] for e in report["exports"].values())
    assert all((tmp_path / v["file"]).is_file() for v in report["views"].values())
    result = manifest(model, report, tmp_path, "roblox")
    assert result["state_hash"] == model.digest()
    assert len(result["components"]) == 2


@pytest.mark.blender
@pytest.mark.skipif(
    os.environ.get("VOXEL_FORGE_TEST_BLENDER") != "1",
    reason="explicit Blender test opt-in required",
)
def test_palette_atlas_roundtrip(tmp_path):
    model = apply(
        Project(name="atlas", palette=["#C68B59", "#82BBA5"]),
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "Body"},
                {
                    "op": "add",
                    "component": "Body",
                    "selection": {"kind": "box", "minimum": [0, 0, 0], "maximum": [4, 4, 4]},
                },
                {
                    "op": "paint",
                    "component": "Body",
                    "palette": 1,
                    "selection": {"kind": "box", "minimum": [2, 0, 0], "maximum": [4, 4, 4]},
                },
            ]
        ),
    )
    profile = tmp_path / "profile.json"
    atomic_json(profile, {"name": "generic", "texture_mode": "palette-atlas"})
    report = process(
        model,
        tmp_path / "export",
        render=False,
        formats=["fbx", "obj", "glb"],
        profile=str(profile),
    )
    assert (tmp_path / "export/palette.png").is_file()
    assert all(e["passed"] for e in report["exports"].values())
