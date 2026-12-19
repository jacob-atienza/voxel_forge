"""JSON-first CLI for persistent editing, real rendering, and asset delivery."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from voxel_forge.agent.tools import (
    create_model,
    execute,
    inspect_model,
    inspect_region,
    inspect_slice,
)
from voxel_forge.config import blender_path
from voxel_forge.core.commands import command_adapter
from voxel_forge.core.grid import load
from voxel_forge.core.snapshots import Workspace
from voxel_forge.export.manifest import manifest
from voxel_forge.render.renderer import process


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Voxel Forge: editable agent-driven voxel assets")
    root.add_argument("--json", action="store_true", help="JSON is the default output format")
    sub = root.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="Check local runtime and Blender")
    sub.add_parser("schema", help="Print validated batch-command JSON schema")
    init = sub.add_parser("init", help="Write a starter model and command example")
    init.add_argument("--directory", type=Path, default=Path("voxel-project"))
    create = sub.add_parser("create", help="Create a persistent empty model")
    create.add_argument("--name", required=True)
    create.add_argument("--resolution", type=int, default=64)
    create.add_argument("--model", type=Path, default=Path("model.voxel.json"))
    for name in (
        "apply",
        "inspect",
        "slice",
        "snapshot",
        "restore",
        "undo",
        "redo",
        "render",
        "export",
    ):
        p = sub.add_parser(name)
        p.add_argument("--model", type=Path, required=True)
        if name == "apply":
            p.add_argument("--commands", type=Path, required=True)
        if name in ("snapshot", "restore"):
            p.add_argument("--name", required=True)
        if name in ("inspect", "slice", "render"):
            p.add_argument("--component")
        if name == "slice":
            p.add_argument("--axis", type=int, choices=[0, 1, 2], required=True)
            p.add_argument("--index", type=int, required=True)
            p.add_argument("--limit", type=int, default=512)
            p.add_argument("--offset", type=int, default=0)
        if name in ("render", "export"):
            p.add_argument("--output", type=Path)
            p.add_argument("--resolution", type=int, default=640)
            p.add_argument("--samples", type=int, default=32)
            p.add_argument("--settings", type=Path, help="RenderSettings JSON file")
        if name == "export":
            p.add_argument("--formats", default="fbx,obj,glb")
            p.add_argument(
                "--profile",
                default="generic",
                help="generic, roblox, unity, or JSON profile path",
            )
    validate = sub.add_parser("validate")
    validate.add_argument("--asset", type=Path, required=True)
    serve_cmd = sub.add_parser("serve", help="Start the local Voxel Forge web UI and API server")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8765)
    serve_cmd.add_argument("--outputs", type=Path, default=None)
    serve_cmd.add_argument("--static", type=Path, default=None)
    serve_cmd.add_argument(
        "--env",
        choices=["development", "testing", "production"],
        default="development",
        help="Runtime environment; defaults to development (overrides environment variables)",
    )
    check_env_cmd = sub.add_parser("check-env", help="Validate runtime environment configuration")
    check_env_cmd.add_argument(
        "--env",
        choices=["development", "testing", "production"],
        default=None,
    )
    query = sub.add_parser("query", help="Read a voxel or occupied box with pagination")
    query.add_argument("--model", type=Path, required=True)
    query.add_argument("--minimum", required=True, help="Integer X,Y,Z lower bound")
    query.add_argument("--maximum", required=True, help="Integer X,Y,Z exclusive upper bound")
    query.add_argument("--component")
    query.add_argument("--limit", type=int, default=512)
    query.add_argument("--offset", type=int, default=0)
    for name in ("concept", "generate", "refine", "resume", "models"):
        p = sub.add_parser(name)
        p.add_argument(
            "--generation-mode",
            choices=["voxel", "low_poly"],
            default=None,
            help="Geometry pipeline: voxel (default) or low_poly (hard-surface 3D for Unity)",
        )
        p.add_argument("--prompt", default="")
        p.add_argument("--reference", type=Path, action="append", default=[])
        p.add_argument("--profile", default=None)
        p.add_argument("--resolution", type=int)
        p.add_argument("--output", type=Path)
        p.add_argument("--model", type=Path)
        p.add_argument("--session", type=Path)
        p.add_argument("--max-cost", type=float)
        p.add_argument("--iterations", type=int)
        p.add_argument("--max-calls", type=int, help="Maximum provider invocations")
        p.add_argument("--session-seconds", type=float, help="Maximum active execution seconds")
        p.add_argument(
            "--preset",
            choices=["draft", "standard", "production"],
            help="Generation preset (draft=1 pass, standard=3 passes, production=5 passes)",
        )
        p.add_argument(
            "--concept-mode",
            choices=["auto", "generate", "reference", "none"],
            default="auto",
            help="Concept handling: auto, generate, reference, or none (text-only)",
        )
        p.add_argument(
            "--provider",
            choices=[
                "auto",
                "codex",
                "antigravity",
                "api",
                "mock",
                "gemini",
                "openrouter",
                "openai",
                "anthropic",
            ],
        )
        p.add_argument(
            "--agent-model", help="Discovered modeling model ID; defaults to provider choice"
        )
        p.add_argument("--config", type=Path, help="Non-secret generation TOML settings")
        p.add_argument("--shape", help="Non-cubic X,Y,Z grid, for example 64,48,80")
        p.add_argument("--category", default="general")
        p.add_argument("--components", default="", help="Required component names, comma-separated")
        p.add_argument(
            "--animated", default="", help="Independently animated names, comma-separated"
        )
        p.add_argument("--palette", help="Optional restricted comma-separated #RRGGBB colors")
        p.add_argument("--export-profile", default=None)
        p.add_argument("--limits", type=Path, help="JSON resource limits; overrides budget flags")
        p.add_argument(
            "--input-price",
            type=float,
            default=None,
            help="Configured dollars per million input tokens",
        )
        p.add_argument(
            "--output-price",
            type=float,
            default=None,
            help="Configured dollars per million output tokens",
        )
        p.add_argument(
            "--image-cost",
            type=float,
            default=None,
            help="Explicit worst-case price per concept image",
        )
    return root


def dispatch(args: argparse.Namespace) -> object:
    action = args.action
    if action == "doctor":
        from voxel_forge.agent.antigravity_provider import AntigravityProvider
        from voxel_forge.agent.codex_provider import CodexProvider

        codex_status: dict[str, object]
        try:
            codex_prov = CodexProvider()
            codex_prov.verify()
            codex_status = {
                "ready": True,
                "provider": "codex",
                "model": codex_prov.model,
                "authentication": "existing ChatGPT login",
                "api_key_required": False,
            }
        except ValueError as error:
            codex_status = {"ready": False, "setup": str(error)}

        antigravity_status: dict[str, object]
        try:
            agy_prov = AntigravityProvider()
            agy_prov.verify()
            antigravity_status = {
                "ready": True,
                "provider": "antigravity",
                "model": agy_prov.model,
                "authentication": "existing Antigravity login",
                "api_key_required": False,
            }
        except ValueError as error:
            antigravity_status = {"ready": False, "setup": str(error)}

        generation: dict[str, object] = (
            codex_status
            if codex_status.get("ready")
            else antigravity_status
            if antigravity_status.get("ready")
            else codex_status
        )
        return {
            "python": sys.version,
            "blender": str(blender_path()),
            "local_workflow": "ready",
            "paid_calls": "disabled without explicit configuration",
            "prompt_generation": generation,
            "local_providers": {
                "codex": codex_status,
                "antigravity": antigravity_status,
            },
        }
    if action == "schema":
        return command_adapter.json_schema()
    if action == "init":
        result = create_model(args.directory / "model.voxel.json", "new-asset")
        from voxel_forge.core.grid import atomic_json

        atomic_json(
            args.directory / "commands.json",
            [
                {"op": "create_component", "name": "Body"},
                {
                    "op": "add",
                    "component": "Body",
                    "selection": {"kind": "box", "minimum": [8, 8, 0], "maximum": [24, 24, 12]},
                },
            ],
        )
        return result
    if action == "create":
        return create_model(args.model, args.name, (args.resolution,) * 3)
    if action == "apply":
        return execute(args.model, json.loads(args.commands.read_text(encoding="utf-8")))
    if action == "inspect":
        return inspect_model(args.model, args.component)
    if action == "slice":
        return inspect_slice(
            args.model, args.axis, args.index, args.component, args.limit, args.offset
        )
    if action == "query":
        from typing import cast

        from voxel_forge.core.grid import Coord

        lo = tuple(int(v) for v in args.minimum.split(","))
        hi = tuple(int(v) for v in args.maximum.split(","))
        if len(lo) != 3 or len(hi) != 3:
            raise ValueError("query bounds must each contain X,Y,Z")
        return inspect_region(
            args.model,
            cast(Coord, lo),
            cast(Coord, hi),
            limit=args.limit,
            offset=args.offset,
            component=args.component,
        )
    if action == "snapshot":
        return {"snapshot": args.name, "state_hash": Workspace(args.model).snapshot(args.name)}
    if action == "restore":
        return Workspace(args.model).restore(args.name).summary()
    if action in ("undo", "redo"):
        return Workspace(args.model).travel(action).summary()
    if action in ("render", "export"):
        model = load(args.model)
        directory = args.output or args.model.parent / action
        if action == "render":
            from voxel_forge.render.settings import RenderSettings

            settings = (
                RenderSettings.model_validate_json(args.settings.read_text())
                if args.settings
                else None
            )
            return process(
                model,
                directory,
                resolution=args.resolution,
                samples=args.samples,
                component=args.component,
                render_settings=settings,
            )
        report = process(
            model, directory, render=False, formats=args.formats.split(","), profile=args.profile
        )
        return manifest(load(directory / "source.voxel.json"), report, directory, args.profile)
    if action == "validate":
        return validate_asset(args.asset)
    if action == "check-env":
        from voxel_forge.config import AppConfig

        cfg = AppConfig.for_environment(args.env)
        return {
            "valid": True,
            "config": cfg.public_capabilities(),
            "storage_root": str(cfg.storage_root),
            "blender": str(blender_path()),
        }
    if action == "serve":
        from voxel_forge.config import AppConfig
        from voxel_forge.web.server import serve

        cfg = AppConfig.for_environment(args.env)
        serve(
            host=args.host,
            port=args.port,
            outputs_dir=args.outputs or cfg.storage_root,
            static_dir=args.static,
            app_config=cfg,
        )
        return {"served": True}
    from voxel_forge.agent.orchestrator import run_cli

    return run_cli(args)


def validate_asset(directory: Path) -> dict:
    import hashlib

    report = json.loads((directory / "render-report.json").read_text(encoding="utf-8"))
    model = load(directory / "source.voxel.json")
    if report["state_hash"] != model.digest():
        raise ValueError("render report does not match saved geometry")
    from voxel_forge.mesh.mesher import mesh_project
    from voxel_forge.mesh.validator import validate_mesh

    errors = [e for m in mesh_project(model) for e in validate_mesh(m)]
    hashes = {}
    for fmt, export in report["exports"].items():
        path = directory / export["path"]
        if not export["passed"] or not path.is_file() or path.stat().st_size != export["bytes"]:
            errors.append(f"invalid {fmt} export")
        else:
            hashes[fmt] = hashlib.sha256(path.read_bytes()).hexdigest()
            if hashes[fmt] != export.get("sha256"):
                errors.append(f"{fmt} export checksum changed since roundtrip")
    if errors:
        raise ValueError(str(errors))
    return {
        "valid": True,
        "state_hash": model.digest(),
        "export_hashes": hashes,
        "roundtrip": {k: v["passed"] for k, v in report["exports"].items()},
    }


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    try:
        result = dispatch(parser().parse_args())
        print(json.dumps(result, indent=2, default=str, allow_nan=False))
        return 0
    except (ValueError, OSError, KeyError, TimeoutError) as error:
        print(json.dumps({"error": str(error), "type": type(error).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
