"""Run in Blender: inspect actual FBX surface geometry for matched-studio rendering."""

import hashlib
import json
import sys
from pathlib import Path

import bpy

source = Path(sys.argv[sys.argv.index("--") + 1])
destination = Path(sys.argv[sys.argv.index("--") + 2])
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=str(source))
palette = []
materials = {}
meshes = []


def srgb(v):
    return v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


for o in bpy.context.scene.objects:
    if o.type != "MESH":
        continue
    pairs = []
    for m in o.data.materials:
        node = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        rgb = node.inputs["Base Color"].default_value[:3]
        color = "#" + "".join(f"{round(max(0, min(1, srgb(v))) * 255):02X}" for v in rgb)
        if color not in palette:
            palette.append(color)
        materials[m.name] = {
            "name": m.name,
            "opacity": node.inputs["Alpha"].default_value,
            "roughness": node.inputs["Roughness"].default_value,
            "emission": 0,
        }
        pairs.append([palette.index(color), m.name])
    meshes.append(
        {
            "name": o.name,
            "pivot": [0, 0, 0],
            "vertices": [list(o.matrix_world @ v.co) for v in o.data.vertices],
            "faces": [list(p.vertices) for p in o.data.polygons],
            "materials": [pairs[p.material_index] for p in o.data.polygons],
        }
    )
result = {
    "state_hash": hashlib.sha256(source.read_bytes()).hexdigest(),
    "meshes": meshes,
    "palette": palette,
    "materials": materials,
    "render": True,
    "formats": [],
    "resolution": 900,
    "samples": 64,
    "profile": {"name": "benchmark", "texture_mode": "materials"},
    "origin_offset": [0, 0, 0],
}
destination.write_text(json.dumps(result), encoding="utf-8")
