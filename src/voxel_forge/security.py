"""Authentication, tenant isolation, upload validation, rate limiting, and error sanitization."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal, Protocol

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict

Role = Literal["user", "developer", "admin"]

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


class AuthContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str
    tenant_id: str
    role: Role = "user"
    authenticated: bool = False


class AuthProvider(Protocol):
    def authenticate(self, headers: dict[str, str]) -> AuthContext: ...


class LocalDevAuthProvider:
    """Anonymous local development context; never used when auth_mode == 'bearer'."""

    def __init__(self, default_role: Role = "developer"):
        self.default_role: Role = default_role

    def authenticate(self, headers: dict[str, str]) -> AuthContext:
        return AuthContext(
            user_id="local-dev",
            tenant_id="local",
            role=self.default_role,
            authenticated=False,
        )


class SignedTokenAuthProvider:
    """Stateless HMAC-SHA256 bearer token verifier for production APIs."""

    def __init__(self, secret: str):
        if len(secret) < 16:
            raise ValueError("auth secret must be at least 16 characters")
        self._secret = secret.encode("utf-8")

    def issue_token(
        self,
        user_id: str,
        tenant_id: str,
        role: Role = "user",
        ttl_seconds: int = 86400,
    ) -> str:
        payload = {
            "sub": user_id,
            "tenant_id": tenant_id,
            "role": role,
            "exp": int(time.time()) + ttl_seconds,
        }
        raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
        sig = hmac.new(self._secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{b64}.{sig}"

    def authenticate(self, headers: dict[str, str]) -> AuthContext:
        auth_header = headers.get("authorization") or headers.get("Authorization") or ""
        if not auth_header.startswith("Bearer "):
            raise PermissionError("authentication required")
        token = auth_header[len("Bearer ") :].strip()
        if "." not in token:
            raise PermissionError("invalid bearer token format")
        b64, sig = token.split(".", 1)
        expected = hmac.new(self._secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise PermissionError("invalid bearer token signature")
        padded = b64 + "=" * (-len(b64) % 4)
        try:
            payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            raise PermissionError("malformed token payload") from error
        if int(payload.get("exp", 0)) < int(time.time()):
            raise PermissionError("token expired")
        user_id = str(payload.get("sub", "")).strip()
        tenant_id = str(payload.get("tenant_id", "")).strip()
        role = payload.get("role", "user")
        if not user_id or not tenant_id or role not in ("user", "developer", "admin"):
            raise PermissionError("invalid token claims")
        return AuthContext(
            user_id=user_id,
            tenant_id=tenant_id,
            role=role,
            authenticated=True,
        )


class RateLimiter:
    """Thread-safe sliding-window per-key rate limiter."""

    def __init__(self, requests_per_minute: int):
        self.rpm = requests_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        if self.rpm <= 0:
            return
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.rpm:
                raise RuntimeError("rate limit exceeded; retry shortly")
            q.append(now)


def validate_image_upload(data: bytes, filename: str, max_bytes: int) -> tuple[str, bytes]:
    """Validate uploaded reference image bytes, format, and filename."""
    if not data:
        raise ValueError("uploaded image is empty")
    if len(data) > max_bytes:
        raise ValueError(f"uploaded image exceeds {max_bytes} byte limit")
    clean_name = Path(filename or "upload.png").name
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError(
            f"unsupported image type {ext!r}; allowed: {sorted(ALLOWED_IMAGE_EXTENSIONS)}"
        )
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "-", Path(clean_name).stem).strip("-")[:48] or "ref"
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except (OSError, UnidentifiedImageError, ValueError) as error:
        raise ValueError("uploaded file is not a valid image") from error
    return f"{safe_stem}{ext}", data


def check_tenant_access(session_data: dict | None, auth: AuthContext) -> None:
    """Enforce tenant isolation when authentication is active."""
    if not auth.authenticated or auth.role == "admin":
        return
    if session_data is None:
        return
    owner_tenant = session_data.get("tenant_id")
    if owner_tenant and owner_tenant != auth.tenant_id:
        raise PermissionError("access denied for this asset")


def sanitize_error(error: Exception, *, debug: bool) -> str:
    """Prevent leaking filesystem paths or internal details in production."""
    message = str(error)
    if debug:
        return message
    if "command " in message or "overlap at" in message:
        return (
            "Some model parts could not be assembled safely. Your saved "
            "model is preserved; retry refinement or revise the design."
        )
    if isinstance(error, (PermissionError, RuntimeError)):
        return message
    # Strip Windows/POSIX absolute paths from user-facing production errors
    cleaned = re.sub(
        r"[A-Za-z]:\\[^\s'\"]+|/(?:home|var|tmp|Users|app)[^\s'\"]+", "[path]", message
    )
    return cleaned[:240]
