"""Serializable design reasoning, spatial constraints, and initial modeling commands."""

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from voxel_forge.agent.normalize import (
    coerce_none_fields,
    normalize_commands_list,
    unwrap_llm_container,
    unwrap_string_list,
)
from voxel_forge.core.commands import Command
from voxel_forge.core.grid import Attachment, Material, Schema


class PlanComponent(Schema):
    name: str
    purpose: str
    bounds: tuple[tuple[int, int, int], tuple[int, int, int]]
    animated: bool = False
    attachment_notes: str = ""


class ModelingPlan(Schema):
    coordinate_frame: Literal["grid", "centered_xy", "centered_xyz", "auto"] = Field(
        default="auto",
        description=(
            "Source-coordinate convention hint. Use one consistent signed space for geometry "
            "and metadata. Compiler derives placement from executable command extents, "
            "not the frame label. Compiled plans and refinements use grid coordinates."
        ),
    )
    name: str
    description: str
    dominant_silhouette: str = ""
    component_hierarchy: list[str] = Field(default_factory=list)
    major_geometric_masses: list[str] = Field(default_factory=list)
    relative_dimensions: str = ""
    spatial_relationships: list[str] = Field(default_factory=list)
    effective_artistic_resolution: tuple[int, int, int] = (32, 32, 32)
    proportions: str = ""
    visible_surfaces: str = ""
    inferred_hidden_surfaces: str = ""
    symmetry: str = ""
    hollow_and_transparent_regions: str = ""
    detail_hierarchy: list[str] = Field(default_factory=list)
    mechanical_details: list[str] = Field(default_factory=list)
    decorative_details: list[str] = Field(default_factory=list)
    components: list[PlanComponent]
    animatable_components: list[str] = Field(default_factory=list)
    gameplay_attachment_requirements: list[str] = Field(default_factory=list)
    prohibited_visual_characteristics: list[str] = Field(default_factory=list)
    spatial_constraints: list[str] = Field(default_factory=list)
    visual_objectives: list[str] = Field(default_factory=list)
    palette: list[str]
    materials: dict[str, Material]
    attachments: dict[str, Attachment] = Field(default_factory=dict)
    initial_commands: list[Command]

    @model_validator(mode="before")
    @classmethod
    def normalize_llm_plan(cls, data: Any) -> Any:
        return coerce_none_fields(
            data,
            list_fields=(
                "component_hierarchy",
                "major_geometric_masses",
                "spatial_relationships",
                "detail_hierarchy",
                "mechanical_details",
                "decorative_details",
                "animatable_components",
                "gameplay_attachment_requirements",
                "prohibited_visual_characteristics",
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
        "effective_artistic_resolution",
        mode="before",
    )
    @classmethod
    def decode_json_container(cls, value: object) -> object:
        """Unwrap provider serialization without inventing design data."""
        return unwrap_llm_container(value)

    @field_validator("initial_commands", mode="before")
    @classmethod
    def normalize_initial_commands(cls, value: object) -> object:
        return normalize_commands_list(value)

    @field_validator(
        "component_hierarchy",
        "animatable_components",
        "spatial_relationships",
        "major_geometric_masses",
        "detail_hierarchy",
        "mechanical_details",
        "decorative_details",
        "spatial_constraints",
        "visual_objectives",
        "gameplay_attachment_requirements",
        "prohibited_visual_characteristics",
        mode="before",
    )
    @classmethod
    def preserve_single_prose_item(cls, value: object) -> object:
        return unwrap_string_list(value)

    def contract_summary(self) -> dict[str, object]:
        """Return the 3D design specification contract without raw initial_commands."""
        data = self.model_dump(mode="json", exclude={"initial_commands"})
        return {k: v for k, v in data.items() if v not in ("", [], {})}


class CommandReplacement(Schema):
    index: int = Field(ge=0)
    commands: list[Command]

    @field_validator("commands", mode="before")
    @classmethod
    def normalize_commands(cls, value: object) -> object:
        return normalize_commands_list(unwrap_llm_container(value))


class PlanRepair(Schema):
    explanation: str
    replacements: list[CommandReplacement] = Field(min_length=1)

    @field_validator("replacements", mode="before")
    @classmethod
    def unwrap_replacements(cls, value: object) -> object:
        return unwrap_llm_container(value)

    def apply_to(self, plan: ModelingPlan) -> ModelingPlan:
        indexes = [entry.index for entry in self.replacements]
        if len(set(indexes)) != len(indexes):
            raise ValueError("repair contains duplicate command indexes")
        commands = list(plan.initial_commands)
        for replacement in sorted(self.replacements, key=lambda item: item.index, reverse=True):
            if replacement.index >= len(plan.initial_commands):
                raise ValueError("repair command index does not exist")
            commands[replacement.index : replacement.index + 1] = replacement.commands
        return plan.model_copy(update={"initial_commands": commands})
