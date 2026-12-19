"""Executed only inside Blender. All images and exports share the same mesh objects."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

job = Path(sys.argv[sys.argv.index("--") + 1])
data = json.loads(job.read_text(encoding="utf-8"))
out = job.parent
bpy.ops.wm.read_factory_settings(use_empty=True)


def linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


materials = {}
atlas = None
if data["profile"].get("texture_mode") == "palette-atlas":
    count = len(data["palette"])
    atlas = bpy.data.images.new("palette", width=count * 8, height=8, alpha=True)
    colors = []
    for color in data["palette"]:
        color = color.lstrip("#")
        colors.append(tuple(linear(int(color[i : i + 2], 16) / 255) for i in (0, 2, 4)) + (1,))
    atlas.pixels = [v for _ in range(8) for c in colors for _ in range(8) for v in c]
    atlas.filepath_raw = str(out / "palette.png")
    atlas.file_format = "PNG"
    atlas.save()
for raw in data["meshes"]:
    for palette, identifier in raw["materials"]:
        key = (palette, identifier)
        if key in materials:
            continue
        spec = data["materials"][identifier]
        color = data["palette"][palette].lstrip("#")
        rgb = tuple(linear(int(color[i : i + 2], 16) / 255) for i in (0, 2, 4))
        m = bpy.data.materials.new(f"p{palette}_{identifier}")
        m.diffuse_color = (*rgb, spec["opacity"])
        m.use_nodes = True
        node = m.node_tree.nodes.get("Principled BSDF")
        node.inputs["Base Color"].default_value = (*rgb, 1)
        if atlas:
            node.inputs["Base Color"].default_value = (1, 1, 1, 1)
            texture = m.node_tree.nodes.new("ShaderNodeTexImage")
            texture.image = atlas
            texture.interpolation = "Closest"
            m.node_tree.links.new(texture.outputs["Color"], node.inputs["Base Color"])
        node.inputs["Roughness"].default_value = spec["roughness"]
        node.inputs["Alpha"].default_value = spec["opacity"]
        node.inputs["Emission Color"].default_value = (*rgb, 1)
        node.inputs["Emission Strength"].default_value = spec["emission"]
        if spec["opacity"] < 1:
            m.surface_render_method = "DITHERED"
            if "Specular IOR Level" in node.inputs:
                node.inputs["Specular IOR Level"].default_value = 0.2
        materials[key] = m

objects = []
transparent_objects = set()
for raw in data["meshes"]:
    mesh = bpy.data.meshes.new(raw["name"])
    mesh.from_pydata(raw["vertices"], [], raw["faces"])
    mesh.update()
    if mesh.validate(verbose=True):
        raise ValueError("Blender repaired an invalid input mesh: " + raw["name"])
    obj = bpy.data.objects.new(raw["name"], mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = [raw["pivot"][i] - data["origin_offset"][i] for i in range(3)]
    slots = {}
    for pair in raw["materials"]:
        key = tuple(pair)
        if key not in slots:
            slots[key] = len(slots)
            mesh.materials.append(materials[key])
    for polygon, pair in zip(mesh.polygons, raw["materials"], strict=True):
        polygon.material_index = slots[tuple(pair)]
        polygon.use_smooth = False
    if raw["materials"] and all(
        data["materials"][pair[1]]["opacity"] < 0.85 for pair in raw["materials"]
    ):
        transparent_objects.add(obj.name)
    if atlas:
        uv = mesh.uv_layers.new(name="PaletteUV")
        for polygon, pair in zip(mesh.polygons, raw["materials"], strict=True):
            for loop in polygon.loop_indices:
                uv.data[loop].uv = ((pair[0] + 0.5) / len(data["palette"]), 0.5)
    obj["voxel_forge_component"] = raw["name"]
    objects.append(obj)


def measure(obs):
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(v) for o in obs for v in o.bound_box]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    components = {}
    for o in obs:
        o.data.calc_loop_triangles()
        areas = {}
        volume = 0
        positions = set()
        for tri in o.data.loop_triangles:
            a, b, c = [o.matrix_world @ o.data.vertices[i].co for i in tri.vertices]
            area = (b - a).cross(c - a).length / 2
            material = o.data.materials[tri.material_index].name
            areas[material] = areas.get(material, 0) + area
            volume += a.dot(b.cross(c)) / 6
            positions.update(tuple(round(v, 5) for v in p) for p in (a, b, c))
        components[o.name] = {
            "origin": list(o.location),
            "materials": sorted(m.name for m in o.data.materials),
            "material_areas": areas,
            "signed_volume": volume,
            "unique_world_vertices": sorted(positions),
        }
    material_properties = {}
    for o in obs:
        for material in o.data.materials:
            node = next((n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if node:
                material_properties[material.name] = {
                    "color": list(node.inputs["Base Color"].default_value),
                    "opacity": node.inputs["Alpha"].default_value,
                    "roughness": node.inputs["Roughness"].default_value,
                    "textures": [
                        n.image.name
                        for n in material.node_tree.nodes
                        if n.type == "TEX_IMAGE" and n.image
                    ],
                }
    return {
        "objects": sorted(o.name for o in obs),
        "bounds": [lo, hi],
        "dimensions": [hi[i] - lo[i] for i in range(3)],
        "triangles": sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in obs),
        "materials": sorted({m.name for o in obs for m in o.data.materials}),
        "components": components,
        "material_properties": material_properties,
    }


before = measure(objects)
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
            add_leaf_bones=False,
            apply_unit_scale=True,
            bake_anim=False,
            use_custom_props=True,
            path_mode="COPY",
            embed_textures=bool(atlas),
        )
    elif fmt == "glb":
        bpy.ops.export_scene.gltf(
            filepath=str(path),
            export_format="GLB",
            use_selection=True,
            export_yup=True,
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
    # Reimport into a fresh scene, then compare real dimensions, names, origins, materials.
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

    # Blender globally uniquifies datablock names while the originals are alive.
    def canonical(n):
        return n.rsplit(".", 1)[0] if n.rsplit(".", 1)[-1].isdigit() else n

    names = sorted(canonical(o.name) for o in imported)
    problems = []
    if names != before["objects"]:
        problems.append("component names differ")
    for i in range(3):
        if abs(after["dimensions"][i] - before["dimensions"][i]) > 0.0001:
            problems.append("dimension mismatch")
    if before["triangles"] != after["triangles"]:
        problems.append("triangle count mismatch")
    expected_mats = {canonical(m) for m in before["materials"]}
    if {canonical(m) for m in after["materials"]} != expected_mats:
        problems.append("material names differ")
    imported_properties = {canonical(k): v for k, v in after["material_properties"].items()}
    for material, spec in before["material_properties"].items():
        actual = imported_properties.get(material)
        if not actual:
            problems.append("missing material properties: " + material)
            continue
        if abs(spec["opacity"] - actual["opacity"]) > 0.01:
            problems.append("material opacity mismatch: " + material)
        if not atlas and max(abs(spec["color"][i] - actual["color"][i]) for i in range(3)) > 0.015:
            problems.append("material color mismatch: " + material)
        if atlas and not actual["textures"]:
            problems.append("palette texture missing after import: " + material)
    for obj in imported:
        name = canonical(obj.name)
        if name in before["components"]:
            expected = before["components"][name]
            actual = after["components"][obj.name]
            actual_areas = {canonical(k): v for k, v in actual["material_areas"].items()}
            for material, area in expected["material_areas"].items():
                if abs(area - actual_areas.get(material, -1)) > max(1e-5, area * 1e-5):
                    problems.append("material surface assignment mismatch: " + name)
            if abs(expected["signed_volume"] - actual["signed_volume"]) > 1e-4:
                problems.append("volume/winding mismatch: " + name)
            if actual["unique_world_vertices"] != expected["unique_world_vertices"]:
                problems.append("world vertex geometry mismatch: " + name)
            if fmt != "obj" and any(
                abs(obj.location[i] - before["components"][name]["origin"][i]) > 0.0001
                for i in range(3)
            ):
                problems.append("pivot mismatch: " + name)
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
            ["OBJ world-space vertices; restore pivots from manifest"] if fmt == "obj" else []
        )
        + ["Alpha, emission and roughness require target-engine visual review"],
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
        clay.diffuse_color = (0.45, 0.45, 0.45, 1)
        scene.view_layers[0].material_override = clay
    scene.world = bpy.data.worlds.new("Soft studio")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (*settings["background"], 1)
    scene.world.node_tree.nodes["Background"].inputs[1].default_value = settings["ambient_strength"]
    lo, hi = [Vector(p) for p in before["bounds"]]
    center = (lo + hi) / 2
    extent = max(hi - lo)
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
    # Render actual reimported files with the source studio to inspect appearance differences.
    cam.data.type = "PERSP"
    cam.location = (
        center
        + Vector(angles.get("three-quarter", (4, -6, 4))).normalized()
        * extent
        * settings["camera_distance"]
    )
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.film_transparent = False
    for fmt in data["formats"]:
        for obj in objects:
            obj.hide_render = True
        existing = set(scene.objects)
        path = out / ("asset." + fmt)
        if fmt == "fbx":
            bpy.ops.import_scene.fbx(filepath=str(path))
        elif fmt == "glb":
            bpy.ops.import_scene.gltf(filepath=str(path))
        else:
            bpy.ops.wm.obj_import(filepath=str(path), forward_axis="NEGATIVE_Z", up_axis="Y")
        imported = set(scene.objects) - existing
        for obj in imported:
            if obj.type == "MESH":
                obj.visible_shadow = settings.get("shadows", True)
        filename = "roundtrip-" + fmt + ".png"
        scene.render.filepath = str(out / filename)
        bpy.ops.render.render(write_still=True)
        exports[fmt]["appearance_preview"] = filename
        for obj in imported:
            bpy.data.objects.remove(obj, do_unlink=True)
        for obj in objects:
            obj.hide_render = False
    if atlas:
        atlas.pack()
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "scene.blend"))

report = {
    "state_hash": data["state_hash"],
    "blender_version": bpy.app.version_string,
    "geometry": before,
    "exports": exports,
    "views": views,
    "settings": {"resolution": data["resolution"], "samples": data["samples"], **settings},
    "origin_offset": data["origin_offset"],
}
(out / "render-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
if any(not e["passed"] for e in exports.values()):
    raise ValueError("round-trip failed; see render-report.json")
