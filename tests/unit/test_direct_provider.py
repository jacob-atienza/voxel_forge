"""Direct backend discovery and spend-policy regression tests; no network calls."""

import pytest

from voxel_forge.agent.direct_provider import DirectProvider


def test_openrouter_requires_free_multimodal_tools(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    monkeypatch.setenv("VOXEL_FORGE_API_FREE_ONLY", "1")
    provider = DirectProvider("openrouter", "sample:free")
    model = {
        "id": "sample:free",
        "supported_parameters": ["tools"],
        "architecture": {"input_modalities": ["text", "image"]},
        "pricing": {"prompt": "0", "completion": "0"},
    }
    monkeypatch.setattr(provider, "catalog", lambda: [model])
    provider.verify()
    assert not provider.billable
    model["pricing"]["completion"] = "0.001"
    with pytest.raises(ValueError, match="free-only"):
        provider.verify()


def test_gemini_unknown_free_tier_rejected(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setenv("VOXEL_FORGE_API_FREE_ONLY", "1")
    provider = DirectProvider("gemini", "sample")
    monkeypatch.setattr(provider, "catalog", lambda: [{"name": "models/sample"}])
    with pytest.raises(ValueError, match="generateContent"):
        provider.verify()


def test_gemini_free_tier_zero_dollar_reservation(monkeypatch):
    from voxel_forge.agent.budgets import Limits, Usage

    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setenv("VOXEL_FORGE_API_FREE_ONLY", "1")
    provider = DirectProvider("gemini", "gemini-2.5-flash")
    monkeypatch.setattr(
        provider,
        "catalog",
        lambda: [
            {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}
        ],
    )
    provider.verify()
    assert not provider.billable
    usage = Usage()
    usage.reserve(Limits(dollars=0), 100, billable=provider.billable)
    assert usage.dollars == 0
