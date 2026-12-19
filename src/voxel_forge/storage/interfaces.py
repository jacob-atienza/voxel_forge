"""Abstract persistence, artifact storage, and background job queue interfaces."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol


class SessionStore(Protocol):
    def list_sessions(self, *, tenant_id: str | None = None) -> list[dict[str, Any]]: ...

    def get_session(self, slug: str, *, tenant_id: str | None = None) -> dict[str, Any] | None: ...

    def duplicate_session(
        self,
        slug: str,
        *,
        tenant_id: str | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any]: ...

    def request_cancel(self, slug: str, *, tenant_id: str | None = None) -> bool: ...


class ArtifactStore(Protocol):
    def save_upload(self, tenant_id: str, filename: str, data: bytes) -> Path: ...

    def resolve_upload(self, tenant_id: str, upload_id: str) -> Path | None: ...


class JobQueue(Protocol):
    def list_jobs(self, *, tenant_id: str | None = None) -> list[dict[str, Any]]: ...

    def get(self, job_id: str) -> Any | None: ...

    def start(
        self,
        kind: str,
        args: list[str],
        cwd: Path,
        *,
        session_dir: str | None = None,
        tenant_id: str = "local",
        env_overrides: dict[str, str] | None = None,
    ) -> Any: ...

    def cancel(self, job_id: str) -> bool: ...
