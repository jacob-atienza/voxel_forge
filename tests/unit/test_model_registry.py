"""Production model choices expose names, never backend configuration."""

from voxel_forge.agent.registry import public_registry, resolve


def test_gemini_production_selection(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-secret")
    result = public_registry("production")
    assert any(m["key"] == "gemini-flash" for m in result["models"])
    assert result["providers"] == []
    assert "test-only-secret" not in str(result)
    assert "pricing_version" not in str(result)
    assert resolve("gemini-flash", "production").model == "gemini-3.8-flash"


def test_missing_credentials_hidden(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert not public_registry("production")["models"]


def test_serve_defaults_to_development_despite_environment(monkeypatch):
    from voxel_forge.cli import parser

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("VOXEL_FORGE_ENV", "production")
    assert parser().parse_args(["serve"]).env == "development"
    assert parser().parse_args(["serve", "--env", "production"]).env == "production"


def test_codex_is_never_production_model(monkeypatch):
    from voxel_forge.agent.registry import ModelSpec

    model = ModelSpec(
        key="unsafe",
        provider="codex",
        model="auto",
        display_name="Local",
        environments=["production"],
        verified=True,
        capabilities=["image_input", "tools"],
    )
    assert model.status("production") != "available"
