import json
from pathlib import Path

import bpy
from mathutils import Vector

root = Path(__file__).resolve().parents[1]
bpy.ops.wm.open_mainfile(filepath=str(root / "benchmarks/slime_reactor/source-inspection.blend"))
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
pts = [o.matrix_world @ Vector(v) for o in meshes for v in o.bound_box]
lo = Vector(tuple(min(p[i] for p in pts) for i in range(3)))
hi = Vector(tuple(max(p[i] for p in pts) for i in range(3)))
center = (lo + hi) / 2
s = bpy.context.scene
s.render.engine = "CYCLES"
s.cycles.samples = 24
s.render.resolution_x = 800
s.render.resolution_y = 800
s.render.resolution_percentage = 100
s.world = bpy.data.worlds.new("Studio")
s.world.use_nodes = True
s.world.node_tree.nodes["Background"].inputs[0].default_value = (0.65, 0.70, 0.75, 1)
s.world.node_tree.nodes["Background"].inputs[1].default_value = 0.7
for loc, power, size in [((3, -4, 7), 650, 5), ((-4, -1, 4), 450, 4), ((2, 5, 6), 800, 3)]:
    bpy.ops.object.light_add(type="AREA", location=center + Vector(loc))
    o = bpy.context.object
    o.data.energy = power
    o.data.shape = "DISK"
    o.data.size = size
    o.rotation_euler = (center - o.location).to_track_quat("-Z", "Y").to_euler()
bpy.ops.object.camera_add()
cam = bpy.context.object
s.camera = cam
cam.data.type = "ORTHO"
cam.data.ortho_scale = max(hi - lo) * 1.45
out = root / "benchmarks/slime_reactor/previews"
out.mkdir(exist_ok=True)
for name, d in [
    ("three-quarter", (6, -9, 6)),
    ("front", (0, -10, 0)),
    ("rear", (0, 10, 0)),
    ("left", (-10, 0, 0)),
    ("right", (10, 0, 0)),
    ("top", (0, 0, 10)),
]:
    cam.location = center + Vector(d)
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    s.render.filepath = str(out / (name + ".png"))
    bpy.ops.render.render(write_still=True)
r = json.loads((root / "benchmarks/slime_reactor/inspection.json").read_text())
mats = {m["name"]: m for o in r for m in o["materials"]}
summary = dict(
    objects=len(r),
    vertices=sum(o["vertices"] for o in r),
    triangles=sum(o["triangles"] for o in r),
    dimensions=list(hi - lo),
    bounds=[list(lo), list(hi)],
    materials=mats,
    components=[o["name"] for o in r],
)
(root / "benchmarks/slime_reactor/summary.json").write_text(json.dumps(summary, indent=2))
