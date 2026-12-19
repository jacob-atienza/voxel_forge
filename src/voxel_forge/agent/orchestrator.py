"""Resumable bounded plan/edit/render/evaluate state machine.

Local Codex-assisted editing uses the same model and workspace without this module.
Backend verification status is documented with the saved live-session receipts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from voxel_forge.agent.antigravity_provider import AntigravityProvider
from voxel_forge.agent.budgets import Limits, Usage
from voxel_forge.agent.codex_provider import CodexProvider, verify_images
from voxel_forge.agent.evaluator import (
    EngineeringValidation,
    Evaluation,
    Refinement,
    check_acceptance,
    compute_weighted_score,
)
from voxel_forge.agent.planner import ModelingPlan, PlanRepair
from voxel_forge.agent.providers import (
    CompatibleProvider,
    MockProvider,
    Provider,
    ProviderConfig,
    image_input,
    resolve_auto_backend,
)
from voxel_forge.agent.settings import output_directory, preset_config, settings
from voxel_forge.core.commands import apply, command_adapter, preflight, sanitize_commands_for_apply
from voxel_forge.core.grid import Project, atomic_json, load, save
from voxel_forge.core.snapshots import Workspace
from voxel_forge.events import event
from voxel_forge.export.manifest import manifest
from voxel_forge.mesh.mesher import mesh_project, metrics
from voxel_forge.mesh.validator import validate_mesh
from voxel_forge.render.renderer import process


def save_compiled_contract(plan: ModelingPlan, model: Project, directory: Path) -> None:
    for component in plan.components:
        cells = model.components.get(component.name)
        if cells and cells.cells:
            component.bounds = (
                type(component)
                .model_validate(
                    {
                        **component.model_dump(),
                        "bounds": [
                            [min(c.position[i] for c in cells.cells) for i in range(3)],
                            [max(c.position[i] for c in cells.cells) + 1 for i in range(3)],
                        ],
                    }
                )
                .bounds
            )
    atomic_json(directory / "plan.json", plan.model_dump(mode="json"))


def prepare_initial_plan(
    directory: Path, shape: tuple[int, int, int], references: list[str]
) -> tuple[ModelingPlan, Project, dict]:
    from voxel_forge.agent.coordinates import normalize_plan
    from voxel_forge.core.commands import CreateComponent
    from voxel_forge.core.grid import Material

    source = ModelingPlan.model_validate_json((directory / "plan.json").read_text(encoding="utf-8"))
    if not (directory / "plan.source.json").exists():
        atomic_json(directory / "plan.source.json", source.model_dump(mode="json"))
    if "matte" not in source.materials:
        source.materials["matte"] = Material(name="Matte")
    created = {cmd.name for cmd in source.initial_commands if isinstance(cmd, CreateComponent)}
    declared = {comp.name: comp for comp in source.components}
    referenced = {
        getattr(cmd, "component", None)
        for cmd in source.initial_commands
        if getattr(cmd, "component", None) in declared
    }
    missing_creates = [
        CreateComponent(op="create_component", name=name, animated=declared[name].animated)
        for name in declared
        if name in referenced and name not in created
    ]
    if missing_creates:
        source = source.model_copy(
            update={"initial_commands": missing_creates + list(source.initial_commands)}
        )
    plan, conversion = normalize_plan(source, shape)
    atomic_json(directory / "plan.json", plan.model_dump(mode="json"))
    model = Project(
        name=plan.name,
        description=plan.description,
        shape=shape,
        palette=plan.palette,
        materials=plan.materials,
        references=references,
    )
    return plan, model, conversion


def art_profile(name: str) -> dict:
    from voxel_forge.profiles.art import load_art_profile

    return load_art_profile(name)


def _compact_schema(node: Any) -> Any:
    """Strip non-functional JSON Schema title metadata to save provider context tokens."""
    if isinstance(node, dict):
        return {
            k: _compact_schema(v) for k, v in node.items() if k != "title" or not isinstance(v, str)
        }
    if isinstance(node, list):
        return [_compact_schema(item) for item in node]
    return node


def _compact_profile(profile: dict) -> dict:
    keep = (
        "name",
        "style",
        "voxel_style",
        "technical_resolution",
        "artistic_resolution",
        "minimum_feature_size",
        "major_alignment",
        "fine_detail_exceptions",
        "palette",
        "palette_restricted",
        "geometry_principles",
        "materials",
        "detail_expectations",
        "asset_instructions",
        "avoid",
        "evaluation",
        "evaluation_weights",
        "acceptance_threshold",
        "style_adherence_threshold",
        "minimum_criterion_threshold",
        "asset_context",
    )
    return {k: profile[k] for k in keep if k in profile and profile[k] not in ("", [], None)}


def _plan_instructions(profile: dict) -> str:
    tech = profile.get("technical_resolution", 64)
    art = profile.get("artistic_resolution", 32)
    align = profile.get("major_alignment", 2)
    style = profile.get("voxel_style", "chunky-voxel")
    return (
        f"Design a complete 3D {style} asset before writing commands. Populate the design "
        f"contract (dominant_silhouette, component_hierarchy, major_geometric_masses, "
        f"relative_dimensions, spatial_relationships, effective_artistic_resolution="
        f"[{art},{art},{art}], detail_hierarchy, animatable_components, "
        f"gameplay_attachment_requirements, prohibited_visual_characteristics). "
        "Return only fields in the supplied ModelingPlan schema; asset_category is input "
        "context, not an output field. components must be an array of component design "
        "objects with name, purpose and bounds, never null. palette and initial_commands "
        "must be arrays; materials and attachments must be objects. Do not JSON-encode "
        "individual fields as strings. On retry, correct all last_error diagnostics. "
        f"Technical grid is {tech}^3; align major structural masses, trim, and curved steps "
        f"to {align}-voxel increments using step={align} on Cylinder/Ellipsoid/Pipe/Box. "
        f"Reserve 1-voxel detail strictly for focal exceptions (buttons, indicators, vents, "
        f"needles, fasteners, eyes/smile, thin hollow glass walls). Batch repetitive "
        f"geometry with repeat/panel/sweep/combine rather than 100+ individual Box edits "
        f"(aim for 25-60 concise commands). "
        f"Use consistent signed coordinates; keep construction spans within the target grid. "
        "The compiler places the whole design. Finish all sides including rear and "
        f"underside; front is -Y, X right, Z up. Include create_component before edits, "
        f"overlap=merge for same-component unions (preserves "
        f"existing cells), keep to preserve all occupied cells, "
        f"replace only for intentional overwrite/ownership transfer, "
        f"error for strict rejection; never overwrite another "
        f"animation component merely to resolve an overlap, 0-based "
        f"palette indices, 'matte' material"
        f"defined, hollow non-overlapping glass with restrained opacity (~0.18-0.25), "
        f"meaningful pivots, and BaseNode attachment. Do not execute tools or read files."
    )


def _evaluate_instructions() -> str:
    return (
        "Compare attached references (if present) against actual geometry renders and "
        "engineering_validation. Score the 6 weighted criteria_scores (0-10): "
        "voxel_style_adherence, silhouette_and_proportions, artistic_craftsmanship, "
        "concept_fidelity, palette_and_materials, multi_angle_completeness. Reward "
        "intentional chunky stepped silhouettes, clean 2-voxel major increments, readable "
        "controls, and finished rear/side elevations; NEVER reward higher voxel/triangle "
        "counts, smoother curves, or extra decorative noise. Report concrete visible "
        "deficiencies (component, view_angle, problem, severity, suggested_correction, "
        "expected_benefit) and a focused refinement_objective. Do not penalize minor "
        "rendering glare as a modeling defect. When previous_best views are attached, set "
        "prefer_current from true overall visual improvement and explain honestly. "
        "Scores are advisory; human approval remains authoritative."
    )


def _refine_instructions(profile: dict) -> str:
    align = profile.get("major_alignment", 2)
    return (
        "Apply surgical command edits to the CURRENT saved model targeting only "
        "refinement_objective and target_components. Do NOT rebuild unrelated approved "
        "components. Use clear or clear_component=true on add when reshaping an affected "
        "component cleanly. Keep major masses and stepped curves aligned with "
        f"step={align} on Cylinder/Ellipsoid/Pipe/Box, and use Panel for vents/hatches. "
        "Keep patches concise (typically 3-20 surgical commands), stay in half-open bounds, "
        "always set overlap='replace' on add when modifying existing components or shared "
        "boundaries, preserve required/animated components and pivots, and finish all views."
    )


def _reference_status(directory: Path, rel_paths: list[str], mode: str) -> dict[str, Any]:
    files = []
    verified = True
    for rel in rel_paths:
        p = directory / rel
        if not p.is_file():
            verified = False
            files.append({"path": rel, "exists": False, "sha256": None})
            continue
        try:
            verify_images([p])
            sha = hashlib.sha256(p.read_bytes()).hexdigest()
            files.append({"path": rel, "exists": True, "sha256": sha})
        except ValueError:
            verified = False
            files.append({"path": rel, "exists": True, "valid_image": False, "sha256": None})
    if mode != "text-only" and not rel_paths:
        verified = False
    return {
        "mode": mode,
        "verified": verified if mode != "text-only" else True,
        "image_count": len(rel_paths),
        "files": files,
    }


def _filter_existing_creates(model: Project, commands: list[Any]) -> list[Any]:
    from voxel_forge.core.commands import CreateComponent

    return [
        cmd
        for cmd in commands
        if not (isinstance(cmd, CreateComponent) and cmd.name in model.components)
    ]


class Session:
    def __init__(self, directory: Path, provider: Provider):
        self.directory = directory
        self.path = directory / "session.json"
        self.provider = provider
        self.state = json.loads(self.path.read_text(encoding="utf-8"))
        self.limits = Limits.model_validate(self.state["limits"])
        self.usage = Usage.model_validate(self.state["usage"])
        self._active_started = time.monotonic()
        self._active_base = self.usage.active_seconds
        self.model_path = directory / "model.voxel.json"

    def persist(self) -> None:
        self.usage.active_seconds = self.elapsed()
        self.usage.total_elapsed_seconds = max(
            self.usage.active_seconds, time.time() - self.usage.started
        )
        self.state["usage"] = self.usage.model_dump()
        atomic_json(self.path, self.state)

    def elapsed(self) -> float:
        return self._active_base + time.monotonic() - self._active_started

    def guard(self) -> None:
        if any(n > self.limits.max_grid_axis or n < 1 for n in self.state["shape"]):
            raise ValueError("session grid exceeds configured resource limit")
        if self.elapsed() > self.limits.seconds:
            raise ValueError("session execution time budget exhausted")
        size = sum(p.stat().st_size for p in self.directory.rglob("*") if p.is_file())
        if size > self.limits.max_output_bytes:
            raise ValueError("session output budget exhausted")
        if self.usage.tokens > self.limits.tokens or self.usage.calls > self.limits.calls:
            raise ValueError("session token/call budget exhausted")

    def capacity(self, additional: int) -> None:
        size = sum(p.stat().st_size for p in self.directory.rglob("*") if p.is_file())
        if size + additional + 100_000 > self.limits.max_output_bytes:
            raise ValueError("output budget would be exceeded; no new artifact committed")

    def validate_engineering(self, model: Project) -> EngineeringValidation:
        profile = self.state.get("profile", {})
        errors: list[str] = []
        geometry_nonempty = any(comp.cells for comp in model.components.values())
        if not geometry_nonempty:
            errors.append("model has no occupied voxels")
        valid_materials = "matte" in model.materials and all(
            cell.material in model.materials
            for comp in model.components.values()
            for cell in comp.cells
        )
        if not valid_materials:
            errors.append("model uses undefined materials or omits matte")
        palette_compliant = True
        if profile.get("palette_restricted") and not set(model.palette) <= set(
            profile.get("palette", [])
        ):
            palette_compliant = False
            errors.append("model palette violates the explicitly restricted palette")
        required = self.state.get("required_components", [])
        missing = [
            name
            for name in required
            if name not in model.components or not model.components[name].cells
        ]
        required_present = not missing
        if missing:
            errors.append(f"required components need occupied geometry: {missing}")
        animated_valid = True
        for name in self.state.get("animated_components", []):
            if (
                name not in model.components
                or not model.components[name].cells
                or not model.components[name].animated
            ):
                animated_valid = False
                errors.append(f"component {name} needs geometry and an animated flag")
        meshes = mesh_project(model) if geometry_nonempty else []
        mesh_errors = [f"{m.name}: {err}" for m in meshes for err in validate_mesh(m)]
        mesh_valid = not mesh_errors and (not geometry_nonempty or bool(meshes))
        errors.extend(mesh_errors)
        mesh_stats = (
            metrics(model, meshes)
            if meshes
            else {"occupied_voxels": 0, "triangles": 0, "mesh_objects": 0}
        )
        return EngineeringValidation(
            passed=not errors,
            geometry_nonempty=geometry_nonempty,
            valid_materials=valid_materials,
            required_components_present=required_present,
            animated_components_valid=animated_valid,
            palette_compliant=palette_compliant,
            mesh_valid=mesh_valid,
            occupied_voxels=int(mesh_stats["occupied_voxels"]),
            triangles=int(mesh_stats["triangles"]),
            mesh_objects=int(mesh_stats["mesh_objects"]),
            errors=errors,
        )

    def validate_constraints(self, model: Project) -> None:
        profile = self.state.get("profile", {})
        if profile.get("palette_restricted") and not set(model.palette) <= set(profile["palette"]):
            raise ValueError("model palette violates the explicitly restricted palette")
        required = self.state.get("required_components", [])
        missing = [
            name
            for name in required
            if name not in model.components or not model.components[name].cells
        ]
        if missing:
            raise ValueError(f"required components need occupied geometry: {missing}")
        for name in self.state.get("animated_components", []):
            if (
                name not in model.components
                or not model.components[name].cells
                or not model.components[name].animated
            ):
                raise ValueError(f"component {name} needs geometry and an animated flag")

    def geometry_phase(self, model: Project, folder: Path, *, final: bool = False) -> dict:
        """Commit rendered/exported artifacts only when the complete phase fits its quota."""
        if not folder.resolve().is_relative_to(self.directory.resolve()):
            raise ValueError("phase destination must remain within the selected session directory")
        remaining = max(1, self.limits.seconds - self.elapsed())
        preset = preset_config(self.state.get("preset", "standard"))
        resolution = int(preset["final_resolution"] if final else preset["render_resolution"])
        samples = int(preset["final_samples"] if final else preset["render_samples"])
        render_settings = None
        if not final:
            from voxel_forge.render.settings import RenderSettings

            render_settings = RenderSettings(
                views={
                    "front": (0, -5, 0),
                    "rear": (0, 5, 0),
                    "left": (-5, 0, 0),
                    "right": (5, 0, 0),
                    "three-quarter": (4, -6, 4),
                }
            )
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="voxel-forge-render-") as temp:
            staged = Path(temp) / "artifacts"
            report = process(
                model,
                staged,
                resolution=resolution,
                samples=samples,
                formats=["fbx", "obj", "glb"] if final else [],
                profile=self.state.get("export_profile", "generic"),
                render_settings=render_settings,
                timeout_seconds=remaining,
            )
            elapsed_geom = time.monotonic() - t0
            if final:
                self.usage.export_seconds += elapsed_geom
            else:
                self.usage.render_seconds += elapsed_geom
            count = sum(p.stat().st_size for p in staged.rglob("*") if p.is_file())
            self.capacity(count)
            if folder.exists():
                # Only a completed phase may be replaced, and never unrelated user files.
                if not (folder / "render-report.json").is_file():
                    raise ValueError("refusing to overwrite an unrecognized output directory")
                old = folder.with_name(folder.name + ".previous")
                if old.exists():
                    raise ValueError("previous phase backup exists; reconcile before resuming")
                folder.rename(old)
                try:
                    shutil.move(str(staged), str(folder))
                except OSError:
                    old.rename(folder)
                    raise
                # All paths are fixed descendants of the explicitly chosen session directory.
                if old.resolve().is_relative_to(self.directory.resolve()):
                    shutil.rmtree(old)
            else:
                folder.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(staged), str(folder))
            return report

    def ask(
        self, name: str, schema: dict, instructions: str, context: dict, images: list[Path]
    ) -> dict:
        self.guard()
        instructions += (
            "\nInitial plans must declare coordinate_frame=grid, centered_xy, or centered_xyz. "
            "Use signed design coordinates consistently across geometry, pivots and attachments. "
            "The compiler derives safe placement from the whole design; frame labels are hints. "
            "The engine converts initial plans to grid coordinates once. Refinement commands "
            "must always use the current model grid frame, never recenter individual parts. "
            "\nOverlap policies for every add: merge (default) unions geometry within the "
            "same component while preserving existing palette/material; keep fills empty "
            "space and preserves every owner; replace intentionally overwrites cells and "
            "transfers ownership; error strictly rejects any occupied coordinate. "
            "Use paint for recoloring. Never replace another independently animated "
            "component to repair an intersection; reshape/subtract or use keep explicitly."
        )
        if images:
            verify_images(images)
        compact_schema = _compact_schema(schema)
        schema_json = json.dumps(compact_schema, separators=(",", ":"))
        context_json = json.dumps(context, separators=(",", ":"))
        breakdown_bytes = {k: len(json.dumps(v, separators=(",", ":"))) for k, v in context.items()}
        image_bytes = sum(p.stat().st_size for p in images)
        # Bytes conservatively bound ordinary text tokens; reserve a floor for image tokens.
        estimate = len(schema_json) + len(instructions) + len(context_json) + 4096
        estimate += sum(max(32768, len(json.dumps(image_input(p)))) for p in images)
        reserve_count = estimate + self.limits.completion_tokens
        request_key = hashlib.sha256(
            json.dumps(
                {
                    "stage": name,
                    "instructions": instructions,
                    "context": context,
                    "schema": compact_schema,
                    "images": [hashlib.sha256(p.read_bytes()).hexdigest() for p in images],
                    "model": self.state.get("provider_model"),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        cached = self.directory / "requests" / (request_key + ".json")
        if cached.is_file():
            return json.loads(cached.read_text(encoding="utf-8"))["payload"]
        context_metrics = {
            "stage": name,
            "schema_bytes": len(schema_json),
            "instructions_bytes": len(instructions),
            "context_bytes": len(context_json),
            "context_breakdown_bytes": breakdown_bytes,
            "image_count": len(images),
            "image_bytes": image_bytes,
            "reserved_estimate": reserve_count,
        }
        input_receipt = {
            "stage": name,
            "model": self.state.get("provider_model"),
            "instructions": instructions,
            "schema": compact_schema,
            "context": context,
            "context_metrics": context_metrics,
            "completion_allowance": self.limits.completion_tokens,
            "images": [
                {
                    "path": str(p.relative_to(self.directory)),
                    "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
                }
                for p in images
            ],
        }
        self.capacity(len(json.dumps(input_receipt, indent=2).encode()) + 5000)
        atomic_json(cached.with_name(request_key + ".input.json"), input_receipt)
        self.usage.reserve(
            self.limits,
            estimate,
            billable=getattr(self.provider, "billable", True),
            elapsed_seconds=self.elapsed(),
        )
        self.persist()
        self.provider.timeout = min(
            self.provider.timeout,
            max(1, self.limits.seconds - self.elapsed()),
        )
        call_started = time.monotonic()
        payload, usage = self.provider.tool(
            name, compact_schema, instructions, context, images, self.limits.completion_tokens
        )
        call_seconds = time.monotonic() - call_started
        self.usage.provider_seconds = round(self.usage.provider_seconds + call_seconds, 3)
        event(
            "provider_call_completed",
            stage=name,
            seconds=round(call_seconds, 2),
            input_tokens=usage.get("input_tokens", usage.get("prompt_tokens", 0)),
            cached_input_tokens=usage.get("cached_input_tokens", 0),
            output_tokens=usage.get("output_tokens", usage.get("completion_tokens", 0)),
        )
        from voxel_forge.billing.analytics import price_for

        if "pricing_snapshot" not in self.state:
            self.state["pricing_snapshot"] = price_for(
                self.provider.model or "", self.usage.started
            )
        if "call_telemetry" not in self.state:
            self.state["call_telemetry"] = list(self.state.get("provider_usage", []))
        self.state["call_telemetry"].append({"stage": name, **usage})
        tool_count = (
            len(payload.get("commands", []))
            if name == "apply_targeted_refinement" and isinstance(payload.get("commands"), list)
            else len(payload.get("initial_commands", []))
            if isinstance(payload.get("initial_commands"), list)
            else 0
        )
        self.usage.record_actual(
            usage,
            reserved_count=reserve_count,
            tool_calls_used=tool_count,
            stage=name,
            limits=self.limits,
            billable=getattr(self.provider, "billable", False),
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
        self.state.setdefault("context_audit", []).append(context_metrics)
        self.persist()
        if name == "submit_modeling_plan" and not payload.get("visual_objectives"):
            prompt = context.get("prompt")
            if isinstance(prompt, str) and prompt.strip():
                payload = {**payload, "visual_objectives": [prompt]}
        from pydantic import ValidationError

        from voxel_forge.agent.normalize import format_validation_error, strip_echoed_context_keys

        payload = strip_echoed_context_keys(payload)
        try:
            validated = {
                "submit_modeling_plan": ModelingPlan,
                "repair_modeling_plan": PlanRepair,
                "evaluate_actual_geometry": Evaluation,
                "apply_targeted_refinement": Refinement,
            }[name].model_validate(payload)
        except ValidationError as error:
            raise ValueError(format_validation_error(error)) from None
        payload = validated.model_dump(mode="json")
        self.capacity(len(json.dumps(payload, indent=2).encode()) + 5000)
        atomic_json(
            cached,
            {
                "stage": name,
                "model": self.state.get("provider_model"),
                "payload": payload,
                "usage": usage,
                "context_metrics": context_metrics,
                "image_hashes": [hashlib.sha256(p.read_bytes()).hexdigest() for p in images],
            },
        )
        return payload

    def request_initial_plan(
        self, context: dict, references: list[Path], profile: dict
    ) -> ModelingPlan:
        existing = self.directory / "plan.json"
        if self.state.get("failed_phase") == "build" and existing.is_file():
            plan = ModelingPlan.model_validate_json(existing.read_text(encoding="utf-8"))
            patch = PlanRepair.model_validate(
                self.ask(
                    "repair_modeling_plan",
                    PlanRepair.model_json_schema(),
                    "Repair only the commands responsible for the supplied diagnostic. "
                    "Return indexed replacements against the existing command list; preserve "
                    "unrelated geometry, ownership, style, materials and component boundaries. "
                    "Do not return a new plan. Signed initial coordinates are compiled locally; "
                    "do not add arbitrary frame offsets or hide genuine overlaps.",
                    {
                        **context,
                        "existing_plan": plan.model_dump(mode="json"),
                        "diagnostic": self.state.get(
                            "build_diagnostic", self.state.get("last_error")
                        ),
                    },
                    references,
                )
            )
            repaired = patch.apply_to(plan)
            atomic_json(
                self.directory / f"plan.repair-{self.state.get('repair_attempts', 0):02}.json",
                patch.model_dump(mode="json"),
            )
            return repaired
        return ModelingPlan.model_validate(
            self.ask(
                "submit_modeling_plan",
                ModelingPlan.model_json_schema(),
                _plan_instructions(profile),
                context,
                references,
            )
        )

    def recover_valid_delivery(self, error: Exception) -> dict | None:
        """Restore best persisted geometry and export without another provider call."""
        state = self.state
        if not self.model_path.is_file() or state.get("best_iteration") is None:
            return None
        diagnostic = {
            "phase": state.get("failed_phase", state.get("phase")),
            "type": type(error).__name__,
            "message": str(error),
        }
        state.setdefault("technical_failures", []).append(diagnostic)
        phase = diagnostic["phase"]
        message = str(error).lower()
        state["outcome"] = (
            "provider-failure"
            if any(word in message for word in ("gemini", "timeout", "connection", "provider http"))
            else "quality-rejection"
            if phase == "evaluate"
            else "partial-success"
        )
        try:
            Workspace(self.model_path).restore("best")
            state["commands"] = list(state.get("best_commands", state.get("commands", [])))
            atomic_json(self.directory / "commands.json", state["commands"])
            self.validate_constraints(load(self.model_path))
            state["phase"] = "export"
            state["review_status"] = "needs-review"
            state["termination_reason"] = "refinement-failed-best-restored"
            state["recovered_from_failure"] = True
            self.persist()
            return self._execute()
        except (ValueError, OSError, KeyError, TimeoutError) as export_error:
            state["phase"] = "export"
            state["status"] = "partial-success"
            state["export_error"] = str(export_error)
            state["recovery_action"] = "retry-export"
            self.persist()
            return {
                "status": "partial-success",
                "review_status": "needs-review",
                "session": str(self.directory),
                "model": str(self.model_path),
                "message": "Your valid model is saved. Retry export to download it.",
            }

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
                        "diverged",
                        "reference mode requires",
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
                    or phase
                    not in (
                        "build",
                        "apply",
                        "plan",
                        "refine",
                        "evaluate",
                    )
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
                f"reference mode '{ref_mode}' requires verified readable reference image(s); "
                "refusing to proceed without image input"
            )
        return [self.directory / p for p in rel_refs]

    def is_cancel_requested(self) -> bool:
        return bool(
            self.state.get("cancel_requested") or (self.directory / ".cancel-requested").is_file()
        )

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
                        Workspace(self.model_path).restore("best")
                    state["status"] = "canceled"
                    state["termination_reason"] = "canceled_by_user"
                    state["review_status"] = "canceled"
                    self.persist()
                    return {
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
                    } | {
                        "session": str(self.directory.resolve()),
                        "model": str(self.model_path.resolve()),
                        "delivery": str((self.directory / "final").resolve()),
                        "provider": state.get("backend", "api"),
                    }
                self.guard()
                phase = state["phase"]
                phase_started = time.monotonic()
                event(
                    "session_phase",
                    phase=phase,
                    iteration=state["iteration"],
                    reserved_dollars=self.usage.dollars,
                )
                references = (
                    [] if phase in ("concept", "concept-uncertain") else self._verified_references()
                )
                compact_prof = _compact_profile(state["profile"])
                base_context: dict[str, Any] = {
                    "prompt": state["prompt"],
                    "art_profile": compact_prof,
                    "grid_shape": state["shape"],
                    "asset_category": state.get("category", "general"),
                    "required_components": state.get("required_components", []),
                    "animated_components": state.get("animated_components", []),
                    "reference_mode": state.get(
                        "reference_mode", "generated-concept" if references else "text-only"
                    ),
                }
                if state.get("last_error"):
                    base_context["last_error"] = state.get("last_error")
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
                    with tempfile.TemporaryDirectory(prefix="voxel-forge-concept-") as temp:
                        staged = Path(temp)
                        result = self.provider.generate_concept(
                            state["prompt"],
                            staged,
                            compact_prof,
                            image_cost=cost,
                            max_cost=cost,
                        )
                        self.capacity(
                            sum(p.stat().st_size for p in staged.rglob("*") if p.is_file())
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
                    if billable and cost > 0:
                        self.usage.record_compute_cost(image_usd=cost)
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
                    metadata = self.directory / "references/concept.json"
                    if metadata.is_file():
                        recovered = json.loads(metadata.read_text(encoding="utf-8"))
                        if recovered.get("mode") in ("generated", "manual-reference"):
                            for reference in recovered["references"]:
                                image = self.directory / "references" / reference["path"]
                                if not image.is_file() or (
                                    reference.get("sha256")
                                    and hashlib.sha256(image.read_bytes()).hexdigest()
                                    != reference["sha256"]
                                ):
                                    raise ValueError(
                                        "saved concept artifact is missing or changed; "
                                        "resume with an explicit --reference"
                                    )
                            state["references"] = [
                                "references/" + p["path"] for p in recovered["references"]
                            ]
                            mode = (
                                "generated-concept"
                                if recovered.get("mode") == "generated"
                                else (
                                    "multi-view-reference"
                                    if len(state["references"]) > 1
                                    else "user-reference"
                                )
                            )
                            state["reference_mode"] = mode
                            state["reference_status"] = _reference_status(
                                self.directory, state["references"], mode
                            )
                            state["phase"] = "plan"
                            self.persist()
                            continue
                    raise ValueError(
                        "concept outcome uncertain; resume with --reference "
                        "to reconcile without a second paid call"
                    )
                elif phase == "plan":
                    plan = self.request_initial_plan(base_context, references, compact_prof)
                    atomic_json(self.directory / "plan.json", plan.model_dump(mode="json"))
                    state["phase"] = "build"
                elif phase == "build":
                    plan, model, conversion = prepare_initial_plan(
                        self.directory, tuple(state["shape"]), state["references"]
                    )
                    state["coordinate_conversion"] = conversion
                    if (
                        state.get("command_count", 0) + len(plan.initial_commands)
                        > self.limits.tool_calls
                    ):
                        raise ValueError("modeling tool budget exceeded")
                    attach_commands = command_adapter.validate_python(
                        [
                            {"op": "attach", "name": name, "attachment": attachment.model_dump()}
                            for name, attachment in plan.attachments.items()
                        ]
                    )
                    commands = plan.initial_commands + attach_commands
                    save(model, self.directory / "initial.voxel.json")
                    initial = model
                    commands, repaired = sanitize_commands_for_apply(model, commands)
                    if repaired:
                        event("commands_auto_repaired", phase="build", repaired=repaired)
                    model = preflight(model, commands)
                    atomic_json(
                        self.directory / "compilation.json",
                        {
                            "version": 2,
                            "status": "validated",
                            "conversion": conversion,
                            "command_count": len(commands),
                            "state_hash": model.digest(),
                        },
                    )
                    save_compiled_contract(plan, model, self.directory)
                    self.validate_constraints(model)
                    if not any(comp.cells for comp in model.components.values()):
                        raise ValueError("modeling plan produced empty geometry")
                    self.capacity(
                        len(json.dumps(model.model_dump(), indent=2).encode()) * 2 + 500000
                    )
                    save(initial, self.model_path)
                    model = Workspace(self.model_path).apply(commands)
                    save(model, self.model_path)
                    state["commands"] = [c.model_dump(mode="json") for c in commands]
                    atomic_json(self.directory / "commands.json", state["commands"])
                    state["command_count"] = len(plan.initial_commands)
                    state["phase"] = "render"
                elif phase == "render":
                    iteration = state["iteration"]
                    folder = self.directory / f"iteration-{iteration:03}"
                    model = load(self.model_path)
                    # Refuse before rendering when even a conservative small render won't fit.
                    size = sum(p.stat().st_size for p in self.directory.rglob("*") if p.is_file())
                    if (
                        size + len(model.model_dump_json()) * 2 + 10_000_000
                        > self.limits.max_output_bytes
                    ):
                        raise ValueError("insufficient output budget for another saved preview")
                    Workspace(self.model_path).snapshot(f"iteration-{iteration:03}")
                    self.geometry_phase(model, folder)
                    state["preview"] = folder.name
                    state["phase"] = "evaluate"
                elif phase == "evaluate":
                    folder = self.directory / state["preview"]
                    model = load(self.model_path)
                    eng = self.validate_engineering(model)
                    view_names = ("front", "rear", "left", "right", "three-quarter")
                    images = references + [folder / (v + ".png") for v in view_names]
                    plan_path = self.directory / "plan.json"
                    plan_contract: dict[str, Any]
                    raw_plan = json.loads(plan_path.read_text(encoding="utf-8"))
                    if "initial_commands" in raw_plan:
                        plan_contract = ModelingPlan.model_validate(raw_plan).contract_summary()
                    else:
                        plan_contract = raw_plan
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
                        prev_best = next(
                            e
                            for e in state["evaluations"]
                            if e["iteration"] == state["best_iteration"]
                        )
                        eval_context["previous_best"] = {
                            k: prev_best[k]
                            for k in (
                                "iteration",
                                "score",
                                "weighted_score",
                                "criteria_scores",
                                "criticisms",
                                "comparison_reason",
                            )
                            if k in prev_best
                        }
                    evaluation = Evaluation.model_validate(
                        self.ask(
                            "evaluate_actual_geometry",
                            Evaluation.model_json_schema(),
                            _evaluate_instructions(),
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
                        improvement = weighted - prev_best_score
                        if improvement + 1e-9 < self.limits.min_improvement:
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
                    # Never replace an engineering-valid best snapshot with an invalid one.
                    prev_best_valid = bool(
                        state.get("best_iteration") is not None
                        and any(
                            e["iteration"] == state["best_iteration"]
                            and e.get("engineering_validation", {}).get("passed", True)
                            for e in state["evaluations"]
                        )
                    )
                    if state.get("best_iteration") is None or (
                        better and (eng.passed or not prev_best_valid)
                    ):
                        Workspace(self.model_path).snapshot("best")
                        state["best_score"] = weighted
                        state["best_iteration"] = state["iteration"]
                        state["best_commands"] = list(state.get("commands", []))
                    else:
                        Workspace(self.model_path).restore("best")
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

                    actionable_deficiencies = [
                        d
                        for d in evaluation.deficiencies
                        if d.severity in ("critical", "major", "minor")
                    ]
                    no_improvements = (
                        evaluation.stop_refining
                        and not evaluation.corrections
                        and not actionable_deficiencies
                    )
                    critical_defect = (not eng.passed) or any(
                        d.severity == "critical" for d in evaluation.deficiencies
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
                    elif state.get(
                        "low_improvement_streak", 0
                    ) >= self.limits.plateau_patience and not (
                        critical_defect and self.usage.calls + 2 <= self.limits.calls
                    ):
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
                    plan_path = self.directory / "plan.json"
                    raw_plan = json.loads(plan_path.read_text(encoding="utf-8"))
                    plan_contract = (
                        ModelingPlan.model_validate(raw_plan).contract_summary()
                        if "initial_commands" in raw_plan
                        else raw_plan
                    )
                    compact_latest = {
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
                            "engineering_validation",
                        )
                        if k in latest
                    }
                    refine_context: dict[str, Any] = {
                        **base_context,
                        "plan": plan_contract,
                        "current_model": load(self.model_path).compact_summary(),
                        "refinement_objective": state.get("active_refinement_objective", ""),
                        "target_components": target_components,
                        "latest_evaluation": compact_latest,
                        "command_history_summary": {
                            "total_commands": len(state.get("commands", [])),
                            "refinement_history": state.get("refinement_explanations", []),
                        },
                    }
                    pending = self.directory / "pending-edit.json"
                    if state.get("failed_phase") == "apply" and pending.is_file():
                        refine_context["rejected_edit"] = json.loads(
                            pending.read_text(encoding="utf-8")
                        )
                    refine_views = ["three-quarter", "rear", "front"]
                    patch = Refinement.model_validate(
                        self.ask(
                            "apply_targeted_refinement",
                            Refinement.model_json_schema(),
                            _refine_instructions(compact_prof),
                            refine_context,
                            references + [folder / (v + ".png") for v in refine_views],
                        )
                    )
                    atomic_json(self.directory / "pending-edit.json", patch.model_dump(mode="json"))
                    state["phase"] = "apply"
                elif phase == "apply":
                    patch = Refinement.model_validate_json(
                        (self.directory / "pending-edit.json").read_text(encoding="utf-8")
                    )
                    # Expected hashes make replay safe after a model/session save interruption.
                    model = load(self.model_path)
                    expected = state.get("pending_before")
                    if state.get("command_count", 0) + len(patch.commands) > self.limits.tool_calls:
                        raise ValueError("modeling tool budget exceeded")
                    if expected and model.digest() != expected:
                        if model.digest() != state.get("pending_after"):
                            raise ValueError(
                                "saved model changed outside this session; "
                                "reconcile before resuming"
                            )
                    else:
                        sanitized_cmds, repaired = sanitize_commands_for_apply(
                            model,
                            _filter_existing_creates(model, patch.commands),
                            allowed_replace_components=set(patch.target_components),
                        )
                        if repaired:
                            event("commands_auto_repaired", phase="apply", repaired=repaired)
                            patch = patch.model_copy(update={"commands": sanitized_cmds})
                        after = apply(model, patch.commands)
                        self.validate_constraints(after)
                        self.capacity(
                            len(json.dumps(after.model_dump(), indent=2).encode()) * 2 + 500000
                        )
                        state["pending_before"] = model.digest()
                        state["pending_after"] = after.digest()
                        self.persist()
                        Workspace(self.model_path).apply(patch.commands)
                    state.pop("pending_before", None)
                    state.pop("pending_after", None)
                    state["iteration"] += 1
                    state.setdefault("commands", []).extend(
                        c.model_dump(mode="json") for c in patch.commands
                    )
                    state.setdefault("refinement_explanations", []).append(
                        {
                            "iteration": state["iteration"],
                            "objective": patch.objective
                            or state.get("active_refinement_objective", ""),
                            "explanation": patch.explanation,
                            "command_count": len(patch.commands),
                        }
                    )
                    atomic_json(self.directory / "commands.json", state["commands"])
                    state["command_count"] = state.get("command_count", 0) + len(patch.commands)
                    state["phase"] = "render"
                elif phase == "export":
                    model = load(self.model_path)
                    self.validate_constraints(model)
                    folder = self.directory / "final"
                    report = self.geometry_phase(model, folder, final=True)
                    document = manifest(
                        model, report, folder, state.get("export_profile", "generic")
                    )
                    document["generation_settings"]["agent"] = {
                        "provider": state.get("backend", "api"),
                        "model": state.get("provider_model"),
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
                    Workspace(self.model_path).snapshot("final")
                    state["phase"] = "done"
                else:
                    raise ValueError("unknown session phase")
                phase_seconds = time.monotonic() - phase_started
                self.usage.record_phase_time(phase, phase_seconds)
                event(
                    "phase_completed",
                    phase=phase,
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
            if state["phase"] == "build":
                from voxel_forge.agent.coordinates import compilation_diagnostic

                state["build_diagnostic"] = compilation_diagnostic(error)
                atomic_json(self.directory / "compilation.json", state["build_diagnostic"])
            if not self.model_path.is_file() and state["phase"] in ("build", "apply"):
                state["outcome"] = "unrecoverable-geometry-failure"
            if state["phase"] == "apply" and "pending_before" not in state:
                state["phase"] = "refine"
            elif state["phase"] == "build":
                state["phase"] = "plan"
            self.persist()
            raise
        except KeyboardInterrupt:
            state["status"] = "interrupted"
            self.persist()
            raise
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
                "session": str(self.directory.resolve()),
                "model": str(self.model_path.resolve()),
                "delivery": str((self.directory / "final").resolve()),
                "provider": state.get("backend", "api"),
            }
        )
        return result


def run_cli(args: argparse.Namespace) -> dict:
    from voxel_forge.concept.generator import concept

    defaults = settings(args.config)
    preset_name = getattr(args, "preset", None) or defaults.preset
    preset_vals = preset_config(preset_name)

    if getattr(args, "provider", None) is None:
        args.provider = defaults.provider
    if getattr(args, "agent_model", None) is None:
        args.agent_model = defaults.agent_model
    for key in ("max_cost", "input_price", "output_price", "image_cost"):
        if getattr(args, key, None) is None:
            setattr(args, key, getattr(defaults, key))

    iterations_arg = getattr(args, "iterations", None)
    max_calls_arg = getattr(args, "max_calls", None)
    session_seconds_arg = getattr(args, "session_seconds", None)
    concept_mode_arg = getattr(args, "concept_mode", "auto")

    saved = None
    if args.action == "resume":
        if not args.session:
            raise ValueError("resume requires --session DIRECTORY")
        saved = json.loads((args.session / "session.json").read_text(encoding="utf-8"))
        args.provider = saved.get("backend", "api")
        args.agent_model = saved.get("provider_model")

    generation_mode = (
        saved.get("generation_mode", "voxel")
        if saved is not None
        else (getattr(args, "generation_mode", None) or defaults.generation_mode)
    )
    if generation_mode not in ("voxel", "low_poly"):
        raise ValueError(f"unsupported generation_mode: {generation_mode}")

    if not getattr(args, "profile", None):
        args.profile = "unity-hard-surface" if generation_mode == "low_poly" else "mutate-a-lab"
    if not getattr(args, "export_profile", None):
        args.export_profile = "unity" if generation_mode == "low_poly" else "generic"

    if args.output is None:
        args.output = output_directory(args.prompt or args.action)
    profile = art_profile(args.profile)
    if args.resolution is None:
        args.resolution = profile.get(
            "technical_resolution", profile.get("preferred_resolution", 64)
        )
    else:
        profile["technical_resolution"] = args.resolution
        profile["preferred_resolution"] = args.resolution
    if args.palette:
        profile["palette"] = args.palette.split(",")
        profile["palette_restricted"] = True
    profile["asset_context"] = {
        "generation_mode": generation_mode,
        "target_grid": args.shape or [args.resolution] * 3,
        "artistic_resolution": [profile.get("artistic_resolution", 32)] * 3,
        "category": args.category,
        "components": args.components,
        "animated_components": args.animated,
    }
    if args.action == "concept" and args.reference:
        return concept(args.prompt, args.reference, args.output, profile=profile)
    from voxel_forge.config import AppConfig

    app_cfg = AppConfig.for_environment()
    backend = resolve_auto_backend(app_cfg) if args.provider == "auto" else args.provider
    if backend == "codex" and app_cfg.env == "production" and not app_cfg.allow_codex_in_production:
        raise ValueError(
            "codex provider is not permitted in production; configure server-side API provider"
        )
    if (
        backend == "antigravity"
        and app_cfg.env == "production"
        and not app_cfg.allow_antigravity_in_production
    ):
        raise ValueError(
            "antigravity provider is not permitted in production; "
            "configure server-side API provider"
        )
    provider: Provider
    if backend == "codex":
        provider = CodexProvider(args.agent_model, timeout=defaults.request_timeout)
        model_id = provider.model
    elif backend == "antigravity":
        provider = AntigravityProvider(args.agent_model, timeout=defaults.request_timeout)
        model_id = provider.model
    elif backend in ("gemini", "openrouter", "openai", "anthropic"):
        from voxel_forge.agent.providers import create_provider

        provider = create_provider(
            backend, agent_model=args.agent_model, timeout=defaults.request_timeout
        )
        model_id = provider.model
    elif backend == "mock":
        provider = MockProvider(args.agent_model, timeout=defaults.request_timeout)
        model_id = provider.model
    else:
        config = ProviderConfig.environment()
        provider = CompatibleProvider(config)
        model_id = config.model
    if args.action == "models":
        return {"provider": backend, "models": provider.discover(), "configured_model": model_id}
    provider.verify()
    if args.action == "concept":
        return provider.generate_concept(
            args.prompt,
            args.output,
            profile,
            image_cost=args.image_cost,
            max_cost=args.max_cost,
        )
    from voxel_forge.config import blender_path

    blender_path()
    if args.action == "resume":
        if generation_mode == "low_poly":
            from voxel_forge.lowpoly.orchestrator import LowPolySession

            session: Session | LowPolySession = LowPolySession(args.session, provider)
        else:
            session = Session(args.session, provider)
        if args.limits:
            revised = Limits.model_validate_json(args.limits.read_text(encoding="utf-8"))
            if (
                revised.tokens < session.usage.tokens
                or revised.calls < session.usage.calls
                or revised.dollars < session.usage.dollars
            ):
                raise ValueError("revised limits cannot be lower than already consumed resources")
            session.limits = revised
            session.state["limits"] = revised.model_dump()
            if session.state["phase"] == "done" and revised.iterations > session.state["iteration"]:
                session.state["phase"] = "refine"
                session.state["low_improvement_streak"] = 0
                session.state.pop("termination_reason", None)
            session.persist()
        elif any(
            v is not None for v in (iterations_arg, max_calls_arg, session_seconds_arg)
        ) or getattr(args, "preset", None):
            revised_data = session.limits.model_dump()
            if getattr(args, "preset", None):
                pvals = preset_config(args.preset)
                revised_data["iterations"] = max(
                    revised_data["iterations"], int(pvals["iterations"])
                )
                revised_data["calls"] = max(revised_data["calls"], int(pvals["calls"]))
                revised_data["seconds"] = max(revised_data["seconds"], float(pvals["seconds"]))
                session.state["preset"] = args.preset
            if iterations_arg is not None:
                revised_data["iterations"] = iterations_arg
            if max_calls_arg is not None:
                revised_data["calls"] = max_calls_arg
            if session_seconds_arg is not None:
                revised_data["seconds"] = session_seconds_arg
            revised = Limits.model_validate(revised_data)
            if (
                revised.tokens < session.usage.tokens
                or revised.calls < session.usage.calls
                or revised.dollars < session.usage.dollars
            ):
                raise ValueError("revised limits cannot be lower than already consumed resources")
            session.limits = revised
            session.state["limits"] = revised.model_dump()
            if session.state["phase"] == "done" and (
                revised.iterations > session.state["iteration"]
                or session.state.get("termination_reason")
                in ("resource_budget_reached", "improvement_plateau")
            ):
                if revised.iterations <= session.state["iteration"]:
                    revised.iterations = session.state["iteration"] + 1
                    session.limits = revised
                    session.state["limits"] = revised.model_dump()
                session.state["phase"] = "refine"
                session.state["low_improvement_streak"] = 0
                session.state.pop("termination_reason", None)
            session.persist()
        if args.reference:
            result = concept(
                session.state["prompt"],
                args.reference,
                args.session / "references",
                profile=session.state["profile"],
            )
            session.state["references"] = ["references/" + p["path"] for p in result["references"]]
            ref_mode = (
                "multi-view-reference" if len(session.state["references"]) > 1 else "user-reference"
            )
            session.state["reference_mode"] = ref_mode
            session.state["reference_status"] = _reference_status(
                args.session, session.state["references"], ref_mode
            )
            if session.state["phase"] == "concept-uncertain":
                session.state["phase"] = "plan"
            session.persist()
        return session.run()
    if not args.prompt.strip() and args.action == "generate":
        raise ValueError("generate requires a nonempty --prompt")

    # Resolve preset and explicit ceiling overrides (preset sets defaults, CLI flags override).
    default_iters = (
        int(preset_vals["iterations"]) if getattr(args, "preset", None) else defaults.iterations
    )
    default_calls = int(preset_vals["calls"]) if getattr(args, "preset", None) else defaults.calls
    default_secs = (
        float(preset_vals["seconds"]) if getattr(args, "preset", None) else defaults.session_seconds
    )
    limits = Limits(
        iterations=iterations_arg if iterations_arg is not None else default_iters,
        calls=max_calls_arg if max_calls_arg is not None else default_calls,
        dollars=args.max_cost,
        input_price=args.input_price,
        output_price=args.output_price,
        seconds=session_seconds_arg if session_seconds_arg is not None else default_secs,
        completion_tokens=16384,
        tokens=4_000_000 if backend in ("codex", "antigravity") else 2_000_000,
        max_output_bytes=500_000_000 if backend in ("codex", "antigravity") else 250_000_000,
        quality_threshold=float(
            profile.get("acceptance_threshold", preset_vals["quality_threshold"])
        ),
        min_improvement=float(preset_vals["min_improvement"]),
        plateau_patience=int(preset_vals["plateau_patience"]),
    )
    if args.limits:
        limits = Limits.model_validate_json(args.limits.read_text(encoding="utf-8"))
    shape = tuple(int(v) for v in args.shape.split(",")) if args.shape else (args.resolution,) * 3
    if len(shape) != 3 or any(n > limits.max_grid_axis or n < 1 for n in shape):
        raise ValueError("grid exceeds configured resolution budget")
    if backend == "api" and (
        limits.dollars <= 0 or limits.input_price <= 0 or limits.output_price <= 0
    ):
        raise ValueError("API mode requires configured max-cost, input-price and output-price")
    if (args.output / "session.json").exists():
        raise ValueError("session exists; use resume --session or a different output")
    refs: list[str] = []
    if concept_mode_arg == "reference" and not args.reference:
        raise ValueError("--concept-mode reference requires at least one --reference image")
    if concept_mode_arg == "none" and args.reference:
        raise ValueError("--concept-mode none cannot be combined with --reference")
    if args.reference:
        metadata = concept(args.prompt, args.reference, args.output / "references", profile=profile)
        refs = ["references/" + p["path"] for p in metadata["references"]]
        ref_mode = "multi-view-reference" if len(refs) > 1 else "user-reference"
        initial_phase = "plan"
    elif concept_mode_arg == "none":
        ref_mode = "text-only"
        initial_phase = "plan"
    else:
        ref_mode = "generated-concept"
        initial_phase = "concept"

    ref_status = (
        _reference_status(args.output, refs, ref_mode)
        if initial_phase == "plan"
        else {
            "mode": ref_mode,
            "verified": False,
            "image_count": 0,
            "files": [],
        }
    )
    import os

    min_iters = min(int(preset_vals["minimum_iterations"]), limits.iterations)
    state = {
        "version": 3,
        "generation_mode": generation_mode,
        "tenant_id": os.environ.get("VOXEL_FORGE_TENANT_ID", "local"),
        "owner_id": os.environ.get("VOXEL_FORGE_USER_ID", "local-dev"),
        "prompt": args.prompt,
        "preset": preset_name,
        "profile": profile,
        "shape": list(shape),
        "references": refs,
        "reference_mode": ref_mode,
        "reference_status": ref_status,
        "limits": limits.model_dump(),
        "usage": Usage().model_dump(),
        "iteration": 1,
        "minimum_iterations": min_iters,
        "first_pass_score": None,
        "current_score": None,
        "best_score": -1,
        "best_iteration": None,
        "score_history": [],
        "low_improvement_streak": 0,
        "active_refinement_objective": "",
        "evaluations": [],
        "phase": initial_phase,
        "image_cost": args.image_cost,
        "status": "created",
        "backend": backend,
        "provider_model": model_id,
        "category": args.category,
        "required_components": args.components.split(",") if args.components else [],
        "animated_components": args.animated.split(",") if args.animated else [],
        "export_profile": args.export_profile,
    }
    if args.action == "refine":
        if not args.model:
            raise ValueError("refine requires --model")
        if generation_mode == "low_poly":
            from voxel_forge.lowpoly.model import load_lowpoly, save_lowpoly

            lp_model = load_lowpoly(args.model)
            save_lowpoly(lp_model, args.output / "model.lowpoly.json")
            save_lowpoly(lp_model, args.output / "initial.lowpoly.json")
            atomic_json(
                args.output / "plan.json",
                {"source": "local low-poly model", "description": lp_model.description},
            )
        else:
            model = load(args.model)
            save(model, args.output / "model.voxel.json")
            save(model, args.output / "initial.voxel.json")
            state["shape"] = list(model.shape)
            atomic_json(
                args.output / "plan.json",
                {"source": "local model", "description": model.description},
            )
        state["phase"] = "render"
        state["commands"] = []
        atomic_json(args.output / "commands.json", [])
    atomic_json(args.output / "session.json", state)
    event(
        "generation_started",
        generation_mode=generation_mode,
        provider=backend,
        preset=preset_name,
        session=str(args.output.resolve()),
    )
    if generation_mode == "low_poly":
        from voxel_forge.lowpoly.orchestrator import LowPolySession

        return LowPolySession(args.output, provider).run()
    return Session(args.output, provider).run()
