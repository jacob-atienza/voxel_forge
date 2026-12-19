"""Unit tests for the low-poly hard-surface 3D pipeline (Unity) and mode dispatch."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from voxel_forge.agent.orchestrator import run_cli
from voxel_forge.agent.settings import settings
from voxel_forge.cli import parser
from voxel_forge.export.profiles import export_profile
from voxel_forge.lowpoly import orchestrator as lp_orchestrator
from voxel_forge.lowpoly.commands import (
    apply_lowpoly,
    lowpoly_command_adapter,
    normalize_lowpoly_commands,
)
from voxel_forge.lowpoly.model import (
    LowPolyProject,
    LowPolyWorkspace,
    load_lowpoly,
    save_lowpoly,
)
from voxel_forge.lowpoly.planner import LowPolyPlan, LowPolyRefinement
from voxel_forge.profiles.art import load_art_profile
from voxel_forge.web.server import ServerState, VoxelForgeHandler, _session_detail, _summarize_entry


def test_lowpoly_commands_primitives_symmetry_repeat_and_workspace(tmp_path: Path) -> None:
    proj = LowPolyProject(name="unity-generator")
    raw_cmds = normalize_lowpoly_commands(
        [
            {"op": "create_component", "name": "Chassis", "pivot": [0.0, 0.0, 0.0]},
            {
                "op": "define_material",
                "id": "steel",
                "color": "#94A3B8",
                "metallic": 0.85,
                "roughness": 0.3,
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "id": "base",
                "kind": "box",
                "material": "body",
                "position": [0.0, 0.0, 0.4],
                "size": [1.0, 0.8, 0.8],
                "bevel_width": 0.02,
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "mirror_x": True,
                "part": {
                    "id": "side_bumper",
                    "kind": "wedge",
                    "material": "trim",
                    "position": [0.55, 0.0, 0.25],
                    "size": [0.12, 0.6, 0.4],
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "core_cell",
                    "kind": "cylinder",
                    "material": "glass",
                    "position": [0.0, -0.1, 0.9],
                    "radius_bottom": 0.2,
                    "radius_top": 0.16,
                    "height": 0.5,
                    "segments": 12,
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "front_cutout",
                    "kind": "box",
                    "operation": "subtract",
                    "material": "trim",
                    "position": [0.0, -0.38, 0.45],
                    "size": [0.4, 0.1, 0.25],
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "rivet_0",
                    "kind": "sphere",
                    "material": "steel",
                    "position": [-0.3, -0.41, 0.7],
                    "radius": 0.02,
                },
            },
            {
                "op": "repeat_part",
                "component": "Chassis",
                "part_id": "rivet_0",
                "count": 4,
                "offset": [0.2, 0.0, 0.0],
                "id_prefix": "rivet",
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "handle_pipe",
                    "kind": "pipe",
                    "material": "metal",
                    "position": [0.0, 0.0, 0.82],
                    "radius": 0.025,
                    "path": [
                        [-0.25, 0.0, 0.0],
                        [-0.25, 0.0, 0.1],
                        [0.25, 0.0, 0.1],
                        [0.25, 0.0, 0.0],
                    ],
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "fin_plate",
                    "kind": "extrude_polygon",
                    "material": "accent",
                    "position": [0.0, 0.42, 0.4],
                    "points": [[-0.2, 0.0], [0.2, 0.0], [0.12, 0.15], [-0.12, 0.15]],
                    "depth": 0.04,
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "ring_collar",
                    "kind": "torus",
                    "material": "steel",
                    "position": [0.0, -0.1, 0.68],
                    "major_radius": 0.22,
                    "minor_radius": 0.03,
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "cap_pod",
                    "kind": "capsule",
                    "material": "emissive",
                    "position": [0.0, -0.1, 0.9],
                    "radius": 0.1,
                    "height": 0.35,
                },
            },
            {
                "op": "add_part",
                "component": "Chassis",
                "part": {
                    "id": "antenna_tip",
                    "kind": "cone",
                    "material": "metal",
                    "position": [0.35, 0.25, 1.0],
                    "radius": 0.04,
                    "height": 0.25,
                },
            },
            {
                "op": "update_part",
                "component": "Chassis",
                "part_id": "base",
                "updates": {"bevel_width": 0.03},
            },
        ]
    )
    cmds = lowpoly_command_adapter.validate_python(raw_cmds)
    built = apply_lowpoly(proj, cmds)

    part_ids = {p.id for p in built.components["Chassis"].parts}
    assert "side_bumper" in part_ids and "side_bumper_mirrored_x" in part_ids
    assert {"rivet_0", "rivet_1", "rivet_2", "rivet_3"}.issubset(part_ids)
    assert built.total_parts() == 14
    assert built.additive_parts() == 13
    assert built.estimated_triangles() > 0

    model_path = tmp_path / "model.lowpoly.json"
    save_lowpoly(built, model_path)
    ws = LowPolyWorkspace(model_path)
    snap_hash = ws.snapshot("v1")
    after_del = ws.apply(
        lowpoly_command_adapter.validate_python(
            [{"op": "delete_part", "component": "Chassis", "part_id": "antenna_tip"}]
        )
    )
    assert after_del.total_parts() == 13
    undone = ws.travel("undo")
    assert undone.digest() == snap_hash
    redone = ws.travel("redo")
    assert redone.total_parts() == 13
    restored = ws.restore("v1")
    assert restored.digest() == snap_hash


def test_unity_export_profile_art_profile_and_settings(tmp_path: Path) -> None:
    prof = export_profile("unity")
    assert prof.name == "unity"
    assert prof.origin == "base-center"
    assert prof.triangle_warning == 8000

    art = load_art_profile("unity-hard-surface")
    assert art["name"] == "unity-hard-surface"

    cfg_path = tmp_path / "voxel-forge.toml"
    cfg_path.write_text('[generation]\ngeneration_mode="low_poly"\n', encoding="utf-8")
    assert settings(cfg_path).generation_mode == "low_poly"

    args = parser().parse_args(["generate", "--generation-mode", "low_poly", "--prompt", "Crate"])
    assert args.generation_mode == "low_poly"


def test_lowpoly_plan_and_refinement_schemas() -> None:
    plan = LowPolyPlan.model_validate(
        {
            "name": "sci-fi-crate",
            "description": "Unity crate",
            "components": [{"name": "Body", "purpose": "Main hull"}],
            "palette": ["#4A5568"],
            "materials": {"body": {"name": "Body", "color": "#4A5568"}},
            "initial_commands": [
                {"op": "create_component", "name": "Body"},
                {
                    "op": "add_part",
                    "component": "Body",
                    "id": "hull",
                    "kind": "box",
                    "material": "body",
                    "size": [1.0, 0.8, 0.7],
                },
            ],
        }
    )
    assert "initial_commands" not in plan.contract_summary()
    patch = LowPolyRefinement.model_validate(
        {
            "explanation": "Add handle",
            "commands": [
                {
                    "op": "update_part",
                    "component": "Body",
                    "part_id": "hull",
                    "updates": {"bevel_width": 0.025},
                }
            ],
        }
    )
    assert len(patch.commands) == 1


def test_lowpoly_session_full_mock_run_and_web_inspection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import voxel_forge.config

    monkeypatch.setattr(voxel_forge.config, "blender_path", lambda: Path("blender"))

    def fake_process_lowpoly(project, directory: Path, **kwargs):
        directory.mkdir(parents=True, exist_ok=True)
        save_lowpoly(project, directory / "source.lowpoly.json")
        for view in ("front", "rear", "left", "right", "three-quarter", "thumbnail"):
            Image.new("RGB", (64, 64), (110, 140, 170)).save(directory / f"{view}.png")
        exports = {}
        for fmt in kwargs.get("formats") or []:
            p = directory / f"asset.{fmt}"
            p.write_bytes(b"fake-unity-export-bytes")
            exports[fmt] = {"path": p.name, "bytes": p.stat().st_size, "passed": True}
        report = {
            "state_hash": project.digest(),
            "generation_mode": "low_poly",
            "geometry": {
                "objects": list(project.components),
                "bounds": [[-0.5, -0.4, 0.0], [0.5, 0.4, 0.9]],
                "dimensions": [1.0, 0.8, 0.9],
                "triangles": 420,
                "vertices": 240,
                "materials": list(project.materials),
            },
            "mesh_metrics": {
                "part_count": project.total_parts(),
                "triangles": 420,
                "vertices": 240,
                "mesh_objects": len(project.components),
                "materials": len(project.materials),
                "dimensions": [1.0, 0.8, 0.9],
            },
            "exports": exports,
            "settings": {"resolution": kwargs.get("resolution", 512), "samples": 16},
            "origin_offset": [0.0, 0.0, 0.0],
        }
        (directory / "render-report.json").write_text(json.dumps(report), encoding="utf-8")
        return report

    monkeypatch.setattr(lp_orchestrator, "process_lowpoly", fake_process_lowpoly)

    outputs = tmp_path / "outputs"
    session_dir = outputs / "unity-crate"
    args = parser().parse_args(
        [
            "generate",
            "--generation-mode",
            "low_poly",
            "--provider",
            "mock",
            "--preset",
            "draft",
            "--concept-mode",
            "none",
            "--prompt",
            "Sci-fi Unity supply crate with beveled armor",
            "--output",
            str(session_dir),
        ]
    )
    result = run_cli(args)
    assert result["generation_mode"] == "low_poly"
    assert (session_dir / "model.lowpoly.json").is_file()
    assert not (session_dir / "model.voxel.json").exists()
    assert (session_dir / "final" / "manifest.json").is_file()
    manifest_data = json.loads(
        (session_dir / "final" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest_data["generation_mode"] == "low_poly"
    assert manifest_data["units"] == "meter"
    assert manifest_data["profile"]["name"] == "unity"
    assert load_lowpoly(session_dir / "model.lowpoly.json").total_parts() == 3

    summary = _summarize_entry(session_dir)
    assert summary is not None
    assert summary["generation_mode"] == "low_poly"
    assert summary["has_model"] is True

    detail = _session_detail(session_dir)
    assert detail["session"]["generation_mode"] == "low_poly"
    assert detail["model"]["mode"] == "low_poly"
    assert detail["model"]["part_count"] == 3


def test_web_api_generate_rejects_invalid_mode_and_accepts_low_poly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io

    state = ServerState(outputs_dir=tmp_path / "outputs")
    captured: list[list[str]] = []

    def fake_start(kind, args, cwd, **kwargs):
        captured.append(list(args))
        return SimpleNamespace(summary=lambda: {"id": "job-lp", "status": "running", "kind": kind})

    monkeypatch.setattr(state.jobs, "start", fake_start)

    def post(payload: dict) -> tuple[int, dict]:
        body = json.dumps(payload).encode("utf-8")
        raw = (
            f"POST /api/generate HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        ).encode() + body
        in_buf, out_buf = io.BytesIO(raw), io.BytesIO()
        sock = SimpleNamespace(
            makefile=lambda mode, *a, **k: in_buf if "r" in mode else out_buf,
            sendall=lambda data: out_buf.write(data),
        )
        VoxelForgeHandler(sock, ("127.0.0.1", 12345), SimpleNamespace(state=state))  # type: ignore[arg-type]
        head, _, resp_body = out_buf.getvalue().partition(b"\r\n\r\n")
        status = int(head.decode("utf-8").splitlines()[0].split()[1])
        return status, json.loads(resp_body.decode("utf-8"))

    status, _ = post({"prompt": "Crate", "generation_mode": "invalid_mode"})
    assert status == 400

    status, _ = post(
        {
            "prompt": "Sci-fi crate",
            "generation_mode": "low_poly",
            "export_profile": "unity",
            "provider": "mock",
        }
    )
    assert status == 202
    assert "--generation-mode" in captured[-1]
    assert captured[-1][captured[-1].index("--generation-mode") + 1] == "low_poly"
    assert "--export-profile" in captured[-1]
    assert captured[-1][captured[-1].index("--export-profile") + 1] == "unity"
