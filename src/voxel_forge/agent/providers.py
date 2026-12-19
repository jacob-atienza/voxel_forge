"""Explicit OpenAI-compatible HTTP provider with discovered model IDs.

No SDK, model name, credential, service subscription, or account credit is assumed.
Only bounded JSON tool results are returned; raw provider responses are not persisted.
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Protocol

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, SecretStr


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str
    api_key: SecretStr
    model: str
    timeout: float = Field(default=120, gt=0)

    @classmethod
    def environment(cls, *, image: bool = False) -> ProviderConfig:
        names = (
            "VOXEL_FORGE_API_BASE",
            "VOXEL_FORGE_API_KEY",
            "VOXEL_FORGE_IMAGE_MODEL" if image else "VOXEL_FORGE_MODEL",
        )
        values = [os.environ.get(n, "") for n in names]
        if not all(values):
            raise ValueError(
                "Provider not configured. Set "
                + ", ".join(names)
                + "; or use a supplied --reference with concept and local commands."
            )
        url = urllib.parse.urlparse(values[0])
        if (
            (url.scheme != "https" and url.hostname not in ("127.0.0.1", "localhost"))
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "API base must be HTTPS (HTTP allowed only on localhost), without credentials/query"
            )
        return cls(base_url=values[0].rstrip("/"), api_key=SecretStr(values[1]), model=values[2])


class Provider(Protocol):
    backend: str
    billable: bool

    @property
    def model(self) -> str | None: ...

    @property
    def timeout(self) -> float: ...

    @timeout.setter
    def timeout(self, value: float) -> None: ...

    def verify(self) -> None: ...

    def discover(self) -> list[str]: ...

    def tool(
        self,
        name: str,
        schema: dict,
        instructions: str,
        context: dict,
        images: list[Path],
        max_tokens: int,
    ) -> tuple[dict, dict]: ...

    def generate_concept(
        self,
        prompt: str,
        output: Path,
        profile: dict,
        references: list[Path] | None = None,
        *,
        image_cost: float = 0.0,
        max_cost: float = 0.0,
    ) -> dict: ...


def image_input(path: Path) -> dict:
    if path.stat().st_size > 30_000_000:
        raise ValueError("reference exceeds 30 MB; supply a smaller image")
    with Image.open(path) as image:
        image.thumbnail((640, 640))
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=85)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}}


class CompatibleProvider:
    backend = "api"
    billable = True

    def __init__(self, config: ProviderConfig):
        self.config = config

    @property
    def model(self) -> str:
        return self.config.model

    @property
    def timeout(self) -> float:
        return self.config.timeout

    @timeout.setter
    def timeout(self, value: float) -> None:
        self.config.timeout = value

    def request(self, route: str, payload: dict | None = None) -> dict:
        request = urllib.request.Request(
            self.config.base_url + route,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={
                "Authorization": "Bearer " + self.config.api_key.get_secret_value(),
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                data = response.read(32_000_001)
                if len(data) > 32_000_000:
                    raise ValueError("provider response exceeded 32 MB")
                return json.loads(data)
        except urllib.error.HTTPError as error:
            raise ValueError(
                f"provider HTTP {error.code}; check capabilities, endpoint, credits and config"
            ) from None
        except urllib.error.URLError:
            raise ValueError(
                "provider connection failed; request may have been charged; reservation retained"
            ) from None

    def discover(self) -> list[str]:
        return [item["id"] for item in self.request("/models").get("data", [])]

    def verify(self) -> None:
        if self.config.model not in self.discover():
            raise ValueError("configured model was not returned by provider model discovery")

    def tool(
        self,
        name: str,
        schema: dict,
        instructions: str,
        context: dict,
        images: list[Path],
        max_tokens: int,
    ) -> tuple[dict, dict]:
        content = [{"type": "text", "text": json.dumps(context, separators=(",", ":"))}] + [
            image_input(p) for p in images
        ]
        # A JSON string envelope avoids provider-specific restrictions on recursive union schemas.
        response = self.request(
            "/chat/completions",
            {
                "model": self.config.model,
                "max_completion_tokens": max_tokens,
                "messages": [
                    {
                        "role": "system",
                        "content": instructions
                        + "\nPayload JSON schema:\n"
                        + json.dumps(schema, separators=(",", ":")),
                    },
                    {"role": "user", "content": content},
                ],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": name,
                            "description": (
                                "Return the structured payload matching the provided JSON schema."
                            ),
                            "parameters": {
                                "type": "object",
                                "properties": {
                                    "payload": {
                                        "type": "string",
                                        "description": "JSON matching the supplied schema",
                                    }
                                },
                                "required": ["payload"],
                                "additionalProperties": False,
                            },
                        },
                    }
                ],
                "tool_choice": {"type": "function", "function": {"name": name}},
            },
        )
        choice = response["choices"][0]
        if choice.get("finish_reason") == "length":
            raise ValueError(
                "provider output truncated at max_completion_tokens; "
                "reduce command count or increase completion_tokens"
            )
        message = choice["message"]
        if message.get("refusal"):
            raise ValueError("provider refused this request; session preserved")
        calls = message.get("tool_calls", [])
        if len(calls) != 1 or calls[0]["function"]["name"] != name:
            raise ValueError("provider did not return the required structured tool call")
        from voxel_forge.agent.normalize import parse_json_payload

        return parse_json_payload(calls[0]["function"]["arguments"]), response.get("usage", {})

    def generate_concept(
        self,
        prompt: str,
        output: Path,
        profile: dict,
        references: list[Path] | None = None,
        *,
        image_cost: float = 0.0,
        max_cost: float = 0.0,
    ) -> dict:
        from voxel_forge.concept.generator import concept

        return concept(
            prompt,
            references or [],
            output,
            image_cost=image_cost,
            max_cost=max_cost,
            profile=profile,
        )


class MockProvider:
    """Deterministic local provider for testing and dry-run verification without network."""

    backend = "mock"
    billable = False

    def __init__(self, model: str | None = "mock-voxel-v1", timeout: float = 120.0):
        self.model = model or "mock-voxel-v1"
        self.timeout = timeout

    def verify(self) -> None:
        return None

    def discover(self) -> list[str]:
        return [self.model]

    def generate_concept(
        self,
        prompt: str,
        output: Path,
        profile: dict,
        references: list[Path] | None = None,
        *,
        image_cost: float = 0.0,
        max_cost: float = 0.0,
    ) -> dict:
        import hashlib

        from voxel_forge.core.grid import atomic_json

        output.mkdir(parents=True, exist_ok=True)
        dest = output / "concept.png"
        Image.new("RGB", (64, 64), (130, 187, 165)).save(dest, format="PNG")
        result = {
            "mode": "generated",
            "provider": "mock",
            "prompt": prompt,
            "model": self.model,
            "provider_usage": {"input_tokens": 500, "cached_input_tokens": 0, "output_tokens": 50},
            "references": [
                {"path": dest.name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
            ],
        }
        atomic_json(output / "concept.json", result)
        return result

    def tool(
        self,
        name: str,
        schema: dict,
        instructions: str,
        context: dict,
        images: list[Path],
        max_tokens: int,
    ) -> tuple[dict, dict]:
        if name == "submit_lowpoly_plan":
            return {
                "name": "mock-hardsurface-crate",
                "description": str(context.get("prompt", "Mock Unity low-poly asset"))[:120],
                "proportions": "1.2m wide x 0.8m deep x 0.9m tall sci-fi supply crate",
                "visible_surfaces": "Beveled painted chassis with dark trim rails",
                "inferred_hidden_surfaces": "Reinforced rear service hatch and mounting feet",
                "symmetry": "bilateral",
                "mechanical_details": ["Beveled corner bumpers", "Side carry handles"],
                "decorative_details": ["Recessed front status strip"],
                "components": [
                    {
                        "name": "Chassis",
                        "purpose": "Main armored body",
                        "bounds_m": [[-0.6, -0.4, 0.0], [0.6, 0.4, 0.9]],
                    }
                ],
                "spatial_constraints": ["Unity meter scale, base at Z=0"],
                "visual_objectives": ["Crisp low-poly hard-surface silhouette"],
                "palette": ["#4A5568", "#1A202C", "#ED8936", "#CBD5E0"],
                "materials": {
                    "body": {
                        "name": "Body",
                        "color": "#4A5568",
                        "roughness": 0.45,
                        "metallic": 0.25,
                    },
                    "trim": {
                        "name": "Trim",
                        "color": "#1A202C",
                        "roughness": 0.5,
                        "metallic": 0.6,
                    },
                    "accent": {
                        "name": "Accent",
                        "color": "#ED8936",
                        "roughness": 0.35,
                        "metallic": 0.1,
                    },
                },
                "attachments": {"BaseMount": {"component": "Chassis", "position": [0.0, 0.0, 0.0]}},
                "initial_commands": [
                    {"op": "create_component", "name": "Chassis", "pivot": [0.0, 0.0, 0.0]},
                    {
                        "op": "add_part",
                        "component": "Chassis",
                        "part": {
                            "id": "main_body",
                            "kind": "box",
                            "material": "body",
                            "position": [0.0, 0.0, 0.45],
                            "size": [1.1, 0.75, 0.8],
                            "bevel_width": 0.03,
                            "bevel_segments": 1,
                        },
                    },
                    {
                        "op": "add_part",
                        "component": "Chassis",
                        "mirror_x": True,
                        "part": {
                            "id": "side_rail",
                            "kind": "box",
                            "material": "trim",
                            "position": [0.56, 0.0, 0.45],
                            "size": [0.06, 0.6, 0.5],
                            "bevel_width": 0.01,
                        },
                    },
                ],
            }, {"input_tokens": 1100, "cached_input_tokens": 0, "output_tokens": 260}
        if name == "apply_lowpoly_refinement":
            return {
                "objective": "Add top accent handle",
                "target_components": ["Chassis"],
                "explanation": "Add low-poly beveled handle bar on top",
                "commands": [
                    {
                        "op": "add_part",
                        "component": "Chassis",
                        "part": {
                            "id": "top_handle",
                            "kind": "pipe",
                            "material": "accent",
                            "position": [0.0, 0.0, 0.85],
                            "radius": 0.025,
                            "segments": 8,
                            "path": [
                                [-0.2, 0.0, 0.0],
                                [-0.2, 0.0, 0.08],
                                [0.2, 0.0, 0.08],
                                [0.2, 0.0, 0.0],
                            ],
                        },
                    }
                ],
            }, {"input_tokens": 850, "cached_input_tokens": 350, "output_tokens": 140}
        if name == "submit_modeling_plan":
            return {
                "name": "mock-asset",
                "description": str(context.get("prompt", "Mock voxel asset"))[:120],
                "proportions": "Chunky toy proportions on 32^3 artistic grid",
                "visible_surfaces": "Matte pastel enclosure",
                "inferred_hidden_surfaces": "Finished rear service panel",
                "symmetry": "bilateral",
                "hollow_and_transparent_regions": "none",
                "mechanical_details": ["Front control trim"],
                "decorative_details": ["Corner bumpers"],
                "components": [
                    {
                        "name": "Body",
                        "purpose": "Main chassis",
                        "bounds": [[16, 16, 0], [48, 48, 32]],
                    }
                ],
                "spatial_constraints": ["Half-open 64^3 bounds"],
                "visual_objectives": ["Clean chunky silhouette"],
                "palette": ["#82BBA5", "#F3EBD1", "#344B50"],
                "materials": {"matte": {"name": "Matte", "opacity": 1.0, "roughness": 0.85}},
                "attachments": {"BaseNode": {"component": "Body", "position": [32, 32, 0]}},
                "initial_commands": [
                    {"op": "create_component", "name": "Body", "pivot": [32, 32, 0]},
                    {
                        "op": "add",
                        "component": "Body",
                        "palette": 0,
                        "selection": {
                            "kind": "box",
                            "minimum": [16, 16, 0],
                            "maximum": [48, 48, 32],
                            "step": 2,
                        },
                    },
                ],
            }, {"input_tokens": 1200, "cached_input_tokens": 0, "output_tokens": 250}
        if name == "apply_targeted_refinement":
            return {
                "objective": "Add rear trim",
                "target_components": ["Body"],
                "explanation": "Add dark rear panel trim",
                "commands": [
                    {
                        "op": "add",
                        "component": "Body",
                        "palette": 2,
                        "overlap": "replace",
                        "selection": {
                            "kind": "box",
                            "minimum": [24, 46, 8],
                            "maximum": [40, 48, 24],
                        },
                    }
                ],
            }, {"input_tokens": 900, "cached_input_tokens": 400, "output_tokens": 120}
        return {
            "silhouette": "Chunky silhouette",
            "proportions": "Balanced proportions",
            "component_completeness": "All elevations finished",
            "materials_and_color": "Cohesive matte palette",
            "craftsmanship": "Clean 2-voxel alignment",
            "spatial_coherence": "Connected assembly",
            "gameplay_readability": "Clear at gameplay scale",
            "multiple_angles": "Consistent across views",
            "animation_readiness": "Valid pivot",
            "criteria_scores": {
                "voxel_style_adherence": 8.8,
                "silhouette_and_proportions": 8.7,
                "artistic_craftsmanship": 8.6,
                "concept_fidelity": 8.6,
                "palette_and_materials": 8.6,
                "multi_angle_completeness": 8.5,
            },
            "deficiencies": [],
            "criticisms": [],
            "corrections": [],
            "score": 8.65,
            "stop_refining": True,
        }, {"input_tokens": 1000, "cached_input_tokens": 500, "output_tokens": 180}


def resolve_auto_backend(app_config: object | None = None) -> str:
    """Resolve `auto` provider selection honoring environment policy and installed local CLIs."""
    from voxel_forge.agent.antigravity_provider import find_antigravity_binary
    from voxel_forge.config import AppConfig

    cfg = app_config if isinstance(app_config, AppConfig) else AppConfig.for_environment()
    if cfg.env == "testing" and cfg.provider_mode == "mock":
        return "mock"
    if all(
        os.environ.get(k)
        for k in ("VOXEL_FORGE_API_BASE", "VOXEL_FORGE_API_KEY", "VOXEL_FORGE_MODEL")
    ):
        return "api"
    if cfg.env == "production":
        return "api"
    has_codex = bool(os.environ.get("VOXEL_FORGE_CODEX") or shutil.which("codex"))
    has_antigravity = bool(find_antigravity_binary())
    default_provider = os.environ.get("DEFAULT_MODEL_PROVIDER", "").strip().lower()
    if default_provider == "antigravity" and (has_antigravity or not has_codex):
        return "antigravity"
    if default_provider == "codex" and (has_codex or not has_antigravity):
        return "codex"
    if not has_codex and has_antigravity:
        return "antigravity"
    return "codex"


def create_provider(
    backend: str,
    *,
    agent_model: str | None = None,
    timeout: float = 300.0,
    app_config: object | None = None,
) -> Provider:
    """Instantiate a validated provider respecting environment policy."""
    from voxel_forge.agent.antigravity_provider import AntigravityProvider
    from voxel_forge.agent.codex_provider import CodexProvider
    from voxel_forge.config import AppConfig

    cfg = app_config if isinstance(app_config, AppConfig) else AppConfig.for_environment()
    resolved = resolve_auto_backend(cfg) if backend == "auto" else backend
    if resolved == "codex" and cfg.env == "production" and not cfg.allow_codex_in_production:
        raise ValueError(
            "codex provider is not permitted in production; configure server-side API provider"
        )
    if (
        resolved == "antigravity"
        and cfg.env == "production"
        and not cfg.allow_antigravity_in_production
    ):
        raise ValueError(
            "antigravity provider is not permitted in production; "
            "configure server-side API provider"
        )
    if resolved == "codex":
        return CodexProvider(agent_model, timeout=timeout)
    if resolved == "antigravity":
        return AntigravityProvider(agent_model, timeout=timeout)
    if resolved == "mock":
        return MockProvider(agent_model, timeout=timeout)
    if resolved in ("gemini", "openrouter", "openai", "anthropic"):
        from voxel_forge.agent.direct_provider import DirectProvider

        model = agent_model or os.environ.get("VOXEL_FORGE_" + resolved.upper() + "_MODEL", "")
        if not model:
            raise ValueError("Explicit direct API model selection is required")
        return DirectProvider(resolved, model, timeout)
    if resolved == "api":
        config = ProviderConfig.environment()
        if agent_model:
            config = config.model_copy(update={"model": agent_model})
        config = config.model_copy(update={"timeout": timeout})
        return CompatibleProvider(config)
    raise ValueError(f"unsupported provider backend: {resolved}")
