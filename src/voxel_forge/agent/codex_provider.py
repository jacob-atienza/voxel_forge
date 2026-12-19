"""Supported Codex CLI provider using existing login and native image generation.

No authentication file is read. Requests run with image/text input and structured
output, with shell, browser and connected-app tools disabled. Only the parent
engine edits voxel geometry. Runtime daemon variables must not leak into a child
CLI invocation launched from the Codex app itself.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from voxel_forge.core.grid import atomic_json

RUNTIME_VARIABLES = {
    "CODEX_THREAD_ID",
    "CODEX_SESSION_ID",
    "CODEX_TOOL_CALL_ID",
    "CODEX_PERMISSION_PROFILE",
    "CODEX_DAEMON_SHUTDOWN_FILE",
    "CODEX_DAEMON_SHUTDOWN_SOCKET",
    "CODEX_CI",
}


def cli_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in RUNTIME_VARIABLES}


def codex_path() -> str:
    executable = os.environ.get("VOXEL_FORGE_CODEX") or shutil.which("codex")
    if not executable or not Path(executable).is_file():
        raise ValueError(
            "Codex CLI not found. Install Codex and run codex login, or configure an API provider."
        )
    return executable


def discovered_models() -> list[dict[str, Any]]:
    """Use the CLI's account-scoped model discovery cache; a real request verifies access."""
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    path = home / "models_cache.json"
    if not path.is_file():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        {
            "id": m["slug"],
            "priority": m.get("priority", 999),
            "modalities": m.get("input_modalities", []),
        }
        for m in raw.get("models", [])
        if "slug" in m and "image" in m.get("input_modalities", [])
    ]


def verify_images(images: list[Path]) -> None:
    """Confirm every image attachment exists and is a readable raster image before calling."""
    for path in images:
        if not path.is_file():
            raise ValueError(f"missing image attachment: {path}")
        try:
            with Image.open(path) as img:
                img.verify()
        except (OSError, UnidentifiedImageError, ValueError) as error:
            raise ValueError(f"unreadable image attachment {path}: {error}") from error


def _extract_usage_fields(raw: dict[str, Any]) -> dict[str, int]:
    inp = int(raw.get("input_tokens", raw.get("prompt_tokens", 0)) or 0)
    out = int(raw.get("output_tokens", raw.get("completion_tokens", 0)) or 0)
    cached = int(raw.get("cached_input_tokens", 0) or 0)
    reasoning = int(raw.get("reasoning_output_tokens", raw.get("reasoning_tokens", 0)) or 0)
    cached = min(max(0, cached), max(0, inp))
    reasoning = min(max(0, reasoning), max(0, out))
    return {
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "uncached_input_tokens": max(0, inp - cached),
        "output_tokens": out,
        "reasoning_tokens": reasoning,
        "total_tokens": inp + out,
    }


def parse_codex_events(stdout: str) -> dict[str, Any]:
    """Parse Codex JSONL output safely without double-counting cumulative or duplicate events.

    Handles:
    - Single or multi-turn `turn.completed` events
    - Repeated/duplicate `turn.completed` events (same turn_id or consecutive identical usage)
    - Explicit cumulative `turn.completed` events (`cumulative: true`)
    - `token_count` events containing cumulative `total_token_usage`
    """
    thread_id: str | None = None
    event_types: list[str] = []
    seen_turn_ids: set[str] = set()
    turn_usages: list[dict[str, int]] = []
    cumulative_usage: dict[str, int] | None = None
    in_turn = False
    completed_in_turn = False
    last_raw_turn_usage: dict[str, Any] | None = None

    for line in stdout.splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        etype = entry.get("type")
        if etype == "thread.started" and entry.get("thread_id"):
            thread_id = str(entry["thread_id"])
        elif etype == "turn.started":
            in_turn = True
            completed_in_turn = False
        elif etype == "token_count":
            info = entry.get("info")
            if isinstance(info, dict) and isinstance(info.get("total_token_usage"), dict):
                cumulative_usage = _extract_usage_fields(info["total_token_usage"])
        elif etype == "thread.usage" and isinstance(entry.get("usage"), dict):
            cumulative_usage = _extract_usage_fields(entry["usage"])
        elif etype == "turn.completed":
            raw_usage = entry.get("usage")
            if isinstance(raw_usage, dict) and raw_usage:
                turn_id = entry.get("turn_id") or entry.get("id")
                if turn_id is not None:
                    tid = str(turn_id)
                    if tid in seen_turn_ids:
                        continue
                    seen_turn_ids.add(tid)
                elif completed_in_turn and raw_usage == last_raw_turn_usage:
                    continue
                elif not in_turn and raw_usage == last_raw_turn_usage and turn_usages:
                    continue
                last_raw_turn_usage = raw_usage
                completed_in_turn = True
                in_turn = False
                parsed = _extract_usage_fields(raw_usage)
                if entry.get("cumulative") or raw_usage.get("cumulative"):
                    cumulative_usage = parsed
                else:
                    turn_usages.append(parsed)
        if item := entry.get("item"):
            if isinstance(item, dict):
                event_types.append(str(item.get("type", "unknown")))

    if cumulative_usage is not None:
        final = dict(cumulative_usage)
        turns = max(1, len(turn_usages)) if turn_usages else 1
    elif turn_usages:
        final = {
            "input_tokens": sum(u["input_tokens"] for u in turn_usages),
            "cached_input_tokens": sum(u["cached_input_tokens"] for u in turn_usages),
            "uncached_input_tokens": sum(u["uncached_input_tokens"] for u in turn_usages),
            "output_tokens": sum(u["output_tokens"] for u in turn_usages),
            "reasoning_tokens": sum(u["reasoning_tokens"] for u in turn_usages),
            "total_tokens": sum(u["total_tokens"] for u in turn_usages),
        }
        turns = len(turn_usages)
    else:
        final = {
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "uncached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
        }
        turns = 0

    return {
        "thread_id": thread_id,
        "turns": turns,
        "usage": final,
        "event_types": event_types,
    }


class CodexProvider:
    billable = False
    backend = "codex"

    def __init__(
        self,
        model: str | None = None,
        timeout: float = 300,
        *,
        persistent_session: bool | None = None,
    ):
        self.executable = codex_path()
        self.timeout = timeout
        self.persistent_session = (
            os.environ.get("VOXEL_FORGE_CODEX_PERSISTENT", "").strip().lower()
            in ("1", "true", "yes")
            if persistent_session is None
            else persistent_session
        )
        self.models = discovered_models()
        if model and self.models and model not in [m["id"] for m in self.models]:
            raise ValueError("requested Codex model was not returned by CLI model discovery")
        self.model = model or (
            min(self.models, key=lambda m: m["priority"])["id"] if self.models else None
        )
        self.last_usage: dict[str, int] = {}
        self.last_events: list[str] = []
        self.last_thread_id: str | None = None
        self.last_turns: int = 0

    def discover(self) -> list[str]:
        return [m["id"] for m in self.models]

    def verify(self) -> None:
        result = subprocess.run(
            [self.executable, "login", "status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=cli_environment(),
            timeout=20,
        )
        if result.returncode:
            raise ValueError("Codex is not signed in. Run codex login once, then retry generation.")
        if "chatgpt" not in (result.stdout + result.stderr).lower():
            raise ValueError(
                "Codex must use ChatGPT login for this backend. API-key logins require "
                "the api backend with explicit spending/pricing limits."
            )

    def request(self, prompt: str, images: list[Path], *, image_generation: bool = False) -> dict:
        if images:
            verify_images(images)
        envelope = {
            "type": "object",
            "properties": {"payload": {"type": "string"}},
            "required": ["payload"],
            "additionalProperties": False,
        }
        with tempfile.TemporaryDirectory(prefix="voxel-forge-codex-") as temp:
            directory = Path(temp)
            schema = directory / "response-schema.json"
            result_path = directory / "response.json"
            atomic_json(schema, envelope)

            def _build_args(resume_id: str | None) -> list[str]:
                base = [self.executable, "exec"]
                if resume_id:
                    base += ["resume", resume_id]
                base += [
                    "--ignore-user-config",
                    *([] if self.persistent_session else ["--ephemeral"]),
                    "--skip-git-repo-check",
                    "--sandbox",
                    "read-only",
                    "--disable",
                    "shell_tool",
                    "--disable",
                    "apps",
                    "--disable",
                    "browser_use",
                    "--disable",
                    "computer_use",
                    "--json",
                    "--output-schema",
                    str(schema),
                    "--output-last-message",
                    str(result_path),
                    "-C",
                    str(directory),
                ]
                base += ["--enable" if image_generation else "--disable", "image_generation"]
                if self.model:
                    base += ["--model", self.model]
                for image in images:
                    base += ["--image", str(image.resolve())]
                base += ["-"]
                return base

            use_resume = (
                self.last_thread_id
                if (self.persistent_session and self.last_thread_id and not image_generation)
                else None
            )
            args = _build_args(use_resume)
            try:
                result = subprocess.run(
                    args,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=cli_environment(),
                    timeout=self.timeout,
                )
                if use_resume and (
                    result.returncode or not result_path.is_file() or not result_path.stat().st_size
                ):
                    # Fall back cleanly to a fresh session if resuming a thread fails.
                    self.last_thread_id = None
                    result = subprocess.run(
                        _build_args(None),
                        input=prompt,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        env=cli_environment(),
                        timeout=self.timeout,
                    )
            except subprocess.TimeoutExpired as error:
                raise ValueError(
                    "Codex exceeded the request time budget; generation can be resumed"
                ) from error
            parsed_events = parse_codex_events(result.stdout)
            self.last_usage = parsed_events["usage"]
            self.last_events = parsed_events["event_types"]
            self.last_thread_id = parsed_events["thread_id"]
            self.last_turns = parsed_events["turns"]
            if result.returncode or not result_path.is_file() or not result_path.stat().st_size:
                # Provider output may contain private context: do not copy stderr or raw events.
                raise ValueError(
                    f"Codex request failed (exit {result.returncode}); "
                    "check codex login status and account usage limits"
                )
            from voxel_forge.agent.normalize import parse_json_payload

            envelope_result = json.loads(result_path.read_text(encoding="utf-8"))
            payload = parse_json_payload(envelope_result)
            if not isinstance(payload, dict):
                raise ValueError("Codex returned a non-object payload")
            return payload

    def tool(
        self,
        name: str,
        schema: dict,
        instructions: str,
        context: dict,
        images: list[Path],
        max_tokens: int,
    ) -> tuple[dict, dict]:
        prompt = (
            "You are the modeling inference provider inside Voxel Forge. "
            "Do not use any tools, execute code, inspect files or delegate. "
            "Return one JSON object in the payload string conforming to the schema. "
            "The application validates and executes commands itself.\n"
            f"Stage: {name}\n{instructions}\n"
            f"Schema: {json.dumps(schema, separators=(',', ':'))}\n"
            f"Context: {json.dumps(context, separators=(',', ':'))}"
        )
        payload = self.request(prompt, images)
        if len(json.dumps(payload)) > max_tokens * 20:
            raise ValueError("structured response exceeded configured output size allowance")
        u = self.last_usage
        usage = {
            "prompt_tokens": u.get("input_tokens", 0),
            "completion_tokens": u.get("output_tokens", 0),
            "input_tokens": u.get("input_tokens", 0),
            "cached_input_tokens": u.get("cached_input_tokens", 0),
            "uncached_input_tokens": u.get("uncached_input_tokens", 0),
            "output_tokens": u.get("output_tokens", 0),
            "reasoning_tokens": u.get("reasoning_tokens", 0),
            "total_tokens": u.get("total_tokens", 0),
            "turns": max(1, self.last_turns),
        }
        return payload, usage

    def generate_concept(
        self,
        prompt: str,
        output: Path,
        profile: dict,
        references: list[Path] | None = None,
        *,
        image_cost: float = 0.0,
        max_cost: float = 0.0,
    ) -> dict:
        import hashlib

        output.mkdir(parents=True, exist_ok=True)
        instructions = (
            "Use the native image_gen image generation tool to create one NEW isolated "
            "asset concept image. You MUST call image_gen; do not draw with code, reuse an old "
            "image, or return only a description. Request a single concept board with coherent "
            "front, side, rear, and three-quarter views of the SAME asset, matching component "
            "proportions and colors. Neutral light background, matte voxel art, no labels, no "
            "environment, clear silhouette and readable mechanical/decorative details. "
            "Do not use shell, browser, apps or delegate. The tool saves the result under "
            "the Codex generated_images directory. In your final payload JSON return "
            '{"image_path":"absolute path returned by image_gen","description":"design summary"}. '
            "Report the actual saved image path from the tool result.\n"
            f"Asset prompt: {prompt}\nArt direction: {json.dumps(profile, separators=(',', ':'))}"
        )
        started = time.time()
        payload = self.request(instructions, references or [], image_generation=True)
        source = Path(payload["image_path"]).resolve()
        home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).resolve()
        if not source.is_relative_to(home / "generated_images") or not source.is_file():
            raise ValueError(
                "native image tool did not return an accessible generated image artifact"
            )
        if source.stat().st_mtime < started - 5:
            raise ValueError(
                "native concept response referenced an older image; a fresh image is required"
            )
        with Image.open(source) as image:
            image.verify()
        dest = output / "concept.png"
        with Image.open(source) as image:
            image.save(dest, format="PNG")
        result = {
            "mode": "generated",
            "provider": "codex-native-imagegen",
            "prompt": instructions,
            "model": None,
            "model_id_status": "native image tool does not expose a model ID",
            "modeling_model": self.model,
            "parameters": {"views": "single coherent multiview board"},
            "description": payload.get("description", ""),
            "provider_usage": self.last_usage,
            "native_event_types": self.last_events,
            "reserved_cost": 0,
            "api_calls": 0,
            "references": [
                {"path": dest.name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
            ],
        }
        atomic_json(output / "concept.json", result)
        return result
