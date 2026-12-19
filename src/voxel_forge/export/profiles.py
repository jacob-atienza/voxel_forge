"""Target choices stay outside integer core geometry."""

from pathlib import Path
from typing import Literal

from pydantic import Field

from voxel_forge.core.grid import Schema


class ExportProfile(Schema):
    name: str = "generic"
    origin: Literal["base-center", "grid"] = "base-center"
    voxel_scale: float | None = Field(default=None, gt=0)
    triangle_warning: int | None = Field(default=None, gt=0)
    texture_mode: Literal["materials", "palette-atlas"] = "materials"


def export_profile(name: str) -> ExportProfile:
    if name in ("generic", "roblox"):
        return ExportProfile(name=name)
    if name == "unity":
        return ExportProfile(
            name="unity",
            origin="base-center",
            triangle_warning=8000,
            texture_mode="materials",
        )
    path = Path(name)
    if not path.is_file():
        raise ValueError("export profile must be generic, roblox, unity, or a JSON profile path")
    return ExportProfile.model_validate_json(path.read_text(encoding="utf-8"))
