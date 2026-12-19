"""Surface integrity checks independent of Blender."""

import math

from voxel_forge.mesh.mesher import Mesh


def validate_mesh(mesh: Mesh) -> list[str]:
    errors = []
    if len(mesh.faces) != len(mesh.materials):
        errors.append("face/material count mismatch")
    if any(not math.isfinite(c) for v in mesh.vertices for c in v):
        errors.append("nonfinite vertex")
    for n, face in enumerate(mesh.faces):
        if len(set(face)) < 4 or any(i < 0 or i >= len(mesh.vertices) for i in face):
            errors.append(f"invalid face {n}")
            continue
        a, b, c, _ = [mesh.vertices[i] for i in face]
        ab, ac = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
        cross = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        if sum(v * v for v in cross) == 0:
            errors.append(f"degenerate face {n}")
    return errors
