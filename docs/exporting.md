# Rendering and exporting

Blender 5.1.2 is locally verified. Package Python never imports bpy. A validated
mesh payload crosses a headless subprocess boundary using argument lists.
`doctor` discovers Blender; `VOXEL_FORGE_BLENDER` overrides its path.

```powershell
uv run voxel-forge render --model model.voxel.json --output outputs/previews --resolution 900 --samples 64
uv run voxel-forge render --model model.voxel.json --component Slime --output outputs/slime-only
uv run voxel-forge export --model model.voxel.json --formats fbx,obj,glb --profile roblox --output outputs/export
uv run voxel-forge validate --asset outputs/export
```

Default views: front/rear/left/right/top orthographic, two perspective quarters,
and transparent inventory thumbnail. Intermediate adaptive refinement passes render
only the 5 evaluation angles (`front`, `rear`, `left`, `right`, `three-quarter`),
while final export renders the full 8-view set plus round-trip previews.
`--settings FILE` accepts RenderSettings:
view directions, camera distance, orthographic scale multiplier, focal length,
lights, ambient strength, background and transparency. Resolution and Cycles
samples are CLI flags (presets configure `draft` 384/16→640/32, `standard`
512/24→900/64, `production` 640/32→1024/64).
Reports preserve settings. Every view represents actual saved mesh geometry.
Shadows and a clay diagnostic material mode are configurable as well.

### Rendering consistency (Cycles & GLB Viewport)

To ensure rendering differences are never misdiagnosed as modeling defects:
- All mesh polygons explicitly set `use_smooth = False` in Blender and
  `flatShading = true` in the Three.js GLB viewport (`VoxelViewport.tsx`).
- Transparent materials (`opacity < 1.0`) use `DITHERED` surface rendering with
  reduced `Specular IOR Level = 0.2`, and transparent-only components
  (`opacity < 0.85`) disable Cycles shadow casting (`visible_shadow = False`,
  matching the viewport) so hollow glass chambers do not darken interior geometry.
- Color management pins `AgX`, `look = "None"`, and `exposure = 0.0`.
- The web server resolves iteration preview GLBs across both 2-digit (`iteration-01`)
  and 3-digit (`iteration-001`) session directories.

## Profiles and coordinate frames

`generic` and `roblox` center occupied X/Y bounds and put the base at Z=0. Native
grid data is not rewritten. Objects retain component-local vertices and pivots;
manifest attachment positions include the same origin offset. Pass a JSON profile
path for custom scale/origin, atlas mode or advisory triangle budgets:

```json
{"name":"roblox","origin":"base-center","voxel_scale":0.075,
 "triangle_warning":20000,"texture_mode":"materials"}
```

For a desired overall stud height, divide it by occupied grid height to obtain
`voxel_scale`. Scale is uniform. Triangle warnings do not decimate or reject art.

Blender source is Z-up; FBX/GLB/OBJ are exported Y-up, forward -Z. Reimport checks
verify conversion back into the source frame. Manifest orientations are source
Z-up Euler degrees; consumers must apply the same axis conversion. Asset origin
and independently animated component pivots are distinct.

| Format | Color | Components/pivots |
| --- | --- | --- |
| FBX | Material slots; optional embedded atlas | Named meshes, origins round-trip |
| GLB | PBR colors, alpha, optional atlas | Named nodes/origins and extras |
| OBJ/MTL | Diffuse colors/opacity; optional PNG | Object groups retained; origins baked into vertices |
| Native JSON | Full palette/material/cell data | Editable layers, pivots, flags, attachments |

`texture_mode: "palette-atlas"` writes a PNG and assigns UV loop centers to color
tiles. Keep OBJ/MTL/PNG together. FBX embeds textures; GLB packages them. Default
material mode does not depend on vertex-color support. Glass is an alpha shell,
not a physically refractive solid. Importers vary in alpha, emission and roughness.

Each export is immediately reimported into a fresh Blender scene. Checks compare
names, world vertices, dimensions, triangles, origins (except OBJ), per-material
surface areas, signed volume/winding and mesh validity. SHA-256 binds reports to
files. `validate` checks source/asset hashes and mesh integrity; rerun export for
a fresh reimport if data changes.

Rendered deliveries also include `roundtrip-fbx.png`, `roundtrip-obj.png` and
`roundtrip-glb.png`: actual reimported files under the same studio and camera.
Color/opacity and palette texture presence are checked alongside geometry.
Optional atlas images are packed into the saved Blender scene for portability.

## Roblox

Use Studio's 3D importer for `asset.fbx`; check stud scale, orientation, glass,
pivots and materials in the target place. This build does not claim a Studio
appearance check it did not perform. Slime, Bubbles, Rotor, GaugeNeedle and lights
remain separate. Use simple opaque collision proxies; disable collisions on glass
and decorative parts. Set transparency/emission explicitly if the importer differs.
Attachments are metadata, not embedded gameplay scripts. Restore OBJ pivots from
the manifest when animation is needed.
