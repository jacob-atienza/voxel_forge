"""Deterministic material-aware greedy meshing with component boundary surfaces."""

from __future__ import annotations

from dataclasses import dataclass, field

from voxel_forge.core.grid import Coord, Project


@dataclass
class Mesh:
    name: str
    vertices: list[tuple[float, float, float]] = field(default_factory=list)
    faces: list[tuple[int, int, int, int]] = field(default_factory=list)
    materials: list[tuple[int, str]] = field(default_factory=list)
    exposed_faces: int = 0
    pivot: tuple[float, float, float] = (0, 0, 0)

    def payload(self) -> dict:
        return {
            "name": self.name,
            "vertices": self.vertices,
            "faces": self.faces,
            "materials": self.materials,
            "pivot": self.pivot,
        }


def mesh_project(project: Project, *, greedy: bool = True) -> list[Mesh]:
    result = []
    scale = project.voxel_scale
    for name, component in project.components.items():
        if not component.cells:
            continue
        cells = {c.position: c for c in component.cells}
        mesh = Mesh(
            name=name,
            pivot=(
                component.pivot[0] * scale,
                component.pivot[1] * scale,
                component.pivot[2] * scale,
            ),
        )
        vertex_map: dict[Coord, int] = {}
        for axis in range(3):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for sign in (-1, 1):
                planes: dict[tuple[int, int, str], set[tuple[int, int]]] = {}
                for p, cell in cells.items():
                    neighbor = list(p)
                    neighbor[axis] += sign
                    other = cells.get((neighbor[0], neighbor[1], neighbor[2]))
                    if other and (
                        other.material == cell.material
                        or project.materials[other.material].opacity == 1
                    ):
                        continue
                    key = (p[axis] + (sign == 1), cell.palette, cell.material)
                    planes.setdefault(key, set()).add((p[u], p[v]))
                    mesh.exposed_faces += 1
                for (plane, palette, material), points in sorted(planes.items()):
                    while points:
                        a, b = min(points)
                        width, height = 1, 1
                        if greedy:
                            while (a + width, b) in points:
                                width += 1
                            while all((a + x, b + height) in points for x in range(width)):
                                height += 1
                        for x in range(width):
                            for y in range(height):
                                points.remove((a + x, b + y))
                        corners = []
                        for x, y in [
                            (a, b),
                            (a + width, b),
                            (a + width, b + height),
                            (a, b + height),
                        ]:
                            q = [0, 0, 0]
                            q[axis], q[u], q[v] = plane, x, y
                            corners.append(tuple(q))
                        if sign < 0:
                            corners.reverse()
                        indices = []
                        for corner in corners:
                            if corner not in vertex_map:
                                vertex_map[corner] = len(mesh.vertices)
                                mesh.vertices.append(
                                    tuple(corner[i] * scale - mesh.pivot[i] for i in range(3))
                                )
                            indices.append(vertex_map[corner])
                        mesh.faces.append(tuple(indices))
                        mesh.materials.append((palette, material))
        result.append(mesh)
    return result


def metrics(project: Project, meshes: list[Mesh]) -> dict:
    points = [c.position for comp in project.components.values() for c in comp.cells]
    lo = [min(p[i] for p in points) for i in range(3)] if points else [0, 0, 0]
    hi = [max(p[i] for p in points) + 1 for i in range(3)] if points else [0, 0, 0]
    return {
        "occupied_voxels": len(points),
        "exposed_faces": sum(m.exposed_faces for m in meshes),
        "vertices": sum(len(m.vertices) for m in meshes),
        "triangles": sum(len(m.faces) * 2 for m in meshes),
        "mesh_objects": len(meshes),
        "materials": len({pair for m in meshes for pair in m.materials}),
        "bounds_grid": [lo, hi],
        "dimensions": [(hi[i] - lo[i]) * project.voxel_scale for i in range(3)],
    }
