import json
import subprocess
import sys


def run(*args):
    return subprocess.run(
        [sys.executable, "-m", "voxel_forge.cli", *map(str, args)], capture_output=True, text=True
    )


def test_cli_edit_workflow(tmp_path):
    path = tmp_path / "m.json"
    assert run("create", "--name", "test", "--model", path).returncode == 0
    command_file = tmp_path / "commands.json"
    command_file.write_text(
        json.dumps(
            [
                {"op": "create_component", "name": "Body"},
                {
                    "op": "add",
                    "component": "Body",
                    "selection": {"kind": "box", "minimum": [0, 0, 0], "maximum": [3, 3, 3]},
                },
            ]
        )
    )
    assert run("apply", "--model", path, "--commands", command_file).returncode == 0
    result = run("inspect", "--model", path)
    assert json.loads(result.stdout)["occupied_voxels"] == 27
    assert run("snapshot", "--model", path, "--name", "good").returncode == 0
    assert run("restore", "--model", path, "--name", "missing").returncode == 2
    assert run("create", "--name", "test", "--model", path).returncode == 2


def test_schema():
    result = run("schema")
    assert result.returncode == 0
    assert "discriminator" in result.stdout
