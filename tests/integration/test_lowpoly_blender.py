"""Real headless Blender integration test for low-poly hard-surface Unity compilation & export."""

from __future__ import annotations

from pathlib import Path

import pytest

from voxel_forge.lowpoly.commands import apply_lowpoly, lowpoly_command_adapter
from voxel_forge.lowpoly.model import LowPolyProject
from voxel_forge.lowpoly.renderer import lowpoly_manifest, process_lowpoly


@pytest.mark.blender
def test_lowpoly_hard_surface_unity_blender_render_and_roundtrip(tmp_path: Path) -> None:
    base = LowPolyProject(name="unity-power-cell", description="Low-poly hard-surface power cell")
    cmds = lowpoly_command_adapter.validate_python(
        [
            {"op": "create_component", "name": "Chassis", "pivot": [0.0, 0.0, 0.0]},
            {
                "op": "create_component",
                "name": "EnergyCore",
                "pivot": [0.0, 0.0, 0.55],
                "animated": True,
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "main_hull",
                    "kind": "box",
                    "material": "body",
                    "position": [0.0, 0.0, 0.45],
                    "size": [1.0, 0.75, 0.8],
                    "bevel_width": 0.03,
                    "bevel_segments": 1,
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "front_recess",
                    "kind": "box",
                    "operation": "subtract",
                    "material": "trim",
                    "position": [0.0, -0.35, 0.5],
                    "size": [0.46, 0.14, 0.36],
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "mirror_x": True,
                "part": {
                    "id": "armor_flank",
                    "kind": "wedge",
                    "material": "trim",
                    "position": [0.54, 0.0, 0.3],
                    "size": [0.14, 0.65, 0.45],
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "top_handle",
                    "kind": "pipe",
                    "material": "metal",
                    "position": [0.0, 0.0, 0.85],
                    "radius": 0.025,
                    "segments": 8,
                    "path": [
                        [-0.24, 0.0, 0.0],
                        [-0.24, 0.0, 0.1],
                        [0.24, 0.0, 0.1],
                        [0.24, 0.0, 0.0],
                    ],
                },
            },
            {
                "op": "add_part",
                "component": "EnergyCore",
                "part": {
                    "id": "core_cylinder",
                    "kind": "cylinder",
                    "material": "emissive",
                    "position": [0.0, -0.26, 0.5],
                    "radius_bottom": 0.12,
                    "radius_top": 0.10,
                    "height": 0.28,
                    "segments": 12,
                    "smooth_shading": True,
                },
            },
            {
                "op": "add_part",
                "component": "EnergyCore",
                "part": {
                    "id": "core_collar",
                    "kind": "torus",
                    "material": "metal",
                    "position": [0.0, -0.26, 0.5],
                    "major_radius": 0.13,
                    "minor_radius": 0.02,
                    "major_segments": 14,
                    "minor_segments": 6,
                },
            },
        ]
    )
    project = apply_lowpoly(base, cmds)
    out_dir = tmp_path / "unity_out"
    report = process_lowpoly(
        project,
        out_dir,
        render=True,
        formats=["fbx", "glb", "obj"],
        resolution=256,
        samples=8,
        profile="unity",
    )
    assert report["generation_mode"] == "low_poly"
    assert report["geometry"]["triangles"] > 0
    assert report["geometry"]["triangles"] < 8000
    assert sorted(report["geometry"]["objects"]) == ["Chassis", "EnergyCore"]
    for fmt in ("fbx", "glb", "obj"):
        assert report["exports"][fmt]["passed"] is True, report["exports"][fmt]["problems"]
        assert (out_dir / f"asset.{fmt}").is_file()
    for view in ("front", "rear", "three-quarter", "thumbnail"):
        assert (out_dir / f"{view}.png").is_file()

    doc = lowpoly_manifest(project, report, out_dir, "unity")
    assert doc["units"] == "meter"
    assert doc["profile"]["name"] == "unity"
    assert (out_dir / "manifest.json").is_file()
