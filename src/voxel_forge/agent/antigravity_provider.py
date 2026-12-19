"""Supported Antigravity CLI (`agy`) provider using existing sign-in for development.

No authentication file is read. Requests run in non-interactive print mode with
structured JSON schema output, slash commands disabled, sandboxed execution, and
an isolated temporary working directory containing only the prompt and verified
reference/preview images. Parent Antigravity session/daemon variables are stripped
so nested invocations never leak host conversation state.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from voxel_forge.agent.codex_provider import verify_images
from voxel_forge.core.grid import atomic_json

RUNTIME_ENV_PREFIX = "ANTIGRAVITY_"
PRESERVED_ENV_KEYS = {"ANTIGRAVITY_ENABLED"}
PREFERRED_DEFAULT_MODELS = (
    "gemini-4-neon-low",
    "gemini-4-carbon-low",
    "gemini-4-hydrogen-medium",
    "gemini-4-neon-medium",
    "gemini-4-hydrogen-low",
)


def cli_environment() -> dict[str, str]:
    """Return a child environment stripped of parent Antigravity runtime/session variables."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(RUNTIME_ENV_PREFIX) or k in PRESERVED_ENV_KEYS
    }


def find_antigravity_binary() -> str | None:
    """Locate the Antigravity CLI (`agy`) via env override, PATH, or standard install paths."""
    explicit = os.environ.get("VOXEL_FORGE_ANTIGRAVITY", "").strip()
    if explicit:
        return explicit if Path(explicit).is_file() else None
    found = shutil.which("agy")
    if found and Path(found).is_file():
        return found
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
        Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe",
        Path.home() / ".local" / "bin" / "agy",
        Path("/usr/local/bin/agy"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def antigravity_path() -> str:
    executable = find_antigravity_binary()
    if not executable:
        raise ValueError(
            "Antigravity CLI (agy) not found. Install Antigravity CLI and run agy login, "
            "or select another provider."
        )
    return executable


def antigravity_home() -> Path:
    return Path(
        os.environ.get("VOXEL_FORGE_ANTIGRAVITY_HOME", str(Path.home() / ".gemini/antigravity-cli"))
    )


def parse_models_output(stdout: str) -> list[dict[str, Any]]:
    """Parse tab-separated `agy models` output into ordered model descriptors."""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in stdout.splitlines():
        if "\t" not in line:
            continue
        model_id, display_name = line.split("\t", 1)
        model_id = model_id.strip()
        display_name = display_name.strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        models.append(
            {
                "id": model_id,
                "display_name": display_name or model_id,
                "priority": len(models),
            }
        )
    return models


def discovered_models(executable: str | None = None) -> list[dict[str, Any]]:
    """Query the signed-in Antigravity CLI for models available on this account."""
    binary = executable or find_antigravity_binary()
    if not binary or not Path(binary).is_file():
        return []
    try:
        result = subprocess.run(
            [binary, "models"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=cli_environment(),
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return parse_models_output(result.stdout)


def _extract_usage_fields(raw: dict[str, Any]) -> dict[str, int]:
    inp = int(raw.get("input_tokens", raw.get("prompt_tokens", 0)) or 0)
    out = int(raw.get("output_tokens", raw.get("completion_tokens", 0)) or 0)
    cached = int(raw.get("cache_read_tokens", raw.get("cached_input_tokens", 0)) or 0)
    reasoning = int(
        raw.get(
            "thinking_tokens",
            raw.get("reasoning_tokens", raw.get("reasoning_output_tokens", 0)),
        )
        or 0
    )
    inp = max(0, inp)
    out = max(0, out)
    cached = min(max(0, cached), inp)
    reasoning = min(max(0, reasoning), out)
    return {
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "uncached_input_tokens": max(0, inp - cached),
        "output_tokens": out,
        "reasoning_tokens": reasoning,
        "total_tokens": inp + out,
    }


def parse_antigravity_response(stdout: str) -> dict[str, Any]:
    """Parse `agy --output-format json` stdout into structured output and normalized usage."""
    text = stdout.strip()
    data: dict[str, Any] | None = None
    if text:
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError:
            for line in reversed(text.splitlines()):
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    parsed = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    data = parsed
                    break
    if data is None:
        raise ValueError("Antigravity CLI did not return a valid JSON response")
    raw_usage = data.get("usage")
    usage = (
        _extract_usage_fields(raw_usage)
        if isinstance(raw_usage, dict)
        else _extract_usage_fields({})
    )
    turns = int(data.get("num_turns") or 1)
    return {
        "conversation_id": str(data["conversation_id"]) if data.get("conversation_id") else None,
        "status": str(data.get("status", "")),
        "turns": max(1, turns),
        "usage": usage,
        "structured_output": data.get("structured_output"),
        "response": data.get("response"),
    }


def select_default_model(models: list[dict[str, Any]]) -> str | None:
    """Pick a fast, capable default model rather than the slowest high-thinking tier."""
    if not models:
        return None
    available = {m["id"] for m in models}
    for preferred in PREFERRED_DEFAULT_MODELS:
        if preferred in available:
            return preferred
    return str(models[0]["id"])


def build_contact_sheet(images: list[Path], dest: Path, *, tile_size: int = 512) -> Path:
    """Combine multiple reference/render images into one labeled contact sheet."""
    count = len(images)
    cols = 2 if count <= 4 else 3
    rows = (count + cols - 1) // cols
    header_h = 28
    pad = 8
    cell_w = tile_size
    cell_h = tile_size + header_h
    sheet = Image.new(
        "RGB",
        (cols * cell_w + (cols + 1) * pad, rows * cell_h + (rows + 1) * pad),
        (236, 239, 244),
    )
    draw = ImageDraw.Draw(sheet)
    for idx, img_path in enumerate(images):
        r, c = divmod(idx, cols)
        x0 = pad + c * (cell_w + pad)
        y0 = pad + r * (cell_h + pad)
        draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + header_h - 1], fill=(30, 41, 59))
        label = f"#{idx + 1}: {img_path.parent.name}/{img_path.name}"[:64]
        draw.text((x0 + 8, y0 + 7), label, fill=(248, 250, 252))
        with Image.open(img_path) as src:
            tile = src.convert("RGB")
            tile.thumbnail((cell_w, tile_size))
            canvas = Image.new("RGB", (cell_w, tile_size), (245, 247, 250))
            ox = (cell_w - tile.width) // 2
            oy = (tile_size - tile.height) // 2
            canvas.paste(tile, (ox, oy))
            sheet.paste(canvas, (x0, y0 + header_h))
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, format="PNG")
    return dest


class AntigravityProvider:
    billable = False
    backend = "antigravity"

    def __init__(
        self,
        model: str | None = None,
        timeout: float = 300,
        *,
        persistent_session: bool | None = None,
    ):
        self.executable = antigravity_path()
        self.timeout = timeout
        self.persistent_session = (
            os.environ.get("VOXEL_FORGE_ANTIGRAVITY_PERSISTENT", "").strip().lower()
            in ("1", "true", "yes")
            if persistent_session is None
            else persistent_session
        )
        self.effort = os.environ.get("VOXEL_FORGE_ANTIGRAVITY_EFFORT", "").strip() or None
        self.models = discovered_models(self.executable)
        requested = (None if model in (None, "", "auto") else model) or (
            os.environ.get("VOXEL_FORGE_ANTIGRAVITY_MODEL", "").strip() or None
        )
        if requested and self.models and requested not in [m["id"] for m in self.models]:
            raise ValueError("requested Antigravity model was not returned by CLI model discovery")
        self.model = requested or select_default_model(self.models)
        self.last_usage: dict[str, int] = {}
        self.last_conversation_id: str | None = None
        self.last_turns: int = 0

    def discover(self) -> list[str]:
        return [m["id"] for m in self.models]

    def verify(self) -> None:
        try:
            result = subprocess.run(
                [self.executable, "usage"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=cli_environment(),
                timeout=20,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError(
                "Antigravity CLI verification timed out; check agy login and local server status"
            ) from error
        except OSError as error:
            raise ValueError(f"Antigravity CLI could not be executed: {error}") from error
        if result.returncode != 0 or not result.stdout.strip():
            raise ValueError(
                "Antigravity CLI is not signed in. Run agy login once, then retry generation."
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
        with tempfile.TemporaryDirectory(prefix="voxel-forge-antigravity-") as temp:
            directory = Path(temp)
            schema = directory / "response-schema.json"
            request_file = directory / "request.txt"
            atomic_json(schema, envelope)

            staged_images: list[Path] = []
            image_summary_lines: list[str] = []
            if images:
                img_dir = directory / "images"
                img_dir.mkdir(parents=True, exist_ok=True)
                if len(images) == 1 or image_generation:
                    for idx, image in enumerate(images):
                        suffix = image.suffix.lower() or ".png"
                        target = img_dir / f"image-{idx:02d}{suffix}"
                        shutil.copy2(image, target)
                        staged_images.append(target)
                        image_summary_lines.append(f"- Image {idx + 1} ({image.name}): {target}")
                else:
                    sheet_path = build_contact_sheet(images, img_dir / "contact-sheet.png")
                    staged_images.append(sheet_path)
                    tile_list = ", ".join(
                        f"#{idx + 1} {img.name}" for idx, img in enumerate(images)
                    )
                    image_summary_lines.append(
                        f"- Contact sheet containing all {len(images)} labeled images "
                        f"({tile_list}): {sheet_path}"
                    )

            prompt_body = prompt
            if staged_images:
                prompt_body = (
                    f"{prompt}\n\nAttached visual input (inspect with read_file in parallel with "
                    f"request.txt before responding):\n" + "\n".join(image_summary_lines)
                )
            request_file.write_text(prompt_body, encoding="utf-8")

            if image_generation:
                driver_prompt = (
                    f"Read {request_file} using read_file and follow its instructions exactly. "
                    "Use only read_file and invoke_subagent (TypeName='image-generator'); "
                    "do not run shell commands or edit workspace files. "
                    "Return the required JSON envelope matching the schema."
                )
            elif staged_images:
                img_refs = ", ".join(str(p) for p in staged_images)
                driver_prompt = (
                    f"In one parallel turn, call read_file on {request_file} and {img_refs}. "
                    "Then immediately return the required JSON object in the payload string "
                    "matching the schema. Do not edit files, run commands, or call other tools."
                )
            else:
                driver_prompt = (
                    f"Call read_file on {request_file}, then immediately return the required "
                    "JSON object in the payload string matching the schema. "
                    "Do not edit files, run commands, search the web, or delegate."
                )

            def _build_args(resume_id: str | None) -> list[str]:
                base = [self.executable]
                if resume_id:
                    base += ["--conversation", resume_id]
                base += [
                    "--output-format",
                    "json",
                    "--json-schema",
                    str(schema),
                    "--disable-slash-commands",
                    "--sandbox",
                    "--add-dir",
                    str(directory),
                    "--print-timeout",
                    f"{max(1, int(self.timeout))}s",
                ]
                if self.model:
                    base += ["--model", self.model]
                if self.effort:
                    base += ["--effort", self.effort]
                base += ["-p", driver_prompt]
                return base

            use_resume = (
                self.last_conversation_id
                if (self.persistent_session and self.last_conversation_id and not image_generation)
                else None
            )
            try:
                result = subprocess.run(
                    _build_args(use_resume),
                    cwd=str(directory),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=cli_environment(),
                    timeout=self.timeout,
                )
                if use_resume and (result.returncode != 0 or not result.stdout.strip()):
                    self.last_conversation_id = None
                    result = subprocess.run(
                        _build_args(None),
                        cwd=str(directory),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        env=cli_environment(),
                        timeout=self.timeout,
                    )
            except subprocess.TimeoutExpired as error:
                raise ValueError(
                    "Antigravity exceeded the request time budget; generation can be resumed"
                ) from error

            if result.returncode != 0 or not result.stdout.strip():
                raise ValueError(
                    f"Antigravity request failed (exit {result.returncode}); "
                    "check agy login status and account usage limits"
                )

            parsed = parse_antigravity_response(result.stdout)
            self.last_usage = parsed["usage"]
            self.last_conversation_id = parsed["conversation_id"]
            self.last_turns = parsed["turns"]

            status = parsed["status"]
            if status and status.upper() != "SUCCESS":
                raise ValueError(
                    f"Antigravity request failed (status {status}); "
                    "check agy login status and account usage limits"
                )

            from voxel_forge.agent.normalize import parse_json_payload

            raw_output = (
                parsed["structured_output"]
                if parsed["structured_output"] is not None
                else parsed["response"]
            )
            if raw_output is None:
                raise ValueError("Antigravity returned an empty structured response")
            payload = parse_json_payload(raw_output)
            if not isinstance(payload, dict):
                raise ValueError("Antigravity returned a non-object payload")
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
            "Do not edit files, execute shell commands, or delegate. "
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
        output.mkdir(parents=True, exist_ok=True)
        instructions = (
            "Use the image-generator subagent (invoke_subagent with TypeName='image-generator') "
            "to create one NEW isolated asset concept image. You MUST invoke image-generator; "
            "do not draw with code, reuse an old image, or return only a description. Request a "
            "single concept board with coherent front, side, rear, and three-quarter views of "
            "the SAME asset, matching component proportions and colors. Neutral light background, "
            "matte voxel art, no labels, no environment, clear silhouette and readable "
            "mechanical/decorative details. Wait for the subagent to reply with the saved image "
            "path. Do not run shell commands or edit files. In your final payload JSON return "
            '{"image_path":"exact absolute path returned by image-generator",'
            '"description":"design summary"}.\n'
            f"Asset prompt: {prompt}\nArt direction: {json.dumps(profile, separators=(',', ':'))}"
        )
        started = time.time()
        payload = self.request(instructions, references or [], image_generation=True)
        raw_path = payload.get("image_path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError(
                "Antigravity image-generator did not return an accessible generated image artifact"
            )
        source = Path(raw_path).resolve()
        brain_root = (antigravity_home() / "brain").resolve()
        if not source.is_relative_to(brain_root) or not source.is_file():
            raise ValueError(
                "Antigravity image-generator did not return an accessible generated image artifact"
            )
        if source.stat().st_mtime < started - 5:
            raise ValueError(
                "Antigravity concept response referenced an older image; a fresh image is required"
            )
        with Image.open(source) as image:
            image.verify()
        dest = output / "concept.png"
        with Image.open(source) as image:
            image.save(dest, format="PNG")
        result = {
            "mode": "generated",
            "provider": "antigravity-native-imagegen",
            "prompt": instructions,
            "model": None,
            "model_id_status": "Antigravity image-generator subagent does not expose a model ID",
            "modeling_model": self.model,
            "parameters": {"views": "single coherent multiview board"},
            "description": payload.get("description", ""),
            "provider_usage": self.last_usage,
            "reserved_cost": 0,
            "api_calls": 0,
            "references": [
                {"path": dest.name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()}
            ],
        }
        atomic_json(output / "concept.json", result)
        return result
