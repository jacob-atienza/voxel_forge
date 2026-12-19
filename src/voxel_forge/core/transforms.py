"""Nearest-neighbor affine resampling and matching point transforms."""

import math
from itertools import product
from typing import cast

from voxel_forge.core.grid import Cell, Coord, Vec3

Matrix = tuple[Vec3, Vec3, Vec3]


def multiply(a: Matrix, b: Matrix) -> Matrix:
    return cast(
        Matrix,
        tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3)),
    )


def euler_matrix(rotation: Vec3) -> Matrix:
    x, y, z = map(math.radians, rotation)
    cx, sx, cy, sy, cz, sz = (
        math.cos(x),
        math.sin(x),
        math.cos(y),
        math.sin(y),
        math.cos(z),
        math.sin(z),
    )
    return (
        (cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx),
        (sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx),
        (-sy, cy * sx, cy * cx),
    )


def matrix_euler(matrix: Matrix) -> Vec3:
    y = math.asin(max(-1, min(1, -matrix[2][0])))
    if abs(math.cos(y)) > 1e-8:
        x, z = math.atan2(matrix[2][1], matrix[2][2]), math.atan2(matrix[1][0], matrix[0][0])
    else:
        x, z = math.atan2(-matrix[1][2], matrix[1][1]), 0
    values = [math.degrees(v) for v in (x, y, z)]
    return cast(Vec3, tuple(round(v) if abs(v - round(v)) < 1e-8 else v for v in values))


def transform_orientation(rotation: Vec3, mode: str, axis: int, angle: float) -> Vec3:
    current = euler_matrix(rotation)
    if mode == "rotate":
        euler = [0.0, 0.0, 0.0]
        euler[axis] = angle
        return matrix_euler(multiply(euler_matrix(cast(Vec3, tuple(euler))), current))
    if mode == "mirror":
        # Reflect forward/up, then reconstruct right to keep a proper right-handed frame.
        forward = [current[i][1] * (-1 if i == axis else 1) for i in range(3)]
        up = [current[i][2] * (-1 if i == axis else 1) for i in range(3)]
        right = (
            forward[1] * up[2] - forward[2] * up[1],
            forward[2] * up[0] - forward[0] * up[2],
            forward[0] * up[1] - forward[1] * up[0],
        )
        return matrix_euler(cast(Matrix, tuple((right[i], forward[i], up[i]) for i in range(3))))
    return rotation


def map_point(
    point: Vec3,
    pivot: Coord,
    mode: str,
    axis: int,
    angle: float,
    factor: float,
    vector: Coord,
    *,
    inverse: bool = False,
) -> Vec3:
    q = [point[i] - pivot[i] for i in range(3)]
    if mode == "translate":
        q = [q[i] + vector[i] * (-1 if inverse else 1) for i in range(3)]
    elif mode == "scale":
        q = [v / (factor) if inverse else v * factor for v in q]
    elif mode == "mirror":
        q[axis] = -q[axis]
    else:
        # Cyclic axes produce a right-handed positive rotation about every axis.
        u, v = (axis + 1) % 3, (axis + 2) % 3
        theta = math.radians(angle) * (-1 if inverse else 1)
        c, s = math.cos(theta), math.sin(theta)
        q[u], q[v] = c * q[u] - s * q[v], s * q[u] + c * q[v]
    result = [q[i] + pivot[i] for i in range(3)]
    return cast(Vec3, tuple(round(v) if abs(v - round(v)) < 1e-9 else v for v in result))


def resample(
    cells: dict[Coord, Cell],
    pivot: Coord,
    mode: str,
    axis: int,
    angle: float,
    factor: float,
    vector: Coord,
    shape: tuple[int, int, int],
) -> dict[Coord, Cell]:
    if not cells:
        return {}
    lo = [min(p[i] for p in cells) for i in range(3)]
    hi = [max(p[i] for p in cells) + 1 for i in range(3)]
    corners = [
        map_point(cast(Vec3, tuple(p)), pivot, mode, axis, angle, factor, vector)
        for p in product(*[(lo[i], hi[i]) for i in range(3)])
    ]
    lower = [math.floor(min(p[i] for p in corners) + 1e-8) for i in range(3)]
    upper = [math.ceil(max(p[i] for p in corners) - 1e-8) for i in range(3)]
    if any(lower[i] < 0 or upper[i] > shape[i] for i in range(3)):
        raise ValueError("transformed bounds outside grid; choose a different pivot or grid")
    out = {}
    for x, y, z in product(*(range(lower[i], upper[i]) for i in range(3))):
        source = map_point(
            (x + 0.5, y + 0.5, z + 0.5), pivot, mode, axis, angle, factor, vector, inverse=True
        )
        source_cell = cast(Coord, tuple(math.floor(v + 1e-8) for v in source))
        if source_cell in cells:
            p = (x, y, z)
            out[p] = cells[source_cell].model_copy(update={"position": p})
    return out
