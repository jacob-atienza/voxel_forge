"""Composable raster selections; geometry is sampled at voxel centers."""

from __future__ import annotations

import math
from typing import Annotated, Literal, cast

from pydantic import Field, TypeAdapter, model_validator

from voxel_forge.core.grid import Coord, Schema, Vec3


class Box(Schema):
    kind: Literal["box"] = "box"
    minimum: Coord
    maximum: Coord
    wall: int = Field(default=0, ge=0)
    bevel: int = Field(default=0, ge=0)
    rounding: int = Field(default=0, ge=0)
    step: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def ordered(self) -> Box:
        if any(a >= b for a, b in zip(self.minimum, self.maximum, strict=True)):
            raise ValueError("box maximum must exceed minimum (half-open)")
        if self.rounding * 2 > min(b - a for a, b in zip(self.minimum, self.maximum, strict=True)):
            raise ValueError("rounding diameter must fit the smallest box dimension")
        return self


class Ellipsoid(Schema):
    kind: Literal["ellipsoid"] = "ellipsoid"
    center: Vec3
    radii: tuple[
        Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)], Annotated[float, Field(gt=0)]
    ]
    wall: float = Field(default=0, ge=0)
    step: int = Field(default=1, ge=1)


class Cylinder(Schema):
    kind: Literal["cylinder"] = "cylinder"
    center: tuple[float, float]
    radius: float = Field(gt=0)
    start: int
    end: int
    axis: Literal[0, 1, 2] = 2
    wall: float = Field(default=0, ge=0)
    step: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def ordered(self) -> Cylinder:
        if self.end <= self.start:
            raise ValueError("cylinder end must exceed start")
        return self


class Pipe(Schema):
    kind: Literal["pipe"] = "pipe"
    points: list[Vec3] = Field(min_length=2)
    radius: float = Field(gt=0)
    wall: float = Field(default=0, ge=0)
    square: bool = False
    step: int = Field(default=1, ge=1)


class Panel(Schema):
    kind: Literal["panel"] = "panel"
    minimum: Coord
    maximum: Coord
    axis: Literal[0, 1, 2] = 1
    border: int = Field(default=2, ge=1)
    slots: int = Field(default=0, ge=0)
    slot_axis: Literal[0, 1, 2] | None = None
    slot_gap: int = Field(default=1, ge=1)
    part: Literal["frame", "recess", "slots"] = "frame"

    @model_validator(mode="after")
    def valid_panel(self) -> Panel:
        if any(a >= b for a, b in zip(self.minimum, self.maximum, strict=True)):
            raise ValueError("panel maximum must exceed minimum (half-open)")
        if self.slot_axis is not None and self.slot_axis == self.axis:
            raise ValueError("panel slot_axis must lie in the panel plane (differ from axis)")
        if self.part == "slots" and self.slots < 1:
            raise ValueError("panel part='slots' requires slots >= 1")
        return self


class Mask(Schema):
    kind: Literal["mask"] = "mask"
    rows: list[str] = Field(min_length=1)
    origin: Coord
    depth: int = Field(gt=0)
    axis: Literal[0, 1, 2] = 1

    @model_validator(mode="after")
    def rectangular(self) -> Mask:
        if not self.rows[0] or len({len(r) for r in self.rows}) != 1:
            raise ValueError("mask must be rectangular")
        if any(c not in "01.#" for r in self.rows for c in r):
            raise ValueError("mask accepts 1/# occupied, 0/. empty")
        return self


class Voxels(Schema):
    kind: Literal["voxels"] = "voxels"
    positions: list[Coord]


class Repeat(Schema):
    kind: Literal["repeat"] = "repeat"
    selection: Selection
    step: Coord
    count: int = Field(ge=1)


class Sweep(Schema):
    kind: Literal["sweep"] = "sweep"
    rows: list[str]
    points: list[Coord] = Field(min_length=2)
    axis: Literal[0, 1, 2] = 2

    @model_validator(mode="after")
    def valid_mask(self) -> Sweep:
        Mask(rows=self.rows, origin=(0, 0, 0), depth=1, axis=self.axis)
        return self


class Combine(Schema):
    kind: Literal["combine"] = "combine"
    mode: Literal["union", "subtract", "intersect"]
    selections: list[Selection] = Field(min_length=1)


Selection = Annotated[
    Box | Ellipsoid | Cylinder | Pipe | Mask | Voxels | Combine | Repeat | Sweep | Panel,
    Field(discriminator="kind"),
]
Combine.model_rebuild()
Repeat.model_rebuild()
selection_adapter: TypeAdapter[Selection] = TypeAdapter(Selection)


def _quantized_center(coord: int, step: int) -> float:
    if step <= 1:
        return coord + 0.5
    return (coord // step) * step + step / 2.0


def _aligned_span(lo: float, hi: float, step: int) -> tuple[int, int]:
    if step <= 1:
        return math.floor(lo), math.ceil(hi)
    return math.floor(math.floor(lo) / step) * step, math.ceil(math.ceil(hi) / step) * step


def selection_bounds(shape: Selection) -> tuple[list, list]:
    """Conservative half-open extents without raster allocation, including signed space."""
    if isinstance(shape, Combine):
        bounds = [selection_bounds(child) for child in shape.selections]
        lo = [min(pair[0][i] for pair in bounds) for i in range(3)]
        hi = [max(pair[1][i] for pair in bounds) for i in range(3)]
    elif isinstance(shape, Repeat):
        low, high = selection_bounds(shape.selection)
        lo = [low[i] + min(0, (shape.count - 1) * shape.step[i]) for i in range(3)]
        hi = [high[i] + max(0, (shape.count - 1) * shape.step[i]) for i in range(3)]
    elif isinstance(shape, (Box, Panel)):
        lo, hi = list(shape.minimum), list(shape.maximum)
    elif isinstance(shape, Voxels):
        if not shape.positions:
            return [0, 0, 0], [0, 0, 0]
        lo = [min(p[i] for p in shape.positions) for i in range(3)]
        hi = [max(p[i] for p in shape.positions) + 1 for i in range(3)]
    elif isinstance(shape, (Mask, Sweep)):
        origins = [shape.origin] if isinstance(shape, Mask) else shape.points
        axes = [i for i in range(3) if i != shape.axis]
        lo = [min(p[i] for p in origins) for i in range(3)]
        hi = [max(p[i] for p in origins) for i in range(3)]
        hi[axes[0]] += len(shape.rows[0])
        hi[axes[1]] += len(shape.rows)
        hi[shape.axis] += shape.depth if isinstance(shape, Mask) else 1
    elif isinstance(shape, Cylinder):
        axes = [i for i in range(3) if i != shape.axis]
        lo = [0, 0, 0]
        hi = [0, 0, 0]
        lo[shape.axis], hi[shape.axis] = shape.start, shape.end
        for j, i in enumerate(axes):
            lo[i], hi[i] = _aligned_span(
                shape.center[j] - shape.radius, shape.center[j] + shape.radius, shape.step
            )
    elif isinstance(shape, Ellipsoid):
        spans = [
            _aligned_span(
                shape.center[i] - shape.radii[i], shape.center[i] + shape.radii[i], shape.step
            )
            for i in range(3)
        ]
        lo = [s[0] for s in spans]
        hi = [s[1] for s in spans]
    else:
        spans = [
            _aligned_span(
                min(p[i] for p in shape.points) - shape.radius,
                max(p[i] for p in shape.points) + shape.radius,
                shape.step,
            )
            for i in range(3)
        ]
        lo = [s[0] for s in spans]
        hi = [s[1] for s in spans]
    return lo, hi


def validate_extent(shape: Selection, grid: Coord) -> None:
    """Reject impossible extents before raster allocation."""
    lo, hi = selection_bounds(shape)
    if any(lo[i] < 0 or hi[i] > grid[i] for i in range(3)):
        raise ValueError(f"selection extent out-of-bounds: {lo} to {hi}, grid {grid}")


def _lattice(lo: Vec3, hi: Vec3, step: int = 1):  # type: ignore[no-untyped-def]
    x0, x1 = _aligned_span(lo[0], hi[0], step)
    y0, y1 = _aligned_span(lo[1], hi[1], step)
    z0, z1 = _aligned_span(lo[2], hi[2], step)
    for x in range(x0, x1):
        qx = _quantized_center(x, step)
        for y in range(y0, y1):
            qy = _quantized_center(y, step)
            for z in range(z0, z1):
                qz = _quantized_center(z, step)
                yield (x, y, z), (qx, qy, qz)


def select(shape: Selection) -> set[Coord]:
    if isinstance(shape, Repeat):
        base = select(shape.selection)
        if shape.step == (0, 0, 0):
            return base
        return {
            cast(Coord, tuple(p[i] + n * shape.step[i] for i in range(3)))
            for p in base
            for n in range(shape.count)
        }
    if isinstance(shape, Sweep):
        result: set[Coord] = set()
        base = select(Mask(rows=shape.rows, origin=(0, 0, 0), depth=1, axis=shape.axis))
        for a, b in zip(shape.points, shape.points[1:], strict=False):
            steps = max(abs(b[i] - a[i]) for i in range(3))
            for n in range(steps + 1):
                offset = [round(a[i] + (b[i] - a[i]) * n / max(steps, 1)) for i in range(3)]
                result.update(cast(Coord, tuple(p[i] + offset[i] for i in range(3))) for p in base)
        return result
    if isinstance(shape, Voxels):
        return set(shape.positions)
    if isinstance(shape, Combine):
        selections = [select(s) for s in shape.selections]
        out = selections[0]
        for other in selections[1:]:
            if shape.mode == "union":
                out |= other
            elif shape.mode == "subtract":
                out -= other
            else:
                out &= other
        return out
    if isinstance(shape, Mask):
        axes = [a for a in range(3) if a != shape.axis]
        result = set()
        for row, line in enumerate(reversed(shape.rows)):
            for col, value in enumerate(line):
                if value in "1#":
                    for step in range(shape.depth):
                        p = list(shape.origin)
                        p[axes[0]] += col
                        p[axes[1]] += row
                        p[shape.axis] += step
                        result.add((p[0], p[1], p[2]))
        return result
    if isinstance(shape, Panel):
        u, v = [i for i in range(3) if i != shape.axis]
        iu_lo, iu_hi = shape.minimum[u] + shape.border, shape.maximum[u] - shape.border
        iv_lo, iv_hi = shape.minimum[v] + shape.border, shape.maximum[v] - shape.border
        out = set()
        if shape.part == "frame":
            for p, _ in _lattice(shape.minimum, shape.maximum):
                if not (iu_lo <= p[u] < iu_hi and iv_lo <= p[v] < iv_hi):
                    out.add(p)
            return out
        if iu_lo >= iu_hi or iv_lo >= iv_hi:
            return out
        if shape.part == "recess":
            for p, _ in _lattice(shape.minimum, shape.maximum):
                if iu_lo <= p[u] < iu_hi and iv_lo <= p[v] < iv_hi:
                    out.add(p)
            return out
        s_axis = shape.slot_axis if shape.slot_axis is not None else v
        lo_s = iu_lo if s_axis == u else iv_lo
        hi_s = iu_hi if s_axis == u else iv_hi
        span = hi_s - lo_s
        slot_coords: set[int] = set()
        available = span - (shape.slots - 1) * shape.slot_gap
        if available >= shape.slots:
            slot_w = available // shape.slots
            extra = span - (shape.slots * slot_w + (shape.slots - 1) * shape.slot_gap)
            start_s = lo_s + extra // 2
            for k in range(shape.slots):
                s0 = start_s + k * (slot_w + shape.slot_gap)
                slot_coords.update(range(s0, s0 + slot_w))
        elif span > 0:
            for k in range(shape.slots):
                slot_coords.add(min(hi_s - 1, lo_s + int(k * span / shape.slots)))
        for p, _ in _lattice(shape.minimum, shape.maximum):
            if iu_lo <= p[u] < iu_hi and iv_lo <= p[v] < iv_hi and p[s_axis] in slot_coords:
                out.add(p)
        return out
    if isinstance(shape, Box):
        out = set()
        for x in range(shape.minimum[0], shape.maximum[0]):
            qx = _quantized_center(x, shape.step)
            for y in range(shape.minimum[1], shape.maximum[1]):
                qy = _quantized_center(y, shape.step)
                for z in range(shape.minimum[2], shape.maximum[2]):
                    p = (x, y, z)
                    q = (qx, qy, _quantized_center(z, shape.step))
                    if shape.rounding:
                        delta = [
                            max(
                                shape.minimum[i] + shape.rounding - q[i],
                                0,
                                q[i] - (shape.maximum[i] - shape.rounding),
                            )
                            for i in range(3)
                        ]
                        if sum(d * d for d in delta) > shape.rounding**2:
                            continue
                    if shape.step <= 1:
                        dist = [
                            min(val - a, b - 1 - val)
                            for val, a, b in zip(p, shape.minimum, shape.maximum, strict=True)
                        ]
                    else:
                        dist = [
                            max(
                                0,
                                math.floor(
                                    min(q[i] - shape.minimum[i], shape.maximum[i] - q[i])
                                    - shape.step / 2.0
                                    + 1e-9
                                ),
                            )
                            for i in range(3)
                        ]
                    # Manhattan corner cuts preserve broad planar faces and voxel steps.
                    if shape.bevel and sum(max(0, shape.bevel - d) for d in dist) > shape.bevel:
                        continue
                    if not shape.wall or min(dist) < shape.wall:
                        out.add(p)
        return out
    if isinstance(shape, Ellipsoid):
        lo = tuple(c - r for c, r in zip(shape.center, shape.radii, strict=True))
        hi = tuple(c + r for c, r in zip(shape.center, shape.radii, strict=True))
        out = set()
        for p, v in _lattice(cast(Vec3, lo), cast(Vec3, hi), shape.step):
            d = sum(((v[i] - shape.center[i]) / shape.radii[i]) ** 2 for i in range(3))
            inner = [r - shape.wall for r in shape.radii]
            inside = (
                shape.wall
                and min(inner) > 0
                and sum(((v[i] - shape.center[i]) / inner[i]) ** 2 for i in range(3)) < 1
            )
            if d <= 1 and not inside:
                out.add(p)
        return out
    if isinstance(shape, Cylinder):
        out = set()
        axes = [a for a in range(3) if a != shape.axis]
        u0, u1 = _aligned_span(
            shape.center[0] - shape.radius, shape.center[0] + shape.radius, shape.step
        )
        v0, v1 = _aligned_span(
            shape.center[1] - shape.radius, shape.center[1] + shape.radius, shape.step
        )
        for u in range(u0, u1):
            cu = _quantized_center(u, shape.step)
            for v in range(v0, v1):
                cv = _quantized_center(v, shape.step)
                d = math.hypot(cu - shape.center[0], cv - shape.center[1])
                if d > shape.radius or (shape.wall and d < shape.radius - shape.wall):
                    continue
                for w in range(shape.start, shape.end):
                    p = [0, 0, 0]
                    p[axes[0]], p[axes[1]], p[shape.axis] = u, v, w
                    out.add(tuple(p))
        return out
    result: set[Coord] = set()
    for a, b in zip(shape.points, shape.points[1:], strict=False):
        lo = tuple(min(a[i], b[i]) - shape.radius for i in range(3))
        hi = tuple(max(a[i], b[i]) + shape.radius for i in range(3))
        ab = tuple(b[i] - a[i] for i in range(3))
        length2 = sum(v * v for v in ab)
        for p, v in _lattice(cast(Vec3, lo), cast(Vec3, hi), shape.step):
            t = (
                max(0.0, min(1.0, sum((v[i] - a[i]) * ab[i] for i in range(3)) / length2))
                if length2
                else 0
            )
            delta = [abs(v[i] - a[i] - t * ab[i]) for i in range(3)]
            d = max(delta) if shape.square else math.sqrt(sum(q * q for q in delta))
            if d <= shape.radius and (not shape.wall or d >= shape.radius - shape.wall):
                result.add(p)
    return result
