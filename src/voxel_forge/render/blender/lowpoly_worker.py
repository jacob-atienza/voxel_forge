"""Executed only inside Blender for low-poly hard-surface 3D compilation, rendering, and export."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

job = Path(sys.argv[sys.argv.index("--") + 1])
data = json.loads(job.read_text(encoding="utf-8"))
out = job.parent
bpy.ops.wm.read_factory_settings(use_empty=True)


def linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear_rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(linear(int(h[i : i + 2], 16) / 255.0) for i in (0, 2, 4))


materials = {}
for mat_id, spec in data["materials"].items():
    rgb = hex_to_linear_rgb(spec["color"])
    em_rgb = hex_to_linear_rgb(spec["emission_color"]) if spec.get("emission_color") else rgb
    m = bpy.data.materials.new(mat_id)
    m.diffuse_color = (*rgb, spec["opacity"])
    m.use_nodes = True
    node = m.node_tree.nodes.get("Principled BSDF")
    node.inputs["Base Color"].default_value = (*rgb, 1.0)
    node.inputs["Roughness"].default_value = spec["roughness"]
    if "Metallic" in node.inputs:
        node.inputs["Metallic"].default_value = spec.get("metallic", 0.0)
    node.inputs["Alpha"].default_value = spec["opacity"]
    node.inputs["Emission Color"].default_value = (*em_rgb, 1.0)
    node.inputs["Emission Strength"].default_value = spec.get("emission", 0.0)
    if spec["opacity"] < 1.0:
        m.surface_render_method = "DITHERED"
        if "Specular IOR Level" in node.inputs:
            node.inputs["Specular IOR Level"].default_value = 0.25
    materials[mat_id] = m


def build_part_bmesh(part):
    bm = bmesh.new()
    kind = part["kind"]

    if kind == "box":
        sx, sy, sz = part["size"]
        bmesh.ops.create_cube(bm, size=1.0)
        bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)

    elif kind == "wedge":
        sx, sy, sz = part["size"]
        hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
        # Sloped front-to-back ramp (low at -Y front, tall at +Y rear)
        verts = [
            bm.verts.new((-hx, -hy, -hz)),
            bm.verts.new((hx, -hy, -hz)),
            bm.verts.new((hx, hy, -hz)),
            bm.verts.new((-hx, hy, -hz)),
            bm.verts.new((hx, hy, hz)),
            bm.verts.new((-hx, hy, hz)),
        ]
        bm.faces.new((verts[0], verts[3], verts[2], verts[1]))  # bottom
        bm.faces.new((verts[3], verts[5], verts[4], verts[2]))  # rear vertical
        bm.faces.new((verts[0], verts[1], verts[4], verts[5]))  # front slope
        bm.faces.new((verts[0], verts[5], verts[3]))  # left tri
        bm.faces.new((verts[1], verts[2], verts[4]))  # right tri

    elif kind == "cylinder":
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=part["segments"],
            radius1=part["radius_bottom"],
            radius2=part["radius_top"],
            depth=part["height"],
        )

    elif kind == "cone":
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            cap_tris=False,
            segments=part["segments"],
            radius1=part["radius"],
            radius2=0.0,
            depth=part["height"],
        )

    elif kind == "sphere":
        bmesh.ops.create_uvsphere(
            bm,
            u_segments=part["segments"],
            v_segments=part["rings"],
            radius=part["radius"],
        )

    elif kind == "capsule":
        r = part["radius"]
        body_h = max(0.0, part["height"] - 2.0 * r)
        rings = max(4, part["rings"])
        if rings % 2 == 1:
            rings += 1
        bmesh.ops.create_uvsphere(bm, u_segments=part["segments"], v_segments=rings, radius=r)
        if body_h > 1e-5:
            half = body_h / 2.0
            for v in bm.verts:
                if v.co.z > 1e-5:
                    v.co.z += half
                elif v.co.z < -1e-5:
                    v.co.z -= half

    elif kind == "torus":
        maj_r = part["major_radius"]
        min_r = part["minor_radius"]
        maj_seg = part["major_segments"]
        min_seg = part["minor_segments"]
        grid = []
        for i in range(maj_seg):
            theta = 2.0 * math.pi * i / maj_seg
            ct, st = math.cos(theta), math.sin(theta)
            ring = []
            for j in range(min_seg):
                phi = 2.0 * math.pi * j / min_seg
                cp, sp = math.cos(phi), math.sin(phi)
                rr = maj_r + min_r * cp
                ring.append(bm.verts.new((rr * ct, rr * st, min_r * sp)))
            grid.append(ring)
        for i in range(maj_seg):
            ni = (i + 1) % maj_seg
            for j in range(min_seg):
                nj = (j + 1) % min_seg
                bm.faces.new((grid[i][j], grid[ni][j], grid[ni][nj], grid[i][nj]))

    elif kind == "extrude_polygon":
        pts = part["points"]
        depth = part["depth"]
        hz = depth / 2.0
        bottom = [bm.verts.new((p[0], p[1], -hz)) for p in pts]
        top = [bm.verts.new((p[0], p[1], hz)) for p in pts]
        bm.faces.new(list(reversed(bottom)))
        bm.faces.new(top)
        n = len(pts)
        for i in range(n):
            ni = (i + 1) % n
            bm.faces.new((bottom[i], bottom[ni], top[ni], top[i]))

    elif kind == "pipe":
        raw_path = [Vector(p) for p in part["path"]]
        # Deduplicate consecutive identical points
        path = [raw_path[0]]
        for pt in raw_path[1:]:
            if (pt - path[-1]).length > 1e-5:
                path.append(pt)
        if len(path) < 2:
            raise ValueError(f"pipe '{part['id']}' has degenerate path")
        r = part["radius"]
        seg = part["segments"]
        rings_verts = []
        prev_t = (path[1] - path[0]).normalized()
        ref = Vector((0.0, 0.0, 1.0)) if abs(prev_t.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        normal = prev_t.cross(ref).normalized()
        binormal = prev_t.cross(normal).normalized()
        for idx, pt in enumerate(path):
            if idx == 0:
                tangent = (path[1] - path[0]).normalized()
            elif idx == len(path) - 1:
                tangent = (path[-1] - path[-2]).normalized()
            else:
                t1 = (path[idx] - path[idx - 1]).normalized()
                t2 = (path[idx + 1] - path[idx]).normalized()
                tangent = t1 + t2
                tangent = tangent.normalized() if tangent.length > 1e-5 else t1
            # Parallel-transport frame to avoid twist
            axis = prev_t.cross(tangent)
            if axis.length > 1e-6:
                angle = prev_t.angle(tangent)
                rot = Matrix.Rotation(angle, 3, axis.normalized())
                normal = (rot @ normal).normalized()
                binormal = tangent.cross(normal).normalized()
            prev_t = tangent
            ring = []
            for s in range(seg):
                ang = 2.0 * math.pi * s / seg
                offset = (normal * math.cos(ang) + binormal * math.sin(ang)) * r
                ring.append(bm.verts.new(pt + offset))
            rings_verts.append(ring)
        for i in range(len(rings_verts) - 1):
            r0, r1 = rings_verts[i], rings_verts[i + 1]
            for s in range(seg):
                ns = (s + 1) % seg
                bm.faces.new((r0[s], r0[ns], r1[ns], r1[s]))
        bm.faces.new(list(reversed(rings_verts[0])))
        bm.faces.new(rings_verts[-1])

    else:
        raise ValueError(f"unsupported primitive kind: {kind}")

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def create_part_object(part, comp_name):
    bm = build_part_bmesh(part)
    mesh = bpy.data.meshes.new(f"{comp_name}__{part['id']}")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy.data.objects.new(f"{comp_name}__{part['id']}", mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = Vector(part["position"])
    obj.rotation_euler = Euler([math.radians(a) for a in part["rotation_deg"]], "XYZ")
    obj.scale = Vector(part["scale"])

    mat = materials[part["material"]]
    mesh.materials.append(mat)
    for poly in mesh.polygons:
        poly.material_index = 0
        poly.use_smooth = bool(part.get("smooth_shading", False))

    # Apply scale into mesh before bevel so bevel_width is in meters.
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    bevel_w = float(part.get("bevel_width", 0.0) or 0.0)
    if bevel_w > 0.0:
        mod = obj.modifiers.new(name="Bevel", type="BEVEL")
        mod.width = bevel_w
        mod.segments = int(part.get("bevel_segments", 1))
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(30.0)
        mod.use_clamp_overlap = True
        bpy.ops.object.modifier_apply(modifier=mod.name)

    if part.get("smooth_shading", False):
        split = obj.modifiers.new(name="EdgeSplit", type="EDGE_SPLIT")
        split.use_edge_angle = True
        split.split_angle = math.radians(float(part.get("auto_smooth_deg", 35.0)))
        bpy.ops.object.modifier_apply(modifier=split.name)

    # Bake world transform into vertices so joining/booleans are exact in world space.
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return obj


def generate_box_uvs(mesh):
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    uv_layer = mesh.uv_layers.active.data
    for poly in mesh.polygons:
        n = poly.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for loop_idx in poly.loop_indices:
            v = mesh.vertices[mesh.loops[loop_idx].vertex_index].co
            if az >= ax and az >= ay:
                uv_layer[loop_idx].uv = (v.x, v.y)
            elif ax >= ay and ax >= az:
                uv_layer[loop_idx].uv = (v.y, v.z)
            else:
                uv_layer[loop_idx].uv = (v.x, v.z)


# Build each component in world coordinates first.
component_objects = []
component_pivots = {}
transparent_objects = set()

for comp in data["components"]:
    cname = comp["name"]
    adds = [p for p in comp["parts"] if p.get("operation", "add") == "add"]
    subs = [p for p in comp["parts"] if p.get("operation", "add") == "subtract"]
    if not adds:
        continue

    add_objs = [create_part_object(p, cname) for p in adds]
    if len(add_objs) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for o in add_objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = add_objs[0]
        bpy.ops.object.join()
    comp_obj = add_objs[0]
    comp_obj.name = cname
    comp_obj.data.name = cname

    for sub in subs:
        cutter = create_part_object(sub, cname)
        bpy.ops.object.select_all(action="DESELECT")
        comp_obj.select_set(True)
        bpy.context.view_layer.objects.active = comp_obj
        mod = comp_obj.modifiers.new(name=f"Cut_{sub['id']}", type="BOOLEAN")
        mod.operation = "DIFFERENCE"
        mod.object = cutter
        if hasattr(mod, "solver"):
            mod.solver = "EXACT"
        try:
            bpy.ops.object.modifier_apply(modifier=mod.name)
        except RuntimeError:
            comp_obj.modifiers.remove(mod)
        bpy.data.objects.remove(cutter, do_unlink=True)

    # Clean up degenerate geometry and ensure valid normals & UVs.
    bm = bmesh.new()
    bm.from_mesh(comp_obj.data)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-5, edges=bm.edges)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(comp_obj.data)
    bm.free()
    comp_obj.data.update()
    comp_obj.data.validate()
    generate_box_uvs(comp_obj.data)

    if comp_obj.data.materials and all(
        data["materials"][m.name]["opacity"] < 0.85
        for m in comp_obj.data.materials
        if m.name in data["materials"]
    ):
        transparent_objects.add(comp_obj.name)

    comp_obj["voxel_forge_component"] = cname
    comp_obj["voxel_forge_mode"] = "low_poly"
    component_objects.append(comp_obj)
    component_pivots[cname] = Vector(comp["pivot"])

if not component_objects:
    raise ValueError("low-poly project produced no mesh objects")

# Compute global origin offset (base-center puts bottom center at world 0,0,0 for Unity).
bpy.context.view_layer.update()
all_world_pts = [o.matrix_world @ Vector(v) for o in component_objects for v in o.bound_box]
lo_all = [min(p[i] for p in all_world_pts) for i in range(3)]
hi_all = [max(p[i] for p in all_world_pts) for i in range(3)]
if data["profile"].get("origin", "base-center") == "base-center":
    origin_offset = Vector(
        ((lo_all[0] + hi_all[0]) / 2.0, (lo_all[1] + hi_all[1]) / 2.0, lo_all[2])
    )
else:
    origin_offset = Vector((0.0, 0.0, 0.0))

# Shift each component so its object origin equals (pivot - origin_offset).
for obj in component_objects:
    target_origin = component_pivots[obj.name] - origin_offset
    for v in obj.data.vertices:
        v.co = (v.co - origin_offset) - target_origin
    obj.data.update()
    obj.location = target_origin

objects = component_objects


def measure(obs):
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(v) for o in obs for v in o.bound_box]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    components = {}
    for o in obs:
        o.data.calc_loop_triangles()
        areas = {}
        for tri in o.data.loop_triangles:
            a, b, c = [o.matrix_world @ o.data.vertices[i].co for i in tri.vertices]
            area = (b - a).cross(c - a).length / 2.0
            mat_name = (
                o.data.materials[tri.material_index].name
                if tri.material_index < len(o.data.materials)
                and o.data.materials[tri.material_index]
                else "default"
            )
            areas[mat_name] = areas.get(mat_name, 0.0) + area
        components[o.name] = {
            "origin": [round(v, 5) for v in o.location],
            "materials": sorted(m.name for m in o.data.materials if m),
            "material_areas": areas,
            "triangles": len(o.data.loop_triangles),
            "vertices": len(o.data.vertices),
        }
    return {
        "objects": sorted(o.name for o in obs),
        "bounds": [lo, hi],
        "dimensions": [hi[i] - lo[i] for i in range(3)],
        "triangles": sum(c["triangles"] for c in components.values()),
        "vertices": sum(c["vertices"] for c in components.values()),
        "materials": sorted({m.name for o in obs for m in o.data.materials if m}),
        "components": components,
    }


before = measure(objects)
is_unity = data["profile"].get("name") == "unity"
exports = {}

for fmt in data["formats"]:
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    path = out / ("asset." + fmt)
    if fmt == "fbx":
        bpy.ops.export_scene.fbx(
            filepath=str(path),
            use_selection=True,
            object_types={"MESH"},
            axis_forward="-Z",
            axis_up="Y",
            apply_scale_options="FBX_SCALE_UNITS" if is_unity else "FBX_SCALE_NONE",
            bake_space_transform=is_unity,
            add_leaf_bones=False,
            apply_unit_scale=True,
            use_mesh_modifiers=True,
            mesh_smooth_type="FACE",
            bake_anim=False,
            use_custom_props=True,
            path_mode="COPY",
        )
    elif fmt == "glb":
        bpy.ops.export_scene.gltf(
            filepath=str(path),
            export_format="GLB",
            use_selection=True,
            export_yup=True,
            export_apply=True,
            export_normals=True,
            export_texcoords=True,
            export_extras=True,
        )
    else:
        bpy.ops.wm.obj_export(
            filepath=str(path),
            export_selected_objects=True,
            forward_axis="NEGATIVE_Z",
            up_axis="Y",
            export_materials=True,
            export_triangulated_mesh=True,
        )

    original_scene = bpy.context.scene
    test_scene = bpy.data.scenes.new("RoundTrip")
    bpy.context.window.scene = test_scene
    if fmt == "fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif fmt == "glb":
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        bpy.ops.wm.obj_import(filepath=str(path), forward_axis="NEGATIVE_Z", up_axis="Y")
    imported = [o for o in test_scene.objects if o.type == "MESH"]
    after = measure(imported)

    def canonical(n):
        return n.rsplit(".", 1)[0] if n.rsplit(".", 1)[-1].isdigit() else n

    names = sorted(canonical(o.name) for o in imported)
    problems = []
    if names != before["objects"]:
        problems.append("component names differ")
    for i in range(3):
        if abs(after["dimensions"][i] - before["dimensions"][i]) > 0.002:
            problems.append("dimension mismatch")
    if after["triangles"] <= 0:
        problems.append("empty imported geometry")
    expected_mats = {canonical(m) for m in before["materials"]}
    if {canonical(m) for m in after["materials"]} != expected_mats:
        problems.append("material names differ")
    for obj in imported:
        if obj.data.validate():
            problems.append("invalid imported geometry")
    exports[fmt] = {
        "path": path.name,
        "bytes": path.stat().st_size,
        "roundtrip": after,
        "problems": problems,
        "passed": not problems,
        "pivot_preserved": fmt != "obj",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "notes": (
            ["Unity FBX baked with Y-up / -Z forward and 1 unit = 1 meter"]
            if fmt == "fbx" and is_unity
            else ["OBJ world-space vertices; restore pivots from manifest"]
            if fmt == "obj"
            else []
        ),
    }
    bpy.context.window.scene = original_scene
    bpy.data.scenes.remove(test_scene)

views = {}
settings = data["render_settings"]
for obj in objects:
    obj.visible_shadow = settings.get("shadows", True) and obj.name not in transparent_objects

if data["render"]:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = data["samples"]
    scene.cycles.use_denoising = True
    scene.render.resolution_x = data["resolution"]
    scene.render.resolution_y = data["resolution"]
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    if settings.get("material_mode") == "clay":
        clay = bpy.data.materials.new("Clay preview override")
        clay.diffuse_color = (0.45, 0.45, 0.45, 1.0)
        scene.view_layers[0].material_override = clay
    scene.world = bpy.data.worlds.new("Soft studio")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (*settings["background"], 1)
    scene.world.node_tree.nodes["Background"].inputs[1].default_value = settings["ambient_strength"]
    lo, hi = [Vector(p) for p in before["bounds"]]
    center = (lo + hi) / 2.0
    extent = max(max(hi - lo), 0.1)
    for light_spec in settings["lights"]:
        direction, power, size = light_spec["direction"], light_spec["power"], light_spec["size"]
        bpy.ops.object.light_add(type="AREA", location=center + Vector(direction) * extent)
        light = bpy.context.object
        light.data.energy = power * extent**2
        light.data.shape = "DISK"
        light.data.size = size * extent
        light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    bpy.ops.object.camera_add()
    cam = bpy.context.object
    scene.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = extent * settings["ortho_scale"]
    angles = settings["views"]
    for name, direction in angles.items():
        cam.data.type = "PERSP" if name in ("three-quarter", "rear-quarter") else "ORTHO"
        cam.data.lens = settings["focal_length"]
        cam.location = (
            center + Vector(direction).normalized() * extent * settings["camera_distance"]
        )
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        scene.render.film_transparent = name == "thumbnail" or settings["transparent_background"]
        scene.render.filepath = str(out / (name + ".png"))
        bpy.ops.render.render(write_still=True)
        views[name] = {
            "file": name + ".png",
            "camera": list(cam.location),
            "type": cam.data.type,
            "ortho_scale": cam.data.ortho_scale,
        }
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "scene.blend"))

report = {
    "state_hash": data["state_hash"],
    "generation_mode": "low_poly",
    "blender_version": bpy.app.version_string,
    "geometry": before,
    "exports": exports,
    "views": views,
    "settings": {"resolution": data["resolution"], "samples": data["samples"], **settings},
    "origin_offset": list(origin_offset),
}
(out / "render-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
if any(not e["passed"] for e in exports.values()):
    raise ValueError("round-trip failed; see render-report.json")
