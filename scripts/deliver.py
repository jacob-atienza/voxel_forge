from pathlib import Path

from voxel_forge.core.grid import load
from voxel_forge.export.manifest import manifest
from voxel_forge.render.renderer import process

for name in ("slime-reactor", "campus-tree"):
    p = Path("outputs") / name
    m = load(p / "model.voxel.json")
    r = process(
        m, p / "final", formats=["fbx", "obj", "glb"], resolution=900, samples=64, profile="roblox"
    )
    manifest(m, r, p / "final", "roblox")
    print(name, r["mesh_metrics"])
