"""Unit tests for the local Voxel Forge HTTP API helpers and request handler."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

from voxel_forge.agent.tools import create_model, execute
from voxel_forge.core.grid import load
from voxel_forge.web.server import (
    ServerState,
    VoxelForgeHandler,
    _ensure_preview_glb,
    _safe_child,
    _safe_subpath,
    _session_detail,
    _summarize_entry,
)


class _DummySocket:
    def __init__(self, raw_request: bytes) -> None:
        self._in = io.BytesIO(raw_request)
        self._out = io.BytesIO()

    def makefile(self, mode: str, *args: object, **kwargs: object):
        return self._in if "r" in mode else self._out

    def sendall(self, data: bytes) -> None:
        self._out.write(data)

    def raw_response(self) -> bytes:
        return self._out.getvalue()


def _dispatch_get(state: ServerState, path: str) -> tuple[int, bytes]:
    sock = _DummySocket(f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
    server = SimpleNamespace(state=state)
    VoxelForgeHandler(sock, ("127.0.0.1", 12345), server)  # type: ignore[arg-type]
    raw = sock.raw_response()
    head, _, body = raw.partition(b"\r\n\r\n")
    status = int(head.decode("utf-8", errors="replace").splitlines()[0].split()[1])
    return status, body


def test_web_server_sessions_preview_glb_and_static(tmp_path: Path, monkeypatch) -> None:
    outputs_dir = tmp_path / "outputs"
    session_dir = outputs_dir / "sample-slime"
    session_dir.mkdir(parents=True)

    model_path = session_dir / "model.voxel.json"
    create_model(model_path, "sample-slime")
    execute(
        model_path,
        [
            {"op": "create_component", "name": "Vat"},
            {
                "op": "add",
                "component": "Vat",
                "selection": {"kind": "box", "minimum": [0, 0, 0], "maximum": [4, 4, 4]},
            },
        ],
    )
    digest = load(model_path).digest()

    final_dir = session_dir / "final"
    final_dir.mkdir()
    (final_dir / "asset.glb").write_bytes(b"glTF-authoritative-bytes")
    (final_dir / "render-report.json").write_text(
        json.dumps({"state_hash": digest, "export_profile": {"name": "roblox"}}),
        encoding="utf-8",
    )

    refs_dir = session_dir / "references"
    refs_dir.mkdir()
    (refs_dir / "concept.json").write_text(
        json.dumps(
            {
                "mode": "generated",
                "provider_usage": {
                    "input_tokens": 50000,
                    "cached_input_tokens": 30000,
                    "output_tokens": 500,
                },
            }
        ),
        encoding="utf-8",
    )
    (refs_dir / "concept.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    (session_dir / "session.json").write_text(
        json.dumps(
            {
                "prompt": "Bubbling Slime Vat",
                "phase": "evaluate",
                "iteration": 2,
                "best_score": 7.2,
                "best_iteration": 2,
                "backend": "codex",
                "evaluations": [],
                "usage": {"calls": 3, "tokens": 999999},
                "provider_usage": [
                    {"prompt_tokens": 20000, "completion_tokens": 1000, "total_tokens": 21000}
                ],
            }
        ),
        encoding="utf-8",
    )

    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>Voxel Forge UI</body></html>")

    summary = _summarize_entry(session_dir)
    assert summary is not None
    assert summary["best_score"] == 7.2
    # Legacy usage reconciles inflated reservation (999,999) to actual telemetry (71,500)
    assert summary["usage"]["total_tokens"] == 71500
    assert summary["usage"]["reserved_tokens"] == 999999

    detail = _session_detail(session_dir)
    assert detail["session"]["prompt"] == "Bubbling Slime Vat"
    assert detail["model"]["voxel_count"] == 64
    # concept.json must NOT appear in image references list
    assert [r["name"] for r in detail["references"]] == ["concept.png"]
    assert detail["reference_status"]["verified"] is True

    assert _safe_child(outputs_dir, "../etc") is None
    assert _safe_subpath(session_dir, "../../etc/passwd") is None

    state = ServerState(outputs_dir=outputs_dir, static_dir=static_dir)

    status, body = _dispatch_get(state, "/api/health")
    assert status == 200
    assert json.loads(body)["ok"] is True

    status, body = _dispatch_get(state, "/api/sessions")
    assert status == 200
    sessions_resp = json.loads(body)
    assert len(sessions_resp["sessions"]) == 1
    assert sessions_resp["sessions"][0]["id"] == "sample-slime"

    # Authoritative final/asset.glb is served directly when state_hash matches
    status, glb_bytes = _dispatch_get(state, "/api/sessions/sample-slime/preview.glb")
    assert status == 200
    assert glb_bytes == b"glTF-authoritative-bytes"

    # When model changes, _ensure_preview_glb regenerates preview GLB into .preview-glb/current
    execute(
        model_path,
        [
            {
                "op": "add",
                "component": "Vat",
                "selection": {"kind": "box", "minimum": [4, 0, 0], "maximum": [5, 1, 1]},
            }
        ],
    )
    new_digest = load(model_path).digest()
    calls: list[Path] = []

    def fake_process(project, directory: Path, **kwargs):
        calls.append(directory)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "asset.glb").write_bytes(b"glTF-regenerated")
        (directory / "render-report.json").write_text(
            json.dumps({"state_hash": project.digest()}),
            encoding="utf-8",
        )
        return {"state_hash": project.digest()}

    monkeypatch.setattr("voxel_forge.web.server.process", fake_process)
    regen_path = _ensure_preview_glb(session_dir)
    assert regen_path is not None
    assert regen_path.read_bytes() == b"glTF-regenerated"
    assert len(calls) == 1
    assert (
        json.loads((regen_path.parent / "render-report.json").read_text())["state_hash"]
        == new_digest
    )

    # Subsequent request hits the matching cache without invoking Blender again
    regen_path_2 = _ensure_preview_glb(session_dir)
    assert regen_path_2 == regen_path
    assert len(calls) == 1

    status, html = _dispatch_get(state, "/")
    assert status == 200
    assert b"Voxel Forge UI" in html

    status, _ = _dispatch_get(state, "/api/sessions/sample-slime/files/../../etc/passwd")
    assert status == 400
