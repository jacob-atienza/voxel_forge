from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import Project
from voxel_forge.mesh.mesher import mesh_project, metrics
from voxel_forge.mesh.validator import validate_mesh


def cube():
    return apply(
        Project(name="cube"),
        command_adapter.validate_python(
            [
                {"op": "create_component", "name": "Body", "pivot": [1, 1, 1]},
                {
                    "op": "add",
                    "component": "Body",
                    "selection": {"kind": "box", "minimum": [1, 1, 1], "maximum": [4, 4, 4]},
                },
            ]
        ),
    )


def test_internal_faces_and_greedy_merging():
    model = cube()
    greedy = mesh_project(model)
    naive = mesh_project(model, greedy=False)
    assert len(greedy[0].faces) == 6
    assert greedy[0].exposed_faces == 54 == len(naive[0].faces)
    assert metrics(model, greedy)["triangles"] == 12
    assert not validate_mesh(greedy[0])


def test_normals_point_outward():
    mesh = mesh_project(cube())[0]
    center = [0.15, 0.15, 0.15]  # relative to component pivot
    for face in mesh.faces:
        a, b, c, d = [mesh.vertices[i] for i in face]
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        mid = [sum(p[i] for p in (a, b, c, d)) / 4 for i in range(3)]
        assert sum(n[i] * (mid[i] - center[i]) for i in range(3)) > 0


def test_material_and_component_boundaries():
    m = cube()
    m.palette.append("#FF0000")
    m = apply(
        m,
        command_adapter.validate_python(
            [
                {
                    "op": "paint",
                    "component": "Body",
                    "selection": {"kind": "voxels", "positions": [[1, 1, 1]]},
                    "palette": 1,
                },
                {"op": "create_component", "name": "Other"},
                {
                    "op": "add",
                    "component": "Other",
                    "selection": {"kind": "voxels", "positions": [[4, 1, 1]]},
                },
            ]
        ),
    )
    meshes = mesh_project(m)
    assert len(meshes) == 2 and len(set(meshes[0].materials)) == 2
    assert len(meshes[1].faces) == 6  # keep interfaces for independent animation
