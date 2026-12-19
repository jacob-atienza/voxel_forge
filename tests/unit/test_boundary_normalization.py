"""Tests for LLM boundary normalization, provider payload parsing, and retry/recovery."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from voxel_forge.agent import orchestrator
from voxel_forge.agent.budgets import Limits, Usage
from voxel_forge.agent.evaluator import Evaluation, Refinement
from voxel_forge.agent.gemini_stream import native_schema
from voxel_forge.agent.normalize import (
    format_validation_error,
    normalize_commands_list,
    parse_json_payload,
    strip_echoed_context_keys,
    unwrap_llm_container,
)
from voxel_forge.agent.planner import ModelingPlan
from voxel_forge.core.grid import Project, atomic_json, save
from voxel_forge.core.operations import Box, Cylinder
from voxel_forge.core.snapshots import Workspace


def test_parse_json_payload_handles_fences_envelopes_and_trailing_data():
    assert parse_json_payload({"payload": '```json\r\n{"a": 1}\r\n```'}) == {"a": 1}
    assert parse_json_payload({"payload": '{"a": 2} trailing prose'}) == {"a": 2}
    assert parse_json_payload({"document": {"a": 3}}) == {"a": 3}
    assert parse_json_payload({"a": 4}) == {"a": 4}
    with pytest.raises(ValueError, match="malformed JSON"):
        parse_json_payload({"payload": "not json at all"})


def test_unwrap_llm_container_handles_unquoted_lists_and_fences():
    assert unwrap_llm_container("[base_box, reinforcement_frame, latch_mechanism]") == [
        "base_box",
        "reinforcement_frame",
        "latch_mechanism",
    ]
    assert unwrap_llm_container('```json\n["a", "b"]\n```') == ["a", "b"]
    assert unwrap_llm_container("[32,32,32]") == [32, 32, 32]


def test_modeling_plan_accepts_stringified_metadata_and_swapped_or_inclusive_boxes():
    base = json.loads(Path("examples/slime-reactor.plan.json").read_text(encoding="utf-8"))
    base["component_hierarchy"] = "[ReactorBase, GlassChamber]"
    base["effective_artistic_resolution"] = "[32,32,32]"
    base["animatable_components"] = "ReactorCore"
    base["attachments"] = None
    base["initial_commands"] = [
        {"op": "create_component", "name": "ReactorBase"},
        {
            "op": "add",
            "component": "ReactorBase",
            "selection": {
                "kind": "box",
                "minimum": [16, 16, 4],
                "maximum": [10, 16, 8],
                "step": 2,
            },
        },
        {
            "op": "add",
            "component": "ReactorBase",
            "selection": {
                "kind": "cylinder",
                "center": [12, 12],
                "radius": 2,
                "start": 8,
                "end": 8,
                "step": 2,
            },
        },
    ]
    plan = ModelingPlan.model_validate(base)
    assert plan.component_hierarchy == ["ReactorBase", "GlassChamber"]
    assert plan.effective_artistic_resolution == (32, 32, 32)
    assert plan.animatable_components == ["ReactorCore"]
    assert plan.attachments == {}
    box_sel = plan.initial_commands[1].selection  # type: ignore[union-attr]
    assert box_sel.minimum == (10, 16, 4) and box_sel.maximum == (16, 18, 8)
    cyl_sel = plan.initial_commands[2].selection  # type: ignore[union-attr]
    assert cyl_sel.start == 8 and cyl_sel.end == 10

    # Core primitives remain strictly half-open when called directly.
    with pytest.raises(ValidationError):
        Box(minimum=(0, 0, 0), maximum=(0, 2, 2))
    with pytest.raises(ValidationError):
        Cylinder(center=(2, 2), radius=1, start=4, end=4)


def test_nested_combine_repeat_normalization():
    cmds = normalize_commands_list(
        [
            {
                "op": "add",
                "component": "Body",
                "selection": {
                    "kind": "combine",
                    "mode": "union",
                    "selections": [
                        {
                            "kind": "box",
                            "minimum": [-24, -24, 20],
                            "maximum": [-24, 8, 22],
                            "step": 2,
                        },
                        {
                            "kind": "repeat",
                            "step": [4, 0, 0],
                            "count": 2,
                            "selection": {
                                "kind": "box",
                                "minimum": [8, 8, 2],
                                "maximum": [4, 10, 4],
                            },
                        },
                    ],
                },
            }
        ]
    )
    children = cmds[0]["selection"]["selections"]
    assert children[0]["maximum"] == [-22, 8, 22]
    assert children[1]["selection"]["minimum"] == [4, 8, 2]
    assert children[1]["selection"]["maximum"] == [8, 10, 4]


def test_evaluation_and_refinement_normalize_string_containers():
    ev = Evaluation.model_validate(
        {
            "silhouette": "ok",
            "proportions": "ok",
            "component_completeness": "ok",
            "materials_and_color": "ok",
            "craftsmanship": "ok",
            "spatial_coherence": "ok",
            "gameplay_readability": "ok",
            "multiple_angles": "ok",
            "animation_readiness": "ok",
            "criticisms": "single criticism",
            "corrections": '["fix rear"]',
            "score": 8.0,
        }
    )
    assert ev.criticisms == ["single criticism"]
    assert ev.corrections == ["fix rear"]

    ref = Refinement.model_validate(
        {
            "target_components": "Body",
            "explanation": "fix",
            "commands": json.dumps(
                [
                    {
                        "op": "add",
                        "component": "Body",
                        "selection": {"kind": "box", "minimum": [2, 2, 2], "maximum": [2, 4, 4]},
                    }
                ]
            ),
        }
    )
    assert ref.target_components == ["Body"]
    assert ref.commands[0].selection.maximum == (3, 4, 4)  # type: ignore[union-attr]


def test_native_schema_keeps_document_untyped_without_defs():
    wire = native_schema(ModelingPlan.model_json_schema())
    doc = wire["properties"]["document"]
    assert doc["type"] == "object"
    assert doc["additionalProperties"] is True
    assert "$defs" not in json.dumps(wire)


def test_ask_reconciles_tokens_on_validation_error_and_strips_echoed_keys(tmp_path):
    class BadThenGoodProvider:
        backend = "gemini"
        billable = False
        model = "gemini-3.1-flash-lite"
        timeout = 60.0

        def tool(self, name, schema, instructions, context, images, max_tokens):
            return {
                "asset_category": "general",
                "target_components": ["Body"],
                "explanation": "bad command",
                "commands": [{"op": "invalid"}],
            }, {"input_tokens": 500, "output_tokens": 100}

    atomic_json(
        tmp_path / "session.json",
        {
            "limits": Limits(calls=3, tokens=100_000).model_dump(),
            "usage": Usage().model_dump(),
            "shape": [16, 16, 16],
            "provider_model": "gemini-3.1-flash-lite",
        },
    )
    session = orchestrator.Session(tmp_path, BadThenGoodProvider())  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="validation error"):
        session.ask("apply_targeted_refinement", {}, "test", {}, [])
    # Reserved byte estimate (~50k) must have been reconciled down to actual 600 tokens.
    assert session.usage.tokens == 600
    assert session.usage.calls == 1

    cleaned = strip_echoed_context_keys({"asset_category": "general", "name": "crate"})
    assert cleaned == {"name": "crate"}


def test_prepare_initial_plan_adds_matte_and_missing_create_components(tmp_path):
    base = json.loads(Path("examples/slime-reactor.plan.json").read_text(encoding="utf-8"))
    base["materials"] = {"metal": {"name": "Metal"}}
    base["components"] = [{"name": "Body", "purpose": "main", "bounds": [[2, 2, 2], [6, 6, 6]]}]
    base["initial_commands"] = [
        {
            "op": "add",
            "component": "Body",
            "material": "metal",
            "selection": {"kind": "box", "minimum": [2, 2, 2], "maximum": [6, 6, 6]},
        }
    ]
    atomic_json(tmp_path / "plan.json", base)
    plan, model, _ = orchestrator.prepare_initial_plan(tmp_path, (32, 32, 32), [])
    assert "matte" in plan.materials
    assert plan.initial_commands[0].op == "create_component"
    assert model.name == plan.name


def test_apply_retries_before_falling_back_to_recover_valid_delivery(tmp_path):
    model = Project(name="retry-test")
    path = tmp_path / "model.voxel.json"
    save(model, path)
    Workspace(path).snapshot("best")

    class RetryProvider:
        backend = "codex"
        billable = False
        model = "test"
        timeout = 60.0

    atomic_json(
        tmp_path / "session.json",
        {
            "limits": Limits(calls=5).model_dump(),
            "usage": Usage().model_dump(),
            "shape": [16, 16, 16],
            "phase": "refine",
            "best_iteration": 1,
            "best_commands": [],
        },
    )
    session = orchestrator.Session(tmp_path, RetryProvider())  # type: ignore[arg-type]
    attempts = []

    def fake_execute():
        attempts.append(1)
        if len(attempts) == 1:
            session.state["failed_phase"] = "apply"
            session.state["phase"] = "refine"
            raise ValueError("command 0 (add): overlap at (1, 1, 1)")
        return {"status": "awaiting-human-visual-review"}

    session._execute = fake_execute  # type: ignore[method-assign]
    result = session.run()
    assert result == {"status": "awaiting-human-visual-review"}
    assert len(attempts) == 2


def test_format_validation_error_strips_pydantic_urls():
    try:
        Box(minimum=(0, 0, 0), maximum=(0, 1, 1))
    except ValidationError as err:
        formatted = format_validation_error(err)
        assert "errors.pydantic.dev" not in formatted
        assert "1 validation error(s):" in formatted
