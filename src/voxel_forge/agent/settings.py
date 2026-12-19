"""Non-secret persisted defaults and generation presets."""

from __future__ import annotations

import os
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field

from voxel_forge.core.grid import Schema

PresetName = Literal["draft", "standard", "production"]
GenerationMode = Literal["voxel", "low_poly"]

PRESETS: dict[str, dict[str, Any]] = {
    "draft": {
        "iterations": 1,
        "minimum_iterations": 1,
        "calls": 3,
        "seconds": 300.0,
        "render_resolution": 384,
        "render_samples": 16,
        "final_resolution": 640,
        "final_samples": 32,
        "quality_threshold": 8.0,
        "min_improvement": 0.2,
        "plateau_patience": 2,
    },
    "standard": {
        "iterations": 3,
        "minimum_iterations": 1,
        "calls": 7,
        "seconds": 600.0,
        "render_resolution": 512,
        "render_samples": 24,
        "final_resolution": 900,
        "final_samples": 64,
        "quality_threshold": 8.5,
        "min_improvement": 0.2,
        "plateau_patience": 2,
    },
    "production": {
        "iterations": 5,
        "minimum_iterations": 1,
        "calls": 13,
        "seconds": 1200.0,
        "render_resolution": 640,
        "render_samples": 32,
        "final_resolution": 1024,
        "final_samples": 64,
        "quality_threshold": 8.7,
        "min_improvement": 0.15,
        "plateau_patience": 2,
    },
}


class GenerationSettings(Schema):
    generation_mode: GenerationMode = "voxel"
    provider: Literal["auto", "codex", "antigravity", "api", "gemini", "openrouter"] = "auto"
    preset: PresetName = "standard"
    iterations: int = Field(default=3, ge=1)
    calls: int = Field(default=7, ge=1)
    max_cost: float = Field(default=0, ge=0)
    input_price: float = Field(default=0, ge=0)
    output_price: float = Field(default=0, ge=0)
    image_cost: float = Field(default=0, ge=0)
    agent_model: str | None = None
    request_timeout: float = Field(default=300, gt=0)
    session_seconds: float = Field(default=600, gt=0)
    minimum_iterations: int = Field(default=1, ge=1)
    quality_threshold: float = Field(default=8.5, ge=0, le=10)
    min_improvement: float = Field(default=0.2, ge=0)
    plateau_patience: int = Field(default=2, ge=1)


def preset_config(name: str) -> dict[str, Any]:
    if name not in PRESETS:
        raise ValueError(
            f"unknown generation preset: {name}; choose draft, standard, or production"
        )
    return dict(PRESETS[name])


def settings(path: Path | None = None) -> GenerationSettings:
    path = path or Path(os.environ.get("VOXEL_FORGE_CONFIG", "voxel-forge.toml"))
    if not path.is_file():
        return GenerationSettings()
    return GenerationSettings.model_validate(
        tomllib.loads(path.read_text(encoding="utf-8")).get("generation", {})
    )


def output_directory(prompt: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", prompt.lower()).strip("-")[:56] or "asset"
    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return Path("outputs") / f"{slug}-{timestamp}-{uuid4().hex[:6]}"
