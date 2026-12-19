"""Unit tests for the local development Antigravity CLI (`agy`) provider."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from voxel_forge.agent import antigravity_provider
from voxel_forge.agent.antigravity_provider import (
    AntigravityProvider,
    build_contact_sheet,
    cli_environment,
    parse_antigravity_response,
    parse_models_output,
    select_default_model,
)
from voxel_forge.agent.providers import create_provider, resolve_auto_backend
from voxel_forge.agent.registry import ModelSpec, public_registry, resolve
from voxel_forge.agent.settings import settings
from voxel_forge.billing.accounting import cost
from voxel_forge.billing.analytics import session_analytics
from voxel_forge.config import AppConfig


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> AntigravityProvider:
    monkeypatch.setattr(antigravity_provider, "antigravity_path", lambda: "agy")
    monkeypatch.setattr(
        antigravity_provider,
        "discovered_models",
        lambda _exe=None: [
            {"id": "gemini-4-neon-high", "display_name": "Gemini Neon (High)", "priority": 0},
            {"id": "gemini-4-neon-low", "display_name": "Gemini Neon (Low)", "priority": 1},
            {
                "id": "gemini-4-hydrogen-low",
                "display_name": "Gemini Hydrogen (Low)",
                "priority": 2,
            },
        ],
    )
    monkeypatch.delenv("VOXEL_FORGE_ANTIGRAVITY_MODEL", raising=False)
    monkeypatch.delenv("VOXEL_FORGE_ANTIGRAVITY_EFFORT", raising=False)
    return AntigravityProvider()


def test_parent_runtime_environment_is_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", "parent-conv")
    monkeypatch.setenv("ANTIGRAVITY_CSRF_TOKEN", "secret-csrf")
    monkeypatch.setenv("ANTIGRAVITY_LS_ADDRESS", "127.0.0.1:9999")
    monkeypatch.setenv("ANTIGRAVITY_ENABLED", "true")
    monkeypatch.setenv("UNRELATED_APP_SETTING", "retained")
    env = cli_environment()
    assert "ANTIGRAVITY_CONVERSATION_ID" not in env
    assert "ANTIGRAVITY_CSRF_TOKEN" not in env
    assert "ANTIGRAVITY_LS_ADDRESS" not in env
    assert env["ANTIGRAVITY_ENABLED"] == "true"
    assert env["UNRELATED_APP_SETTING"] == "retained"


def test_parse_models_output_and_response_usage_clamping() -> None:
    raw_models = (
        "Fetching available models...\n"
        "gemini-4-neon-high\tGemini Neon (High)\n"
        "gemini-4-hydrogen-low\tGemini Hydrogen (Low)\n"
        "gemini-4-neon-high\tDuplicate\n"
    )
    models = parse_models_output(raw_models)
    assert [m["id"] for m in models] == ["gemini-4-neon-high", "gemini-4-hydrogen-low"]
    assert models[0]["display_name"] == "Gemini Neon (High)"

    # Real agy responses can report cache_read_tokens > input_tokens across internal tool turns.
    stdout = json.dumps(
        {
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "num_turns": 2,
            "structured_output": {"payload": json.dumps({"ok": True})},
            "usage": {
                "input_tokens": 26727,
                "output_tokens": 207,
                "thinking_tokens": 108,
                "cache_read_tokens": 51938,
                "total_tokens": 26934,
            },
        }
    )
    parsed = parse_antigravity_response(stdout)
    assert parsed["conversation_id"] == "conv-123"
    assert parsed["turns"] == 2
    u = parsed["usage"]
    assert u["input_tokens"] == 26727
    assert u["cached_input_tokens"] == 26727
    assert u["uncached_input_tokens"] == 0
    assert u["output_tokens"] == 207
    assert u["reasoning_tokens"] == 108
    assert u["total_tokens"] == 26934


def test_structured_cli_contract_and_image_staging(
    provider: AntigravityProvider, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    image = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), "red").save(image)

    def execute(args, **kwargs):
        assert "--output-format" in args and args[args.index("--output-format") + 1] == "json"
        assert "--json-schema" in args
        assert "--disable-slash-commands" in args
        assert "--sandbox" in args
        assert "--model" in args and args[args.index("--model") + 1] == "gemini-4-neon-low"
        assert kwargs["env"].get("ANTIGRAVITY_CONVERSATION_ID") is None
        workdir = Path(kwargs["cwd"])
        assert (workdir / "request.txt").is_file()
        assert (workdir / "images" / "image-00.png").is_file()
        assert "image-00.png" in (workdir / "request.txt").read_text(encoding="utf-8")
        out = json.dumps(
            {
                "conversation_id": "conv-abc",
                "status": "SUCCESS",
                "num_turns": 2,
                "structured_output": {"payload": json.dumps({"observed": "red"})},
                "usage": {
                    "input_tokens": 250,
                    "cache_read_tokens": 100,
                    "output_tokens": 40,
                    "thinking_tokens": 15,
                },
            }
        )
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(subprocess, "run", execute)
    result, usage = provider.tool("probe", {}, "Describe the image", {}, [image], 100)
    assert result == {"observed": "red"}
    assert usage["total_tokens"] == 290
    assert usage["cached_input_tokens"] == 100
    assert usage["reasoning_tokens"] == 15
    assert usage["turns"] == 2


def test_default_model_preference_and_multi_image_contact_sheet(
    provider: AntigravityProvider, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert (
        select_default_model(
            [
                {"id": "gemini-4-neon-high"},
                {"id": "gemini-4-neon-low"},
                {"id": "gemini-4-hydrogen-medium"},
            ]
        )
        == "gemini-4-neon-low"
    )
    assert select_default_model([{"id": "custom-model"}]) == "custom-model"

    imgs = []
    for name, color in (("front.png", "red"), ("rear.png", "green"), ("side.png", "blue")):
        p = tmp_path / name
        Image.new("RGB", (64, 64), color).save(p)
        imgs.append(p)

    sheet = build_contact_sheet(imgs, tmp_path / "sheet.png", tile_size=128)
    assert sheet.is_file()
    with Image.open(sheet) as im:
        assert im.width > 200 and im.height > 200

    def execute(args, **kwargs):
        workdir = Path(kwargs["cwd"])
        assert (workdir / "images" / "contact-sheet.png").is_file()
        assert not (workdir / "images" / "image-00.png").exists()
        assert "contact-sheet.png" in args[args.index("-p") + 1]
        out = json.dumps(
            {
                "conversation_id": "conv-sheet",
                "status": "SUCCESS",
                "num_turns": 2,
                "structured_output": {"payload": json.dumps({"views": 3})},
                "usage": {"input_tokens": 200, "output_tokens": 30},
            }
        )
        return subprocess.CompletedProcess(args, 0, out, "")

    monkeypatch.setattr(subprocess, "run", execute)
    res, _ = provider.tool("eval", {}, "Evaluate views", {}, imgs, 100)
    assert res == {"views": 3}


def test_verify_and_timeout_errors(
    provider: AntigravityProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kw: subprocess.CompletedProcess(
            args, 0, "Gemini Models\tFive Hour Limit Remaining\t96%\n", ""
        ),
    )
    provider.verify()

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kw: subprocess.CompletedProcess(args, 1, "", "not signed in"),
    )
    with pytest.raises(ValueError, match="agy login"):
        provider.verify()

    def _timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("agy", 1)

    monkeypatch.setattr(subprocess, "run", _timeout)
    with pytest.raises(ValueError, match="resumed"):
        provider.request("test", [])


def test_persistent_session_resume_and_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(antigravity_provider, "antigravity_path", lambda: "agy")
    monkeypatch.setattr(antigravity_provider, "discovered_models", lambda _exe=None: [])

    calls: list[list[str]] = []

    def _fake_run(args, **kwargs):
        calls.append(list(args))
        if "--conversation" in args and len(calls) == 3:
            return SimpleNamespace(returncode=1, stdout="", stderr="resume failed")
        out = json.dumps(
            {
                "conversation_id": "conv_xyz",
                "status": "SUCCESS",
                "num_turns": 1,
                "structured_output": {"payload": json.dumps({"ok": True})},
                "usage": {"input_tokens": 100, "output_tokens": 20},
            }
        )
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    monkeypatch.setattr(antigravity_provider.subprocess, "run", _fake_run)
    prov = AntigravityProvider(persistent_session=True)

    assert prov.request("first", []) == {"ok": True}
    assert "--conversation" not in calls[0]
    assert prov.last_conversation_id == "conv_xyz"

    assert prov.request("second", []) == {"ok": True}
    assert "--conversation" in calls[1]
    assert calls[1][calls[1].index("--conversation") + 1] == "conv_xyz"

    assert prov.request("third", []) == {"ok": True}
    assert "--conversation" in calls[2]
    assert "--conversation" not in calls[3]


def test_native_concept_image_copied_and_outside_rejected(
    provider: AntigravityProvider, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    home = tmp_path / "agy-home"
    brain = home / "brain" / "conv-1"
    brain.mkdir(parents=True)
    image = brain / "concept_raw.jpg"
    Image.new("RGB", (32, 32), "green").save(image)
    monkeypatch.setenv("VOXEL_FORGE_ANTIGRAVITY_HOME", str(home))
    monkeypatch.setattr(
        provider, "request", lambda *a, **kw: {"image_path": str(image), "description": "concept"}
    )
    result = provider.generate_concept("Tree", tmp_path / "project", {})
    assert result["mode"] == "generated"
    assert result["provider"] == "antigravity-native-imagegen"
    assert (tmp_path / "project" / "concept.png").is_file()
    assert result["references"][0]["sha256"]

    outside = tmp_path / "outside.png"
    Image.new("RGB", (8, 8), "blue").save(outside)
    monkeypatch.setattr(provider, "request", lambda *a, **kw: {"image_path": str(outside)})
    with pytest.raises(ValueError, match="accessible"):
        provider.generate_concept("Tree", tmp_path / "rejected", {})


def test_development_vs_production_policy_and_registry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="antigravity"):
        AppConfig(
            env="production",
            debug=False,
            diagnostic_endpoints=False,
            expose_internals=False,
            provider_mode="antigravity",
            auth_mode="bearer",
            auth_secret="a-very-long-production-secret-key",
        )

    prod_cfg = AppConfig(
        env="production",
        debug=False,
        diagnostic_endpoints=False,
        expose_internals=False,
        provider_mode="api",
        auth_mode="bearer",
        auth_secret="a-very-long-production-secret-key",
    )
    with pytest.raises(ValueError, match="antigravity"):
        create_provider("antigravity", app_config=prod_cfg)

    model = ModelSpec(
        key="unsafe-agy",
        provider="antigravity",
        model="auto",
        display_name="Local Antigravity",
        environments=["production"],
        verified=True,
        capabilities=["image_input", "tools"],
    )
    assert model.status("production") != "available"

    fake_agy = tmp_path / "agy.exe"
    fake_agy.write_text("", encoding="utf-8")
    monkeypatch.setenv("ANTIGRAVITY_ENABLED", "true")
    monkeypatch.setenv("VOXEL_FORGE_ANTIGRAVITY", str(fake_agy))
    dev_registry = public_registry("development")
    dev_keys = {m["key"] for m in dev_registry["models"] if m["available"]}
    assert {
        "local-antigravity",
        "antigravity-fast",
        "antigravity-balanced",
        "antigravity-craft",
    }.issubset(dev_keys)
    assert any(p["provider"] == "antigravity" for p in dev_registry["providers"])
    assert resolve("local-antigravity", "development").provider == "antigravity"
    assert resolve("antigravity-fast", "development").model == "gemini-4-hydrogen-medium"
    prod_keys = {m["key"] for m in public_registry("production")["models"]}
    assert not (
        {"local-antigravity", "antigravity-fast", "antigravity-balanced", "antigravity-craft"}
        & prod_keys
    )

    monkeypatch.setenv("DEFAULT_MODEL_PROVIDER", "antigravity")
    for key in ("VOXEL_FORGE_API_BASE", "VOXEL_FORGE_API_KEY", "VOXEL_FORGE_MODEL"):
        monkeypatch.delenv(key, raising=False)
    assert resolve_auto_backend(AppConfig.for_environment("development")) == "antigravity"

    cfg_file = tmp_path / "voxel-forge.toml"
    cfg_file.write_text('[generation]\nprovider="antigravity"\niterations=2\n', encoding="utf-8")
    assert settings(cfg_file).provider == "antigravity"


def test_accounting_and_analytics_treat_antigravity_as_subscription(tmp_path: Path) -> None:
    assert cost({"uncached_input_tokens": 1000}, {}, "antigravity") == 0.0
    session_dir = tmp_path / "agy-session"
    session_dir.mkdir()
    (session_dir / "session.json").write_text(
        json.dumps(
            {
                "backend": "antigravity",
                "provider_model": "gemini-4-neon-high",
                "status": "awaiting-human-visual-review",
                "usage": {"calls": 1, "started": 1794943575, "total_elapsed_seconds": 12.0},
                "provider_usage": [
                    {
                        "stage": "submit_modeling_plan",
                        "input_tokens": 5000,
                        "cached_input_tokens": 2000,
                        "output_tokens": 400,
                    }
                ],
                "evaluations": [{"iteration": 1, "score": 8.6}],
                "best_score": 8.6,
            }
        ),
        encoding="utf-8",
    )
    row = session_analytics(session_dir)
    assert row["provider"] == "antigravity"
    assert row["actual_provider_charge_usd"] is None
    assert row["actual_charge_source"] == "subscription-not-api"
