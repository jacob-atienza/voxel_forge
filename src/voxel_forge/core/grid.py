"""Sparse component layers and validated persistent project state."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Coord = tuple[int, int, int]
Vec3 = tuple[float, float, float]
Positive = Annotated[int, Field(gt=0)]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


class Material(Schema):
    name: str
    opacity: float = Field(default=1, ge=0, le=1)
    roughness: float = Field(default=0.8, ge=0, le=1)
    emission: float = Field(default=0, ge=0)


class Cell(Schema):
    position: Coord
    palette: int = Field(default=0, ge=0)
    material: str = "matte"


class Component(Schema):
    name: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,95}$")
    pivot: Vec3 = (0, 0, 0)
    animated: bool = False
    cells: list[Cell] = Field(default_factory=list)


class Attachment(Schema):
    component: str
    position: Vec3
    rotation: Vec3 = (0, 0, 0)


class Project(Schema):
    version: int = Field(default=1, ge=1, le=1)
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    shape: tuple[Positive, Positive, Positive] = (64, 64, 64)
    voxel_scale: float = Field(default=0.1, gt=0)
    palette: list[str] = Field(default_factory=lambda: ["#88BFA8"])
    materials: dict[str, Material] = Field(
        default_factory=lambda: {"matte": Material(name="Matte")}
    )
    components: dict[str, Component] = Field(default_factory=dict)
    attachments: dict[str, Attachment] = Field(default_factory=dict)
    references: list[str] = Field(default_factory=list)

    @field_validator("palette")
    @classmethod
    def valid_palette(cls, values: list[str]) -> list[str]:
        if not values or any(re.fullmatch(r"#[0-9a-fA-F]{6}", v) is None for v in values):
            raise ValueError("palette must contain #RRGGBB colors")
        return values

    @model_validator(mode="after")
    def integrity(self) -> Project:
        if not math.isfinite(self.voxel_scale):
            raise ValueError("voxel_scale must be finite")
        occupied: dict[Coord, str] = {}
        for name, component in self.components.items():
            if name != component.name:
                raise ValueError("component key and name differ")
            for cell in component.cells:
                p = cell.position
                if any(v < 0 or v >= n for v, n in zip(p, self.shape, strict=True)):
                    raise ValueError(f"out-of-bounds voxel {p}; grid {self.shape}")
                if p in occupied:
                    raise ValueError(
                        f"overlap at {p} between {occupied[p]} and {name}; "
                        "use explicit replace semantics or carve the destination"
                    )
                occupied[p] = name
                if cell.palette >= len(self.palette) or cell.material not in self.materials:
                    raise ValueError(f"invalid palette/material at {p}")
        for attachment in self.attachments.values():
            if attachment.component not in self.components:
                raise ValueError("attachment references missing component")
        return self

    def digest(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()

    def layers(self) -> dict[str, dict[Coord, Cell]]:
        return {name: {c.position: c for c in comp.cells} for name, comp in self.components.items()}

    def summary(self, component: str | None = None) -> dict[str, object]:
        comps = self.components if component is None else {component: self.components[component]}
        bounds = {}
        for name, comp in comps.items():
            pts = [c.position for c in comp.cells]
            bounds[name] = (
                [
                    [min(p[i] for p in pts) for i in range(3)],
                    [max(p[i] for p in pts) + 1 for i in range(3)],
                ]
                if pts
                else None
            )
        return {
            "name": self.name,
            "shape": self.shape,
            "state_hash": self.digest(),
            "occupied_voxels": sum(len(c.cells) for c in comps.values()),
            "components": bounds,
        }

    def compact_summary(self, component: str | None = None) -> dict[str, object]:
        comps = self.components if component is None else {component: self.components[component]}
        details: dict[str, object] = {}
        for name, comp in comps.items():
            pts = [c.position for c in comp.cells]
            details[name] = {
                "bounds": (
                    [
                        [min(p[i] for p in pts) for i in range(3)],
                        [max(p[i] for p in pts) + 1 for i in range(3)],
                    ]
                    if pts
                    else None
                ),
                "voxels": len(comp.cells),
                "pivot": list(comp.pivot),
                "animated": comp.animated,
                "palettes": sorted({c.palette for c in comp.cells}),
                "materials": sorted({c.material for c in comp.cells}),
            }
        return {
            "name": self.name,
            "shape": self.shape,
            "state_hash": self.digest(),
            "occupied_voxels": sum(len(c.cells) for c in comps.values()),
            "components": details,
        }


def atomic_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def save(project: Project, path: Path) -> None:
    atomic_json(path, project.model_dump(mode="json"))


def load(path: Path) -> Project:
    return Project.model_validate_json(path.read_text(encoding="utf-8"))
