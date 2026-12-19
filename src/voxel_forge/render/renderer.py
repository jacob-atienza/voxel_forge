"""Subprocess boundary: package Python never imports bpy."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from voxel_forge.config import blender_path
from voxel_forge.core.grid import Project, atomic_json, save
from voxel_forge.events import event
from voxel_forge.export.profiles import export_profile
from voxel_forge.mesh.mesher import mesh_project, metrics
from voxel_forge.mesh.validator import validate_mesh
from voxel_forge.render.settings import RenderSettings


def run_blender(payload: dict, directory: Path, timeout: float = 600) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    job = directory / "geometry-job.json"
    atomic_json(job, payload)
    report_path = directory / "render-report.json"
    report_path.unlink(missing_ok=True)
    script = Path(__file__).parent / "blender" / "worker.py"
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
            "Blender exceeded execution time budget; saved geometry is intact"
        ) from error
    (directory / "blender.log").write_text(result.stdout + result.stderr, encoding="utf-8")
    if result.returncode:
        raise ValueError(f"Blender failed ({result.returncode}); see {directory / 'blender.log'}")
    if not report_path.exists():
        raise ValueError(f"Blender did not produce report; see {directory / 'blender.log'}")
    return json.loads(report_path.read_text(encoding="utf-8"))


def process(
    project: Project,
    directory: Path,
    *,
    render: bool = True,
    formats: list[str] | None = None,
    resolution: int = 640,
    samples: int = 32,
    component: str | None = None,
    profile: str = "generic",
    render_settings: RenderSettings | None = None,
    timeout_seconds: float = 600,
) -> dict:
    if resolution < 64 or resolution > 4096:
        raise ValueError("render resolution must be between 64 and 4096")
    if samples < 1:
        raise ValueError("samples must be positive")
    formats = formats or []
    settings = export_profile(profile)
    if settings.voxel_scale is not None:
        project = project.model_copy(update={"voxel_scale": settings.voxel_scale})
    if any(f not in ("fbx", "obj", "glb") for f in formats):
        raise ValueError("supported exports: fbx,obj,glb")
    meshes = mesh_project(project)
    if component:
        meshes = [m for m in meshes if m.name == component]
    if not meshes:
        raise ValueError("model/component is empty")
    for mesh in meshes:
        if errors := validate_mesh(mesh):
            raise ValueError(f"{mesh.name}: {errors}")
    mesh_metrics = metrics(project, meshes)
    lo, hi = mesh_metrics["bounds_grid"]
    offset = (
        [((lo[i] + hi[i]) / 2 if i < 2 else lo[i]) * project.voxel_scale for i in range(3)]
        if settings.origin == "base-center"
        else [0, 0, 0]
    )
    directory.mkdir(parents=True, exist_ok=True)
    save(project, directory / "source.voxel.json")
    payload = {
        "state_hash": project.digest(),
        "meshes": [m.payload() for m in meshes],
        "palette": project.palette,
        "materials": {k: m.model_dump() for k, m in project.materials.items()},
        "render": render,
        "resolution": resolution,
        "samples": samples,
        "formats": formats,
        "profile": settings.model_dump(),
        "origin_offset": offset,
        "render_settings": (render_settings or RenderSettings()).model_dump(mode="json"),
    }
    report = run_blender(payload, directory, timeout=timeout_seconds)
    event(
        "geometry_processed",
        state_hash=project.digest(),
        components=len(meshes),
        rendered=render,
        exports=",".join(formats),
    )
    report["mesh_metrics"] = mesh_metrics
    report["export_profile"] = settings.model_dump()
    report["warnings"] = (
        ["configured triangle warning exceeded"]
        if settings.triangle_warning and mesh_metrics["triangles"] > settings.triangle_warning
        else []
    )
    atomic_json(directory / "render-report.json", report)
    return report
