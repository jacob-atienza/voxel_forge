"""Render benchmark FBX geometry in the engine's identical studio/camera setup."""

import json
import subprocess
from pathlib import Path

from voxel_forge.config import blender_path
from voxel_forge.render.renderer import run_blender
from voxel_forge.render.settings import RenderSettings

root = Path(__file__).resolve().parents[1]
source = root / "benchmarks/slime_reactor/references/slime_reactor.fbx"
output = root / "benchmarks/slime_reactor/previews/matched"
output.mkdir(parents=True, exist_ok=True)
payload = output / "fbx-payload.json"
subprocess.run(
    [
        str(blender_path()),
        "-b",
        "-t",
        "4",
        "--python-exit-code",
        "1",
        "--python",
        str(root / "scripts/benchmark_payload.py"),
        "--",
        str(source),
        str(payload),
    ],
    check=True,
)
job = json.loads(payload.read_text(encoding="utf-8"))
job["render_settings"] = RenderSettings().model_dump(mode="json")
run_blender(job, output)
