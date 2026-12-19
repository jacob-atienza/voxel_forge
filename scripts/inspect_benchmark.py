import json
from pathlib import Path

import bpy
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
root = Path(__file__).resolve().parents[1]
out = root / "benchmarks/slime_reactor"
bpy.ops.import_scene.fbx(filepath=str(out / "references/slime_reactor.fbx"))
report = []
for o in bpy.context.scene.objects:
    if o.type == "MESH":
        o.data.calc_loop_triangles()
        report.append(
            dict(
                name=o.name,
                vertices=len(o.data.vertices),
                polygons=len(o.data.polygons),
                triangles=len(o.data.loop_triangles),
                dimensions=list(o.dimensions),
                location=list(o.location),
                bounds=[list(o.matrix_world @ Vector(c)) for c in o.bound_box],
                materials=[
                    dict(
                        name=m.name,
                        diffuse=list(m.diffuse_color),
                        nodes=[
                            dict(
                                type=n.type,
                                inputs={
                                    i.name: list(i.default_value)
                                    if hasattr(i.default_value, "__len__")
                                    else i.default_value
                                    for i in n.inputs
                                    if hasattr(i, "default_value")
                                    and i.name
                                    in ["Base Color", "Alpha", "Roughness", "Transmission Weight"]
                                },
                            )
                            for n in m.node_tree.nodes
                        ]
                        if m.use_nodes
                        else [],
                    )
                    for m in o.data.materials
                    if m
                ],
            )
        )
(out / "inspection.json").write_text(json.dumps(report, indent=2))
bpy.ops.wm.save_as_mainfile(filepath=str(out / "source-inspection.blend"))
print("Inspected", len(report), "mesh objects")
