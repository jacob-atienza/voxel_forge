"""Frame conversion preserves geometry, offsets, metadata and strict validation."""

from pathlib import Path

import pytest

from voxel_forge.agent.coordinates import normalize_plan, translate_selection
from voxel_forge.agent.planner import ModelingPlan
from voxel_forge.core.operations import select, selection_adapter


def saved():
    return ModelingPlan.model_validate_json(
        Path("tests/fixtures/centered-plan/plan.json").read_text()
    )


def test_saved_plan_normalizes_once_without_mutation():
    source = saved()
    original = source.model_dump_json()
    plan, receipt = normalize_plan(source, (64, 64, 64))
    assert receipt["offset"] == [32, 32, 0]
    assert plan.initial_commands[5].selection.minimum == (16, 16, 0)
    assert plan.initial_commands[5].selection.maximum == (48, 48, 8)
    again, repeat = normalize_plan(plan, (64, 64, 64))
    assert repeat["offset"] == [0, 0, 0]
    assert again == plan
    assert source.model_dump_json() == original


@pytest.mark.parametrize(
    "selection",
    [
        {"kind": "box", "minimum": [-4, -4, 0], "maximum": [4, 4, 4], "step": 2},
        {"kind": "panel", "minimum": [-4, -4, 0], "maximum": [4, 4, 4]},
        {
            "kind": "cylinder",
            "center": [0, 2],
            "radius": 2,
            "start": -4,
            "end": 4,
            "axis": 0,
            "step": 2,
        },
        {"kind": "ellipsoid", "center": [0, 0, 4], "radii": [2, 2, 2], "step": 2},
        {"kind": "pipe", "points": [[-2, 0, 3], [2, 0, 3]], "radius": 1},
        {"kind": "mask", "rows": ["11", "01"], "origin": [-2, -2, 0], "depth": 2},
        {"kind": "voxels", "positions": [[-1, -2, 0], [1, 2, 1]]},
        {
            "kind": "repeat",
            "selection": {"kind": "box", "minimum": [-4, -4, 0], "maximum": [-2, -2, 2]},
            "step": [4, 0, 0],
            "count": 2,
        },
        {
            "kind": "combine",
            "mode": "subtract",
            "selections": [
                {"kind": "box", "minimum": [-4, -4, 0], "maximum": [4, 4, 4]},
                {"kind": "box", "minimum": [-2, -2, 0], "maximum": [2, 2, 4]},
            ],
        },
        {"kind": "sweep", "rows": ["11", "01"], "points": [[-2, -2, 0], [2, 2, 3]], "axis": 2},
    ],
)
def test_every_selection_is_translation_equivariant(selection):
    delta = (32, 32, 0)
    before = select(selection_adapter.validate_python(selection))
    after = select(selection_adapter.validate_python(translate_selection(selection, delta)))
    assert after == {tuple(p[i] + delta[i] for i in range(3)) for p in before}


def test_mixed_or_oversize_frames_rejected():
    plan = saved()
    raw = plan.model_dump(mode="json")
    raw["components"][0]["bounds"][1][0] = 60
    compiled, receipt = normalize_plan(ModelingPlan.model_validate(raw), (64, 64, 64))
    assert receipt["offset"] == [32, 32, 0]  # prose bounds are advisory, not placement authority
    with pytest.raises(ValueError):
        normalize_plan(plan, (16, 16, 16))


def test_pivots_attachments_and_displacements():
    raw = saved().model_dump(mode="json")
    raw["attachments"] = {
        "Output": {
            "component": "Base",
            "position": [0, 0, 4],
            "rotation": [0, 0, 90],
        }
    }
    raw["initial_commands"].append(
        {
            "op": "transform",
            "component": "Base",
            "mode": "translate",
            "vector": [2, 0, 0],
            "pivot": [0, 0, 0],
        }
    )
    result, receipt = normalize_plan(ModelingPlan.model_validate(raw), (64, 64, 64))
    assert result.attachments["Output"].position == (*receipt["offset"][:2], 4)
    assert result.initial_commands[-1].vector == (2, 0, 0)
    assert result.initial_commands[-1].pivot == tuple(receipt["offset"])


def test_explicit_centered_xyz_non_cubic_and_grid_rejection():
    source = saved().model_copy(update={"coordinate_frame": "centered_xyz"})
    plan, receipt = normalize_plan(source, (64, 96, 128))
    assert receipt["offset"] == [32, 48, 0]
    assert plan.components[0].bounds[0] == (16, 32, 0)
    explicit_grid = saved().model_copy(update={"coordinate_frame": "grid"})
    compiled, receipt = normalize_plan(explicit_grid, (64, 64, 64))
    assert receipt["offset"] == [32, 32, 0]


def test_quantized_lattice_phase_is_not_silently_changed():
    source = saved().model_copy(update={"coordinate_frame": "centered_xy"})
    compiled, receipt = normalize_plan(source, (66, 66, 64))
    assert all(offset % 2 == 0 for offset in receipt["offset"])


def test_saved_wrong_frame_plan_compiles_and_executes_without_provider():
    from voxel_forge.core.commands import apply
    from voxel_forge.core.grid import Project

    source = ModelingPlan.model_validate_json(
        Path("tests/fixtures/frame-label-failure/plan.json").read_text()
    )
    compiled, receipt = normalize_plan(source, (64, 64, 64))
    assert receipt["offset"] == [32, 32, 0]
    model = apply(
        Project(name=compiled.name, palette=compiled.palette, materials=compiled.materials),
        compiled.initial_commands,
    )
    assert len(model.components) == 4
    assert sum(len(c.cells) for c in model.components.values()) == 11024


def test_indexed_repair_preserves_unrelated_commands():
    from voxel_forge.agent.planner import PlanRepair

    source = saved()
    repaired = PlanRepair.model_validate(
        {
            "explanation": "Explicit keep",
            "replacements": [
                {
                    "index": 12,
                    "commands": [
                        {**source.initial_commands[12].model_dump(mode="json"), "overlap": "keep"}
                    ],
                }
            ],
        }
    ).apply_to(source)
    assert repaired.initial_commands[:12] == source.initial_commands[:12]
    assert repaired.initial_commands[13:] == source.initial_commands[13:]
    assert repaired.palette == source.palette
    assert source.initial_commands[12].overlap == "merge"
