from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from voxel_forge.core.grid import Project, atomic_json, load
from voxel_forge.export.profiles import export_profile


def manifest(project: Project, report: dict, directory: Path, profile: str) -> dict:
    if project.digest() != report.get("state_hash"):
        project = load(directory / "source.voxel.json")
        if project.digest() != report.get("state_hash"):
            raise ValueError("manifest source does not match the saved export geometry")
    settings = export_profile(profile)
    offset = report.get("origin_offset", [0, 0, 0])
    result = {
        "schema_version": 1,
        "asset_id": str(uuid5(NAMESPACE_URL, "voxel-forge:" + project.name)),
        "name": project.name,
        "description": project.description,
        "state_hash": project.digest(),
        "grid_resolution": project.shape,
        "voxel_scale": project.voxel_scale,
        "coordinate_system": "right-handed X right, Y back, Z up; front is -Y",
        "export_axes": "FBX/GLB/OBJ: Y up, front -Z (Blender conversion)",
        "profile": settings.model_dump(),
        "units": "stud" if settings.name == "roblox" else "unit",
        "origin_offset_from_grid": offset,
        "origin": [0, 0, 0],
        "pivot": [0, 0, 0],
        "bounding_box": report["geometry"]["bounds"],
        "dimensions": report["geometry"]["dimensions"],
        "palette": project.palette,
        "materials": {k: m.model_dump() for k, m in project.materials.items()},
        "components": [
            {
                "name": c.name,
                "pivot_grid": c.pivot,
                "pivot": [c.pivot[i] * project.voxel_scale - offset[i] for i in range(3)],
                "transform": {
                    "translation": [c.pivot[i] * project.voxel_scale - offset[i] for i in range(3)],
                    "rotation": [0, 0, 0],
                    "scale": [1, 1, 1],
                },
                "animated": c.animated,
                "exported": bool(c.cells),
            }
            for c in project.components.values()
        ],
        "attachments": {
            k: {
                **a.model_dump(),
                "position": [a.position[i] * project.voxel_scale - offset[i] for i in range(3)],
            }
            for k, a in project.attachments.items()
        },
        "mesh_metrics": report["mesh_metrics"],
        "collision_recommendations": (
            "Use a separate low-detail opaque body proxy; disable collision on glass, s"
            "lime, lights and decorative meshes."
        ),
        "animation_recommendations": (
            "Animate named components about their manifest pivots. No skeleton or anima"
            "tion clips are generated."
        ),
        "source_references": project.references,
        "generation_settings": {"mesher": "material-aware greedy", "renderer": report["settings"]},
        "exports": report["exports"],
        "compatibility": (
            "OBJ bakes component origins into world vertices; restore pivots from this "
            "manifest. Roblox importer appearance requires a Studio visual check; alpha"
            " and emissive properties vary."
        ),
    }
    atomic_json(directory / "manifest.json", result)
    return result
