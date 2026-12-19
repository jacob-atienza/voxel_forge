"""Streaming transport publishes progress but never executes partial commands."""

from types import SimpleNamespace

from voxel_forge.agent.gemini_stream import stream_tool


def test_stream_payload_and_no_retries(monkeypatch):
    options = []
    events = []
    usage = SimpleNamespace(
        prompt_token_count=20,
        cached_content_token_count=5,
        candidates_token_count=10,
        thoughts_token_count=3,
    )
    chunk = SimpleNamespace(
        function_calls=[SimpleNamespace(name="submit", args={"payload": '{"ok":true}'})],
        usage_metadata=usage,
    )

    class Client:
        def __init__(self, **kwargs):
            options.append(kwargs["http_options"])
            self.models = self

        def generate_content_stream(self, **kwargs):
            return iter([chunk])

        def close(self):
            pass

    monkeypatch.setattr("voxel_forge.agent.gemini_stream.genai.Client", Client)
    monkeypatch.setattr("voxel_forge.agent.gemini_stream.event", lambda *a, **k: events.append(k))
    payload, receipt = stream_tool(
        "test-only", "gemini-3.8-flash", 20, "submit", {}, "Return ok", {}, [], 128
    )
    assert payload == {"ok": True}
    assert receipt["output_tokens"] == 13
    assert receipt["reasoning_tokens"] == 3
    assert options[0].timeout == 20000
    assert options[0].retry_options.attempts == 1
    assert [e["status"] for e in events] == ["waiting", "receiving"]


def test_native_structured_arguments_do_not_require_nested_json():
    from voxel_forge.agent.gemini_stream import decode_arguments

    payload = {"name": "crate", "initial_commands": []}
    assert decode_arguments(payload) == payload


def test_legacy_extra_data_is_rejected_without_discarding_commands():
    import pytest

    from voxel_forge.agent.gemini_stream import decode_arguments

    with pytest.raises(ValueError, match="trailing or malformed"):
        decode_arguments({"payload": '{"name":"crate"} {"initial_commands":[]} '})
    assert decode_arguments({"payload": '```json\n{"ok":true}\n```'}) == {"ok": True}


def test_lightweight_wire_grammar_keeps_engine_strict():
    import pytest

    from voxel_forge.agent.gemini_stream import native_schema
    from voxel_forge.agent.planner import ModelingPlan
    from voxel_forge.core.operations import selection_adapter

    engine = ModelingPlan.model_json_schema()
    wire = native_schema(engine)
    assert wire["properties"]["document"]["type"] == "object"
    assert "$defs" not in wire
    assert "selections" in engine["$defs"]["Combine"]["required"]
    with pytest.raises(ValueError):
        selection_adapter.validate_python({"kind": "combine", "mode": "union"})
    with pytest.raises(ValueError):
        selection_adapter.validate_python({"kind": "repeat", "step": [1, 0, 0], "count": 2})


def test_native_document_envelope():
    from voxel_forge.agent.gemini_stream import decode_arguments

    assert decode_arguments({"document": {"name": "crate", "initial_commands": []}}) == {
        "name": "crate",
        "initial_commands": [],
    }


def test_stream_native_json_mime_type_and_truncation(monkeypatch):
    import pytest

    configs = []
    usage = SimpleNamespace(
        prompt_token_count=30,
        cached_content_token_count=0,
        candidates_token_count=15,
        thoughts_token_count=2,
    )
    chunks = [
        SimpleNamespace(text='{"name": "crate", ', usage_metadata=None),
        SimpleNamespace(text='"initial_commands": []}', usage_metadata=usage),
    ]

    class Client:
        def __init__(self, **kwargs):
            self.models = self

        def generate_content_stream(self, **kwargs):
            configs.append(kwargs["config"])
            return iter(chunks)

        def close(self):
            pass

    monkeypatch.setattr("voxel_forge.agent.gemini_stream.genai.Client", Client)
    monkeypatch.setattr("voxel_forge.agent.gemini_stream.event", lambda *a, **k: None)
    payload, receipt = stream_tool(
        "test-only", "gemini-3.1-flash-lite", 20, "submit", {}, "Return json", {}, [], 128
    )
    assert configs[0].response_mime_type == "application/json"
    assert payload == {"name": "crate", "initial_commands": []}
    assert receipt["output_tokens"] == 17

    chunks[:] = [
        SimpleNamespace(
            text='{"name": "partial',
            candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
            usage_metadata=usage,
        )
    ]
    with pytest.raises(ValueError, match="truncated at max_output_tokens"):
        stream_tool(
            "test-only", "gemini-3.1-flash-lite", 20, "submit", {}, "Return json", {}, [], 128
        )
