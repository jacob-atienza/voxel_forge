import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from voxel_forge.agent import codex_provider
from voxel_forge.agent.budgets import Limits, Usage
from voxel_forge.agent.codex_provider import CodexProvider, cli_environment
from voxel_forge.agent.settings import output_directory, settings


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr(codex_provider, "codex_path", lambda: "codex")
    monkeypatch.setattr(
        codex_provider,
        "discovered_models",
        lambda: [{"id": "account-vision-model", "priority": 1, "modalities": ["text", "image"]}],
    )
    return CodexProvider()


def test_parent_runtime_environment_is_not_inherited(monkeypatch):
    monkeypatch.setenv("CODEX_THREAD_ID", "parent-thread")
    monkeypatch.setenv("CODEX_DAEMON_SHUTDOWN_SOCKET", "parent-daemon")
    monkeypatch.setenv("CODEX_HOME", "custom-home")
    monkeypatch.setenv("UNRELATED_APP_SETTING", "retained")
    env = cli_environment()
    assert "CODEX_THREAD_ID" not in env and "CODEX_DAEMON_SHUTDOWN_SOCKET" not in env
    assert env["CODEX_HOME"] == "custom-home" and env["UNRELATED_APP_SETTING"] == "retained"


def test_structured_cli_contract_and_image_input(provider, monkeypatch, tmp_path):
    image = tmp_path / "ref.png"
    Image.new("RGB", (16, 16), "red").save(image)

    def execute(args, **kwargs):
        assert "--image" in args and str(image.resolve()) in args
        assert kwargs["env"].get("CODEX_THREAD_ID") is None
        assert args[args.index("--sandbox") + 1] == "read-only"
        assert "--disable" in args and "shell_tool" in args
        path = Path(args[args.index("--output-last-message") + 1])
        path.write_text(json.dumps({"payload": json.dumps({"observed": "red"})}))
        events = json.dumps(
            {"type": "turn.completed", "usage": {"input_tokens": 25, "output_tokens": 10}}
        )
        return subprocess.CompletedProcess(args, 0, events, "")

    monkeypatch.setattr(subprocess, "run", execute)
    result, usage = provider.tool("probe", {}, "Describe the image", {}, [image], 100)
    assert result == {"observed": "red"} and usage["total_tokens"] == 35


def test_api_key_login_cannot_bypass_spending_limits(provider, monkeypatch):
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a, 0, "Logged in using an API key", ""),
    )
    with pytest.raises(ValueError, match="spending"):
        provider.verify()


def test_native_image_is_copied_into_project(provider, monkeypatch, tmp_path):
    home = tmp_path / "codex-home"
    images = home / "generated_images"
    images.mkdir(parents=True)
    image = images / "fresh.png"
    Image.new("RGB", (32, 32), "green").save(image)
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.setattr(
        provider, "request", lambda *a, **kw: {"image_path": str(image), "description": "concept"}
    )
    result = provider.generate_concept("Tree", tmp_path / "project", {})
    assert result["mode"] == "generated" and (tmp_path / "project/concept.png").is_file()
    assert result["references"][0]["sha256"]
    assert result["model"] is None  # Native tool does not expose an image model ID.


def test_old_or_outside_image_is_rejected(provider, monkeypatch, tmp_path):
    image = tmp_path / "outside.png"
    Image.new("RGB", (8, 8), "green").save(image)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    monkeypatch.setattr(provider, "request", lambda *a, **kw: {"image_path": str(image)})
    with pytest.raises(ValueError, match="accessible"):
        provider.generate_concept("Tree", tmp_path / "output", {})


def test_cli_timeout_is_actionable(provider, monkeypatch):
    def execute(*args, **kwargs):
        raise subprocess.TimeoutExpired("codex", 1)

    monkeypatch.setattr(subprocess, "run", execute)
    with pytest.raises(ValueError, match="resumed"):
        provider.request("test", [])


def test_subscription_budget_and_nonsecret_defaults(tmp_path):
    usage = Usage()
    usage.reserve(Limits(calls=1), 50, billable=False)
    assert usage.calls == 1 and usage.dollars == 0
    with pytest.raises(ValueError, match="exceeded"):
        usage.reserve(Limits(calls=1), 50, billable=False)
    config = tmp_path / "voxel-forge.toml"
    config.write_text('[generation]\nprovider="codex"\niterations=4\n')
    assert settings(config).iterations == 4
    first, second = output_directory("A charming tree"), output_directory("A charming tree")
    assert first != second and first.parent == Path("outputs")


def test_parse_codex_events_handles_cached_reasoning_duplicates_and_cumulative():
    from voxel_forge.agent.codex_provider import parse_codex_events

    # 1) Multi-turn incremental stream with a duplicate turn_id and consecutive duplicate event
    stream = "\n".join(
        [
            json.dumps({"type": "thread.started", "thread_id": "thr-123"}),
            json.dumps({"type": "turn.started"}),
            json.dumps(
                {
                    "type": "turn.completed",
                    "turn_id": "t1",
                    "usage": {
                        "input_tokens": 20000,
                        "cached_input_tokens": 12000,
                        "output_tokens": 1000,
                        "reasoning_output_tokens": 400,
                    },
                }
            ),
            # Exact duplicate turn_id must not double-count
            json.dumps(
                {
                    "type": "turn.completed",
                    "turn_id": "t1",
                    "usage": {
                        "input_tokens": 20000,
                        "cached_input_tokens": 12000,
                        "output_tokens": 1000,
                        "reasoning_output_tokens": 400,
                    },
                }
            ),
            json.dumps({"type": "turn.started"}),
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": 5000,
                        "cached_input_tokens": 3000,
                        "output_tokens": 500,
                        "reasoning_output_tokens": 100,
                    },
                }
            ),
            # Consecutive duplicate without turn.started must be ignored
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {
                        "input_tokens": 5000,
                        "cached_input_tokens": 3000,
                        "output_tokens": 500,
                        "reasoning_output_tokens": 100,
                    },
                }
            ),
        ]
    )
    parsed = parse_codex_events(stream)
    assert parsed["thread_id"] == "thr-123"
    assert parsed["turns"] == 2
    u = parsed["usage"]
    assert u["input_tokens"] == 25000
    assert u["cached_input_tokens"] == 15000
    assert u["uncached_input_tokens"] == 10000
    assert u["output_tokens"] == 1500
    assert u["reasoning_tokens"] == 500
    # Never add cached_input_tokens to input_tokens or reasoning_tokens to output_tokens
    assert u["total_tokens"] == 26500

    # 2) Cumulative token_count / cumulative turn.completed events must NOT sum cumulatively
    cum_stream = "\n".join(
        [
            json.dumps(
                {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 10000,
                            "cached_input_tokens": 5000,
                            "output_tokens": 400,
                        }
                    },
                }
            ),
            json.dumps(
                {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {
                            "input_tokens": 18000,
                            "cached_input_tokens": 11000,
                            "output_tokens": 900,
                            "reasoning_output_tokens": 200,
                        }
                    },
                }
            ),
        ]
    )
    cum_parsed = parse_codex_events(cum_stream)
    assert cum_parsed["usage"]["input_tokens"] == 18000
    assert cum_parsed["usage"]["cached_input_tokens"] == 11000
    assert cum_parsed["usage"]["uncached_input_tokens"] == 7000
    assert cum_parsed["usage"]["output_tokens"] == 900
    assert cum_parsed["usage"]["reasoning_tokens"] == 200
    assert cum_parsed["usage"]["total_tokens"] == 18900


def test_usage_reconciles_reservations_and_rejects_missing_images(provider, tmp_path):
    usage = Usage()
    limits = Limits(calls=5, tokens=500_000)
    # Conservative pre-call reservation for a multimodal prompt + 16384 completion allowance
    usage.reserve(limits, 60_000, billable=False)
    reserved = 60_000 + limits.completion_tokens
    assert usage.reserved_tokens == reserved and usage.tokens == reserved
    # Authoritative provider telemetry reconciles inflated reservation
    usage.record_actual(
        {
            "input_tokens": 24_000,
            "cached_input_tokens": 16_000,
            "output_tokens": 1_200,
            "reasoning_tokens": 300,
            "turns": 1,
        },
        reserved_count=reserved,
        tool_calls_used=12,
    )
    assert usage.input_tokens == 24_000
    assert usage.cached_input_tokens == 16_000
    assert usage.uncached_input_tokens == 8_000
    assert usage.output_tokens == 1_200
    assert usage.reasoning_tokens == 300
    assert usage.total_tokens == 25_200
    assert usage.tokens == 25_200
    assert usage.tool_calls == 12
    assert usage.token_source == "provider"

    missing = tmp_path / "missing.png"
    with pytest.raises(ValueError, match="missing image"):
        provider.request("describe", [missing])
