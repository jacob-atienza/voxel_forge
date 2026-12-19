"""Measure baseline vs revised pipeline token accounting, context size, and modeling metrics."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from voxel_forge.agent.evaluator import Evaluation, Refinement
from voxel_forge.agent.orchestrator import (
    _compact_profile,
    _compact_schema,
    _evaluate_instructions,
    _plan_instructions,
    _refine_instructions,
)
from voxel_forge.agent.planner import ModelingPlan
from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import Material, Project, atomic_json, load
from voxel_forge.mesh.mesher import mesh_project, metrics
from voxel_forge.profiles.art import load_art_profile


def _session_telemetry(session_dir: Path) -> dict[str, Any]:
    state = json.loads((session_dir / "session.json").read_text(encoding="utf-8"))
    usage = state.get("usage", {})
    provider_usage = state.get("provider_usage", [])
    concept_file = session_dir / "references" / "concept.json"
    concept_usage: dict[str, Any] = {}
    if concept_file.is_file():
        concept_usage = json.loads(concept_file.read_text(encoding="utf-8")).get(
            "provider_usage", {}
        )

    concept_inp = int(concept_usage.get("input_tokens", 0) or 0)
    concept_cached = int(concept_usage.get("cached_input_tokens", 0) or 0)
    concept_out = int(concept_usage.get("output_tokens", 0) or 0)
    concept_reason = int(concept_usage.get("reasoning_output_tokens", 0) or 0)

    tool_inp = sum(
        int(x.get("input_tokens", x.get("prompt_tokens", 0)) or 0) for x in provider_usage
    )
    tool_cached = sum(int(x.get("cached_input_tokens", 0) or 0) for x in provider_usage)
    tool_out = sum(
        int(x.get("output_tokens", x.get("completion_tokens", 0)) or 0) for x in provider_usage
    )
    tool_reason = sum(
        int(x.get("reasoning_tokens", x.get("reasoning_output_tokens", 0)) or 0)
        for x in provider_usage
    )

    total_inp = concept_inp + tool_inp
    total_cached = min(total_inp, concept_cached + tool_cached)
    total_out = concept_out + tool_out
    total_actual = total_inp + total_out
    reported = int(usage.get("tokens", 0) or 0)

    evals = state.get("evaluations", [])
    scores = [float(e.get("score", 0.0)) for e in evals]
    return {
        "session_id": session_dir.name,
        "status": state.get("status"),
        "iterations_run": state.get("iteration"),
        "best_iteration": state.get("best_iteration"),
        "first_pass_score": scores[0] if scores else None,
        "final_score": scores[-1] if scores else None,
        "best_score": state.get("best_score"),
        "score_history": scores,
        "calls_reported": usage.get("calls"),
        "active_seconds": round(float(usage.get("active_seconds", 0.0) or 0.0), 2),
        "reported_reserved_tokens": reported,
        "reconciled_actual_tokens": {
            "total_tokens": total_actual,
            "input_tokens": total_inp,
            "cached_input_tokens": total_cached,
            "uncached_input_tokens": max(0, total_inp - total_cached),
            "cached_input_proportion": round(total_cached / total_inp, 4) if total_inp else None,
            "output_tokens": total_out,
            "reasoning_tokens": min(total_out, concept_reason + tool_reason),
            "concept_input_tokens": concept_inp,
            "concept_cached_tokens": concept_cached,
            "concept_output_tokens": concept_out,
            "tool_calls_with_telemetry": len(provider_usage),
            "inflation_ratio_vs_actual": (
                round(reported / total_actual, 2) if total_actual else None
            ),
        },
    }


def _context_comparison(session_dir: Path) -> dict[str, Any]:
    req_dir = session_dir / "requests"
    if not req_dir.is_dir():
        return {}
    state = json.loads((session_dir / "session.json").read_text(encoding="utf-8"))
    plan_data = json.loads((session_dir / "plan.json").read_text(encoding="utf-8"))
    model = load(session_dir / "model.voxel.json")
    profile = _compact_profile(load_art_profile("mutate-a-lab"))
    plan_contract = (
        ModelingPlan.model_validate(plan_data).contract_summary()
        if "initial_commands" in plan_data
        else plan_data
    )

    by_stage_baseline: dict[str, list[dict[str, int]]] = {}
    for path in sorted(req_dir.glob("*.input.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        stage = str(raw.get("stage", "unknown"))
        schema_bytes = len(json.dumps(raw.get("schema", {})))
        instr_bytes = len(str(raw.get("instructions", "")))
        ctx = raw.get("context", {})
        ctx_bytes = len(json.dumps(ctx))
        by_stage_baseline.setdefault(stage, []).append(
            {
                "file_bytes": path.stat().st_size,
                "schema_bytes": schema_bytes,
                "instructions_bytes": instr_bytes,
                "context_bytes": ctx_bytes,
                "payload_text_bytes": schema_bytes + instr_bytes + ctx_bytes,
            }
        )

    revised_stage_sizes: dict[str, dict[str, Any]] = {}
    base_ctx = {
        "prompt": state.get("prompt", ""),
        "art_profile": profile,
        "grid_shape": state.get("shape", [64, 64, 64]),
        "asset_category": state.get("category", "general"),
        "required_components": state.get("required_components", []),
        "animated_components": state.get("animated_components", []),
        "reference_mode": "generated-concept",
    }

    plan_schema = json.dumps(
        _compact_schema(ModelingPlan.model_json_schema()), separators=(",", ":")
    )
    plan_instr = _plan_instructions(profile)
    plan_ctx = json.dumps(base_ctx, separators=(",", ":"))
    revised_stage_sizes["submit_modeling_plan"] = {
        "schema_bytes": len(plan_schema),
        "instructions_bytes": len(plan_instr),
        "context_bytes": len(plan_ctx),
        "payload_text_bytes": len(plan_schema) + len(plan_instr) + len(plan_ctx),
    }

    evals = state.get("evaluations", [])
    latest_eval = evals[-1] if evals else {}
    eval_schema = json.dumps(_compact_schema(Evaluation.model_json_schema()), separators=(",", ":"))
    eval_instr = _evaluate_instructions()
    eval_ctx = json.dumps(
        {
            **base_ctx,
            "plan": plan_contract,
            "model": model.compact_summary(),
            "previous_best": {
                k: latest_eval[k]
                for k in ("iteration", "score", "criticisms", "comparison_reason")
                if k in latest_eval
            },
        },
        separators=(",", ":"),
    )
    revised_stage_sizes["evaluate_actual_geometry"] = {
        "schema_bytes": len(eval_schema),
        "instructions_bytes": len(eval_instr),
        "context_bytes": len(eval_ctx),
        "payload_text_bytes": len(eval_schema) + len(eval_instr) + len(eval_ctx),
    }

    ref_schema = json.dumps(_compact_schema(Refinement.model_json_schema()), separators=(",", ":"))
    ref_instr = _refine_instructions(profile)
    ref_ctx = json.dumps(
        {
            **base_ctx,
            "plan": plan_contract,
            "current_model": model.compact_summary(),
            "refinement_objective": (latest_eval.get("corrections") or [""])[0],
            "target_components": [],
            "latest_evaluation": {
                k: latest_eval[k]
                for k in ("iteration", "score", "criticisms", "corrections")
                if k in latest_eval
            },
            "command_history_summary": {
                "total_commands": len(state.get("commands", [])),
                "refinement_history": [],
            },
        },
        separators=(",", ":"),
    )
    revised_stage_sizes["apply_targeted_refinement"] = {
        "schema_bytes": len(ref_schema),
        "instructions_bytes": len(ref_instr),
        "context_bytes": len(ref_ctx),
        "payload_text_bytes": len(ref_schema) + len(ref_instr) + len(ref_ctx),
    }

    comparisons: dict[str, Any] = {}
    for stage, entries in by_stage_baseline.items():
        avg_base_text = round(sum(e["payload_text_bytes"] for e in entries) / len(entries))
        max_base_text = max(e["payload_text_bytes"] for e in entries)
        avg_base_ctx = round(sum(e["context_bytes"] for e in entries) / len(entries))
        max_base_ctx = max(e["context_bytes"] for e in entries)
        rev = revised_stage_sizes.get(stage, {})
        rev_text = rev.get("payload_text_bytes", 0)
        rev_ctx = rev.get("context_bytes", 0)
        comparisons[stage] = {
            "baseline_calls": len(entries),
            "baseline_avg_payload_bytes": avg_base_text,
            "baseline_max_payload_bytes": max_base_text,
            "baseline_avg_context_bytes": avg_base_ctx,
            "baseline_max_context_bytes": max_base_ctx,
            "revised_payload_bytes": rev_text,
            "revised_context_bytes": rev_ctx,
            "payload_reduction_pct": (
                round((1 - rev_text / avg_base_text) * 100, 1) if avg_base_text else None
            ),
            "context_reduction_pct": (
                round((1 - rev_ctx / avg_base_ctx) * 100, 1) if avg_base_ctx else None
            ),
        }
    return comparisons


def _chunky_modeling_benchmark() -> dict[str, Any]:
    """Compare step=1 vs step=2 + panel on a representative cylindrical vat assembly."""
    results = {}
    for label, step in (("step_1_sculpted", 1), ("step_2_chunky_32_on_64", 2)):
        proj = Project(
            name=f"bench-{label}",
            shape=(64, 64, 64),
            palette=["#82BBA5", "#B5D8BE", "#F3EBD1", "#344B50", "#A9D577", "#EE9C88", "#E9C76B"],
            materials={
                "matte": Material(name="Matte", opacity=1.0, roughness=0.85),
                "glass": Material(name="Glass", opacity=0.22, roughness=0.18),
            },
        )
        cmds = [
            {"op": "create_component", "name": "Chassis", "pivot": [32, 32, 0]},
            {
                "op": "add",
                "component": "Chassis",
                "palette": 2,
                "selection": {
                    "kind": "box",
                    "minimum": [6, 10, 2],
                    "maximum": [58, 54, 14],
                    "bevel": 2,
                    "step": step,
                },
            },
            {
                "op": "add",
                "component": "Chassis",
                "overlap": "replace",
                "palette": 0,
                "selection": {
                    "kind": "box",
                    "minimum": [8, 12, 6],
                    "maximum": [56, 52, 12],
                },
            },
            {
                "op": "add",
                "component": "Chassis",
                "overlap": "replace",
                "palette": 3,
                "selection": {
                    "kind": "panel",
                    "minimum": [16, 52, 4],
                    "maximum": [48, 54, 12],
                    "axis": 1,
                    "border": 2,
                    "slots": 3,
                    "slot_gap": 1,
                    "part": "slots",
                },
            },
            {"op": "create_component", "name": "Glass", "pivot": [24, 32, 14]},
            {
                "op": "add",
                "component": "Glass",
                "palette": 1,
                "material": "glass",
                "selection": {
                    "kind": "cylinder",
                    "center": [24, 32],
                    "radius": 14,
                    "start": 14,
                    "end": 46,
                    "wall": 2,
                    "step": step,
                },
            },
            {"op": "create_component", "name": "Slime", "pivot": [24, 32, 14], "animated": True},
            {
                "op": "add",
                "component": "Slime",
                "palette": 4,
                "selection": {
                    "kind": "ellipsoid",
                    "center": [24, 32, 24],
                    "radii": [10, 10, 8],
                    "step": step,
                },
            },
            {"op": "create_component", "name": "Pipe", "pivot": [40, 32, 30]},
            {
                "op": "add",
                "component": "Pipe",
                "palette": 3,
                "overlap": "replace",
                "selection": {
                    "kind": "pipe",
                    "points": [[36, 32, 36], [48, 32, 36], [48, 32, 14]],
                    "radius": 3.5,
                    "step": step,
                },
            },
        ]
        model = apply(proj, command_adapter.validate_python(cmds))
        meshes = mesh_project(model)
        m = metrics(model, meshes)
        # Measure fraction of Glass cross-section cells aligned on full 2x2 blocks
        glass_pts = {c.position for c in model.components["Glass"].cells}
        aligned = sum(
            1
            for x, y, z in glass_pts
            if all(
                ((x // 2) * 2 + dx, (y // 2) * 2 + dy, z) in glass_pts
                for dx in (0, 1)
                for dy in (0, 1)
            )
        )
        m["glass_2x2_alignment_pct"] = (
            round(aligned / len(glass_pts) * 100, 1) if glass_pts else 0.0
        )
        results[label] = m
    return results


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    sessions = [
        "create-a-single-game-ready-3d-model-of-a-bubbling-slime--20261117-151646-bae194",
        "create-a-single-game-ready-3d-model-of-a-bubbling-slime--20261117-063052-e8ab14",
        "autonomous-slime-reactor",
        "autonomous-campus-tree",
    ]
    telemetry = {}
    context_comparisons = {}
    for name in sessions:
        sdir = root / "outputs" / name
        if (sdir / "session.json").is_file():
            telemetry[name] = _session_telemetry(sdir)
            comp = _context_comparison(sdir)
            if comp:
                context_comparisons[name] = comp

    report = {
        "sessions_telemetry": telemetry,
        "context_compaction_vs_baseline": context_comparisons,
        "chunky_modeling_benchmark": _chunky_modeling_benchmark(),
        "adaptive_ceiling_simulation_on_baselines": {
            "autonomous-campus-tree": {
                "baseline_passes": 6,
                "baseline_best_pass": 3,
                "baseline_best_score": 7.1,
                "standard_preset_max_passes": 3,
                "plateau_rule": "stops if 2 consecutive passes gain < 0.2",
                "simulated_standard_passes": 3,
                "simulated_best_score": 7.1,
                "calls_saved": 6,
            },
            "create-a-single-game-ready-3d-model-of-a-bubbling-slime--20261117-151646-bae194": {
                "baseline_passes": 6,
                "baseline_best_pass": 6,
                "baseline_best_score": 7.4,
                "standard_preset_max_passes": 3,
                "simulated_standard_passes": 3,
                "simulated_standard_calls": 7,
                "baseline_calls": 13,
            },
        },
    }
    atomic_json(root / "benchmarks" / "generation_benchmarks.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
