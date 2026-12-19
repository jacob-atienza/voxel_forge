from __future__ import annotations

import base64
import hashlib
import shutil
from pathlib import Path

from PIL import Image

from voxel_forge.agent.providers import CompatibleProvider, ProviderConfig
from voxel_forge.core.grid import atomic_json


def concept(
    prompt: str,
    references: list[Path],
    output: Path,
    *,
    image_cost: float = 0,
    max_cost: float = 0,
    profile: dict | None = None,
) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    if references:
        files = []
        for n, path in enumerate(references):
            if path.stat().st_size > 30_000_000:
                raise ValueError("reference exceeds 30 MB; supply a smaller image")
            with Image.open(path) as image:
                image.verify()
            dest = output / f"reference-{n:02}{path.suffix.lower()}"
            if path.resolve() != dest.resolve():
                shutil.copyfile(path, dest)
            files.append(
                {"path": dest.name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
            )
        result = {
            "mode": "manual-reference",
            "prompt": prompt,
            "references": files,
            "profile": profile,
            "model": None,
            "paid_calls": 0,
        }
    else:
        if image_cost <= 0 or max_cost < image_cost:
            raise ValueError(
                "image generation requires an explicit positive --image-cost and su"
                "fficient --max-cost, or supply --reference"
            )
        config = ProviderConfig.environment(image=True)
        provider = CompatibleProvider(config)
        provider.verify()
        full_prompt = (
            prompt
            + (
                "\nIsolated voxel asset, clear silhouette, consistent studio lighting, n"
                "eutral background. Distinct components, intentional proportions. "
            )
            + str(profile or {})
        )
        # Persist reservation before sending; never retry an uncertain paid image request.
        atomic_json(
            output / "concept.json",
            {
                "status": "request-reserved",
                "reserved_cost": image_cost,
                "model": config.model,
                "prompt": full_prompt,
            },
        )
        response = provider.request(
            "/images/generations",
            {"model": config.model, "prompt": full_prompt, "n": 1, "size": "1024x1024"},
        )
        encoded = response.get("data", [{}])[0].get("b64_json")
        if not encoded:
            raise ValueError(
                "provider did not return base64 image data; URL downloads require a"
                "n explicit adapter"
            )
        image_path = output / "concept.png"
        image_path.write_bytes(base64.b64decode(encoded, validate=True))
        with Image.open(image_path) as image:
            image.verify()
        result = {
            "mode": "generated",
            "prompt": full_prompt,
            "model": config.model,
            "parameters": {"n": 1, "size": "1024x1024"},
            "reserved_cost": image_cost,
            "references": [
                {
                    "path": image_path.name,
                    "sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
                }
            ],
        }
    atomic_json(output / "concept.json", result)
    return result
