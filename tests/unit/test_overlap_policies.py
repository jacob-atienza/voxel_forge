"""Overlap policies preserve attributes, ownership, transactions and deterministic errors."""

import json
from pathlib import Path

import pytest

from voxel_forge.core.commands import apply, command_adapter, preflight, sanitize_commands_for_apply
from voxel_forge.core.grid import Project, load


def batch(commands):
    return command_adapter.validate_python(commands)


def add(component="A", policy="merge", palette=0):
    return {
        "op": "add",
        "component": component,
        "palette": palette,
        "overlap": policy,
        "selection": {"kind": "box", "minimum": [1, 1, 1], "maximum": [3, 3, 3]},
    }


def test_merge_keep_replace_strict():
    model = apply(
        Project(name="test", palette=["#112233", "#445566"]),
        batch(
            [
                {"op": "create_component", "name": "A"},
                {"op": "create_component", "name": "B", "animated": True},
                add(),
            ]
        ),
    )
    digest = model.digest()
    merged = preflight(model, batch([add(palette=1)]))
    assert merged.digest() == digest
    kept = preflight(model, batch([add("B", "keep")]))
    assert not kept.components["B"].cells
    with pytest.raises(ValueError, match="target='B'"):
        preflight(model, batch([add("B")]))
    with pytest.raises(ValueError, match="policy='error'"):
        preflight(model, batch([add(policy="error")]))
    replaced = preflight(model, batch([add("B", "replace")]))
    assert not replaced.components["A"].cells
    assert replaced.components["B"].animated
    assert model.digest() == digest


def test_sanitizer_cannot_steal_target_ownership():
    model = apply(
        Project(name="test", palette=["#112233", "#445566"]),
        batch(
            [
                {"op": "create_component", "name": "A"},
                {"op": "create_component", "name": "B"},
                add(),
            ]
        ),
    )
    commands = batch([add("B", "error")])
    result, repaired = sanitize_commands_for_apply(
        model, commands, allowed_replace_components={"A"}
    )
    assert repaired == 0
    with pytest.raises(ValueError):
        apply(model, result)


def test_saved_failure_is_genuine_cross_component_conflict():
    root = Path("tests/fixtures/overlap-failure")
    model = load(root / "initial.json")
    commands = batch(json.loads((root / "commands.json").read_text()))
    before = model.digest()
    for _ in range(2):
        with pytest.raises(ValueError, match=r"command 7 .*target='Glass_Tube'.*Metal_Stand"):
            preflight(model, commands)
    assert model.digest() == before
