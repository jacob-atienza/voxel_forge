"""Thread-safe HTTP API, SSE job runner, security boundaries, and static UI server."""

from __future__ import annotations

import base64
import json
import mimetypes
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from voxel_forge.agent.tools import inspect_model
from voxel_forge.config import AppConfig, blender_path
from voxel_forge.core.grid import load
from voxel_forge.export.manifest import manifest
from voxel_forge.render.renderer import process
from voxel_forge.security import (
    AuthContext,
    AuthProvider,
    LocalDevAuthProvider,
    RateLimiter,
    SignedTokenAuthProvider,
    check_tenant_access,
    sanitize_error,
    validate_image_upload,
)
from voxel_forge.storage.local import (
    Job,
    JobConflictError,
    JobManager,
    LocalArtifactStore,
    LocalJsonSessionStore,
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}

STAGE_LABELS = {
    "concept": "Designing",
    "concept-uncertain": "Designing",
    "plan": "Designing",
    "build": "Building model",
    "render": "Evaluating",
    "evaluate": "Evaluating",
    "refine": "Refining",
    "apply": "Refining",
    "export": "Preparing exports",
    "done": "Complete",
}

PRODUCTION_ALLOWED_FILE_PREFIXES = ("references/", "final/", "iteration-")
PRODUCTION_BLOCKED_FILENAMES = {
    "session.json",
    "plan.json",
    "commands.json",
    "pending-edit.json",
    "concept.json",
    "blender.log",
    "geometry-job.json",
    "render-report.json",
    "source.voxel.json",
    "source.lowpoly.json",
}


def recovery_message(data: dict) -> str | None:
    if not data.get("last_error"):
        return None
    if data.get("recovered_from_failure"):
        if data.get("export_error"):
            return "Your best valid model is saved. Retry export to download it."
        return (
            "Refinement stopped safely. Your best valid model and exports are available for review."
        )
    if data.get("outcome") == "provider-failure":
        return (
            "The model service could not finish. Your saved progress is preserved; try again later."
        )
    if data.get("failed_phase") == "plan":
        return "The design response could not be completed. Please retry generation."
    return "The edit could not be applied safely. Saved geometry is unchanged; retry refinement."


def stage_label(phase: str) -> str:
    return STAGE_LABELS.get(phase, "Processing")


class ServerState:
    """Shared workspace paths, stores, security, and job manager for HTTP requests."""

    def __init__(
        self,
        outputs_dir: Path,
        static_dir: Path | None = None,
        cwd: Path | None = None,
        app_config: AppConfig | None = None,
    ):
        self.config = app_config or AppConfig.for_environment()
        self.outputs_dir = outputs_dir.resolve()
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.static_dir = static_dir.resolve() if static_dir else None
        self.cwd = (cwd or self.outputs_dir.parent).resolve()
        self.sessions = LocalJsonSessionStore(self.outputs_dir)
        self.artifacts = LocalArtifactStore(self.outputs_dir)
        self.jobs = JobManager(jobs_dir=self.outputs_dir / ".jobs")
        self.auth: AuthProvider = (
            SignedTokenAuthProvider(self.config.auth_secret)
            if self.config.auth_mode == "bearer"
            else LocalDevAuthProvider()
        )
        self.limiter = RateLimiter(self.config.rate_limit_rpm)


def _safe_child(root: Path, slug: str) -> Path | None:
    if not slug or "/" in slug or "\\" in slug or slug in (".", ".."):
        return None
    candidate = (root / slug).resolve()
    if candidate.parent != root.resolve() or not candidate.is_dir():
        return None
    return candidate


def _safe_subpath(base: Path, rel: str) -> Path | None:
    clean = unquote(rel).lstrip("/")
    if not clean:
        return None
    candidate = (base / clean).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError:
        return None
    return candidate


def _list_iteration_dirs(session_dir: Path) -> list[Path]:
    dirs = [
        p
        for p in session_dir.iterdir()
        if p.is_dir() and p.name.startswith("iteration-") and p.name[10:].isdigit()
    ]
    return sorted(dirs, key=lambda p: int(p.name[10:]))


def _pick_thumbnail(session_dir: Path) -> str | None:
    candidates: list[Path] = []
    final_dir = session_dir / "final"
    if final_dir.is_dir():
        candidates.extend([final_dir / "three-quarter.png", final_dir / "thumbnail.png"])
    iter_dirs = _list_iteration_dirs(session_dir)
    if iter_dirs:
        last_iter = iter_dirs[-1]
        candidates.extend([last_iter / "three-quarter.png", last_iter / "thumbnail.png"])
    candidates.append(session_dir / "references" / "concept.png")
    for candidate in candidates:
        if candidate.is_file():
            rel = candidate.relative_to(session_dir).as_posix()
            return f"/api/sessions/{session_dir.name}/files/{rel}"
    return None


def _reconcile_legacy_usage(entry_dir: Path, data: dict[str, Any]) -> dict[str, Any]:
    """Synthesize accurate token breakdown for legacy v2 sessions without mutating disk."""
    usage = dict(data.get("usage", {}))
    if usage.get("token_source") in ("provider", "mixed"):
        return usage
    pu = list(data.get("provider_usage", []))
    concept_file = entry_dir / "references" / "concept.json"
    concept_usage: dict[str, Any] = {}
    if concept_file.is_file():
        try:
            concept_usage = json.loads(concept_file.read_text(encoding="utf-8")).get(
                "provider_usage", {}
            )
        except (OSError, json.JSONDecodeError):
            concept_usage = {}
    if not pu and not concept_usage:
        return usage
    inp = int(concept_usage.get("input_tokens", 0) or 0) + sum(
        int(x.get("input_tokens", x.get("prompt_tokens", 0)) or 0) for x in pu
    )
    cached = min(
        inp,
        int(concept_usage.get("cached_input_tokens", 0) or 0)
        + sum(int(x.get("cached_input_tokens", 0)) or 0 for x in pu),
    )
    out = int(concept_usage.get("output_tokens", 0) or 0) + sum(
        int(x.get("output_tokens", x.get("completion_tokens", 0)) or 0) for x in pu
    )
    reasoning = min(
        out,
        int(
            concept_usage.get("reasoning_output_tokens", concept_usage.get("reasoning_tokens", 0))
            or 0
        )
        + sum(int(x.get("reasoning_tokens", x.get("reasoning_output_tokens", 0)) or 0) for x in pu),
    )
    usage["credits_consumed"] = data.get("credits", {}).get("consumed", 0)
    total = inp + out
    reserved = int(usage.get("tokens", 0) or 0)
    usage.update(
        {
            "reserved_tokens": reserved,
            "input_tokens": inp,
            "cached_input_tokens": cached,
            "uncached_input_tokens": max(0, inp - cached),
            "output_tokens": out,
            "reasoning_tokens": reasoning,
            "total_tokens": total,
            "token_source": "provider" if total > 0 else "estimated",
        }
    )
    return usage


def _summarize_entry(
    entry_dir: Path,
    *,
    expose_internals: bool = True,
    auth: AuthContext | None = None,
) -> dict[str, Any] | None:
    session_file = entry_dir / "session.json"
    model_file = entry_dir / "model.voxel.json"
    lowpoly_file = entry_dir / "model.lowpoly.json"
    has_model = model_file.is_file() or lowpoly_file.is_file()
    if not session_file.is_file() and not has_model:
        return None

    mtime_file = (
        session_file
        if session_file.is_file()
        else (model_file if model_file.is_file() else lowpoly_file)
    )
    mtime = mtime_file.stat().st_mtime
    summary: dict[str, Any] = {
        "id": entry_dir.name,
        "kind": "session" if session_file.is_file() else "model",
        "generation_mode": "low_poly" if lowpoly_file.is_file() else "voxel",
        "updated_at": mtime,
        "thumbnail": _pick_thumbnail(entry_dir),
        "has_final": (entry_dir / "final").is_dir(),
        "has_model": has_model,
    }

    if session_file.is_file():
        try:
            data = json.loads(session_file.read_text(encoding="utf-8"))
            if auth is not None:
                check_tenant_access(data, auth)
            prof = data.get("profile", {})
            phase = str(data.get("phase", "unknown"))
            summary.update(
                {
                    "generation_mode": data.get(
                        "generation_mode",
                        "low_poly" if lowpoly_file.is_file() else "voxel",
                    ),
                    "prompt": data.get("prompt", entry_dir.name),
                    "phase": phase,
                    "stage_label": stage_label(phase),
                    "status": data.get("status"),
                    "review_status": data.get("review_status"),
                    "termination_reason": data.get("termination_reason"),
                    "preset": data.get("preset", "standard"),
                    "iteration": data.get("iteration", 0),
                    "profile_name": prof.get("name", "mutate-a-lab"),
                }
            )
            if expose_internals:
                summary.update(
                    {
                        "first_pass_score": data.get("first_pass_score"),
                        "current_score": data.get("current_score"),
                        "best_score": data.get("best_score", 0.0),
                        "best_iteration": data.get("best_iteration", 0),
                        "backend": data.get("backend", "codex"),
                        "provider_model": data.get("provider_model"),
                        "shape": data.get("shape", [64, 64, 64]),
                        "artistic_resolution": [prof.get("artistic_resolution", 32)] * 3,
                        "usage": _reconcile_legacy_usage(entry_dir, data),
                        "limits": data.get("limits", {}),
                    }
                )
        except PermissionError:
            return None
        except (OSError, json.JSONDecodeError):
            summary["prompt"] = entry_dir.name
            summary["phase"] = "corrupt"
            summary["stage_label"] = "Failed"
    else:
        summary["prompt"] = entry_dir.name
        summary["phase"] = "local"
        summary["stage_label"] = "Complete"

    return summary


def _session_detail(entry_dir: Path, *, expose_internals: bool = True) -> dict[str, Any]:
    slug = entry_dir.name
    detail: dict[str, Any] = {
        "id": slug,
        "kind": "session" if (entry_dir / "session.json").is_file() else "model",
        "session": None,
        "plan": None,
        "model": None,
        "iterations": [],
        "final": None,
        "references": [],
        "concept_meta": None,
        "reference_status": None,
    }
    session_file = entry_dir / "session.json"
    if session_file.is_file():
        sess_data = json.loads(session_file.read_text(encoding="utf-8"))
        if expose_internals:
            sess_data["usage"] = _reconcile_legacy_usage(entry_dir, sess_data)
            detail["session"] = sess_data
        else:
            phase = str(sess_data.get("phase", "unknown"))
            detail["session"] = {
                "generation_mode": sess_data.get("generation_mode", "voxel"),
                "prompt": sess_data.get("prompt", slug),
                "phase": phase,
                "stage_label": stage_label(phase),
                "status": sess_data.get("status"),
                "review_status": sess_data.get("review_status"),
                "outcome": sess_data.get("outcome"),
                "recovery_action": sess_data.get("recovery_action"),
                "termination_reason": sess_data.get("termination_reason"),
                "preset": sess_data.get("preset", "standard"),
                "iteration": sess_data.get("iteration", 0),
                "best_iteration": sess_data.get("best_iteration"),
                "last_error": recovery_message(sess_data),
                "usage": {
                    "credits_consumed": sess_data.get("credits", {}).get("consumed"),
                    "credits_estimated": sess_data.get("credits", {}).get("estimated"),
                },
                "profile": {
                    "name": sess_data.get("profile", {}).get("name", "mutate-a-lab"),
                    "style": sess_data.get("profile", {}).get("style", ""),
                    "palette": sess_data.get("profile", {}).get("palette", []),
                },
            }
        detail["reference_status"] = sess_data.get("reference_status")

    plan_file = entry_dir / "plan.json"
    if expose_internals and plan_file.is_file():
        try:
            detail["plan"] = json.loads(plan_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            detail["plan"] = None

    project_refs: list[str] = []
    model_file = entry_dir / "model.voxel.json"
    lowpoly_file = entry_dir / "model.lowpoly.json"
    if model_file.is_file():
        project = load(model_file)
        project_refs = list(project.references)
        info = inspect_model(model_file)
        comp_details: dict[str, Any] = {}
        for cname, comp in project.components.items():
            pts = [c.position for c in comp.cells]
            comp_details[cname] = {
                "voxel_count": len(comp.cells),
                "pivot": list(comp.pivot),
                "animated": comp.animated,
                "visible": True,
                "bounds": (
                    {
                        "minimum": [min(p[i] for p in pts) for i in range(3)],
                        "maximum": [max(p[i] for p in pts) + 1 for i in range(3)],
                    }
                    if pts
                    else None
                ),
            }
        detail["model"] = {
            "mode": "voxel",
            "name": project.name,
            "shape": list(project.shape),
            "voxel_scale": project.voxel_scale,
            "state_hash": info["state_hash"],
            "voxel_count": info["occupied_voxels"],
            "palette": list(project.palette),
            "materials": {k: v.model_dump() for k, v in project.materials.items()},
            "components": comp_details,
            "references": project_refs,
        }
    elif lowpoly_file.is_file():
        from voxel_forge.lowpoly.model import load_lowpoly

        lp_project = load_lowpoly(lowpoly_file)
        project_refs = list(lp_project.references)
        lp_comps: dict[str, Any] = {}
        for cname, comp in lp_project.components.items():
            lp_comps[cname] = {
                "voxel_count": len(comp.parts),
                "part_count": len(comp.parts),
                "pivot": list(comp.pivot),
                "animated": comp.animated,
                "visible": True,
                "bounds": lp_project.component_bounds(cname),
            }
        detail["model"] = {
            "mode": "low_poly",
            "name": lp_project.name,
            "shape": [0, 0, 0],
            "voxel_scale": 1.0,
            "state_hash": lp_project.digest(),
            "voxel_count": 0,
            "part_count": lp_project.total_parts(),
            "estimated_triangles": lp_project.estimated_triangles(),
            "triangle_budget": lp_project.triangle_budget,
            "palette": list(lp_project.palette),
            "materials": {k: v.model_dump() for k, v in lp_project.materials.items()},
            "components": lp_comps,
            "references": project_refs,
        }

    refs_dir = entry_dir / "references"
    if refs_dir.is_dir():
        concept_meta_file = refs_dir / "concept.json"
        if expose_internals and concept_meta_file.is_file():
            try:
                detail["concept_meta"] = json.loads(concept_meta_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                detail["concept_meta"] = None
        detail["references"] = [
            {
                "name": p.name,
                "url": f"/api/sessions/{slug}/files/references/{p.name}",
            }
            for p in sorted(refs_dir.iterdir())
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
        ]
    if detail["reference_status"] is None:
        if detail["references"]:
            mode = (
                "generated-concept" if (refs_dir / "concept.json").is_file() else "user-reference"
            )
            detail["reference_status"] = {
                "mode": mode,
                "verified": True,
                "image_count": len(detail["references"]),
                "files": [{"path": r["name"], "exists": True} for r in detail["references"]],
            }
        elif project_refs:
            detail["reference_status"] = {
                "mode": "workspace-reference",
                "verified": False,
                "image_count": len(project_refs),
                "files": [{"path": r, "exists": False} for r in project_refs],
            }
        else:
            detail["reference_status"] = {
                "mode": "text-only" if detail["session"] else "none",
                "verified": bool(detail["session"]),
                "image_count": 0,
                "files": [],
            }

    for iter_dir in _list_iteration_dirs(entry_dir):
        idx = int(iter_dir.name[10:])
        images = {
            p.stem: f"/api/sessions/{slug}/files/{iter_dir.name}/{p.name}"
            for p in sorted(iter_dir.glob("*.png"))
        }
        report = None
        report_file = iter_dir / "render-report.json"
        if expose_internals and report_file.is_file():
            try:
                report = json.loads(report_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                report = None
        detail["iterations"].append(
            {
                "iteration": idx,
                "name": iter_dir.name,
                "images": images,
                "has_model": (iter_dir / "source.voxel.json").is_file()
                or (iter_dir / "source.lowpoly.json").is_file(),
                "report": report,
            }
        )

    final_dir = entry_dir / "final"
    if final_dir.is_dir():
        exports = []
        allowed_export_exts = (
            (".fbx", ".obj", ".mtl", ".glb")
            if not expose_internals
            else (
                ".fbx",
                ".obj",
                ".mtl",
                ".glb",
                ".json",
            )
        )
        for p in sorted(final_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in allowed_export_exts:
                exports.append(
                    {
                        "name": p.name,
                        "bytes": p.stat().st_size,
                        "url": f"/api/sessions/{slug}/files/final/{p.name}",
                    }
                )
        final_images = {
            p.stem: f"/api/sessions/{slug}/files/final/{p.name}"
            for p in sorted(final_dir.glob("*.png"))
        }
        detail["final"] = {"images": final_images, "exports": exports}

    return detail


def _doctor_payload() -> dict[str, Any]:
    blender: str | None = None
    blender_ready = False
    try:
        blender = str(blender_path())
        blender_ready = True
    except ValueError as error:
        blender = str(error)

    codex_ready = False
    codex_info: dict[str, Any]
    try:
        from voxel_forge.agent.codex_provider import CodexProvider

        provider = CodexProvider()
        provider.verify()
        codex_ready = True
        codex_info = {
            "ready": True,
            "model": provider.model,
            "models": provider.discover(),
        }
    except ValueError as error:
        codex_info = {"ready": False, "error": str(error)}

    antigravity_ready = False
    antigravity_info: dict[str, Any]
    try:
        from voxel_forge.agent.antigravity_provider import AntigravityProvider

        agy_provider = AntigravityProvider()
        agy_provider.verify()
        antigravity_ready = True
        antigravity_info = {
            "ready": True,
            "model": agy_provider.model,
            "models": agy_provider.discover(),
        }
    except ValueError as error:
        antigravity_info = {"ready": False, "error": str(error)}

    return {
        "python": sys.version.split()[0],
        "blender_ready": blender_ready,
        "blender": blender,
        "codex_ready": codex_ready,
        "codex": codex_info,
        "antigravity_ready": antigravity_ready,
        "antigravity": antigravity_info,
    }


def _resolve_export_profile(entry_dir: Path) -> str:
    report_file = entry_dir / "final" / "render-report.json"
    if report_file.is_file():
        try:
            report = json.loads(report_file.read_text(encoding="utf-8"))
            name = report.get("export_profile", {}).get("name")
            if isinstance(name, str) and name:
                return name
        except (OSError, json.JSONDecodeError):
            pass
    if (entry_dir / "model.lowpoly.json").is_file():
        return "unity"
    if (entry_dir / "session.json").is_file():
        try:
            sess = json.loads((entry_dir / "session.json").read_text(encoding="utf-8"))
            if sess.get("generation_mode") == "low_poly":
                return str(sess.get("export_profile") or "unity")
        except (OSError, json.JSONDecodeError):
            pass
        return "roblox"
    return "generic"


def _report_matches_hash(report_path: Path, state_hash: str) -> bool:
    if not report_path.is_file():
        return False
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        return report.get("state_hash") == state_hash
    except (OSError, json.JSONDecodeError):
        return False


def _ensure_preview_glb(entry_dir: Path, iter_param: str | None = None) -> Path | None:
    is_lowpoly = (entry_dir / "model.lowpoly.json").is_file() or (
        entry_dir / "final" / "source.lowpoly.json"
    ).is_file()
    if iter_param and iter_param.isdigit():
        target_num = int(iter_param)
        matched = next(
            (p for p in _list_iteration_dirs(entry_dir) if int(p.name[10:]) == target_num),
            None,
        )
        iter_name = matched.name if matched else f"iteration-{target_num:03d}"
        lp_iter = entry_dir / iter_name / "source.lowpoly.json"
        if lp_iter.is_file():
            is_lowpoly = True
            model_path = lp_iter
        else:
            model_path = entry_dir / iter_name / "source.voxel.json"
        cache_key = iter_name
    else:
        if is_lowpoly:
            model_path = entry_dir / "model.lowpoly.json"
            if not model_path.is_file():
                model_path = entry_dir / "final" / "source.lowpoly.json"
        else:
            model_path = entry_dir / "model.voxel.json"
            if not model_path.is_file():
                model_path = entry_dir / "final" / "source.voxel.json"
        cache_key = "current"

    if not model_path.is_file():
        return None

    if is_lowpoly:
        from voxel_forge.lowpoly.model import load_lowpoly
        from voxel_forge.lowpoly.renderer import process_lowpoly

        lp_project = load_lowpoly(model_path)
        state_hash = lp_project.digest()
        if cache_key == "current":
            final_glb = entry_dir / "final" / "asset.glb"
            if final_glb.is_file() and _report_matches_hash(
                entry_dir / "final" / "render-report.json", state_hash
            ):
                return final_glb
        cache_dir = entry_dir / ".preview-glb" / cache_key
        cached_glb = cache_dir / "asset.glb"
        if cached_glb.is_file() and _report_matches_hash(
            cache_dir / "render-report.json", state_hash
        ):
            return cached_glb
        profile = _resolve_export_profile(entry_dir)
        process_lowpoly(lp_project, cache_dir, render=False, formats=["glb"], profile=profile)
        return cached_glb

    project = load(model_path)
    state_hash = project.digest()

    if cache_key == "current":
        final_glb = entry_dir / "final" / "asset.glb"
        if final_glb.is_file() and _report_matches_hash(
            entry_dir / "final" / "render-report.json", state_hash
        ):
            return final_glb

    cache_dir = entry_dir / ".preview-glb" / cache_key
    cached_glb = cache_dir / "asset.glb"
    if cached_glb.is_file() and _report_matches_hash(cache_dir / "render-report.json", state_hash):
        return cached_glb

    profile = _resolve_export_profile(entry_dir)
    process(project, cache_dir, render=False, formats=["glb"], profile=profile)
    return cached_glb


def _is_public_session_file(rel: str) -> bool:
    clean = unquote(rel).lstrip("/")
    name = Path(clean).name
    if name in PRODUCTION_BLOCKED_FILENAMES or clean.startswith(
        ("requests/", ".model.voxel.json.history/")
    ):
        return False
    if clean.endswith(".input.json") or clean.endswith(".log"):
        return False
    return clean.startswith(PRODUCTION_ALLOWED_FILE_PREFIXES)


class VoxelForgeHandler(BaseHTTPRequestHandler):
    """HTTP handler for the Voxel Forge REST API, SSE streams, and UI."""

    server_version = "VoxelForgeWeb/0.3"

    @property
    def state(self) -> ServerState:
        return self.server.state  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: object) -> None:
        return

    def _authenticate(self) -> AuthContext | None:
        try:
            headers = {k: v for k, v in self.headers.items()}
            return self.state.auth.authenticate(headers)
        except PermissionError as error:
            self._send_json({"error": str(error)}, HTTPStatus.UNAUTHORIZED)
            return None

    def _send_cors(self) -> None:
        origins = self.state.config.cors_origins
        if "*" in origins:
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origins:
            req_origin = self.headers.get("Origin", "")
            if req_origin in origins:
                self.send_header("Access-Control-Allow-Origin", req_origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self._send_cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        if length > self.state.config.max_upload_bytes * 2:
            raise ValueError("request body exceeds maximum allowed size")
        raw = self.rfile.read(length).decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _serve_file(
        self, path: Path, *, content_type: str | None = None, no_store: bool = False
    ) -> None:
        if not path.is_file():
            self._send_json({"error": "File not found"}, HTTPStatus.NOT_FOUND)
            return
        mime = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._send_cors()
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if no_store:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _check_session_access(self, entry_dir: Path, auth: AuthContext) -> bool:
        data = self.state.sessions.read_session_json(entry_dir)
        try:
            check_tenant_access(data, auth)
            return True
        except PermissionError as error:
            self._send_json({"error": str(error)}, HTTPStatus.FORBIDDEN)
            return False

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json({"ok": True, "env": self.state.config.env})
            return
        if path == "/api/config":
            self._send_json(self.state.config.public_capabilities())
            return

        if path.startswith("/api/"):
            auth = self._authenticate()
            if auth is None:
                return
        else:
            auth = AuthContext(user_id="anonymous", tenant_id="local", role="user")

        if path == "/api/analytics":
            if self.state.config.env != "development" and not (
                auth.authenticated and auth.role == "admin"
            ):
                self._send_json(
                    {"error": "Analytics requires development or administrator access"},
                    HTTPStatus.FORBIDDEN,
                )
                return
            from voxel_forge.billing.analytics import Economics, aggregate, session_analytics

            try:
                economics = Economics.model_validate(
                    {k: float(v[0]) for k, v in query.items() if k in Economics.model_fields}
                )
            except ValueError:
                self._send_json(
                    {"error": "Invalid economics configuration"}, HTTPStatus.BAD_REQUEST
                )
                return
            rows = []
            skipped = 0
            for folder in sorted(self.state.outputs_dir.iterdir()):
                if (folder / "session.json").is_file():
                    try:
                        rows.append(session_analytics(folder, economics))
                    except (ValueError, OSError, KeyError, TypeError):
                        skipped += 1
            self._send_json(
                {
                    "sessions": rows,
                    "groups": aggregate(rows),
                    "provider_groups": aggregate([{**row, "model": "All models"} for row in rows]),
                    "skipped_corrupt_sessions": skipped,
                    "economics": economics.model_dump(),
                }
            )
            return

        if path == "/api/models":
            from voxel_forge.agent.registry import public_registry

            self._send_json(public_registry(self.state.config.env))
            return

        if path == "/api/doctor":
            if not self.state.config.diagnostic_endpoints:
                self._send_json({"error": "Diagnostic endpoint disabled"}, HTTPStatus.FORBIDDEN)
                return
            self._send_json(_doctor_payload())
            return

        if path == "/api/sessions":
            items = []
            for entry in self.state.outputs_dir.iterdir():
                if entry.is_dir():
                    summary = _summarize_entry(
                        entry,
                        expose_internals=self.state.config.expose_internals,
                        auth=auth,
                    )
                    if summary:
                        items.append(summary)
            items.sort(key=lambda item: item["updated_at"], reverse=True)
            self._send_json({"sessions": items})
            return

        if path == "/api/jobs":
            tenant_filter = auth.tenant_id if auth.authenticated and auth.role != "admin" else None
            self._send_json({"jobs": self.state.jobs.list_jobs(tenant_id=tenant_filter)})
            return

        if path.startswith("/api/jobs/") and path.endswith("/events"):
            job_id = path[len("/api/jobs/") : -len("/events")].strip("/")
            job = self.state.jobs.get(job_id)
            if not job:
                self._send_json({"error": "Job not found"}, HTTPStatus.NOT_FOUND)
                return
            if auth.authenticated and auth.role != "admin" and job.tenant_id != auth.tenant_id:
                self._send_json({"error": "Forbidden"}, HTTPStatus.FORBIDDEN)
                return
            self._stream_job_events(job, expose_internals=self.state.config.expose_internals)
            return

        if path.startswith("/api/sessions/"):
            rest = path[len("/api/sessions/") :]
            parts = rest.split("/", 2)
            slug = unquote(parts[0])
            entry_dir = _safe_child(self.state.outputs_dir, slug)
            if not entry_dir:
                self._send_json({"error": "Session not found"}, HTTPStatus.NOT_FOUND)
                return
            if not self._check_session_access(entry_dir, auth):
                return
            if len(parts) == 1:
                self._send_json(
                    _session_detail(entry_dir, expose_internals=self.state.config.expose_internals)
                )
                return
            if len(parts) == 2 and parts[1] == "preview.glb":
                iter_param = query.get("iteration", [None])[0]
                try:
                    glb_path = _ensure_preview_glb(entry_dir, iter_param)
                except (ValueError, OSError) as error:
                    msg = sanitize_error(error, debug=self.state.config.debug)
                    self._send_json({"error": msg}, HTTPStatus.INTERNAL_SERVER_ERROR)
                    return
                if not glb_path or not glb_path.is_file():
                    self._send_json({"error": "Preview GLB unavailable"}, HTTPStatus.NOT_FOUND)
                    return
                self._serve_file(glb_path, content_type="model/gltf-binary", no_store=True)
                return
            if len(parts) >= 2 and parts[1] == "files":
                rel = parts[2] if len(parts) == 3 else ""
                if not self.state.config.expose_internals and not _is_public_session_file(rel):
                    self._send_json({"error": "File access forbidden"}, HTTPStatus.FORBIDDEN)
                    return
                target = _safe_subpath(entry_dir, rel)
                if not target:
                    self._send_json({"error": "Invalid file path"}, HTTPStatus.BAD_REQUEST)
                    return
                self._serve_file(target)
                return

        if self.state.static_dir and self.state.static_dir.is_dir():
            rel = "index.html" if path == "/" else path.lstrip("/")
            candidate = _safe_subpath(self.state.static_dir, rel)
            if candidate and candidate.is_file():
                self._serve_file(candidate)
                return
            index_file = self.state.static_dir / "index.html"
            if index_file.is_file() and not path.startswith("/api/"):
                self._serve_file(index_file)
                return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        auth = self._authenticate()
        if auth is None:
            return

        try:
            self.state.limiter.check(auth.tenant_id)
        except RuntimeError as error:
            self._send_json({"error": str(error)}, HTTPStatus.TOO_MANY_REQUESTS)
            return

        try:
            body = self._read_json()
        except (ValueError, json.JSONDecodeError) as error:
            self._send_json(
                {"error": sanitize_error(error, debug=self.state.config.debug)},
                HTTPStatus.BAD_REQUEST,
            )
            return

        worker_env = {
            "VOXEL_FORGE_ENV": self.state.config.env,
            "VOXEL_FORGE_TENANT_ID": auth.tenant_id,
            "VOXEL_FORGE_USER_ID": auth.user_id,
        }

        if path == "/api/uploads":
            filename = str(body.get("filename", "reference.png"))
            b64 = str(body.get("data_base64", ""))
            if "," in b64 and b64.startswith("data:"):
                b64 = b64.split(",", 1)[1]
            try:
                raw = base64.b64decode(b64, validate=True)
                clean_name, validated_bytes = validate_image_upload(
                    raw, filename, self.state.config.max_upload_bytes
                )
                saved = self.state.artifacts.save_upload(
                    auth.tenant_id, clean_name, validated_bytes
                )
                rel_ref = saved.relative_to(
                    self.state.artifacts.root
                    / saved.relative_to(self.state.artifacts.root).parts[0]
                ).as_posix()
            except (ValueError, OSError) as error:
                self._send_json(
                    {"error": sanitize_error(error, debug=self.state.config.debug)},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            self._send_json({"upload_ref": rel_ref, "filename": clean_name}, HTTPStatus.CREATED)
            return

        if path == "/api/generate":
            prompt = str(body.get("prompt", "")).strip()
            if not prompt:
                self._send_json({"error": "prompt is required"}, HTTPStatus.BAD_REQUEST)
                return
            requested_provider = body.get("provider")
            selected_model = None
            if body.get("model_key"):
                from voxel_forge.agent.registry import resolve

                try:
                    selected_model = resolve(str(body["model_key"]), self.state.config.env)
                except ValueError as error:
                    self._send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
                    return
                requested_provider = selected_model.provider
            elif self.state.config.env == "production" and requested_provider:
                self._send_json({"error": "Select a registered model"}, HTTPStatus.BAD_REQUEST)
                return
            if (
                self.state.config.env == "production"
                and requested_provider == "codex"
                and not self.state.config.allow_codex_in_production
            ):
                self._send_json(
                    {"error": "codex provider is disabled in production"},
                    HTTPStatus.BAD_REQUEST,
                )
                return
            if (
                self.state.config.env == "production"
                and requested_provider == "antigravity"
                and not self.state.config.allow_antigravity_in_production
            ):
                self._send_json(
                    {"error": "antigravity provider is disabled in production"},
                    HTTPStatus.BAD_REQUEST,
                )
                return

            args = ["generate", "--prompt", prompt]
            if selected_model:
                if selected_model.model != "auto":
                    args += ["--agent-model", selected_model.model]
                import os

                ceiling = float(os.environ.get("VOXEL_FORGE_MAX_GENERATION_USD", "0"))
                if selected_model.provider not in ("codex", "antigravity"):
                    free_only = os.environ.get("VOXEL_FORGE_API_FREE_ONLY", "1") == "1"
                    if ceiling <= 0 and not free_only:
                        self._send_json(
                            {"error": "Generation is temporarily unavailable"},
                            HTTPStatus.SERVICE_UNAVAILABLE,
                        )
                        return
                    args += [
                        "--max-cost",
                        str(ceiling),
                        "--input-price",
                        str(selected_model.input_per_million),
                        "--output-price",
                        str(selected_model.output_per_million),
                    ]
                    worker_env["VOXEL_FORGE_API_FREE_ONLY"] = "1" if free_only else "0"
            if generation_mode := body.get("generation_mode"):
                if str(generation_mode) not in ("voxel", "low_poly"):
                    self._send_json(
                        {"error": "generation_mode must be 'voxel' or 'low_poly'"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                args += ["--generation-mode", str(generation_mode)]
            if export_prof := body.get("export_profile"):
                args += ["--export-profile", str(export_prof)]
            if preset := body.get("preset"):
                args += ["--preset", str(preset)]
            if profile := body.get("profile"):
                args += ["--profile", str(profile)]
            if requested_provider:
                args += ["--provider", str(requested_provider)]
            elif self.state.config.provider_mode != "auto":
                args += ["--provider", self.state.config.provider_mode]
            if resolution := body.get("resolution"):
                args += ["--resolution", str(int(resolution))]
            if iterations := body.get("iterations"):
                args += ["--iterations", str(int(iterations))]
            if max_calls := body.get("max_calls"):
                args += ["--max-calls", str(int(max_calls))]
            if session_seconds := body.get("session_seconds"):
                args += ["--session-seconds", str(float(session_seconds))]
            if concept_mode := body.get("concept_mode"):
                args += ["--concept-mode", str(concept_mode)]
            if category := body.get("category"):
                args += ["--category", str(category)]
            if components := body.get("components"):
                args += ["--components", str(components)]
            if animated := body.get("animated"):
                args += ["--animated", str(animated)]
            upload_refs = body.get("upload_refs") or []
            if isinstance(upload_refs, list):
                for ref in upload_refs[:4]:
                    resolved_ref = self.state.artifacts.resolve_upload(auth.tenant_id, str(ref))
                    if not resolved_ref:
                        self._send_json(
                            {"error": "invalid reference upload_ref"},
                            HTTPStatus.BAD_REQUEST,
                        )
                        return
                    args += ["--reference", str(resolved_ref)]
            job = self.state.jobs.start(
                "generate",
                args,
                self.state.cwd,
                tenant_id=auth.tenant_id,
                env_overrides=worker_env,
            )
            self._send_json(job.summary(), HTTPStatus.ACCEPTED)
            return

        if path.startswith("/api/sessions/"):
            rest = path[len("/api/sessions/") :]
            parts = rest.split("/", 1)
            slug = unquote(parts[0])
            action = parts[1] if len(parts) == 2 else ""
            entry_dir = _safe_child(self.state.outputs_dir, slug)
            if not entry_dir:
                self._send_json({"error": "Session not found"}, HTTPStatus.NOT_FOUND)
                return
            if not self._check_session_access(entry_dir, auth):
                return

            if action == "cancel":
                ok = self.state.sessions.request_cancel(slug)
                self.state.jobs.cancel_session(slug)
                self._send_json({"ok": ok, "status": "canceled"})
                return

            if action == "duplicate":
                try:
                    dup = self.state.sessions.duplicate_session(
                        slug, tenant_id=auth.tenant_id, owner_id=auth.user_id
                    )
                except (FileNotFoundError, PermissionError, OSError) as error:
                    self._send_json(
                        {"error": sanitize_error(error, debug=self.state.config.debug)},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                self._send_json(dup, HTTPStatus.CREATED)
                return

            if action in ("resume", "refine"):
                if not (entry_dir / "session.json").is_file():
                    self._send_json({"error": "No session.json to resume"}, HTTPStatus.BAD_REQUEST)
                    return
                args = ["resume", "--session", str(entry_dir)]
                if action == "refine" and not body.get("iterations"):
                    sess_data = self.state.sessions.read_session_json(entry_dir) or {}
                    cur_iter = int(sess_data.get("iteration", 1))
                    cur_calls = int(sess_data.get("limits", {}).get("calls", 7))
                    cur_used = int(sess_data.get("usage", {}).get("calls", 0))
                    args += [
                        "--iterations",
                        str(cur_iter + 2),
                        "--max-calls",
                        str(max(cur_calls + 4, cur_used + 4)),
                    ]
                else:
                    if preset := body.get("preset"):
                        args += ["--preset", str(preset)]
                    if iterations := body.get("iterations"):
                        args += ["--iterations", str(int(iterations))]
                    if max_calls := body.get("max_calls"):
                        args += ["--max-calls", str(int(max_calls))]
                    if session_seconds := body.get("session_seconds"):
                        args += ["--session-seconds", str(float(session_seconds))]
                try:
                    job = self.state.jobs.start(
                        action,
                        args,
                        self.state.cwd,
                        session_dir=slug,
                        tenant_id=auth.tenant_id,
                        env_overrides=worker_env,
                    )
                except JobConflictError as error:
                    self._send_json({"error": str(error)}, HTTPStatus.CONFLICT)
                    return
                self._send_json(job.summary(), HTTPStatus.ACCEPTED)
                return

            model_file = entry_dir / "model.voxel.json"
            lowpoly_file = entry_dir / "model.lowpoly.json"
            if not model_file.is_file() and not lowpoly_file.is_file():
                self._send_json({"error": "Model file not found"}, HTTPStatus.NOT_FOUND)
                return

            if action == "export":
                formats = str(body.get("formats", "fbx,obj,glb")).split(",")
                default_prof = "unity" if lowpoly_file.is_file() else "roblox"
                profile = str(body.get("profile", default_prof))
                out_dir = entry_dir / "final"
                if lowpoly_file.is_file() and not model_file.is_file():
                    from voxel_forge.lowpoly.model import load_lowpoly
                    from voxel_forge.lowpoly.renderer import lowpoly_manifest, process_lowpoly

                    lp_project = load_lowpoly(lowpoly_file)
                    report = process_lowpoly(
                        lp_project, out_dir, render=False, formats=formats, profile=profile
                    )
                    result = lowpoly_manifest(
                        load_lowpoly(out_dir / "source.lowpoly.json"), report, out_dir, profile
                    )
                else:
                    project = load(model_file)
                    report = process(
                        project, out_dir, render=False, formats=formats, profile=profile
                    )
                    result = manifest(load(out_dir / "source.voxel.json"), report, out_dir, profile)
                self._send_json(
                    {"ok": True, "manifest": result if self.state.config.expose_internals else {}}
                )
                return

            if action == "render":
                resolution = int(body.get("resolution", 640))
                samples = int(body.get("samples", 32))
                out_dir = entry_dir / "render"
                if lowpoly_file.is_file() and not model_file.is_file():
                    from voxel_forge.lowpoly.model import load_lowpoly
                    from voxel_forge.lowpoly.renderer import process_lowpoly

                    lp_project = load_lowpoly(lowpoly_file)
                    report = process_lowpoly(
                        lp_project, out_dir, resolution=resolution, samples=samples
                    )
                else:
                    project = load(model_file)
                    report = process(project, out_dir, resolution=resolution, samples=samples)
                self._send_json(
                    {"ok": True, "report": report if self.state.config.expose_internals else {}}
                )
                return

        self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def _stream_job_events(self, job: Job, *, expose_internals: bool = True) -> None:
        self.send_response(HTTPStatus.OK)
        self._send_cors()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        cursor = 0
        try:
            while True:
                with job.condition:
                    while cursor >= len(job.events) and job.status == "running":
                        job.condition.wait(timeout=15.0)
                        if cursor >= len(job.events) and job.status == "running":
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                    batch = job.events[cursor:]
                    cursor = len(job.events)
                    done = job.status != "running" and cursor >= len(job.events)

                for ev in batch:
                    out_ev = ev
                    if not expose_internals:
                        ev_name = ev.get("event")
                        if ev_name == "session_phase":
                            out_ev = {
                                "event": "stage",
                                "stage": stage_label(str(ev.get("phase", ""))),
                            }
                        elif ev_name == "provider_progress":
                            out_ev = {
                                "event": "provider_progress",
                                "status": ev.get("status"),
                                "chunks": ev.get("chunks"),
                                "elapsed_seconds": ev.get("elapsed_seconds"),
                            }
                        elif ev_name in ("job_started", "job_finished", "job_canceling"):
                            out_ev = {
                                "event": ev_name,
                                "status": ev.get("status"),
                                "session": ev.get("session"),
                            }
                        elif ev_name == "geometry_processed":
                            out_ev = {"event": "geometry_processed"}
                        elif "error" in ev:
                            out_ev = {"event": "error", "error": "Generation failed"}
                        else:
                            continue
                    chunk = f"data: {json.dumps(out_ev, default=str)}\n\n".encode()
                    self.wfile.write(chunk)
                self.wfile.flush()
                if done:
                    break
        except (BrokenPipeError, ConnectionResetError, OSError):
            return


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    outputs_dir: Path = Path("outputs"),
    static_dir: Path | None = None,
    app_config: AppConfig | None = None,
) -> ThreadingHTTPServer:
    """Create a configured ThreadingHTTPServer instance."""
    resolved_static = static_dir
    if resolved_static is None:
        candidate = Path(__file__).resolve().parents[3] / "web" / "dist"
        if candidate.is_dir():
            resolved_static = candidate
    server = ThreadingHTTPServer((host, port), VoxelForgeHandler)
    server.state = ServerState(  # type: ignore[attr-defined]
        outputs_dir=outputs_dir,
        static_dir=resolved_static,
        app_config=app_config,
    )
    return server


def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    outputs_dir: Path = Path("outputs"),
    static_dir: Path | None = None,
    app_config: AppConfig | None = None,
) -> None:
    """Run the Voxel Forge web server until interrupted."""
    server = create_server(
        host=host,
        port=port,
        outputs_dir=outputs_dir,
        static_dir=static_dir,
        app_config=app_config,
    )
    print(f"Voxel Forge web server listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
