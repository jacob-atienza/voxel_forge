"""Validated portable art profiles, independent of engine-specific geometry."""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from voxel_forge.core.grid import Project

DEFAULT_EVALUATION_WEIGHTS: dict[str, float] = {
    "voxel_style_adherence": 0.25,
    "silhouette_and_proportions": 0.20,
    "artistic_craftsmanship": 0.20,
    "concept_fidelity": 0.15,
    "palette_and_materials": 0.10,
    "multi_angle_completeness": 0.10,
}


class ArtProfile(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)
    name: str = Field(min_length=1)
    style: str = Field(min_length=1)
    preferred_resolution: int = Field(default=64, gt=0)
    technical_resolution: int = Field(default=64, gt=0)
    artistic_resolution: int = Field(default=32, gt=0)
    minimum_feature_size: int = Field(default=2, ge=1)
    major_alignment: int = Field(default=2, ge=1)
    fine_detail_exceptions: list[str] = Field(
        default_factory=lambda: [
            "buttons",
            "indicators",
            "vents",
            "gauge needles",
            "facial features",
            "fasteners",
        ]
    )
    voxel_style: Literal[
        "chunky-voxel",
        "rounded-cubic-low-poly",
        "high-res-sculpted-voxel",
    ] = "chunky-voxel"
    palette: list[str] = Field(default_factory=list)
    palette_restricted: bool = False
    geometry_principles: list[str] = Field(default_factory=list)
    materials: str = "Matte surfaces with intentional material separation."
    detail_expectations: str = "Purposeful details and readable forms at gameplay scale."
    asset_instructions: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    evaluation: list[str] = Field(default_factory=list)
    evaluation_weights: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_EVALUATION_WEIGHTS)
    )
    acceptance_threshold: float = Field(default=8.5, ge=0, le=10)
    style_adherence_threshold: float = Field(default=8.5, ge=0, le=10)
    minimum_criterion_threshold: float = Field(default=7.0, ge=0, le=10)
    export: str = "Preserve independent components and meaningful pivots."

    @field_validator("palette")
    @classmethod
    def colors(cls, values: list[str]) -> list[str]:
        return Project.valid_palette(values) if values else values

    @field_validator("evaluation_weights")
    @classmethod
    def valid_weights(cls, values: dict[str, float]) -> dict[str, float]:
        if not values or any(v < 0 for v in values.values()) or sum(values.values()) <= 0:
            raise ValueError("evaluation_weights must be nonnegative and sum to a positive total")
        return values

    @model_validator(mode="after")
    def sync_resolutions(self) -> "ArtProfile":
        if (
            "technical_resolution" not in self.model_fields_set
            and "preferred_resolution" in self.model_fields_set
        ):
            object.__setattr__(self, "technical_resolution", self.preferred_resolution)
        elif (
            "preferred_resolution" not in self.model_fields_set
            and "technical_resolution" in self.model_fields_set
        ):
            object.__setattr__(self, "preferred_resolution", self.technical_resolution)
        return self


def load_art_profile(name_or_path: str) -> dict:
    path = Path(name_or_path)
    if not path.is_file():
        path = Path(__file__).parent / (name_or_path + ".json")
    if not path.is_file():
        raise ValueError(f"unknown art profile: {name_or_path}; use a preset or JSON file path")
    return ArtProfile.model_validate_json(path.read_text(encoding="utf-8")).model_dump(mode="json")
