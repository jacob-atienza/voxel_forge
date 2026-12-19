from voxel_forge.agent.budgets import Limits
from voxel_forge.agent.health import read, record
from voxel_forge.agent.registry import public_registry, resolve
from voxel_forge.agent.settings import preset_config


def test_lite_registry_and_standard(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setenv("VOXEL_FORGE_HEALTH_DB", str(tmp_path / "health.sqlite"))
    model = resolve("gemini-flash-lite", "production")
    assert model.model == "gemini-3.1-flash-lite"
    assert Limits().completion_tokens == 16384
    assert preset_config("standard")["iterations"] == 3
    result = public_registry("production")
    assert len(result["models"]) == 2
    assert result["models"][0]["estimated_credits"]["standard"] == 7
    record(model.model, "overloaded", 2)
    assert read(model.model)["failures"] == 1
    record(model.model, "healthy", 1)
    assert read(model.model)["failures"] == 0
