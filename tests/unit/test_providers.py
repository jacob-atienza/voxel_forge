import time

import pytest
from PIL import Image

from voxel_forge.agent.budgets import Limits, Usage
from voxel_forge.agent.orchestrator import Session
from voxel_forge.agent.providers import CompatibleProvider, ProviderConfig
from voxel_forge.concept.generator import concept
from voxel_forge.core.commands import command_adapter
from voxel_forge.core.grid import Project, atomic_json, load, save
from voxel_forge.core.snapshots import Workspace


def test_missing_and_insecure_provider_config(monkeypatch):
    for name in ("VOXEL_FORGE_API_BASE", "VOXEL_FORGE_API_KEY", "VOXEL_FORGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValueError, match="not configured"):
        ProviderConfig.environment()
    monkeypatch.setenv("VOXEL_FORGE_API_BASE", "http://example.com/v1")
    monkeypatch.setenv("VOXEL_FORGE_API_KEY", "secret-test-key")
    monkeypatch.setenv("VOXEL_FORGE_MODEL", "discovered-test-model")
    with pytest.raises(ValueError, match="HTTPS"):
        ProviderConfig.environment()
    monkeypatch.setenv("VOXEL_FORGE_API_BASE", "https://example.com/v1")
    config = ProviderConfig.environment()
    assert "secret-test-key" not in repr(config)


def test_model_discovery_and_refusal(monkeypatch):
    config = ProviderConfig(base_url="https://example.com/v1", api_key="test", model="available")
    provider = CompatibleProvider(config)
    monkeypatch.setattr(provider, "request", lambda *a, **kw: {"data": [{"id": "available"}]})
    provider.verify()
    config.model = "absent"
    with pytest.raises(ValueError, match="discovery"):
        provider.verify()
    monkeypatch.setattr(
        provider, "request", lambda *a, **kw: {"choices": [{"message": {"refusal": "No"}}]}
    )
    with pytest.raises(ValueError, match="refused"):
        provider.tool("test", {}, "test", {}, [], 100)


def test_budget_reserves_before_request_and_survives_reload():
    limits = Limits(dollars=0.1, input_price=1, output_price=2, completion_tokens=100, calls=1)
    usage = Usage()
    usage.reserve(limits, 100)
    restored = Usage.model_validate(usage.model_dump())
    assert restored.calls == 1 and restored.tokens == 200 and restored.dollars == 0.0003
    with pytest.raises(ValueError, match="exceeded"):
        restored.reserve(limits, 1)
    with pytest.raises(ValueError):
        Usage().reserve(Limits(), 100)
    with pytest.raises(ValueError):
        Usage(started=time.time() - 3600).reserve(limits, 100)
    with pytest.raises(ValueError):
        Usage().reserve(limits, -10)


def test_manual_concept_never_needs_provider(tmp_path):
    image = tmp_path / "input.png"
    Image.new("RGB", (16, 16), "green").save(image)
    result = concept("Tree", [image], tmp_path / "concept")
    assert result["mode"] == "manual-reference" and result["paid_calls"] == 0
    assert (tmp_path / "concept/reference-00.png").is_file()
    with pytest.raises(ValueError, match="explicit"):
        concept("Tree", [], tmp_path / "blocked")


class NoProvider:
    def discover(self):
        return []

    def tool(self, *args):
        raise AssertionError("No provider call should occur")


def test_interrupted_apply_recovers_without_duplicate_geometry(tmp_path):
    model = Project(name="resume")
    path = tmp_path / "model.voxel.json"
    save(model, path)
    patch = {
        "explanation": "initial edit",
        "commands": [{"op": "create_component", "name": "Body"}],
    }
    after = Workspace(path).apply(command_adapter.validate_python(patch["commands"]))
    atomic_json(tmp_path / "pending-edit.json", patch)
    state = {
        "limits": Limits(dollars=1, input_price=1, output_price=1).model_dump(),
        "usage": Usage().model_dump(),
        "shape": [64, 64, 64],
        "prompt": "Test",
        "profile": {},
        "references": [],
        "phase": "apply",
        "iteration": 1,
        "pending_before": model.digest(),
        "pending_after": after.digest(),
        "status": "interrupted",
    }
    atomic_json(tmp_path / "session.json", state)
    session = Session(tmp_path, NoProvider())
    # Stop when the recovered state reaches render; the edit itself must not execute twice.
    original_guard = session.guard

    def guard():
        original_guard()
        if session.state["phase"] == "render":
            raise ValueError("test render boundary")

    session.guard = guard
    with pytest.raises(ValueError, match="render boundary"):
        session.run()
    assert load(path).digest() == after.digest()
    assert session.state["iteration"] == 2 and session.state["phase"] == "render"
    assert session.usage.calls == 0


def test_workspace_recovers_interrupted_commit(tmp_path):
    path = tmp_path / "m.json"
    save(Project(name="x"), path)
    w = Workspace(path)
    before = load(path)
    after = before.model_copy(update={"description": "changed"})
    digest = w.preserve(after)
    atomic_json(
        w.index,
        {
            "undo": [],
            "redo": [],
            "snapshots": {},
            "commands": [],
            "pending": {"before": before.digest(), "after": digest},
        },
    )
    assert "pending" not in w.state()
    assert load(path).description == "changed"
