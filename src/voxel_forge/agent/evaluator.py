"""Explicit visual criticism, weighted criteria, and engineering separation."""

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from voxel_forge.agent.normalize import (
    coerce_none_fields,
    normalize_commands_list,
    unwrap_llm_container,
    unwrap_string_list,
)
from voxel_forge.core.commands import Command
from voxel_forge.core.grid import Schema
from voxel_forge.profiles.art import DEFAULT_EVALUATION_WEIGHTS


class CriterionScores(Schema):
    voxel_style_adherence: float = Field(ge=0, le=10)
    silhouette_and_proportions: float = Field(ge=0, le=10)
    artistic_craftsmanship: float = Field(ge=0, le=10)
    concept_fidelity: float = Field(ge=0, le=10)
    palette_and_materials: float = Field(ge=0, le=10)
    multi_angle_completeness: float = Field(ge=0, le=10)


class Deficiency(Schema):
    component: str
    view_angle: str
    problem: str
    severity: Literal["critical", "major", "minor", "cosmetic"]
    suggested_correction: str
    expected_benefit: str


class EngineeringValidation(Schema):
    passed: bool
    geometry_nonempty: bool
    valid_materials: bool
    required_components_present: bool
    animated_components_valid: bool
    palette_compliant: bool
    mesh_valid: bool
    occupied_voxels: int = 0
    triangles: int = 0
    mesh_objects: int = 0
    errors: list[str] = Field(default_factory=list)


def compute_weighted_score(
    criteria: CriterionScores, weights: dict[str, float] | None = None
) -> float:
    active = weights or DEFAULT_EVALUATION_WEIGHTS
    total_w = sum(active.get(k, 0.0) for k in DEFAULT_EVALUATION_WEIGHTS)
    if total_w <= 0:
        active = DEFAULT_EVALUATION_WEIGHTS
        total_w = sum(active.values())
    raw = sum(getattr(criteria, k) * active.get(k, 0.0) for k in DEFAULT_EVALUATION_WEIGHTS)
    return round(raw / total_w, 2)


class Evaluation(Schema):
    silhouette: str
    proportions: str
    component_completeness: str
    materials_and_color: str
    craftsmanship: str
    spatial_coherence: str
    gameplay_readability: str
    multiple_angles: str
    animation_readiness: str
    criteria_scores: CriterionScores | None = None
    weighted_score: float | None = Field(default=None, ge=0, le=10)
    deficiencies: list[Deficiency] = Field(default_factory=list)
    criticisms: list[str]
    corrections: list[str]
    refinement_objective: str = ""
    score: float = Field(ge=0, le=10)
    stop_refining: bool = False
    prefer_current: bool | None = None
    comparison_reason: str = ""

    @model_validator(mode="before")
    @classmethod
    def normalize_llm_evaluation(cls, data: Any) -> Any:
        return coerce_none_fields(data, list_fields=("deficiencies", "criticisms", "corrections"))

    @field_validator("criteria_scores", "deficiencies", mode="before")
    @classmethod
    def unwrap_containers(cls, value: object) -> object:
        return unwrap_llm_container(value)

    @field_validator("criticisms", "corrections", mode="before")
    @classmethod
    def unwrap_or_single_prose_list(cls, value: object) -> object:
        return unwrap_string_list(value)

    @model_validator(mode="after")
    def sync_weighted_score(self) -> "Evaluation":
        if self.criteria_scores is not None:
            computed = compute_weighted_score(self.criteria_scores)
            if self.weighted_score is None:
                object.__setattr__(self, "weighted_score", computed)
            object.__setattr__(self, "score", self.weighted_score)
        elif self.weighted_score is None:
            object.__setattr__(self, "weighted_score", self.score)
        return self


def check_acceptance(
    evaluation: Evaluation,
    engineering: EngineeringValidation,
    profile: dict,
    *,
    score_override: float | None = None,
) -> tuple[bool, list[str]]:
    """Return whether independent engineering checks and subjective thresholds pass."""
    reasons: list[str] = []
    if not engineering.passed:
        reasons.extend(engineering.errors or ["engineering validation failed"])
    threshold = float(profile.get("acceptance_threshold", 8.5))
    style_threshold = float(profile.get("style_adherence_threshold", 8.5))
    min_criterion = float(profile.get("minimum_criterion_threshold", 7.0))
    effective_score = (
        score_override
        if score_override is not None
        else (
            evaluation.weighted_score if evaluation.weighted_score is not None else evaluation.score
        )
    )
    if effective_score < threshold:
        reasons.append(f"weighted score {effective_score:.2f} below {threshold:.2f}")
    if evaluation.criteria_scores is not None:
        if evaluation.criteria_scores.voxel_style_adherence < style_threshold:
            reasons.append(
                f"voxel_style_adherence {evaluation.criteria_scores.voxel_style_adherence:.1f} "
                f"below {style_threshold:.1f}"
            )
        for key in DEFAULT_EVALUATION_WEIGHTS:
            val = getattr(evaluation.criteria_scores, key)
            if val < min_criterion:
                reasons.append(f"{key} {val:.1f} below {min_criterion:.1f}")
    else:
        # Without structured criterion breakdown, require explicit score threshold and stop signal.
        if effective_score < style_threshold:
            reasons.append(f"score {effective_score:.2f} below {style_threshold:.2f}")
    return len(reasons) == 0, reasons


class Refinement(Schema):
    objective: str = ""
    target_components: list[str] = Field(default_factory=list)
    explanation: str
    commands: list[Command]

    @model_validator(mode="before")
    @classmethod
    def normalize_llm_refinement(cls, data: Any) -> Any:
        return coerce_none_fields(data, list_fields=("target_components",))

    @field_validator("commands", mode="before")
    @classmethod
    def unwrap_commands(cls, value: object) -> object:
        return normalize_commands_list(unwrap_llm_container(value))

    @field_validator("target_components", mode="before")
    @classmethod
    def unwrap_or_single_target(cls, value: object) -> object:
        return unwrap_string_list(value)
