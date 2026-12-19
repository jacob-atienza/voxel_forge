"""Local filesystem implementations of SessionStore, ArtifactStore, and JobQueue."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from voxel_forge.core.grid import atomic_json


def _safe_child(root: Path, slug: str) -> Path | None:
    if not slug or "/" in slug or "\\" in slug or slug in (".", ".."):
        return None
    candidate = (root / slug).resolve()
    if candidate.parent != root.resolve() or not candidate.is_dir():
        return None
    return candidate


class LocalJsonSessionStore:
    """File-backed session store compatible with outputs/ directory layout."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def session_dir(self, slug: str) -> Path | None:
        return _safe_child(self.root, slug)

    def read_session_json(self, entry_dir: Path) -> dict[str, Any] | None:
        session_file = entry_dir / "session.json"
        if not session_file.is_file():
            return None
        try:
            return json.loads(session_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def duplicate_session(
        self,
        slug: str,
        *,
        tenant_id: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        src_dir = self.session_dir(slug)
        if not src_dir:
            raise FileNotFoundError("session not found")
        src_data = self.read_session_json(src_dir)
        if tenant_id and src_data and src_data.get("tenant_id") not in (None, tenant_id):
            raise PermissionError("access denied for this asset")

        new_slug = f"{slug[:48]}-copy-{uuid.uuid4().hex[:6]}"
        dst_dir = self.root / new_slug
        dst_dir.mkdir(parents=True, exist_ok=False)

        for fname in (
            "model.voxel.json",
            "initial.voxel.json",
            "model.lowpoly.json",
            "initial.lowpoly.json",
            "plan.json",
            "commands.json",
        ):
            src_file = src_dir / fname
            if src_file.is_file():
                shutil.copy2(src_file, dst_dir / fname)

        refs_src = src_dir / "references"
        if refs_src.is_dir():
            shutil.copytree(refs_src, dst_dir / "references", dirs_exist_ok=True)

        if src_data:
            new_state = dict(src_data)
            new_state["status"] = "created"
            new_state["phase"] = "render"
            new_state["iteration"] = 1
            new_state["best_iteration"] = None
            new_state["best_score"] = -1
            new_state["first_pass_score"] = None
            new_state["current_score"] = None
            new_state["score_history"] = []
            new_state["evaluations"] = []
            new_state["low_improvement_streak"] = 0
            new_state.pop("termination_reason", None)
            new_state.pop("review_status", None)
            new_state.pop("cancel_requested", None)
            new_state.pop("provider_usage", None)
            new_state.pop("context_audit", None)
            new_state["duplicated_from"] = slug
            if tenant_id:
                new_state["tenant_id"] = tenant_id
            if owner_id:
                new_state["owner_id"] = owner_id
            from voxel_forge.agent.budgets import Usage

            new_state["usage"] = Usage().model_dump()
            atomic_json(dst_dir / "session.json", new_state)

        return {"id": new_slug, "duplicated_from": slug}

    def request_cancel(self, slug: str, *, tenant_id: str | None = None) -> bool:
        entry_dir = self.session_dir(slug)
        if not entry_dir:
            return False
        data = self.read_session_json(entry_dir)
        if tenant_id and data and data.get("tenant_id") not in (None, tenant_id):
            raise PermissionError("access denied for this asset")
        (entry_dir / ".cancel-requested").write_text("1", encoding="utf-8")
        if data is not None:
            data["cancel_requested"] = True
            if data.get("status") in ("created", "running"):
                data["status"] = "canceled"
                data["termination_reason"] = "canceled_by_user"
                data["review_status"] = "canceled"
            atomic_json(entry_dir / "session.json", data)
        return True


class LocalArtifactStore:
    """Safe local upload staging store."""

    def __init__(self, root: Path):
        self.root = (root / ".uploads").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def save_upload(self, tenant_id: str, filename: str, data: bytes) -> Path:
        safe_tenant = "".join(c for c in tenant_id if c.isalnum() or c in ("-", "_")) or "local"
        upload_id = uuid.uuid4().hex[:12]
        folder = self.root / safe_tenant / upload_id
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / Path(filename).name
        dest.write_bytes(data)
        return dest

    def resolve_upload(self, tenant_id: str, upload_ref: str) -> Path | None:
        safe_tenant = "".join(c for c in tenant_id if c.isalnum() or c in ("-", "_")) or "local"
        tenant_dir = (self.root / safe_tenant).resolve()
        if not tenant_dir.is_dir():
            return None
        candidate = (tenant_dir / upload_ref).resolve()
        try:
            candidate.relative_to(tenant_dir)
        except ValueError:
            return None
        return candidate if candidate.is_file() else None


@dataclass
class Job:
    """Durable background CLI subprocess with buffered JSON/log events for SSE."""

    id: str
    kind: str
    command: list[str]
    session_dir: str | None = None
    tenant_id: str = "local"
    status: str = "running"
    returncode: int | None = None
    created_at: float = field(default_factory=time.time)
    events: list[dict[str, Any]] = field(default_factory=list)
    condition: threading.Condition = field(default_factory=threading.Condition)
    process: subprocess.Popen[str] | None = None

    def push(self, event: dict[str, Any]) -> None:
        with self.condition:
            self.events.append(event)
            self.condition.notify_all()

    def finish(self, returncode: int, *, canceled: bool = False) -> None:
        with self.condition:
            self.returncode = returncode
            if canceled:
                self.status = "canceled"
            else:
                self.status = "completed" if returncode == 0 else "failed"
            self.events.append(
                {
                    "event": "job_finished",
                    "status": self.status,
                    "returncode": returncode,
                    "session": self.session_dir,
                }
            )
            self.condition.notify_all()

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "returncode": self.returncode,
            "session": self.session_dir,
            "tenant_id": self.tenant_id,
            "created_at": self.created_at,
            "event_count": len(self.events),
        }


class JobConflictError(RuntimeError):
    """Raised when a session already has an active running job."""


class JobManager:
    """Tracks background generation, resume, and refine jobs with per-session locks."""

    def __init__(self, jobs_dir: Path | None = None) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._jobs_dir = jobs_dir
        if self._jobs_dir is not None:
            self._jobs_dir.mkdir(parents=True, exist_ok=True)
            self._recover_orphans()

    def _persist_job(self, job: Job) -> None:
        if self._jobs_dir is None:
            return
        atomic_json(self._jobs_dir / f"{job.id}.json", job.summary())

    def _recover_orphans(self) -> None:
        if self._jobs_dir is None:
            return
        for path in sorted(self._jobs_dir.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if data.get("status") == "running":
                data["status"] = "interrupted"
                atomic_json(path, data)
            job = Job(
                id=str(data["id"]),
                kind=str(data.get("kind", "generate")),
                command=[],
                session_dir=data.get("session"),
                tenant_id=str(data.get("tenant_id", "local")),
                status=str(data.get("status", "interrupted")),
                returncode=data.get("returncode"),
                created_at=float(data.get("created_at", 0.0)),
            )
            self._jobs[job.id] = job

    def list_jobs(self, *, tenant_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                job.summary()
                for job in sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
                if tenant_id is None or job.tenant_id == tenant_id
            ]

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active_for_session(self, session_slug: str) -> Job | None:
        with self._lock:
            for job in self._jobs.values():
                if job.session_dir == session_slug and job.status == "running":
                    return job
        return None

    def start(
        self,
        kind: str,
        args: list[str],
        cwd: Path,
        session_dir: str | None = None,
        *,
        tenant_id: str = "local",
        env_overrides: dict[str, str] | None = None,
    ) -> Job:
        with self._lock:
            if session_dir:
                for existing in self._jobs.values():
                    if existing.session_dir == session_dir and existing.status == "running":
                        raise JobConflictError(
                            f"session {session_dir} already has a running job ({existing.id})"
                        )
            job_id = uuid.uuid4().hex[:12]
            cmd = [sys.executable, "-m", "voxel_forge.cli", *args]
            job = Job(
                id=job_id,
                kind=kind,
                command=cmd,
                session_dir=session_dir,
                tenant_id=tenant_id,
            )
            self._jobs[job_id] = job
            self._persist_job(job)

        thread = threading.Thread(
            target=self._run_job,
            args=(job, cwd, env_overrides or {}),
            daemon=True,
        )
        thread.start()
        return job

    def cancel_session(self, session_slug: str) -> bool:
        job = self.active_for_session(session_slug)
        if not job:
            return False
        return self.cancel(job.id)

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if not job or job.status != "running":
            return False
        proc = job.process
        if proc is not None and proc.poll() is None:
            proc.terminate()
        job.push({"event": "job_canceling", "job_id": job.id})
        return True

    def _run_job(self, job: Job, cwd: Path, env_overrides: dict[str, str]) -> None:
        job.push({"event": "job_started", "job_id": job.id, "kind": job.kind})
        env = dict(os.environ)
        env.update(env_overrides)
        try:
            proc = subprocess.Popen(
                job.command,
                cwd=str(cwd),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            job.process = proc
        except OSError as error:
            job.push({"event": "error", "error": str(error), "type": type(error).__name__})
            job.finish(2)
            self._persist_job(job)
            return

        assert proc.stdout is not None
        canceled = False
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    if "session" in parsed and isinstance(parsed["session"], str):
                        job.session_dir = Path(parsed["session"]).name
                        self._persist_job(job)
                    if parsed.get("status") == "canceled":
                        canceled = True
                    job.push(parsed)
                    continue
            except json.JSONDecodeError:
                pass
            job.push({"event": "log", "message": line})

        returncode = proc.wait()
        job.finish(returncode, canceled=canceled or returncode < 0)
        self._persist_job(job)
