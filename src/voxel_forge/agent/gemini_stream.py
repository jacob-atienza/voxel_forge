"""Official SDK streaming transport; validated payloads remain atomic upstream."""

from __future__ import annotations

import json
import time
from pathlib import Path

from google import genai
from google.genai import types

from voxel_forge.agent.normalize import parse_json_payload, strip_code_fence
from voxel_forge.events import event


def native_schema(value: object) -> dict:
    """Small wire grammar; full recursive engine contract stays in prompt/validator.

    Gemini's constrained decoder cannot serve the full recursive command union,
    and partial property schemas cause its tool-call decoder to mangle or
    stringify nested fields inside untyped objects. Keeping document untyped
    lets Gemini emit native JSON objects/arrays while our boundary normalizer
    and Pydantic validator enforce the full contract.
    """
    return {
        "type": "object",
        "properties": {"document": {"type": "object", "additionalProperties": True}},
        "required": ["document"],
        "additionalProperties": False,
    }


def decode_arguments(arguments: dict) -> dict:
    """Native arguments are already JSON objects. Legacy envelopes remain strict."""
    if set(arguments) == {"document"} and isinstance(arguments["document"], dict):
        return arguments["document"]
    if set(arguments) == {"payload"} and isinstance(arguments["payload"], str):
        text = strip_code_fence(arguments["payload"])
        try:
            result = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Invalid structured provider payload at character {error.pos}: "
                "expected one complete JSON object; trailing or malformed data was rejected"
            ) from None
    else:
        result = arguments
    if not isinstance(result, dict):
        raise ValueError("Structured provider response must be an object")
    return result


def stream_tool(
    key: str,
    model: str,
    timeout: float,
    name: str,
    schema: dict,
    instructions: str,
    context: dict,
    images: list[Path],
    max_tokens: int,
    reasoning: str | None = None,
) -> tuple[dict, dict]:
    from voxel_forge.agent.health import record

    started = time.monotonic()
    client = genai.Client(
        api_key=key,
        http_options=types.HttpOptions(
            api_version="v1beta",
            timeout=int(timeout * 1000),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    parts = [types.Part.from_text(text=json.dumps(context, separators=(",", ":")))]
    for image in images:
        import base64

        from voxel_forge.agent.providers import image_input

        data = base64.b64decode(image_input(image)["image_url"]["url"].split(",", 1)[1])
        parts.append(types.Part.from_bytes(data=data, mime_type="image/jpeg"))
    config = types.GenerateContentConfig(
        system_instruction=instructions
        + "\nReturn one complete, valid JSON object matching the engine schema below. "
        "Do not wrap it in a 'document' or 'payload' envelope, and do not include markdown "
        "fences or extra prose.\nEngine schema:\n" + json.dumps(schema, separators=(",", ":")),
        response_mime_type="application/json",
        max_output_tokens=max_tokens,
        thinking_config=types.ThinkingConfig(
            thinking_level=types.ThinkingLevel(reasoning or "low")
        ),
    )
    calls = []
    text_parts: list[str] = []
    truncated = False
    usage: dict = {}
    first = None
    chunks = 0
    try:
        event("provider_progress", status="waiting", stage=name)
        for chunk in client.models.generate_content_stream(
            model=model, contents=types.Content(role="user", parts=parts), config=config
        ):
            chunks += 1
            if first is None:
                first = time.monotonic() - started
            event(
                "provider_progress",
                status="receiving",
                stage=name,
                chunks=chunks,
                elapsed_seconds=round(time.monotonic() - started, 2),
            )
            chunk_calls = getattr(chunk, "function_calls", None)
            if chunk_calls:
                calls.extend(chunk_calls)
            chunk_text = getattr(chunk, "text", None)
            if isinstance(chunk_text, str) and chunk_text:
                text_parts.append(chunk_text)
            for candidate in getattr(chunk, "candidates", None) or ():
                reason = str(getattr(candidate, "finish_reason", "") or "")
                if "MAX_TOKENS" in reason:
                    truncated = True
            if chunk.usage_metadata:
                u = chunk.usage_metadata
                usage = {
                    "input_tokens": u.prompt_token_count or 0,
                    "cached_input_tokens": u.cached_content_token_count or 0,
                    "output_tokens": (u.candidates_token_count or 0)
                    + (u.thoughts_token_count or 0),
                    "reasoning_tokens": u.thoughts_token_count or 0,
                }
        if truncated and not calls:
            raise ValueError(
                "Gemini output truncated at max_output_tokens; "
                "reduce command count or increase completion_tokens"
            )
        if len(calls) == 1 and calls[0].name == name and calls[0].args:
            result = decode_arguments(calls[0].args)
        elif text_parts:
            result = parse_json_payload("".join(text_parts))
        else:
            raise ValueError("Gemini stream did not return a valid JSON response")
        usage.update(
            first_response_seconds=first,
            total_seconds=time.monotonic() - started,
            stream_chunks=chunks,
        )
        record(model, "healthy", time.monotonic() - started)
        return result, usage
    except Exception as error:
        event("provider_diagnostic", detail=str(error).replace(key, "[redacted]")[:1500])
        code = getattr(error, "code", None)
        status = (
            "overloaded"
            if code == 503
            else "timeout"
            if "timeout" in type(error).__name__.lower()
            else "error"
        )
        record(model, status, time.monotonic() - started)
        event("provider_progress", status=status, stage=name)
        if isinstance(error, ValueError):
            raise
        code = getattr(error, "code", None)
        raise ValueError(
            f"Gemini {status}: request failed ({code or type(error).__name__}); "
            "no retry or model fallback attempted"
        ) from None
    finally:
        client.close()
