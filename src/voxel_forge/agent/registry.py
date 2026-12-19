"""Single server-owned registry; no credentials or inferred model capabilities."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LOCAL_CLI_PROVIDERS = ("codex", "antigravity")

PROVIDERS = {
    "codex": "CODEX_ENABLED",
    "antigravity": "ANTIGRAVITY_ENABLED",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
}


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    key: str
    provider: Literal["codex", "antigravity", "openai", "gemini", "anthropic", "openrouter"]
    model: str
    display_name: str
    description: str = ""
    capabilities: list[str] = Field(default_factory=list)
    reasoning: list[str] = Field(default_factory=list)
    context_limit: int | None = Field(default=None, gt=0)
    environments: list[str] = Field(default_factory=lambda: ["development", "testing"])
    verified: bool = False
    documentation: str = ""
    pricing_version: str = "unconfigured"
    input_per_million: float | None = Field(default=None, ge=0)
    cached_per_million: float | None = Field(default=None, ge=0)
    output_per_million: float | None = Field(default=None, ge=0)

    def status(self, env: str) -> str:
        if env == "production" and self.provider == "codex":
            return "Local Codex is development only"
        if env == "production" and self.provider == "antigravity":
            return "Local Antigravity is development only"
        if env not in self.environments:
            return "Unavailable in this environment"
        if self.provider == "codex":
            if os.environ.get("CODEX_ENABLED", "true").lower() not in ("1", "true"):
                return "Set CODEX_ENABLED=true"
            if not (os.environ.get("VOXEL_FORGE_CODEX") or shutil.which("codex")):
                return "Install Codex and sign in"
        elif self.provider == "antigravity":
            from voxel_forge.agent.antigravity_provider import find_antigravity_binary

            if os.environ.get("ANTIGRAVITY_ENABLED", "true").lower() not in ("1", "true"):
                return "Set ANTIGRAVITY_ENABLED=true"
            if not find_antigravity_binary():
                return "Install Antigravity CLI (agy) and sign in"
        elif not os.environ.get(PROVIDERS[self.provider]):
            return "Set " + PROVIDERS[self.provider] + " in the backend environment"
        if not self.verified or not {"image_input", "tools"}.issubset(self.capabilities):
            return "Verify model discovery and multimodal tool capabilities"
        if self.provider not in LOCAL_CLI_PROVIDERS and None in (
            self.input_per_million,
            self.cached_per_million,
            self.output_per_million,
        ):
            return "Configure versioned model pricing"
        return "available"


def registry() -> list[ModelSpec]:
    path = Path(os.environ.get("VOXEL_FORGE_MODEL_REGISTRY", "models.json"))
    if not path.is_file():
        return []
    import json

    models = [
        ModelSpec.model_validate(item)
        for item in json.loads(path.read_text(encoding="utf-8"))["models"]
    ]
    if len({m.key for m in models}) != len(models):
        raise ValueError("duplicate model registry key")
    return models


def public_registry(env: str) -> dict:
    models = []
    for model in registry():
        status = model.status(env)
        if env == "production" and status != "available":
            continue
        item = {
            "key": model.key,
            "display_name": model.display_name,
            "description": model.description,
            "available": status == "available",
        }
        if env != "production":
            item.update(model.model_dump())
            item["status"] = status
        from voxel_forge.agent.health import read

        health = read(model.model)
        item["service_status"] = health["status"]
        item["estimated_credits"] = {"draft": 3, "standard": 7, "production": 13}
        item["credit_policy_version"] = "preview-call-v1"
        models.append(item)
    from voxel_forge.agent.antigravity_provider import find_antigravity_binary

    providers = (
        []
        if env == "production"
        else [
            {
                "provider": p,
                "configured": (
                    bool(os.environ.get("VOXEL_FORGE_CODEX") or shutil.which("codex"))
                    if p == "codex"
                    else bool(find_antigravity_binary())
                    if p == "antigravity"
                    else bool(os.environ.get(k))
                ),
                "configuration": k,
            }
            for p, k in PROVIDERS.items()
        ]
    )
    return {"models": models, "providers": providers}


def resolve(key: str, env: str) -> ModelSpec:
    for model in registry():
        if model.key == key:
            if model.status(env) != "available":
                raise ValueError(model.status(env))
            return model
    raise ValueError("Unknown model selection; configure the server model registry")
