import json
from pathlib import Path

import pytest

from voxel_forge.core.commands import apply, command_adapter
from voxel_forge.core.grid import load
from voxel_forge.mesh.mesher import mesh_project, metrics


@pytest.mark.parametrize(
    "name,voxels,triangles", [("slime-reactor", 54532, 4700), ("campus-tree", 35905, 1762)]
)
def test_authored_histories_replay_deterministically(name, voxels, triangles):
    root = Path(__file__).resolve().parents[2]
    initial = load(root / "examples" / (name + ".initial.json"))
    commands = []
    for suffix in (".commands.json", ".refine-02.json"):
        commands.extend(
            json.loads((root / "examples" / (name + suffix)).read_text(encoding="utf-8"))
        )
    first = apply(initial, command_adapter.validate_python(commands))
    second = apply(initial, command_adapter.validate_python(commands))
    assert first.digest() == second.digest()
    result = metrics(first, mesh_project(first))
    assert result["occupied_voxels"] == voxels and result["triangles"] == triangles
