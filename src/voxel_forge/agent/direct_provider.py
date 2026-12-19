"""Direct API adapters. Credentials remain in the backend environment."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from pydantic import SecretStr

from voxel_forge.agent.providers import CompatibleProvider, ProviderConfig, image_input


class DirectProvider(CompatibleProvider):
    def __init__(self, backend: str, model: str, timeout: float = 120):
        self.backend = backend
        key = os.environ.get(
            {
                "gemini": "GEMINI_API_KEY",
                "openrouter": "OPENROUTER_API_KEY",
                "openai": "OPENAI_API_KEY",
                "anthropic": "ANTHROPIC_API_KEY",
            }[backend]
        )
        if not key:
            raise ValueError(f"{backend} backend API key is missing")
        super().__init__(
            ProviderConfig(
                base_url=(
                    "https://generativelanguage.googleapis.com/v1beta"
                    if backend == "gemini"
                    else {
                        "openrouter": "https://openrouter.ai/api/v1",
                        "openai": "https://api.openai.com/v1",
                        "anthropic": "https://api.anthropic.com/v1",
                    }[backend]
                ),
                api_key=SecretStr(key),
                model=model,
                timeout=timeout,
            )
        )
        self.reasoning = os.environ.get(f"VOXEL_FORGE_{backend.upper()}_REASONING")
        self.free_only = os.environ.get("VOXEL_FORGE_API_FREE_ONLY", "1") == "1"

    def request(self, route: str, payload: dict | None = None) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.backend == "gemini":
            headers["x-goog-api-key"] = self.config.api_key.get_secret_value()
        elif self.backend == "anthropic":
            headers["x-api-key"] = self.config.api_key.get_secret_value()
            headers["anthropic-version"] = "2023-06-01"
        else:
            headers["Authorization"] = "Bearer " + self.config.api_key.get_secret_value()
        if payload is not None and self.backend == "openrouter":
            payload = dict(payload)
            payload["provider"] = {"allow_fallbacks": False, "require_parameters": True}
            if self.reasoning:
                payload["reasoning"] = {"effort": self.reasoning}
        deadline = time.monotonic() + self.timeout
        for attempt in range(4):
            request = urllib.request.Request(
                self.config.base_url + route,
                data=json.dumps(payload).encode() if payload is not None else None,
                headers=headers,
            )
            try:
                with urllib.request.urlopen(
                    request, timeout=max(1, deadline - time.monotonic())
                ) as response:
                    data = response.read(32_000_001)
                    if len(data) > 32_000_000:
                        raise ValueError("provider response exceeded 32 MB")
                    return json.loads(data)
            except urllib.error.HTTPError as error:
                if error.code != 429 or attempt == 3:
                    raise ValueError(
                        f"provider HTTP {error.code}; no model fallback attempted"
                    ) from None
                try:
                    delay = max(1, float(error.headers.get("Retry-After") or str(2**attempt)))
                except ValueError:
                    delay = float(2**attempt)
                if delay > 30 or time.monotonic() + delay >= deadline:
                    raise ValueError("provider rate limit exceeds request deadline") from None
                time.sleep(delay)
        raise ValueError("provider retry ceiling reached")

    def catalog(self) -> list[dict[str, Any]]:
        if self.backend in ("openrouter", "openai", "anthropic"):
            return self.request("/models").get("data", [])
        result = []
        token = ""
        while True:
            response = self.request("/models" + ("?pageToken=" + token if token else ""))
            result.extend(response.get("models", []))
            token = response.get("nextPageToken", "")
            if not token:
                return result

    def discover(self) -> list[str]:
        return [m.get("id", m.get("name", "")).removeprefix("models/") for m in self.catalog()]

    def verify(self) -> None:
        if self.backend in ("openai", "anthropic"):
            if self.model not in self.discover():
                raise ValueError("model not returned by discovery")
            if self.free_only:
                raise ValueError("paid API requires explicit cost authorization")
            return
        matches = [
            m
            for m in self.catalog()
            if m.get("id", m.get("name", "")).removeprefix("models/") == self.model
        ]
        if not matches:
            raise ValueError("model not returned by discovery")
        model = matches[0]
        if self.backend == "openrouter":
            if "tools" not in model.get("supported_parameters", []):
                raise ValueError("model does not advertise native tools")
            if "image" not in model.get("architecture", {}).get("input_modalities", []):
                raise ValueError("model does not advertise image input")
            prices = model.get("pricing", {})
            if self.free_only and (not prices or any(float(v) != 0 for v in prices.values())):
                raise ValueError("free-only policy rejected nonzero or unknown pricing")
            if self.free_only:
                self.billable = False
        else:
            if "generateContent" not in model.get("supportedGenerationMethods", []):
                raise ValueError("Gemini model does not support generateContent")
            if self.free_only:
                # Eligibility is not account billing detection. Use a Free-tier Google
                # project: Google offers no per-request free-only billing switch.
                if self.model not in {
                    "gemini-2.5-flash",
                    "gemini-2.5-flash-lite",
                    "gemini-3.8-flash",
                    "gemini-3.1-flash-lite",
                }:
                    raise ValueError("configured Gemini model is not approved for free-tier mode")
                self.billable = False

    def tool(
        self,
        name: str,
        schema: dict,
        instructions: str,
        context: dict,
        images: list[Path],
        max_tokens: int,
    ) -> tuple[dict, dict]:
        if self.backend in ("openrouter", "openai"):
            return super().tool(name, schema, instructions, context, images, max_tokens)
        if self.backend == "anthropic":
            content: list[dict] = [{"type": "text", "text": json.dumps(context)}]
            for path in images:
                encoded = image_input(path)["image_url"]["url"].split(",", 1)[1]
                content.append(
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/jpeg", "data": encoded},
                    }
                )
            response = self.request(
                "/messages",
                {
                    "model": self.model,
                    "max_tokens": max_tokens,
                    "system": instructions + "\nPayload schema:\n" + json.dumps(schema),
                    "messages": [{"role": "user", "content": content}],
                    "tools": [
                        {
                            "name": name,
                            "description": "Submit validated JSON payload",
                            "input_schema": {
                                "type": "object",
                                "properties": {"payload": {"type": "string"}},
                                "required": ["payload"],
                            },
                        }
                    ],
                    "tool_choice": {"type": "tool", "name": name},
                },
            )
            calls = [c for c in response.get("content", []) if c.get("type") == "tool_use"]
            if len(calls) != 1 or calls[0]["name"] != name:
                raise ValueError("expected one native tool call")
            from voxel_forge.agent.normalize import parse_json_payload

            return parse_json_payload(calls[0]["input"]), response.get("usage", {})
        from voxel_forge.agent.gemini_stream import stream_tool

        return stream_tool(
            self.config.api_key.get_secret_value(),
            self.model,
            self.timeout,
            name,
            schema,
            instructions,
            context,
            images,
            max_tokens,
            self.reasoning,
        )
