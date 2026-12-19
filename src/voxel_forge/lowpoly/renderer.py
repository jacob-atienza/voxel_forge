"""Subprocess boundary and Unity-ready manifest generation for low-poly hard-surface assets."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from voxel_forge.config import blender_path
from voxel_forge.core.grid import atomic_json
from voxel_forge.events import event
from voxel_forge.export.profiles import export_profile
from voxel_forge.lowpoly.model import LowPolyProject, load_lowpoly, save_lowpoly
from voxel_forge.render.settings import RenderSettings


def run_lowpoly_blender(payload: dict, directory: Path, timeout: float = 600) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    job = directory / "geometry-job.json"
    atomic_json(job, payload)
    report_path = directory / "render-report.json"
    report_path.unlink(missing_ok=True)
    script = Path(__file__).resolve().parents[1] / "render" / "blender" / "lowpoly_worker.py"
    try:
        result = subprocess.run(
            [
                str(blender_path()),
                "-b",
                "-t",
                "8",
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
                str(job.resolve()),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError(
            "Blender exceeded execution time budget; saved low-poly geometry is intact"
        ) from error
    (directory / "blender.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode:
        raise ValueError(f"Blender failed ({result.returncode}); see {directory / 'blender.log'}")
    if not report_path.exists():
        raise ValueError(f"Blender did not produce report; see {directory / 'blender.log'}")
    return json.loads(report_path.read_text(encoding="utf-8"))


def process_lowpoly(
    project: LowPolyProject,
    directory: Path,
    *,
    render: bool = True,
    formats: list[str] | None = None,
    resolution: int = 640,
    samples: int = 32,
    component: str | None = None,
    profile: str = "unity",
    render_settings: RenderSettings | None = None,
    timeout_seconds: float = 600,
) -> dict:
    if resolution < 64 or resolution > 4096:
        raise ValueError("render resolution must be between 64 and 4096")
    if samples < 1:
        raise ValueError("samples must be positive")
    formats = formats or []
    settings = export_profile(profile)
    if any(f not in ("fbx", "obj", "glb") for f in formats):
        raise ValueError("supported exports: fbx,obj,glb")

    components = [
        c.model_dump(mode="json")
        for c in project.components.values()
        if any(p.operation == "add" for p in c.parts) and (component is None or c.name == component)
    ]
    if not components:
        raise ValueError("low-poly model/component has no additive geometry")

    directory.mkdir(parents=True, exist_ok=True)
    save_lowpoly(project, directory / "source.lowpoly.json")
    payload = {
        "state_hash": project.digest(),
        "generation_mode": "low_poly",
        "components": components,
        "materials": {k: m.model_dump(mode="json") for k, m in project.materials.items()},
        "render": render,
        "resolution": resolution,
        "samples": samples,
        "formats": formats,
        "profile": settings.model_dump(mode="json"),
        "render_settings": (render_settings or RenderSettings()).model_dump(mode="json"),
    }
    report = run_lowpoly_blender(payload, directory, timeout=timeout_seconds)
    geom = report["geometry"]
    mesh_metrics = {
        "part_count": project.total_parts(),
        "vertices": geom.get("vertices", 0),
        "triangles": geom.get("triangles", 0),
        "mesh_objects": len(geom.get("objects", [])),
        "materials": len(geom.get("materials", [])),
        "dimensions": geom.get("dimensions", [0, 0, 0]),
    }
    event(
        "geometry_processed",
        generation_mode="low_poly",
        state_hash=project.digest(),
        components=mesh_metrics["mesh_objects"],
        rendered=render,
        exports=",".join(formats),
    )
    report["mesh_metrics"] = mesh_metrics
    report["export_profile"] = settings.model_dump(mode="json")
    tri_warn = settings.triangle_warning or project.triangle_budget
    report["warnings"] = (
        [f"triangle count {mesh_metrics['triangles']} exceeds budget {tri_warn}"]
        if tri_warn and mesh_metrics["triangles"] > tri_warn
        else []
    )
    atomic_json(directory / "render-report.json", report)
    return report


def lowpoly_manifest(
    project: LowPolyProject, report: dict, directory: Path, profile: str = "unity"
) -> dict:
    if project.digest() != report.get("state_hash"):
        project = load_lowpoly(directory / "source.lowpoly.json")
        if project.digest() != report.get("state_hash"):
            raise ValueError("manifest source does not match the saved export geometry")
    settings = export_profile(profile)
    offset = report.get("origin_offset", [0.0, 0.0, 0.0])
    result = {
        "schema_version": 1,
        "generation_mode": "low_poly",
        "asset_id": str(uuid5(NAMESPACE_URL, "voxel-forge-lowpoly:" + project.name)),
        "name": project.name,
        "description": project.description,
        "state_hash": project.digest(),
        "coordinate_system": "right-handed X right, Y back, Z up; front is -Y",
        "export_axes": "Unity FBX/GLB: Y up, -Z forward, 1 unit = 1 meter (baked space transform)",
        "profile": settings.model_dump(mode="json"),
        "units": "meter",
        "origin_offset": offset,
        "origin": [0.0, 0.0, 0.0],
        "pivot": [0.0, 0.0, 0.0],
        "bounding_box": report["geometry"]["bounds"],
        "dimensions": report["geometry"]["dimensions"],
        "palette": project.palette,
        "materials": {k: m.model_dump(mode="json") for k, m in project.materials.items()},
        "components": [
            {
                "name": c.name,
                "pivot": [round(c.pivot[i] - offset[i], 5) for i in range(3)],
                "part_count": len(c.parts),
                "animated": c.animated,
                "exported": any(p.operation == "add" for p in c.parts),
            }
            for c in project.components.values()
        ],
        "attachments": {
            k: {
                **a.model_dump(mode="json"),
                "position": [round(a.position[i] - offset[i], 5) for i in range(3)],
            }
            for k, a in project.attachments.items()
        },
        "mesh_metrics": report["mesh_metrics"],
        "unity_import_notes": (
            "Drop asset.fbx into Unity Assets/; Scale Factor = 1.0 (meters), "
            "Bake Axis Conversion enabled, materials use Principled BSDF Metallic/Roughness "
            "mapped cleanly to Unity URP/HDRP Lit shaders."
        ),
        "collision_recommendations": (
            "Generate Box/Capsule colliders or a simplified Convex MeshCollider on primary chassis "
            "components; disable colliders on glass, emissive indicators, and small trim."
        ),
        "animation_recommendations": (
            "Animate named child MeshFilter/Transform components around their preserved pivots."
        ),
        "source_references": project.references,
        "generation_settings": {
            "geometry_engine": "parametric low-poly hard-surface (Blender bmesh + bevels/CSG)",
            "renderer": report["settings"],
        },
        "exports": report["exports"],
    }
    atomic_json(directory / "manifest.json", result)
    return result
