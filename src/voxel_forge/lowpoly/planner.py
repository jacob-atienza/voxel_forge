"""Serializable design contract and refinement schemas for low-poly hard-surface modeling."""

from __future__ import annotations

from typing import Any

from pydantic import Field, field_validator, model_validator

from voxel_forge.agent.normalize import (
    coerce_none_fields,
    unwrap_llm_container,
    unwrap_string_list,
)
from voxel_forge.core.grid import Schema
from voxel_forge.lowpoly.commands import LowPolyCommand, normalize_lowpoly_commands
from voxel_forge.lowpoly.model import HardSurfaceAttachment, HardSurfaceMaterial, Vec3


class LowPolyPlanComponent(Schema):
    name: str
    purpose: str
    bounds_m: tuple[Vec3, Vec3] = ((-0.5, -0.5, 0.0), (0.5, 0.5, 1.0))
    animated: bool = False
    attachment_notes: str = ""


class LowPolyPlan(Schema):
    name: str
    description: str
    dominant_silhouette: str = ""
    component_hierarchy: list[str] = Field(default_factory=list)
    major_geometric_masses: list[str] = Field(default_factory=list)
    proportions: str = ""
    visible_surfaces: str = ""
    inferred_hidden_surfaces: str = ""
    symmetry: str = ""
    mechanical_details: list[str] = Field(default_factory=list)
    decorative_details: list[str] = Field(default_factory=list)
    components: list[LowPolyPlanComponent]
    spatial_constraints: list[str] = Field(default_factory=list)
    visual_objectives: list[str] = Field(default_factory=list)
    palette: list[str]
    materials: dict[str, HardSurfaceMaterial]
    attachments: dict[str, HardSurfaceAttachment] = Field(default_factory=dict)
    initial_commands: list[LowPolyCommand]

    @model_validator(mode="before")
    @classmethod
    def normalize_plan(cls, data: Any) -> Any:
        return coerce_none_fields(
            data,
            list_fields=(
                "component_hierarchy",
                "major_geometric_masses",
                "mechanical_details",
                "decorative_details",
                "spatial_constraints",
                "visual_objectives",
            ),
            dict_fields=("attachments",),
        )

    @field_validator(
        "components",
        "palette",
        "materials",
        "attachments",
        "initial_commands",
        mode="before",
    )
    @classmethod
    def decode_containers(cls, value: object) -> object:
        return unwrap_llm_container(value)

    @field_validator("initial_commands", mode="before")
    @classmethod
    def normalize_initial_commands(cls, value: object) -> object:
        return normalize_lowpoly_commands(value)

    @field_validator(
        "component_hierarchy",
        "major_geometric_masses",
        "mechanical_details",
        "decorative_details",
        "spatial_constraints",
        "visual_objectives",
        mode="before",
    )
    @classmethod
    def preserve_single_prose_item(cls, value: object) -> object:
        return unwrap_string_list(value)

    def contract_summary(self) -> dict[str, object]:
        data = self.model_dump(mode="json", exclude={"initial_commands"})
        return {k: v for k, v in data.items() if v not in ("", [], {})}


class LowPolyRefinement(Schema):
    objective: str = ""
    target_components: list[str] = Field(default_factory=list)
    explanation: str
    commands: list[LowPolyCommand]

    @model_validator(mode="before")
    @classmethod
    def normalize_refinement(cls, data: Any) -> Any:
        return coerce_none_fields(data, list_fields=("target_components",))

    @field_validator("commands", mode="before")
    @classmethod
    def unwrap_and_normalize_commands(cls, value: object) -> object:
        return normalize_lowpoly_commands(unwrap_llm_container(value))

    @field_validator("target_components", mode="before")
    @classmethod
    def unwrap_target_components(cls, value: object) -> object:
        return unwrap_string_list(value)
