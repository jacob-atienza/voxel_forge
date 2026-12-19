"""Resumable bounded plan/build/render/evaluate/refine state machine for low-poly Unity assets."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from voxel_forge.agent.budgets import Limits, Usage
from voxel_forge.agent.codex_provider import verify_images
from voxel_forge.agent.evaluator import (
    EngineeringValidation,
    Evaluation,
    check_acceptance,
    compute_weighted_score,
)
from voxel_forge.agent.orchestrator import _compact_profile, _reference_status
from voxel_forge.agent.providers import Provider, image_input
from voxel_forge.agent.settings import preset_config
from voxel_forge.core.grid import atomic_json
from voxel_forge.events import event
from voxel_forge.lowpoly.commands import (
    apply_lowpoly,
    filter_existing_creates,
    lowpoly_command_adapter,
)
from voxel_forge.lowpoly.model import (
    LowPolyProject,
    LowPolyWorkspace,
    load_lowpoly,
    save_lowpoly,
)
from voxel_forge.lowpoly.planner import LowPolyPlan, LowPolyRefinement
from voxel_forge.lowpoly.renderer import lowpoly_manifest, process_lowpoly


def _lowpoly_plan_instructions(profile: dict) -> str:
    return (
        "Design a complete, game-ready LOW-POLY HARD-SURFACE 3D asset for Unity. "
        "Do NOT build voxel blocks; compose crisp beveled hard-surface primitives, "
        "tapered cylinders, wedges, extruded profiles, swept pipes, and boolean cutouts.\n"
        "COORDINATE SYSTEM: Right-handed X-right, Y-back, Z-up, front faces -Y, units in METERS "
        "(1.0 = 1 meter). Rest the base cleanly near Z=0 with typical prop dimensions around "
        "0.6–2.0 meters.\n"
        "MATERIALS: Define 4–7 cohesive PBR materials (e.g. body, trim, metal, accent, glass, "
        "emissive) with hex colors (#RRGGBB), roughness (0..1), metallic (0..1), opacity, and "
        "optional emission.\n"
        "PRIMITIVE KINDS for add_part.part (include ONLY fields for that kind; omit nulls):\n"
        "  - box: size=[w,d,h], bevel_width (0.01..0.04m for crisp edge highlights)\n"
        "  - wedge: size=[w,d,h] (angled armor ramp / chamfered housing)\n"
        "  - cylinder: radius_bottom, radius_top (tapered frustum), height, segments (8..16)\n"
        "  - cone: radius, height, segments (8..16)\n"
        "  - sphere: radius, segments (10..14), rings (6..8)\n"
        "  - capsule: radius, height, segments (10..14)\n"
        "  - torus: major_radius, minor_radius, major_segments (12..16), minor_segments (6..8)\n"
        "  - extrude_polygon: points=[[x,y],...] (min 3), depth\n"
        "  - pipe: path=[[x,y,z],...] (min 2), radius, segments (6..10)\n"
        "BUDGET & CONCISENESS:\n"
        "  - Target 18–38 concise initial_commands (never spam 60+ tiny parts).\n"
        "  - Use mirror_x=true for left/right symmetry and repeat_part for bolts/ribs.\n"
        "  - Omit default/null optional fields (e.g., omit points/path/torus fields on a box).\n"
        "  - Keep prose fields (description, proportions, etc.) crisp: 1–2 sentences max.\n"
        "HARD-SURFACE CRAFT:\n"
        "  - Set operation='subtract' to cut recessed panels, vents, sockets, or frames.\n"
        "  - Layer primary silhouette -> secondary housings -> tertiary mechanical hardware.\n"
        "  - Anchor every part solidly into its parent mass (zero floating geometry).\n"
        "  - Finish front, side, rear, and top elevations; keep total triangles <= 8,000.\n"
        "  - Separate independently animatable Unity sub-parts into named components with pivots.\n"
        f"ART DIRECTION: {profile.get('style', 'Low-poly hard-surface 3D for Unity')}"
    )


def _lowpoly_evaluate_instructions() -> str:
    return (
        "Inspect the Blender-rendered views of this LOW-POLY HARD-SURFACE 3D Unity asset "
        "(front, rear, left, right, three-quarter) against the prompt, references (if any), "
        "and hard-surface art profile. Keep each prose field concise (1–2 sentences max). "
        "Score 0–10 on each criterion:\n"
        "- voxel_style_adherence: HARD-SURFACE LOW-POLY STYLE ADHERENCE (beveled silhouettes, "
        "crisp paneling, low-poly efficiency, zero blocky voxel artifacts or ugly clipping).\n"
        "- silhouette_and_proportions: primary silhouette, massing, readability at game scale.\n"
        "- artistic_craftsmanship: bevel highlights, panel breaks, recessed cutouts, mechanical "
        "connectors, zero floating parts.\n"
        "- concept_fidelity: alignment with prompt/reference subject and key features.\n"
        "- palette_and_materials: cohesive PBR color palette, metallic vs matte contrast.\n"
        "- multi_angle_completeness: finished rear, sides, top, underside, Unity pivot readiness.\n"
        "List the top 2–5 concrete component-level deficiencies with view_angle, severity, and "
        "surgical fixes. Only set stop_refining=true when genuinely ready for Unity."
    )


def _lowpoly_refine_instructions(profile: dict) -> str:
    return (
        "Apply 3–12 SURGICAL low-poly hard-surface commands to fix the listed deficiencies while "
        "preserving already-approved components. Omit unused/null optional fields on parts.\n"
        "Available commands: create_component, delete_component, set_pivot, define_material, "
        "add_part (with replace_existing=true or mirror_x=true), update_part (modify position, "
        "rotation_deg, scale, size, radius, height, bevel_width, material, etc. by part_id), "
        "delete_part, repeat_part, attach.\n"
        "Focus strictly on target_components and active refinement_objective. Keep units in "
        "meters, Z-up, front -Y, zero floating parts, and stay within the Unity triangle budget.\n"
        f"ART DIRECTION: {profile.get('style', 'Low-poly hard-surface 3D for Unity')}"
    )


class LowPolySession:
    """Bounded iterative session state machine for low-poly hard-surface 3D assets."""

    def __init__(self, directory: Path, provider: Provider):
        self.directory = directory
        self.provider = provider
        self.state_path = directory / "session.json"
        self.model_path = directory / "model.lowpoly.json"
        self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.limits = Limits.model_validate(self.state["limits"])
        self.usage = Usage.model_validate(self.state["usage"])
        self.session_started = time.monotonic()

    def persist(self) -> None:
        self.state["usage"] = self.usage.model_dump()
        self.state["limits"] = self.limits.model_dump()
        atomic_json(self.state_path, self.state)

    def elapsed(self) -> float:
        return self.usage.active_seconds + (time.monotonic() - self.session_started)

    def guard(self) -> None:
        self.usage.total_elapsed_seconds = time.time() - self.usage.started
        if self.elapsed() >= self.limits.seconds:
            raise ValueError("session time budget reached")

    def _preset_settings(self) -> dict[str, Any]:
        return preset_config(self.state.get("preset", "standard"))

    def estimate_tokens(self, text: str, images: list[Path]) -> int:
        image_tokens = 0
        for p in images:
            try:
                image_tokens += len(image_input(p)["image_url"]["url"]) // 16
            except OSError:
                image_tokens += 2000
        return len(text) // 4 + image_tokens

    def ask(
        self,
        name: str,
        schema: dict,
        instructions: str,
        context: dict,
        images: list[Path],
    ) -> dict:
        self.guard()
        if images:
            verify_images(images)
        schema_json = json.dumps(schema, separators=(",", ":"))
        context_json = json.dumps(context, separators=(",", ":"))
        estimate = self.estimate_tokens(instructions + schema_json + context_json, images)
        billable = getattr(self.provider, "billable", True)
        self.usage.reserve(self.limits, estimate, billable=billable)
        reserve_count = estimate + self.limits.completion_tokens
        self.persist()
        remaining = max(15.0, self.limits.seconds - self.elapsed())
        original_timeout = getattr(self.provider, "timeout", remaining)
        self.provider.timeout = min(original_timeout, remaining)
        call_started = time.monotonic()
        try:
            payload, usage = self.provider.tool(
                name, schema, instructions, context, images, self.limits.completion_tokens
            )
        finally:
            self.provider.timeout = original_timeout
        call_seconds = round(time.monotonic() - call_started, 3)
        self.usage.active_seconds += call_seconds
        tool_count = len(payload.get("initial_commands", payload.get("commands", [])))
        self.usage.record_actual(
            usage,
            reserved_count=reserve_count,
            tool_calls_used=tool_count,
            stage=name,
            limits=self.limits,
            billable=billable,
        )
        from voxel_forge.billing.accounting import normalize_usage

        normalized = normalize_usage(usage, self.provider.backend)
        self.state.setdefault("inference_receipts", []).append(
            {
                "schema_version": 1,
                "stage": name,
                "provider": self.provider.backend,
                "model": self.provider.model,
                "duration_seconds": call_seconds,
                "usage": normalized,
                "api_charge_status": "subscription-not-api"
                if self.provider.backend in ("codex", "antigravity")
                else "estimate-or-unavailable",
            }
        )
        self.state.setdefault("provider_usage", []).append({"stage": name, **usage})
        self.state["credits"] = {
            "policy_version": "preview-call-v1",
            "payments_enabled": False,
            "estimated": self.limits.calls,
            "consumed": self.usage.calls,
            "unit": "one inference request",
            "usage_source": "request-count",
        }
        self.persist()
        return payload

    def geometry_phase(self, model: LowPolyProject, folder: Path, *, final: bool = False) -> dict:
        pvals = self._preset_settings()
        resolution = int(pvals["final_resolution"] if final else pvals["render_resolution"])
        samples = int(pvals["final_samples"] if final else pvals["render_samples"])
        formats = ["fbx", "obj", "glb"] if final else []
        export_prof = self.state.get("export_profile", "unity")
        started = time.monotonic()
        report = process_lowpoly(
            model,
            folder,
            render=True,
            formats=formats,
            resolution=resolution,
            samples=samples,
            profile=export_prof,
            timeout_seconds=max(60.0, self.limits.seconds - self.elapsed()),
        )
        elapsed = time.monotonic() - started
        if final:
            self.usage.export_seconds += elapsed
        else:
            self.usage.render_seconds += elapsed
        return report

    def validate_engineering(
        self, model: LowPolyProject, report: dict | None = None
    ) -> EngineeringValidation:
        errors: list[str] = []
        nonempty = model.additive_parts() > 0
        if not nonempty:
            errors.append("low-poly model has no additive parts")
        required = set(self.state.get("required_components", []))
        missing = sorted(required - set(model.components))
        if missing:
            errors.append(f"missing required components: {missing}")
        animated = set(self.state.get("animated_components", []))
        bad_anim = sorted(
            name
            for name in animated
            if name not in model.components or not model.components[name].parts
        )
        if bad_anim:
            errors.append(f"invalid animated components: {bad_anim}")
        geom = (report or {}).get("geometry", {})
        tris = int(geom.get("triangles", model.estimated_triangles()))
        mesh_objs = int(len(geom.get("objects", [])) or len(model.components))
        if tris > model.triangle_budget * 2:
            errors.append(f"triangle count {tris} exceeds hard ceiling {model.triangle_budget * 2}")
        return EngineeringValidation(
            passed=not errors,
            geometry_nonempty=nonempty,
            valid_materials=True,
            required_components_present=not missing,
            animated_components_valid=not bad_anim,
            palette_compliant=True,
            mesh_valid=not errors,
            occupied_voxels=0,
            triangles=tris,
            mesh_objects=mesh_objs,
            errors=errors,
        )

    def _verified_references(self) -> list[Path]:
        state = self.state
        ref_mode = state.get(
            "reference_mode", "generated-concept" if state.get("references") else "text-only"
        )
        rel_refs = list(state.get("references", []))
        status = _reference_status(self.directory, rel_refs, ref_mode)
        state["reference_status"] = status
        if ref_mode != "text-only" and not status["verified"]:
            raise ValueError(
                f"reference mode '{ref_mode}' requires verified readable reference image(s)"
            )
        return [self.directory / p for p in rel_refs]

    def is_cancel_requested(self) -> bool:
        return bool(
            self.state.get("cancel_requested") or (self.directory / ".cancel-requested").is_file()
        )

    def recover_valid_delivery(self, error: Exception) -> dict | None:
        if self.state.get("best_iteration") is None or not self.model_path.is_file():
            return None
        ws = LowPolyWorkspace(self.model_path)
        try:
            ws.restore("best")
        except ValueError:
            pass
        model = load_lowpoly(self.model_path)
        folder = self.directory / "final"
        try:
            report = self.geometry_phase(model, folder, final=True)
            doc = lowpoly_manifest(model, report, folder, self.state.get("export_profile", "unity"))
            doc["generation_settings"]["agent"] = {
                "provider": self.state.get("backend", "api"),
                "model": self.state.get("provider_model"),
                "generation_mode": "low_poly",
                "preset": self.state.get("preset", "standard"),
                "iterations": self.state["iteration"],
                "best_iteration": self.state["best_iteration"],
            }
            atomic_json(folder / "manifest.json", doc)
            ws.snapshot("final")
        except (ValueError, OSError) as export_error:
            self.state["export_error"] = str(export_error)
        self.state["recovered_from_failure"] = True
        self.state["last_error"] = str(error)[:1000]
        self.state["status"] = "partial-success"
        self.state["review_status"] = "needs-review"
        self.state["phase"] = "done"
        self.persist()
        return self._result_payload()

    def _result_payload(self) -> dict:
        state = self.state
        result = {
            k: state.get(k)
            for k in (
                "status",
                "review_status",
                "termination_reason",
                "iteration",
                "first_pass_score",
                "current_score",
                "best_iteration",
                "best_score",
                "usage",
            )
        }
        result.update(
            {
                "generation_mode": "low_poly",
                "session": str(self.directory.resolve()),
                "model": str(self.model_path.resolve()),
                "delivery": str((self.directory / "final").resolve()),
                "provider": state.get("backend", "api"),
            }
        )
        return result

    def run(self) -> dict:
        for attempt in range(4):
            try:
                return self._execute()
            except (ValueError, OSError, KeyError, TimeoutError) as error:
                phase = self.state.get("failed_phase")
                message = str(error).lower()
                non_retryable = any(
                    word in message
                    for word in (
                        "budget",
                        "refused",
                        "connection",
                        "timeout",
                        "time budget",
                        "missing image",
                        "unreadable image",
                    )
                ) or message.startswith(
                    (
                        "provider http",
                        "codex request failed",
                        "antigravity request failed",
                        "gemini overloaded",
                        "gemini timeout",
                        "gemini error",
                    )
                )
                if (
                    attempt == 3
                    or non_retryable
                    or phase not in ("build", "apply", "plan", "refine", "evaluate")
                ):
                    if phase in ("apply", "refine", "evaluate", "render"):
                        recovered = self.recover_valid_delivery(error)
                        if recovered is not None:
                            return recovered
                    raise
                self.state["repair_attempts"] = self.state.get("repair_attempts", 0) + 1
                event("repairing_invalid_model_call", phase=phase, attempt=attempt + 1)
                self.persist()
        raise ValueError("repair attempts exhausted")

    def _execute(self) -> dict:
        state = self.state
        state["status"] = "running"
        state.pop("cancel_requested", None)
        (self.directory / ".cancel-requested").unlink(missing_ok=True)
        self.persist()
        try:
            while state["phase"] != "done":
                if self.is_cancel_requested():
                    if state.get("best_iteration") is not None and self.model_path.is_file():
                        LowPolyWorkspace(self.model_path).restore("best")
                    state["status"] = "canceled"
                    state["termination_reason"] = "canceled_by_user"
                    state["review_status"] = "canceled"
                    self.persist()
                    return self._result_payload()

                self.guard()
                phase = state["phase"]
                phase_started = time.monotonic()
                event(
                    "session_phase",
                    phase=phase,
                    generation_mode="low_poly",
                    iteration=state["iteration"],
                    reserved_dollars=self.usage.dollars,
                )
                references = (
                    [] if phase in ("concept", "concept-uncertain") else self._verified_references()
                )
                compact_prof = _compact_profile(state["profile"])
                base_context: dict[str, Any] = {
                    "generation_mode": "low_poly",
                    "target_engine": state.get("export_profile", "unity"),
                    "prompt": state["prompt"],
                    "art_profile": compact_prof,
                    "asset_category": state.get("category", "general"),
                    "required_components": state.get("required_components", []),
                    "animated_components": state.get("animated_components", []),
                    "reference_mode": state.get(
                        "reference_mode", "generated-concept" if references else "text-only"
                    ),
                }
                if state.get("last_error"):
                    base_context["last_error"] = state["last_error"]
                    base_context["repair_attempt"] = state.get("repair_attempts", 0)

                if phase == "concept":
                    cost = state["image_cost"]
                    billable = getattr(self.provider, "billable", True)
                    if billable and (cost <= 0 or self.usage.dollars + cost > self.limits.dollars):
                        raise ValueError("concept image exceeds configured cost budget")
                    if self.usage.calls >= self.limits.calls:
                        raise ValueError("provider call budget exhausted before concept generation")
                    self.usage.dollars += cost if billable else 0
                    self.usage.calls += 1
                    state["phase"] = "concept-uncertain"
                    self.persist()
                    concept_prompt = (
                        f"Low-poly hard-surface 3D Unity asset concept board (NOT voxel): "
                        f"{state['prompt']}"
                    )
                    with tempfile.TemporaryDirectory(prefix="voxel-forge-lp-concept-") as temp:
                        staged = Path(temp)
                        result = self.provider.generate_concept(
                            concept_prompt,
                            staged,
                            compact_prof,
                            image_cost=cost,
                            max_cost=cost,
                        )
                        shutil.copytree(staged, self.directory / "references", dirs_exist_ok=True)
                    concept_usage = result.get("provider_usage", {})
                    self.usage.record_actual(
                        concept_usage,
                        reserved_count=0,
                        stage="concept",
                        limits=self.limits,
                        billable=billable,
                    )
                    if concept_usage:
                        state.setdefault("provider_usage", []).append(
                            {"stage": "concept", **concept_usage}
                        )
                    state["references"] = ["references/" + p["path"] for p in result["references"]]
                    state["reference_mode"] = "generated-concept"
                    state["reference_status"] = _reference_status(
                        self.directory, state["references"], "generated-concept"
                    )
                    state["phase"] = "plan"

                elif phase == "concept-uncertain":
                    metadata = self.directory / "references" / "concept.json"
                    if metadata.is_file():
                        recovered = json.loads(metadata.read_text(encoding="utf-8"))
                        state["references"] = [
                            "references/" + p["path"] for p in recovered.get("references", [])
                        ]
                        state["reference_status"] = _reference_status(
                            self.directory, state["references"], "generated-concept"
                        )
                        state["phase"] = "plan"
                        self.persist()
                        continue
                    raise ValueError(
                        "concept outcome uncertain; resume with --reference to reconcile"
                    )

                elif phase == "plan":
                    raw_plan = self.ask(
                        "submit_lowpoly_plan",
                        LowPolyPlan.model_json_schema(),
                        _lowpoly_plan_instructions(compact_prof),
                        base_context,
                        references,
                    )
                    plan = LowPolyPlan.model_validate(raw_plan)
                    atomic_json(self.directory / "plan.json", plan.model_dump(mode="json"))
                    state["phase"] = "build"

                elif phase == "build":
                    plan = LowPolyPlan.model_validate_json(
                        (self.directory / "plan.json").read_text(encoding="utf-8")
                    )
                    initial = LowPolyProject(
                        name=plan.name,
                        description=plan.description,
                        palette=plan.palette,
                        materials=plan.materials,
                        references=list(state["references"]),
                    )
                    attach_cmds = lowpoly_command_adapter.validate_python(
                        [
                            {
                                "op": "attach",
                                "name": aname,
                                "attachment": att.model_dump(mode="json"),
                            }
                            for aname, att in plan.attachments.items()
                        ]
                    )
                    commands = (
                        filter_existing_creates(initial, list(plan.initial_commands)) + attach_cmds
                    )
                    model = apply_lowpoly(initial, commands)
                    if model.additive_parts() == 0:
                        raise ValueError("low-poly plan produced empty geometry")
                    save_lowpoly(initial, self.directory / "initial.lowpoly.json")
                    save_lowpoly(initial, self.model_path)
                    model = LowPolyWorkspace(self.model_path).apply(commands)
                    save_lowpoly(model, self.model_path)
                    state["commands"] = [c.model_dump(mode="json") for c in commands]
                    atomic_json(self.directory / "commands.json", state["commands"])
                    state["command_count"] = len(commands)
                    state["phase"] = "render"

                elif phase == "render":
                    iteration = state["iteration"]
                    folder = self.directory / f"iteration-{iteration:03}"
                    model = load_lowpoly(self.model_path)
                    LowPolyWorkspace(self.model_path).snapshot(f"iteration-{iteration:03}")
                    self.geometry_phase(model, folder, final=False)
                    state["preview"] = folder.name
                    state["phase"] = "evaluate"

                elif phase == "evaluate":
                    folder = self.directory / state["preview"]
                    model = load_lowpoly(self.model_path)
                    report_file = folder / "render-report.json"
                    render_report = (
                        json.loads(report_file.read_text(encoding="utf-8"))
                        if report_file.is_file()
                        else None
                    )
                    eng = self.validate_engineering(model, render_report)
                    view_names = ("front", "rear", "left", "right", "three-quarter")
                    images = references + [folder / (v + ".png") for v in view_names]
                    raw_plan = json.loads(
                        (self.directory / "plan.json").read_text(encoding="utf-8")
                    )
                    plan_contract = (
                        LowPolyPlan.model_validate(raw_plan).contract_summary()
                        if "initial_commands" in raw_plan
                        else raw_plan
                    )
                    eval_context: dict[str, Any] = {
                        **base_context,
                        "plan": plan_contract,
                        "model": model.compact_summary(),
                        "engineering_validation": eng.model_dump(mode="json"),
                        "image_roles": [state.get("reference_mode", "reference")] * len(references)
                        + ["current " + v for v in view_names],
                    }
                    if state.get("best_iteration") is not None:
                        best_folder = self.directory / f"iteration-{state['best_iteration']:03}"
                        images += [best_folder / "front.png", best_folder / "three-quarter.png"]
                        eval_context["image_roles"] += [
                            "previous best front",
                            "previous best three-quarter",
                        ]
                    evaluation = Evaluation.model_validate(
                        self.ask(
                            "evaluate_actual_geometry",
                            Evaluation.model_json_schema(),
                            _lowpoly_evaluate_instructions(),
                            eval_context,
                            images,
                        )
                    )
                    weighted = (
                        compute_weighted_score(
                            evaluation.criteria_scores,
                            state["profile"].get("evaluation_weights"),
                        )
                        if evaluation.criteria_scores is not None
                        else float(evaluation.score)
                    )
                    evaluation.weighted_score = weighted
                    evaluation.score = weighted
                    accepted, acceptance_reasons = check_acceptance(
                        evaluation, eng, state["profile"], score_override=weighted
                    )
                    entry = {
                        **evaluation.model_dump(mode="json"),
                        "engineering_validation": eng.model_dump(mode="json"),
                        "accepted": accepted,
                        "acceptance_gaps": acceptance_reasons,
                        "iteration": state["iteration"],
                        "preview": state["preview"],
                        "state_hash": model.digest(),
                    }
                    state["evaluations"].append(entry)
                    if state.get("first_pass_score") is None:
                        state["first_pass_score"] = weighted
                    state["current_score"] = weighted

                    prev_best_score = float(state.get("best_score", -1))
                    if state["iteration"] > 1 and prev_best_score >= 0:
                        if (weighted - prev_best_score) + 1e-9 < self.limits.min_improvement:
                            state["low_improvement_streak"] = (
                                state.get("low_improvement_streak", 0) + 1
                            )
                        else:
                            state["low_improvement_streak"] = 0
                    else:
                        state["low_improvement_streak"] = 0

                    better = (
                        evaluation.prefer_current
                        if evaluation.prefer_current is not None
                        else weighted > prev_best_score
                    )
                    if state.get("best_iteration") is None or (better and eng.passed):
                        LowPolyWorkspace(self.model_path).snapshot("best")
                        state["best_score"] = weighted
                        state["best_iteration"] = state["iteration"]
                        state["best_commands"] = list(state.get("commands", []))
                    else:
                        LowPolyWorkspace(self.model_path).restore("best")
                        state["preview"] = f"iteration-{state['best_iteration']:03}"
                        state["commands"] = list(state.get("best_commands", []))
                        atomic_json(self.directory / "commands.json", state["commands"])

                    state.setdefault("score_history", []).append(
                        {
                            "iteration": state["iteration"],
                            "score": weighted,
                            "best_score": state["best_score"],
                            "accepted": accepted,
                        }
                    )
                    objective = evaluation.refinement_objective
                    if not objective and evaluation.deficiencies:
                        objective = evaluation.deficiencies[0].problem
                    elif not objective and evaluation.corrections:
                        objective = evaluation.corrections[0]
                    state["active_refinement_objective"] = objective

                    actionable = [
                        d
                        for d in evaluation.deficiencies
                        if d.severity in ("critical", "major", "minor")
                    ]
                    no_improvements = (
                        evaluation.stop_refining and not evaluation.corrections and not actionable
                    )
                    min_iters = state.get("minimum_iterations", 1)
                    if accepted and state["iteration"] >= min_iters:
                        state["termination_reason"] = "quality_threshold_reached"
                        state["review_status"] = "ready-for-human-review"
                        state["phase"] = "export"
                    elif no_improvements and state["iteration"] >= min_iters:
                        state["termination_reason"] = "no_meaningful_improvements_remaining"
                        state["review_status"] = (
                            "ready-for-human-review" if accepted else "needs-review"
                        )
                        state["phase"] = "export"
                    elif state["iteration"] >= self.limits.iterations:
                        state["termination_reason"] = "max_iterations_reached"
                        state["review_status"] = "needs-review"
                        state["phase"] = "export"
                    elif state.get("low_improvement_streak", 0) >= self.limits.plateau_patience:
                        state["termination_reason"] = "improvement_plateau"
                        state["review_status"] = "needs-review"
                        state["phase"] = "export"
                    elif (
                        self.usage.calls + 2 > self.limits.calls
                        or self.elapsed() >= self.limits.seconds
                    ):
                        state["termination_reason"] = "resource_budget_reached"
                        state["review_status"] = "needs-review"
                        state["phase"] = "export"
                    else:
                        state["phase"] = "refine"

                elif phase == "refine":
                    folder = self.directory / state["preview"]
                    latest = state["evaluations"][-1]
                    target_components = sorted(
                        {
                            d["component"]
                            for d in latest.get("deficiencies", [])
                            if d.get("component")
                        }
                    )
                    raw_plan = json.loads(
                        (self.directory / "plan.json").read_text(encoding="utf-8")
                    )
                    plan_contract = (
                        LowPolyPlan.model_validate(raw_plan).contract_summary()
                        if "initial_commands" in raw_plan
                        else raw_plan
                    )
                    refine_context: dict[str, Any] = {
                        **base_context,
                        "plan": plan_contract,
                        "current_model": load_lowpoly(self.model_path).compact_summary(),
                        "refinement_objective": state.get("active_refinement_objective", ""),
                        "target_components": target_components,
                        "latest_evaluation": {
                            k: latest[k]
                            for k in (
                                "iteration",
                                "score",
                                "weighted_score",
                                "criteria_scores",
                                "refinement_objective",
                                "deficiencies",
                                "criticisms",
                                "corrections",
                            )
                            if k in latest
                        },
                    }
                    refine_views = ["three-quarter", "rear", "front"]
                    patch = LowPolyRefinement.model_validate(
                        self.ask(
                            "apply_lowpoly_refinement",
                            LowPolyRefinement.model_json_schema(),
                            _lowpoly_refine_instructions(compact_prof),
                            refine_context,
                            references + [folder / (v + ".png") for v in refine_views],
                        )
                    )
                    atomic_json(self.directory / "pending-edit.json", patch.model_dump(mode="json"))
                    state["phase"] = "apply"

                elif phase == "apply":
                    patch = LowPolyRefinement.model_validate_json(
                        (self.directory / "pending-edit.json").read_text(encoding="utf-8")
                    )
                    model = load_lowpoly(self.model_path)
                    cmds = filter_existing_creates(model, list(patch.commands))
                    after = apply_lowpoly(model, cmds)
                    if after.additive_parts() == 0:
                        raise ValueError("refinement removed all geometry")
                    LowPolyWorkspace(self.model_path).apply(cmds)
                    state["iteration"] += 1
                    state.setdefault("commands", []).extend(c.model_dump(mode="json") for c in cmds)
                    state.setdefault("refinement_explanations", []).append(
                        {
                            "iteration": state["iteration"],
                            "objective": patch.objective
                            or state.get("active_refinement_objective", ""),
                            "explanation": patch.explanation,
                            "command_count": len(cmds),
                        }
                    )
                    atomic_json(self.directory / "commands.json", state["commands"])
                    state["command_count"] = state.get("command_count", 0) + len(cmds)
                    state["phase"] = "render"

                elif phase == "export":
                    model = load_lowpoly(self.model_path)
                    folder = self.directory / "final"
                    export_prof = state.get("export_profile", "unity")
                    report = self.geometry_phase(model, folder, final=True)
                    document = lowpoly_manifest(model, report, folder, export_prof)
                    document["generation_settings"]["agent"] = {
                        "provider": state.get("backend", "api"),
                        "model": state.get("provider_model"),
                        "generation_mode": "low_poly",
                        "preset": state.get("preset", "standard"),
                        "iterations": state["iteration"],
                        "best_iteration": state["best_iteration"],
                        "termination_reason": state.get("termination_reason"),
                        "review_status": state.get("review_status"),
                        "usage": self.usage.model_dump(),
                        "limits": self.limits.model_dump(),
                        "command_history_sha256": hashlib.sha256(
                            (self.directory / "commands.json").read_bytes()
                        ).hexdigest(),
                    }
                    atomic_json(folder / "manifest.json", document)
                    LowPolyWorkspace(self.model_path).snapshot("final")
                    state["phase"] = "done"

                else:
                    raise ValueError(f"unknown session phase: {phase}")

                phase_seconds = time.monotonic() - phase_started
                self.usage.record_phase_time(phase, phase_seconds)
                event(
                    "phase_completed",
                    phase=phase,
                    generation_mode="low_poly",
                    iteration=state["iteration"],
                    seconds=round(phase_seconds, 3),
                )
                self.persist()

            state["status"] = (
                "partial-success"
                if state.get("recovered_from_failure")
                else "awaiting-human-visual-review"
            )
            self.persist()
        except (ValueError, OSError, KeyError, TimeoutError) as error:
            from voxel_forge.agent.normalize import format_validation_error

            state["status"] = "interrupted"
            state["last_error"] = format_validation_error(error, max_chars=1000)
            state["failed_phase"] = state["phase"]
            if state["phase"] == "apply":
                state["phase"] = "refine"
            elif state["phase"] == "build":
                state["phase"] = "plan"
            self.persist()
            raise
        except KeyboardInterrupt:
            state["status"] = "interrupted"
            self.persist()
            raise
        return self._result_payload()
