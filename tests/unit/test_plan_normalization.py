"""Safe local singleton normalization does not weaken command validation."""

from voxel_forge.agent.planner import ModelingPlan


def test_json_encoded_plan_containers_preserve_design():
    import json
    from pathlib import Path

    plan = json.loads(Path("examples/slime-reactor.plan.json").read_text())
    expected = ModelingPlan.model_validate(plan)
    for field in ("components", "palette", "materials", "attachments", "initial_commands"):
        plan[field] = json.dumps(plan[field])
    assert ModelingPlan.model_validate(plan) == expected


def test_container_normalization_keeps_contract_validation_strict():
    import json
    from pathlib import Path

    import pytest
    from pydantic import ValidationError

    original = json.loads(Path("examples/slime-reactor.plan.json").read_text())
    for update in (
        {"components": None},
        {"asset_category": "general"},
        {"palette": '"red"'},
        {"materials": "[]"},
        {"initial_commands": '[{"op":"invalid-op"}]'},
        {"initial_commands": "[] trailing"},
    ):
        with pytest.raises(ValidationError):
            ModelingPlan.model_validate({**original, **update})


def test_plan_prompt_explains_provider_contract_errors():
    from voxel_forge.agent.orchestrator import _plan_instructions

    instructions = _plan_instructions({})
    assert "never null" in instructions
    assert "not an output field" in instructions
    assert "correct all last_error diagnostics" in instructions


def test_prose_singleton_keeps_original_paragraph():
    text = "Base at Z=0. Tube centered above the stand."
    assert ModelingPlan.preserve_single_prose_item(text) == [text]
    assert ModelingPlan.preserve_single_prose_item([text]) == [text]
    assert ModelingPlan.preserve_single_prose_item(123) == 123


def test_missing_detail_notes_default_without_weakening_geometry():
    import json
    from pathlib import Path

    import pytest
    from pydantic import ValidationError

    plan = json.loads(Path("examples/slime-reactor.plan.json").read_text())
    plan.pop("mechanical_details", None)
    plan.pop("decorative_details", None)
    model = ModelingPlan.model_validate(plan)
    assert model.mechanical_details == []
    assert model.decorative_details == []
    assert model.initial_commands
    required = ModelingPlan.model_json_schema()["required"]
    assert "mechanical_details" not in required
    assert "decorative_details" not in required
    assert "initial_commands" in required
    plan["initial_commands"] = [{"op": "invalid-op"}]
    with pytest.raises(ValidationError):
        ModelingPlan.model_validate(plan)


def test_missing_visual_objectives_does_not_invalidate_geometry():
    import json
    from pathlib import Path

    plan = json.loads(Path("examples/slime-reactor.plan.json").read_text())
    plan.pop("visual_objectives", None)
    validated = ModelingPlan.model_validate(plan)
    assert validated.visual_objectives == []
    assert validated.initial_commands
    assert "visual_objectives" not in ModelingPlan.model_json_schema()["required"]
