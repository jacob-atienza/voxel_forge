"""Parametric low-poly hard-surface 3D data model, persistence, and snapshots.

Coordinate system: right-handed X-right, Y-back, Z-up; front faces -Y; units in meters.
No Blender or provider code belongs in this module.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from voxel_forge.core.grid import Schema, atomic_json

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")

PrimitiveKind = Literal[
    "box",
    "cylinder",
    "sphere",
    "cone",
    "torus",
    "wedge",
    "capsule",
    "extrude_polygon",
    "pipe",
]


class HardSurfaceMaterial(Schema):
    name: str = Field(min_length=1, max_length=64)
    color: str = "#8C96A0"
    roughness: float = Field(default=0.55, ge=0.0, le=1.0)
    metallic: float = Field(default=0.0, ge=0.0, le=1.0)
    opacity: float = Field(default=1.0, gt=0.0, le=1.0)
    emission: float = Field(default=0.0, ge=0.0, le=10.0)
    emission_color: str | None = None

    @field_validator("color")
    @classmethod
    def valid_color(cls, value: str) -> str:
        if not HEX_COLOR.match(value):
            raise ValueError(f"invalid hex color: {value}")
        return value.upper()

    @field_validator("emission_color")
    @classmethod
    def valid_emission_color(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not HEX_COLOR.match(value):
            raise ValueError(f"invalid emission hex color: {value}")
        return value.upper()


class PrimitivePart(Schema):
    """Single deterministic hard-surface primitive or boolean cutout within a component."""

    id: str = Field(min_length=1, max_length=64)
    kind: PrimitiveKind
    material: str = "body"
    operation: Literal["add", "subtract"] = "add"
    position: Vec3 = (0.0, 0.0, 0.0)
    rotation_deg: Vec3 = (0.0, 0.0, 0.0)
    scale: Vec3 = (1.0, 1.0, 1.0)
    bevel_width: float = Field(default=0.0, ge=0.0, le=0.5)
    bevel_segments: int = Field(default=1, ge=1, le=4)
    smooth_shading: bool = False
    auto_smooth_deg: float = Field(default=35.0, ge=0.0, le=180.0)

    # Box / wedge dimensions (width X, depth Y, height Z) in meters
    size: Vec3 | None = None
    # Cylinder / cone / sphere / capsule / pipe parameters
    radius: float | None = Field(default=None, gt=0.0)
    radius_bottom: float | None = Field(default=None, gt=0.0)
    radius_top: float | None = Field(default=None, ge=0.0)
    height: float | None = Field(default=None, gt=0.0)
    segments: int = Field(default=12, ge=3, le=32)
    rings: int = Field(default=8, ge=3, le=20)
    # Torus parameters
    major_radius: float | None = Field(default=None, gt=0.0)
    minor_radius: float | None = Field(default=None, gt=0.0)
    major_segments: int = Field(default=16, ge=6, le=32)
    minor_segments: int = Field(default=8, ge=4, le=16)
    # Extruded 2D polygon (XY points) + Z depth
    points: list[Vec2] = Field(default_factory=list)
    depth: float | None = Field(default=None, gt=0.0)
    # Swept pipe polyline (3D points)
    path: list[Vec3] = Field(default_factory=list)

    @field_validator("scale")
    @classmethod
    def nonzero_scale(cls, value: Vec3) -> Vec3:
        if any(abs(v) < 1e-4 for v in value):
            raise ValueError("scale components must be nonzero")
        return value

    @model_validator(mode="after")
    def validate_shape_parameters(self) -> PrimitivePart:
        if self.kind in ("box", "wedge"):
            if self.size is None:
                object.__setattr__(self, "size", (0.5, 0.5, 0.5))
            assert self.size is not None
            if any(v <= 0 for v in self.size):
                raise ValueError(f"{self.kind} size dimensions must be positive")
        elif self.kind == "cylinder":
            r_bot = self.radius_bottom if self.radius_bottom is not None else (self.radius or 0.25)
            r_top = self.radius_top if self.radius_top is not None else r_bot
            object.__setattr__(self, "radius_bottom", r_bot)
            object.__setattr__(self, "radius_top", r_top)
            if self.height is None:
                object.__setattr__(self, "height", 0.5)
        elif self.kind == "cone":
            if self.radius is None:
                object.__setattr__(self, "radius", self.radius_bottom or 0.25)
            if self.height is None:
                object.__setattr__(self, "height", 0.5)
        elif self.kind == "sphere":
            if self.radius is None:
                object.__setattr__(self, "radius", 0.25)
        elif self.kind == "capsule":
            if self.radius is None:
                object.__setattr__(self, "radius", 0.15)
            if self.height is None:
                object.__setattr__(self, "height", 0.6)
        elif self.kind == "torus":
            if self.major_radius is None:
                object.__setattr__(self, "major_radius", 0.3)
            if self.minor_radius is None:
                object.__setattr__(self, "minor_radius", 0.08)
            assert self.major_radius is not None and self.minor_radius is not None
            if self.minor_radius >= self.major_radius:
                raise ValueError("torus minor_radius must be smaller than major_radius")
        elif self.kind == "extrude_polygon":
            if len(self.points) < 3:
                raise ValueError("extrude_polygon requires at least 3 2D points")
            if self.depth is None:
                object.__setattr__(self, "depth", 0.1)
        elif self.kind == "pipe":
            if len(self.path) < 2:
                raise ValueError("pipe requires at least 2 3D path points")
            if self.radius is None:
                object.__setattr__(self, "radius", 0.04)
        return self

    def estimated_triangles(self) -> int:
        if self.kind == "box":
            base = 12
        elif self.kind == "wedge":
            base = 8
        elif self.kind == "cylinder":
            base = self.segments * 4
        elif self.kind == "cone":
            base = self.segments * 2
        elif self.kind == "sphere":
            base = self.segments * self.rings * 2
        elif self.kind == "capsule":
            base = self.segments * (self.rings + 2) * 2
        elif self.kind == "torus":
            base = self.major_segments * self.minor_segments * 2
        elif self.kind == "extrude_polygon":
            n = len(self.points)
            base = max(4, (n - 2) * 2 + n * 2)
        else:  # pipe
            base = max(1, len(self.path) - 1) * self.segments * 2 + self.segments * 2
        if self.bevel_width > 0:
            base = int(base * (1.5 + self.bevel_segments * 0.75))
        return base

    def approx_bounds(self) -> tuple[Vec3, Vec3]:
        px, py, pz = self.position
        sx, sy, sz = (abs(self.scale[0]), abs(self.scale[1]), abs(self.scale[2]))
        if self.kind in ("box", "wedge"):
            assert self.size is not None
            hx, hy, hz = self.size[0] * sx / 2, self.size[1] * sy / 2, self.size[2] * sz / 2
        elif self.kind == "cylinder":
            r = max(self.radius_bottom or 0.25, self.radius_top or 0.0)
            hx, hy, hz = r * sx, r * sy, (self.height or 0.5) * sz / 2
        elif self.kind == "cone":
            r = self.radius or 0.25
            hx, hy, hz = r * sx, r * sy, (self.height or 0.5) * sz / 2
        elif self.kind == "sphere":
            r = self.radius or 0.25
            hx, hy, hz = r * sx, r * sy, r * sz
        elif self.kind == "capsule":
            r = self.radius or 0.15
            hx, hy, hz = r * sx, r * sy, ((self.height or 0.6) / 2 + r) * sz
        elif self.kind == "torus":
            mr = (self.major_radius or 0.3) + (self.minor_radius or 0.08)
            mn = self.minor_radius or 0.08
            hx, hy, hz = mr * sx, mr * sy, mn * sz
        elif self.kind == "extrude_polygon":
            xs = [p[0] for p in self.points]
            ys = [p[1] for p in self.points]
            hz = (self.depth or 0.1) * sz / 2
            return (
                (px + min(xs) * sx, py + min(ys) * sy, pz - hz),
                (px + max(xs) * sx, py + max(ys) * sy, pz + hz),
            )
        else:  # pipe
            r = self.radius or 0.04
            xs = [p[0] for p in self.path]
            ys = [p[1] for p in self.path]
            zs = [p[2] for p in self.path]
            return (
                (px + min(xs) * sx - r, py + min(ys) * sy - r, pz + min(zs) * sz - r),
                (px + max(xs) * sx + r, py + max(ys) * sy + r, pz + max(zs) * sz + r),
            )
        # Expand slightly if rotated so rough bounds remain conservative.
        if any(abs(a) > 1e-3 for a in self.rotation_deg):
            rad = math.sqrt(hx * hx + hy * hy + hz * hz)
            return ((px - rad, py - rad, pz - rad), (px + rad, py + rad, pz + rad))
        return ((px - hx, py - hy, pz - hz), (px + hx, py + hy, pz + hz))


class HardSurfaceComponent(Schema):
    name: str = Field(min_length=1, max_length=64)
    pivot: Vec3 = (0.0, 0.0, 0.0)
    animated: bool = False
    parts: list[PrimitivePart] = Field(default_factory=list)


class HardSurfaceAttachment(Schema):
    component: str
    position: Vec3
    direction: Vec3 = (0.0, -1.0, 0.0)
    purpose: str = ""


class LowPolyProject(Schema):
    """Authoritative parametric low-poly hard-surface asset definition."""

    schema_version: Literal[1] = 1
    mode: Literal["low_poly"] = "low_poly"
    name: str = Field(min_length=1, max_length=64)
    description: str = ""
    target_bounds_m: Vec3 = (2.0, 2.0, 2.0)
    triangle_budget: int = Field(default=8000, ge=100, le=100_000)
    palette: list[str] = Field(
        default_factory=lambda: ["#4A5568", "#D9E2EC", "#2B6CB0", "#ED8936", "#1A202C"]
    )
    materials: dict[str, HardSurfaceMaterial] = Field(
        default_factory=lambda: {
            "body": HardSurfaceMaterial(
                name="Body", color="#4A5568", roughness=0.45, metallic=0.25
            ),
            "trim": HardSurfaceMaterial(name="Trim", color="#1A202C", roughness=0.5, metallic=0.6),
            "accent": HardSurfaceMaterial(
                name="Accent", color="#ED8936", roughness=0.35, metallic=0.1
            ),
            "metal": HardSurfaceMaterial(
                name="Metal", color="#CBD5E0", roughness=0.28, metallic=0.85
            ),
            "glass": HardSurfaceMaterial(
                name="Glass", color="#90CDF4", roughness=0.1, metallic=0.0, opacity=0.35
            ),
            "emissive": HardSurfaceMaterial(
                name="Emissive", color="#63B3ED", roughness=0.2, metallic=0.0, emission=2.0
            ),
        }
    )
    components: dict[str, HardSurfaceComponent] = Field(default_factory=dict)
    attachments: dict[str, HardSurfaceAttachment] = Field(default_factory=dict)
    references: list[str] = Field(default_factory=list)

    @field_validator("palette")
    @classmethod
    def valid_palette(cls, values: list[str]) -> list[str]:
        if not values:
            raise ValueError("palette must contain at least one hex color")
        for color in values:
            if not HEX_COLOR.match(color):
                raise ValueError(f"invalid hex color: {color}")
        return [c.upper() for c in values]

    @model_validator(mode="after")
    def validate_references(self) -> LowPolyProject:
        for cname, comp in self.components.items():
            if comp.name != cname:
                raise ValueError(f"component key mismatch: {cname} != {comp.name}")
            seen_ids: set[str] = set()
            for part in comp.parts:
                if part.id in seen_ids:
                    raise ValueError(f"duplicate part id '{part.id}' in component '{cname}'")
                seen_ids.add(part.id)
                if part.material not in self.materials:
                    raise ValueError(f"unknown material '{part.material}' on part '{part.id}'")
        for aname, att in self.attachments.items():
            if att.component not in self.components:
                raise ValueError(f"attachment '{aname}' references unknown component")
        return self

    def digest(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def total_parts(self) -> int:
        return sum(len(c.parts) for c in self.components.values())

    def additive_parts(self) -> int:
        return sum(1 for c in self.components.values() for p in c.parts if p.operation == "add")

    def estimated_triangles(self) -> int:
        return sum(p.estimated_triangles() for c in self.components.values() for p in c.parts)

    def component_bounds(self, name: str) -> dict[str, list[float]] | None:
        comp = self.components[name]
        adds = [p for p in comp.parts if p.operation == "add"]
        if not adds:
            return None
        boxes = [p.approx_bounds() for p in adds]
        lo = [round(min(b[0][i] for b in boxes), 4) for i in range(3)]
        hi = [round(max(b[1][i] for b in boxes), 4) for i in range(3)]
        return {"minimum": lo, "maximum": hi}

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "mode": self.mode,
            "target_bounds_m": list(self.target_bounds_m),
            "triangle_budget": self.triangle_budget,
            "estimated_triangles": self.estimated_triangles(),
            "state_hash": self.digest(),
            "part_count": self.total_parts(),
            "palette": self.palette,
            "materials": list(self.materials),
            "attachments": list(self.attachments),
            "components": {
                name: {
                    "part_count": len(comp.parts),
                    "pivot": list(comp.pivot),
                    "animated": comp.animated,
                    "bounds": self.component_bounds(name),
                }
                for name, comp in self.components.items()
            },
        }

    def compact_summary(self) -> dict[str, Any]:
        """Bounded inspection summary for refinement prompts."""
        return {
            "name": self.name,
            "mode": "low_poly",
            "units": "meters",
            "state_hash": self.digest(),
            "part_count": self.total_parts(),
            "estimated_triangles": self.estimated_triangles(),
            "triangle_budget": self.triangle_budget,
            "palette": self.palette,
            "materials": {
                k: {
                    "color": m.color,
                    "roughness": m.roughness,
                    "metallic": m.metallic,
                    "opacity": m.opacity,
                    "emission": m.emission,
                }
                for k, m in self.materials.items()
            },
            "components": {
                name: {
                    "pivot": list(comp.pivot),
                    "animated": comp.animated,
                    "bounds": self.component_bounds(name),
                    "parts": [
                        {
                            "id": p.id,
                            "kind": p.kind,
                            "op": p.operation,
                            "material": p.material,
                            "position": list(p.position),
                            "rotation_deg": list(p.rotation_deg),
                            "size": list(p.size) if p.size else None,
                            "radius": p.radius,
                            "radius_bottom": p.radius_bottom,
                            "radius_top": p.radius_top,
                            "height": p.height,
                            "bevel_width": p.bevel_width,
                        }
                        for p in comp.parts
                    ],
                }
                for name, comp in self.components.items()
            },
            "attachments": list(self.attachments),
        }


def save_lowpoly(project: LowPolyProject, path: Path) -> None:
    atomic_json(path, project.model_dump(mode="json"))


def load_lowpoly(path: Path) -> LowPolyProject:
    return LowPolyProject.model_validate_json(path.read_text(encoding="utf-8"))


class LowPolyWorkspace:
    """Transactional file-backed workspace with named snapshots and undo/redo history."""

    def __init__(self, path: Path):
        self.path = path
        self.history = path.parent / f".{path.name}.history"
        self.index = self.history / "index.json"

    def _state(self) -> dict[str, Any]:
        if not self.index.is_file():
            return {"undo": [], "redo": [], "snapshots": {}}
        return json.loads(self.index.read_text(encoding="utf-8"))

    def _store(self, project: LowPolyProject) -> str:
        digest = project.digest()
        target = self.history / f"{digest}.json"
        if not target.is_file():
            atomic_json(target, project.model_dump(mode="json"))
        return digest

    def snapshot(self, name: str) -> str:
        project = load_lowpoly(self.path)
        digest = self._store(project)
        state = self._state()
        state["snapshots"][name] = digest
        atomic_json(self.index, state)
        return digest

    def restore(self, name: str) -> LowPolyProject:
        state = self._state()
        if name not in state["snapshots"]:
            raise ValueError(f"unknown snapshot: {name}")
        digest = state["snapshots"][name]
        project = load_lowpoly(self.history / f"{digest}.json")
        save_lowpoly(project, self.path)
        return project

    def apply(self, commands: list[Any]) -> LowPolyProject:
        from voxel_forge.lowpoly.commands import apply_lowpoly

        before = load_lowpoly(self.path)
        after = apply_lowpoly(before, commands)
        before_digest = self._store(before)
        self._store(after)
        state = self._state()
        state["undo"].append(before_digest)
        state["redo"] = []
        save_lowpoly(after, self.path)
        atomic_json(self.index, state)
        return after

    def travel(self, direction: Literal["undo", "redo"]) -> LowPolyProject:
        state = self._state()
        source = state["undo"] if direction == "undo" else state["redo"]
        dest = state["redo"] if direction == "undo" else state["undo"]
        if not source:
            raise ValueError(f"nothing to {direction}")
        current = load_lowpoly(self.path)
        dest.append(self._store(current))
        target_digest = source.pop()
        restored = load_lowpoly(self.history / f"{target_digest}.json")
        save_lowpoly(restored, self.path)
        atomic_json(self.index, state)
        return restored
