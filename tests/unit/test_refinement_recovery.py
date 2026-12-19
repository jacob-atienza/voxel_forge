"""Saved refinement replay and best-snapshot recovery without network."""

import json
from pathlib import Path

import pytest

from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import load


def test_saved_refinement_inherits_material_transactionally():
    folder = Path("tests/fixtures/material-refinement")
    before = load(folder / "before.json")
    digest = before.digest()
    commands = json.loads((folder / "commands.json").read_text())
    after = apply(before, command_adapter.validate_python(commands))
    cell = next(c for c in after.components["liquid"].cells if c.position == (30, 30, 30))
    assert cell.material == "liquid"
    assert before.digest() == digest
    commands.append(
        {
            "op": "add",
            "component": "liquid",
            "material": "not-defined",
            "selection": {"kind": "voxels", "positions": [[1, 1, 1]]},
        }
    )
    with pytest.raises(ValueError, match="unknown palette index or material"):
        apply(before, command_adapter.validate_python(commands))
    assert before.digest() == digest


def test_recovery_restores_best_before_export(tmp_path):
    from voxel_forge.agent.orchestrator import Session
    from voxel_forge.core.grid import save
    from voxel_forge.core.snapshots import Workspace

    folder = Path("tests/fixtures/material-refinement")
    model = load(folder / "before.json")
    path = tmp_path / "model.voxel.json"
    save(model, path)
    workspace = Workspace(path)
    workspace.snapshot("best")
    original = model.digest()
    commands = command_adapter.validate_python(json.loads((folder / "commands.json").read_text()))
    workspace.apply(commands)
    session = Session.__new__(Session)
    session.directory = tmp_path
    session.model_path = path
    session.state = {
        "best_iteration": 1,
        "failed_phase": "apply",
        "commands": [],
        "best_commands": [],
    }
    session.persist = lambda: None
    session.validate_constraints = lambda model: None

    def exported():
        assert load(path).digest() == original
        assert session.state["phase"] == "export"
        return {"status": "exported"}

    session._execute = exported
    assert session.recover_valid_delivery(ValueError("command 1: conflict")) == {
        "status": "exported"
    }
    assert session.state["review_status"] == "needs-review"
    assert session.state["technical_failures"][0]["phase"] == "apply"


def test_production_recovery_message_hides_commands():
    from voxel_forge.web.server import recovery_message

    data = {"last_error": "command 7: overlap secret component", "recovered_from_failure": True}
    message = recovery_message(data)
    assert "exports are available" in message
    assert "command" not in message
    data["export_error"] = "internal exporter path"
    assert "Retry export" in recovery_message(data)
