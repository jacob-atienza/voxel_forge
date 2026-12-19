"""Reproducible render settings; distances and light powers are model-relative."""

from typing import Literal

from pydantic import Field, model_validator

from voxel_forge.core.grid import Schema, Vec3


class Light(Schema):
    direction: Vec3
    power: float = Field(gt=0)
    size: float = Field(gt=0)


class RenderSettings(Schema):
    shadows: bool = True
    material_mode: Literal["materials", "clay"] = "materials"
    background: Vec3 = (0.65, 0.72, 0.78)
    ambient_strength: float = Field(default=0.55, ge=0)
    ortho_scale: float = Field(default=1.5, gt=0)
    camera_distance: float = Field(default=2.65, gt=0)
    focal_length: float = Field(default=55, gt=0)
    transparent_background: bool = False
    lights: list[Light] = Field(
        default_factory=lambda: [
            Light(direction=(1, -2, 3), power=60, size=1.3),
            Light(direction=(-2, -1, 1), power=35, size=1.1),
            Light(direction=(1, 2, 2), power=75, size=1),
        ]
    )
    views: dict[str, Vec3] = Field(
        default_factory=lambda: {
            "front": (0, -5, 0),
            "rear": (0, 5, 0),
            "left": (-5, 0, 0),
            "right": (5, 0, 0),
            "top": (0, 0, 5),
            "three-quarter": (4, -6, 4),
            "rear-quarter": (-4, 6, 3),
            "thumbnail": (4, -6, 4),
        }
    )

    @model_validator(mode="after")
    def valid_directions(self) -> "RenderSettings":
        import re

        if any(sum(v * v for v in direction) == 0 for direction in self.views.values()):
            raise ValueError("camera direction cannot be zero")
        if any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in self.views):
            raise ValueError("view names must be safe file names")
        return self
