"""Boundary normalization and error formatting for LLM provider payloads."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

ECHOED_CONTEXT_KEYS = frozenset(
    {
        "asset_category",
        "grid_shape",
        "reference_mode",
        "required_components",
        "animated_components",
        "art_profile",
        "prompt",
        "image_roles",
        "engineering_validation",
    }
)


def strip_code_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        match = re.match(r"^```(?:json)?\s*\r?\n(.*?)\r?\n```\s*$", stripped, re.DOTALL)
        if match:
            return match.group(1).strip()
    return stripped


def parse_json_payload(raw: Any) -> dict[str, Any]:
    """Parse a structured JSON object from provider tool arguments or text envelopes."""
    current = raw
    for _ in range(3):
        if isinstance(current, dict):
            if set(current) == {"payload"}:
                current = current["payload"]
                continue
            if set(current) == {"document"} and isinstance(current["document"], (dict, str)):
                current = current["document"]
                continue
            return current
        if isinstance(current, str):
            text = strip_code_fence(current)
            try:
                current = json.loads(text)
                continue
            except json.JSONDecodeError:
                start = text.find("{")
                if start != -1:
                    try:
                        decoded, _ = json.JSONDecoder().raw_decode(text, start)
                        current = decoded
                        continue
                    except json.JSONDecodeError:
                        pass
                raise ValueError("provider returned malformed JSON payload") from None
        break
    raise ValueError("provider returned a non-object structured payload")


def unwrap_llm_container(value: Any) -> Any:
    """Decode stringified JSON containers or unquoted bracketed lists from LLM fields."""
    if not isinstance(value, str):
        return value
    text = strip_code_fence(value)
    if not text:
        return value
    try:
        decoded = json.loads(text)
        if isinstance(decoded, (list, dict)):
            return decoded
    except json.JSONDecodeError:
        pass
    if text.startswith("[") and text.endswith("]") and "{" not in text and '"' not in text:
        inner = text[1:-1].strip()
        if not inner:
            return []
        return [item.strip().strip("'") for item in inner.split(",") if item.strip()]
    return value


def unwrap_string_list(value: Any) -> Any:
    """Unwrap a container or wrap a single non-empty string into a one-element list."""
    unwrapped = unwrap_llm_container(value)
    if isinstance(unwrapped, str) and unwrapped.strip():
        return [unwrapped.strip()]
    return unwrapped


def coerce_none_fields(
    data: Any, *, list_fields: tuple[str, ...] = (), dict_fields: tuple[str, ...] = ()
) -> Any:
    """Coerce explicit null values on optional container fields to empty lists/dicts."""
    if not isinstance(data, dict):
        return data
    cleaned = dict(data)
    for key in list_fields:
        if key in cleaned and cleaned[key] is None:
            cleaned[key] = []
    for key in dict_fields:
        if key in cleaned and cleaned[key] is None:
            cleaned[key] = {}
    return cleaned


def _normalize_span(lo: float | int, hi: float | int, step: int) -> tuple[int, int]:
    ia, ib = int(round(lo)), int(round(hi))
    if ia > ib:
        ia, ib = ib, ia
    if ia == ib:
        ib = ia + step
    return ia, ib


def normalize_selection_dict(selection: Any) -> Any:
    """Normalize unambiguous LLM coordinate slips (swapped min/max, 0-thickness) at boundary."""
    if not isinstance(selection, dict):
        return selection
    sel = dict(selection)
    kind = sel.get("kind")
    step = sel.get("step", 1)
    step = step if isinstance(step, int) and step >= 1 else 1
    if kind in ("box", "panel"):
        lo, hi = sel.get("minimum"), sel.get("maximum")
        if (
            isinstance(lo, (list, tuple))
            and isinstance(hi, (list, tuple))
            and len(lo) == 3
            and len(hi) == 3
        ):
            new_lo, new_hi = list(lo), list(hi)
            expand = step if kind == "box" else 1
            for i in range(3):
                if isinstance(lo[i], (int, float)) and isinstance(hi[i], (int, float)):
                    new_lo[i], new_hi[i] = _normalize_span(lo[i], hi[i], expand)
            sel["minimum"], sel["maximum"] = new_lo, new_hi
    elif kind == "cylinder":
        start, end = sel.get("start"), sel.get("end")
        if isinstance(start, (int, float)) and isinstance(end, (int, float)):
            sel["start"], sel["end"] = _normalize_span(start, end, step)
    elif kind == "combine" and isinstance(sel.get("selections"), list):
        sel["selections"] = [normalize_selection_dict(item) for item in sel["selections"]]
    elif kind == "repeat" and isinstance(sel.get("selection"), dict):
        sel["selection"] = normalize_selection_dict(sel["selection"])
    return sel


def normalize_commands_list(commands: Any) -> Any:
    """Normalize selection dicts inside an LLM-generated command list."""
    if not isinstance(commands, list):
        return commands
    return [
        {**cmd, "selection": normalize_selection_dict(cmd["selection"])}
        if isinstance(cmd, dict) and isinstance(cmd.get("selection"), dict)
        else cmd
        for cmd in commands
    ]


def strip_echoed_context_keys(data: Any) -> Any:
    """Remove harmless echoed prompt-context keys from top-level LLM response objects."""
    if not isinstance(data, dict):
        return data
    return {k: v for k, v in data.items() if k not in ECHOED_CONTEXT_KEYS}


def format_validation_error(error: Exception, max_chars: int = 1000) -> str:
    """Format Pydantic ValidationError concisely without doc URLs or huge input dumps."""
    if not isinstance(error, ValidationError):
        return str(error)[:max_chars]
    lines = [f"{error.error_count()} validation error(s):"]
    for item in error.errors(include_url=False):
        loc = ".".join(str(part) for part in item.get("loc", ())) or "<root>"
        msg = item.get("msg", "invalid value")
        lines.append(f"- {loc}: {msg}")
    return "\n".join(lines)[:max_chars]
