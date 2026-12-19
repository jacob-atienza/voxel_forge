import json
import time
from pathlib import Path

import pytest
from PIL import Image

from voxel_forge.agent import orchestrator
from voxel_forge.cli import parser
from voxel_forge.core.grid import atomic_json, load, save
from voxel_forge.mesh.mesher import mesh_project, metrics


class ScriptedProvider:
    backend = "codex"
    """Unit-test transport only. Live inference is exercised separately."""

    billable = False
    model = "unit-test-model"
    evaluations = 0

    def __init__(self, *args, **kwargs):
        self.timeout = 120
        self.evaluations = 0

    def discover(self):
        return [self.model]

    def verify(self):
        pass

    def generate_concept(self, prompt, output, profile, references=None, **kwargs):
        output.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), "green").save(output / "concept.png")
        result = {
            "mode": "generated",
            "references": [{"path": "concept.png"}],
            "provider_usage": {},
        }
        atomic_json(output / "concept.json", result)
        return result

    def tool(self, name, schema, instructions, context, images, max_tokens):
        if name == "submit_modeling_plan":
            return {
                "name": "unit-test-asset",
                "description": "Fixture",
                "proportions": "Fixture",
                "visible_surfaces": "Fixture",
                "inferred_hidden_surfaces": "Fixture",
                "symmetry": "none",
                "hollow_and_transparent_regions": "none",
                "mechanical_details": [],
                "decorative_details": [],
                "components": [
                    {"name": "Body", "purpose": "test", "bounds": [[2, 2, 2], [6, 6, 6]]}
                ],
                "spatial_constraints": ["test"],
                "visual_objectives": ["test"],
                "palette": ["#82BBA5"],
                "materials": {"matte": {"name": "Matte"}},
                "attachments": {"BaseNode": {"component": "Body", "position": [4, 4, 2]}},
                "initial_commands": [
                    {"op": "create_component", "name": "Body"},
                    {
                        "op": "add",
                        "component": "Body",
                        "selection": {"kind": "box", "minimum": [2, 2, 2], "maximum": [6, 6, 6]},
                    },
                ],
            }, {"total_tokens": 100}
        if name == "apply_targeted_refinement":
            return {
                "explanation": "Fixture targeted edit",
                "commands": [
                    {
                        "op": "add",
                        "component": "Body",
                        "selection": {"kind": "voxels", "positions": [[10, 10, 10]]},
                    }
                ],
            }, {"total_tokens": 50}
        self.evaluations += 1
        result = {
            k: "unit test assessment"
            for k in (
                "silhouette",
                "proportions",
                "component_completeness",
                "materials_and_color",
                "craftsmanship",
                "spatial_coherence",
                "gameplay_readability",
                "multiple_angles",
                "animation_readiness",
            )
        }
        result.update(
            criticisms=["unit test criticism"],
            corrections=["unit test correction"],
            score=8 if self.evaluations == 1 else 2,
            stop_refining=True,
        )
        return result, {"total_tokens": 50}


def fake_geometry(model, output, **kwargs):
    output.mkdir(parents=True)
    save(model, output / "source.voxel.json")
    for name in ("front", "rear", "left", "right", "top", "three-quarter"):
        Image.new("RGB", (16, 16), "blue").save(output / (name + ".png"))
    report = {
        "state_hash": model.digest(),
        "geometry": {"bounds": [[0, 0, 0], [1, 1, 1]], "dimensions": [1, 1, 1]},
        "settings": {},
        "exports": {},
        "mesh_metrics": metrics(model, mesh_project(model)),
    }
    atomic_json(output / "render-report.json", report)
    return report


def test_full_session_retains_best_and_replayable_commands(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestrator, "CodexProvider", ScriptedProvider)
    monkeypatch.setattr(orchestrator, "process", fake_geometry)
    import voxel_forge.config

    monkeypatch.setattr(voxel_forge.config, "blender_path", lambda: Path("blender"))
    output = tmp_path / "generated"
    args = parser().parse_args(
        [
            "generate",
            "--provider",
            "codex",
            "--prompt",
            "A new asset",
            "--iterations",
            "2",
            "--output",
            str(output),
        ]
    )
    result = orchestrator.run_cli(args)
    state = json.loads((output / "session.json").read_text())
    assert result["status"] == "awaiting-human-visual-review"
    assert state["iteration"] == 2  # A first-round stop cannot bypass minimum refinement.
    assert state["best_iteration"] == 1
    model = load(output / "model.voxel.json")
    assert sum(len(c.cells) for c in model.components.values()) == 64
    from voxel_forge.core.commands import apply, command_adapter

    replay = apply(
        load(output / "initial.voxel.json"),
        command_adapter.validate_python(json.loads((output / "commands.json").read_text())),
    )
    assert replay.digest() == model.digest()
    assert (output / "final/manifest.json").is_file() and state["usage"]["dollars"] == 0
    assert state["usage"]["calls"] == 5


def test_repeated_structured_request_uses_completed_result_cache(monkeypatch, tmp_path):
    limits = orchestrator.Limits().model_dump()
    state = {
        "limits": limits,
        "usage": orchestrator.Usage().model_dump(),
        "shape": [16] * 3,
        "provider_model": "unit-test-model",
    }
    atomic_json(tmp_path / "session.json", state)
    provider = ScriptedProvider()
    session = orchestrator.Session(tmp_path, provider)
    first = session.ask("apply_targeted_refinement", {}, "test", {}, [])
    second = session.ask("apply_targeted_refinement", {}, "test", {}, [])
    assert first == second and session.usage.calls == 1


def test_validation_documentation_url_does_not_disable_repair(tmp_path, monkeypatch):
    state = {
        "limits": orchestrator.Limits().model_dump(),
        "usage": orchestrator.Usage().model_dump(),
        "shape": [16] * 3,
        "phase": "refine",
        "failed_phase": "apply",
    }
    atomic_json(tmp_path / "session.json", state)
    session = orchestrator.Session(tmp_path, ScriptedProvider())
    calls = []

    def execute():
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("overlap at (1,2,3); see https://errors.pydantic.dev/example")
        return {"recovered": True}

    monkeypatch.setattr(session, "_execute", execute)
    assert session.run() == {"recovered": True} and len(calls) == 2

    def fail():
        raise ValueError("provider HTTP 401; check credentials")

    monkeypatch.setattr(session, "_execute", fail)
    with pytest.raises(ValueError, match="HTTP 401"):
        session.run()


def test_resume_preserves_active_time_without_charging_offline_pause(tmp_path):
    usage = orchestrator.Usage(started=time.time() - 86400, active_seconds=30)
    atomic_json(
        tmp_path / "session.json",
        {
            "limits": orchestrator.Limits(seconds=100).model_dump(),
            "usage": usage.model_dump(),
            "shape": [16] * 3,
        },
    )
    session = orchestrator.Session(tmp_path, ScriptedProvider())
    session.guard()
    session.persist()
    resumed = orchestrator.Session(tmp_path, ScriptedProvider())
    assert 30 <= resumed.elapsed() < 32


def test_refinement_cannot_remove_required_geometry_or_break_palette(tmp_path):
    from voxel_forge.core.grid import Component, Project

    atomic_json(
        tmp_path / "session.json",
        {
            "limits": orchestrator.Limits().model_dump(),
            "usage": orchestrator.Usage().model_dump(),
            "shape": [16] * 3,
            "required_components": ["Rotor"],
            "profile": {},
        },
    )
    session = orchestrator.Session(tmp_path, ScriptedProvider())
    with pytest.raises(ValueError, match="occupied geometry"):
        session.validate_constraints(
            Project(name="x", components={"Rotor": Component(name="Rotor")})
        )
    session.state["required_components"] = []
    session.state["profile"] = {"palette_restricted": True, "palette": ["#FFFFFF"]}
    with pytest.raises(ValueError, match="restricted palette"):
        session.validate_constraints(Project(name="x", palette=["#FF0000"]))


def test_adaptive_early_acceptance_and_compact_context(monkeypatch, tmp_path):
    observed_contexts: list[tuple[str, dict]] = []

    class HighQualityProvider(ScriptedProvider):
        def tool(self, name, schema, instructions, context, images, max_tokens):
            observed_contexts.append((name, context))
            if name == "evaluate_actual_geometry":
                self.evaluations += 1
                return {
                    "silhouette": "strong chunky silhouette",
                    "proportions": "balanced toy proportions",
                    "component_completeness": "complete on all sides",
                    "materials_and_color": "clean matte palette",
                    "craftsmanship": "crisp 2-voxel steps",
                    "spatial_coherence": "solid connections",
                    "gameplay_readability": "readable at scale",
                    "multiple_angles": "finished rear and sides",
                    "animation_readiness": "valid pivots",
                    "criteria_scores": {
                        "voxel_style_adherence": 9.0,
                        "silhouette_and_proportions": 8.8,
                        "artistic_craftsmanship": 8.7,
                        "concept_fidelity": 8.5,
                        "palette_and_materials": 8.6,
                        "multi_angle_completeness": 8.4,
                    },
                    "deficiencies": [],
                    "criticisms": [],
                    "corrections": [],
                    "score": 8.7,
                    "stop_refining": True,
                }, {"input_tokens": 12000, "cached_input_tokens": 8000, "output_tokens": 450}
            payload, _ = super().tool(name, schema, instructions, context, images, max_tokens)
            return payload, {
                "input_tokens": 10000,
                "cached_input_tokens": 6000,
                "output_tokens": 900,
            }

    monkeypatch.setattr(orchestrator, "CodexProvider", HighQualityProvider)
    monkeypatch.setattr(orchestrator, "process", fake_geometry)
    import voxel_forge.config

    monkeypatch.setattr(voxel_forge.config, "blender_path", lambda: Path("blender"))

    output = tmp_path / "early-accept"
    args = parser().parse_args(
        [
            "generate",
            "--provider",
            "codex",
            "--prompt",
            "A chunky lab console",
            "--preset",
            "standard",
            "--concept-mode",
            "none",
            "--output",
            str(output),
        ]
    )
    result = orchestrator.run_cli(args)
    state = json.loads((output / "session.json").read_text())
    assert result["termination_reason"] == "quality_threshold_reached"
    assert result["review_status"] == "ready-for-human-review"
    assert state["iteration"] == 1
    assert state["limits"]["iterations"] == 3 and state["limits"]["calls"] == 7
    assert state["limits"]["seconds"] == 600.0
    assert state["reference_mode"] == "text-only"
    assert state["usage"]["calls"] == 2  # plan + evaluate only (text-only)
    assert state["usage"]["total_tokens"] == 23350
    assert state["usage"]["cached_input_tokens"] == 14000
    eval_ctx = dict(observed_contexts)["evaluate_actual_geometry"]
    assert "initial_commands" not in eval_ctx["plan"]
    assert "engineering_validation" in eval_ctx


def test_plateau_detection_needs_review_and_manual_resume(monkeypatch, tmp_path):
    observed_refine: list[dict] = []

    class PlateauProvider(ScriptedProvider):
        def tool(self, name, schema, instructions, context, images, max_tokens):
            if name == "apply_targeted_refinement":
                observed_refine.append(context)
                return {
                    "objective": "add rear trim",
                    "target_components": ["Body"],
                    "explanation": "Fixture targeted edit",
                    "commands": [
                        {
                            "op": "add",
                            "component": "Body",
                            "overlap": "replace",
                            "selection": {"kind": "voxels", "positions": [[10, 10, 10]]},
                        }
                    ],
                }, {"input_tokens": 11000, "cached_input_tokens": 5000, "output_tokens": 500}
            if name == "evaluate_actual_geometry":
                prev = context.get("previous_best", {}).get("iteration")
                # Pass 1 = 7.0, Pass 2 = 7.1 (+0.1 < 0.2), Pass 3 = 7.2 (+0.1 < 0.2) -> plateau!
                # On resume (prev == 3), Pass 4 reaches 8.8 -> accepted!
                scores = {None: 7.0, 1: 7.1, 2: 7.2, 3: 8.8}
                s = scores[prev]
                return {
                    "silhouette": "good",
                    "proportions": "good",
                    "component_completeness": "good",
                    "materials_and_color": "good",
                    "craftsmanship": "good",
                    "spatial_coherence": "good",
                    "gameplay_readability": "good",
                    "multiple_angles": "good",
                    "animation_readiness": "good",
                    "criteria_scores": {
                        "voxel_style_adherence": s,
                        "silhouette_and_proportions": s,
                        "artistic_craftsmanship": s,
                        "concept_fidelity": s,
                        "palette_and_materials": s,
                        "multi_angle_completeness": s,
                    },
                    "deficiencies": (
                        []
                        if s >= 8.5
                        else [
                            {
                                "component": "Body",
                                "view_angle": "rear",
                                "problem": "minor flatness",
                                "severity": "minor",
                                "suggested_correction": "add rear trim",
                                "expected_benefit": "richer rear silhouette",
                            }
                        ]
                    ),
                    "criticisms": [] if s >= 8.5 else ["minor flatness"],
                    "corrections": [] if s >= 8.5 else ["add rear trim"],
                    "refinement_objective": "" if s >= 8.5 else "add rear trim",
                    "score": s,
                    "stop_refining": s >= 8.5,
                }, {"input_tokens": 11000, "cached_input_tokens": 5000, "output_tokens": 500}
            return super().tool(name, schema, instructions, context, images, max_tokens)

    monkeypatch.setattr(orchestrator, "CodexProvider", PlateauProvider)
    monkeypatch.setattr(orchestrator, "process", fake_geometry)
    import voxel_forge.config

    monkeypatch.setattr(voxel_forge.config, "blender_path", lambda: Path("blender"))

    output = tmp_path / "plateau-session"
    args = parser().parse_args(
        [
            "generate",
            "--provider",
            "codex",
            "--prompt",
            "A plateau test machine",
            "--preset",
            "production",
            "--output",
            str(output),
        ]
    )
    res = orchestrator.run_cli(args)
    assert res["termination_reason"] == "improvement_plateau"
    assert res["review_status"] == "needs-review"
    assert res["iteration"] == 3  # Stopped early before production ceiling of 5!
    assert res["best_score"] == 7.2
    assert observed_refine and "current_commands" not in observed_refine[0]
    assert "initial_commands" not in observed_refine[0]["plan"]

    # Manual resume with additional budget picks up from pass 3 without losing state
    resume_args = parser().parse_args(
        [
            "resume",
            "--session",
            str(output),
            "--iterations",
            "5",
            "--max-calls",
            "15",
        ]
    )
    res2 = orchestrator.run_cli(resume_args)
    assert res2["iteration"] == 4 and res2["best_score"] == 8.8
    assert res2["termination_reason"] == "quality_threshold_reached"
    assert res2["review_status"] == "ready-for-human-review"


def test_presets_and_reference_verification(monkeypatch, tmp_path):
    monkeypatch.setattr(orchestrator, "CodexProvider", ScriptedProvider)
    monkeypatch.setattr(orchestrator, "process", fake_geometry)
    import voxel_forge.config

    monkeypatch.setattr(voxel_forge.config, "blender_path", lambda: Path("blender"))

    ref1 = tmp_path / "front.png"
    ref2 = tmp_path / "side.png"
    Image.new("RGB", (24, 24), "teal").save(ref1)
    Image.new("RGB", (24, 24), "coral").save(ref2)

    output = tmp_path / "draft-multiview"
    args = parser().parse_args(
        [
            "generate",
            "--provider",
            "codex",
            "--prompt",
            "Multi view draft",
            "--preset",
            "draft",
            "--reference",
            str(ref1),
            "--reference",
            str(ref2),
            "--output",
            str(output),
        ]
    )
    res = orchestrator.run_cli(args)
    state = json.loads((output / "session.json").read_text())
    assert state["preset"] == "draft"
    assert state["limits"]["iterations"] == 1 and state["limits"]["calls"] == 3
    assert state["reference_mode"] == "multi-view-reference"
    assert state["reference_status"]["verified"] is True
    assert state["reference_status"]["image_count"] == 2
    assert res["termination_reason"] == "max_iterations_reached"
    assert res["review_status"] == "needs-review"

    # Deleting a referenced image must fail explicitly rather than proceeding silently
    (output / "references/reference-00.png").unlink()
    session = orchestrator.Session(output, ScriptedProvider())
    with pytest.raises(ValueError, match="requires verified readable reference"):
        session._verified_references()
