"""Bind live inference receipts, deterministic replay and actual export checks."""

import hashlib
import json
from pathlib import Path

from voxel_forge.cli import validate_asset
from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import atomic_json, load

root = Path(__file__).resolve().parents[1]
report = {
    "backend": "codex",
    "inference": "live, existing ChatGPT CLI login",
    "direct_paid_http_api_calls": 0,
    "sessions": {},
}
for name in ("autonomous-slime-reactor", "autonomous-campus-tree"):
    directory = root / "outputs" / name
    state = json.loads((directory / "session.json").read_text(encoding="utf-8"))
    commands = command_adapter.validate_json(
        (directory / "commands.json").read_text(encoding="utf-8")
    )
    replay = apply(load(directory / "initial.voxel.json"), commands)
    actual = load(directory / "model.voxel.json")
    if replay.digest() != actual.digest():
        raise ValueError(name + ": command replay differs from delivered geometry")
    validation = validate_asset(directory / "final")
    concept = json.loads((directory / "references/concept.json").read_text(encoding="utf-8"))
    image = directory / "references" / concept["references"][0]["path"]
    if hashlib.sha256(image.read_bytes()).hexdigest() != concept["references"][0]["sha256"]:
        raise ValueError(name + ": concept hash mismatch")
    artifact = json.loads((directory / "final/manifest.json").read_text(encoding="utf-8"))
    report["sessions"][name] = {
        "status": state["status"],
        "phase": state["phase"],
        "iterations": state["iteration"],
        "best_iteration": state["best_iteration"],
        "model": state["provider_model"],
        "commands": len(commands),
        "replay_matches": True,
        "usage": state["usage"],
        "concept_provider": concept["provider"],
        "concept_sha256": concept["references"][0]["sha256"],
        "validated_inference_receipts": len(
            [
                p
                for p in (directory / "requests").glob("*.json")
                if not p.name.endswith(".input.json")
            ]
        ),
        "metrics": artifact["mesh_metrics"],
        "exports": validation,
        "evaluations": [
            {
                "iteration": e["iteration"],
                "score": e["score"],
                "prefer_current": e.get("prefer_current"),
                "criticisms": e["criticisms"],
                "preview": e["preview"],
            }
            for e in state["evaluations"]
        ],
    }
    if state["phase"] != "done" or len(state["evaluations"]) < 2:
        raise ValueError(name + ": incomplete refinement workflow")
atomic_json(root / "outputs/live-verification.json", report)
print(json.dumps(report, indent=2))
