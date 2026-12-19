"""Centralized environment configuration and platform-aware Blender discovery."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EnvironmentName = Literal["development", "testing", "production"]
ProviderMode = Literal["auto", "codex", "antigravity", "api", "mock"]
AuthMode = Literal["none", "bearer"]


class AppConfig(BaseModel):
    """Strongly typed configuration separating development, testing, and production."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    env: EnvironmentName = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    debug: bool = True
    diagnostic_endpoints: bool = True
    expose_internals: bool = True
    experimental_features: bool = False
    provider_mode: ProviderMode = "auto"
    allow_codex_in_production: bool = False
    allow_antigravity_in_production: bool = False
    storage_root: Path = Path("outputs")
    max_upload_bytes: int = Field(default=10_000_000, gt=0)
    rate_limit_rpm: int = Field(default=0, ge=0)
    auth_mode: AuthMode = "none"
    auth_secret: str = ""
    billing_enabled: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])
    config_path: Path = Path("voxel-forge.toml")

    @model_validator(mode="after")
    def validate_environment_policy(self) -> AppConfig:
        if self.env == "production":
            if self.debug:
                raise ValueError("debug mode must be disabled in production")
            if self.diagnostic_endpoints:
                raise ValueError("diagnostic_endpoints must be disabled in production")
            if self.expose_internals:
                raise ValueError("expose_internals must be disabled in production")
            if self.provider_mode == "codex" and not self.allow_codex_in_production:
                raise ValueError(
                    "codex provider is prohibited in production; use 'api' (or 'mock' for dry-run)"
                )
            if self.provider_mode == "antigravity" and not self.allow_antigravity_in_production:
                raise ValueError(
                    "antigravity provider is prohibited in production; "
                    "use 'api' (or 'mock' for dry-run)"
                )
            if self.auth_mode == "bearer" and len(self.auth_secret) < 16:
                raise ValueError(
                    "production bearer auth requires VOXEL_FORGE_AUTH_SECRET (>= 16 chars)"
                )
        return self

    @classmethod
    def for_environment(cls, env: EnvironmentName | None = None) -> AppConfig:
        from dotenv import load_dotenv

        load_dotenv(Path.cwd() / ".env", override=False)
        raw_env = (
            (env or os.environ.get("VOXEL_FORGE_ENV") or os.environ.get("APP_ENV") or "development")
            .strip()
            .lower()
        )
        if raw_env not in ("development", "testing", "production"):
            raise ValueError(
                f"invalid VOXEL_FORGE_ENV={raw_env!r}; expected development, testing, or production"
            )
        resolved_env: EnvironmentName = raw_env  # type: ignore[assignment]

        if resolved_env == "production":
            defaults: dict[str, object] = {
                "env": "production",
                "log_level": "INFO",
                "debug": False,
                "diagnostic_endpoints": False,
                "expose_internals": False,
                "experimental_features": False,
                "provider_mode": "api",
                "rate_limit_rpm": 60,
                "auth_mode": "bearer" if os.environ.get("VOXEL_FORGE_AUTH_SECRET") else "none",
                "cors_origins": [],
            }
        elif resolved_env == "testing":
            defaults = {
                "env": "testing",
                "log_level": "WARNING",
                "debug": False,
                "diagnostic_endpoints": True,
                "expose_internals": True,
                "experimental_features": False,
                "provider_mode": "mock",
                "rate_limit_rpm": 0,
                "auth_mode": "none",
                "cors_origins": ["*"],
            }
        else:
            defaults = {
                "env": "development",
                "log_level": "DEBUG",
                "debug": True,
                "diagnostic_endpoints": True,
                "expose_internals": True,
                "experimental_features": True,
                "provider_mode": "auto",
                "rate_limit_rpm": 0,
                "auth_mode": "none",
                "cors_origins": ["*"],
            }

        def _env_bool(key: str, current: bool) -> bool:
            val = os.environ.get(key)
            if val is None or val == "":
                return current
            return val.strip().lower() in ("1", "true", "yes", "on")

        if val := os.environ.get("VOXEL_FORGE_LOG_LEVEL"):
            defaults["log_level"] = val.strip().upper()
        defaults["debug"] = _env_bool("VOXEL_FORGE_DEBUG", bool(defaults["debug"]))
        defaults["diagnostic_endpoints"] = _env_bool(
            "VOXEL_FORGE_DIAGNOSTIC_ENDPOINTS", bool(defaults["diagnostic_endpoints"])
        )
        defaults["expose_internals"] = _env_bool(
            "VOXEL_FORGE_EXPOSE_INTERNALS", bool(defaults["expose_internals"])
        )
        defaults["experimental_features"] = _env_bool(
            "VOXEL_FORGE_EXPERIMENTAL", bool(defaults["experimental_features"])
        )
        if val := os.environ.get("VOXEL_FORGE_PROVIDER"):
            defaults["provider_mode"] = val.strip().lower()
        if val := os.environ.get("VOXEL_FORGE_STORAGE_ROOT"):
            defaults["storage_root"] = Path(val)
        if val := os.environ.get("VOXEL_FORGE_CONFIG"):
            defaults["config_path"] = Path(val)
        if val := os.environ.get("VOXEL_FORGE_MAX_UPLOAD_BYTES"):
            defaults["max_upload_bytes"] = int(val)
        if val := os.environ.get("VOXEL_FORGE_RATE_LIMIT_RPM"):
            defaults["rate_limit_rpm"] = int(val)
        if val := os.environ.get("VOXEL_FORGE_AUTH_MODE"):
            defaults["auth_mode"] = val.strip().lower()
        if val := os.environ.get("VOXEL_FORGE_AUTH_SECRET"):
            defaults["auth_secret"] = val
        defaults["billing_enabled"] = _env_bool("VOXEL_FORGE_BILLING_ENABLED", False)
        if val := os.environ.get("VOXEL_FORGE_CORS_ORIGINS"):
            defaults["cors_origins"] = [o.strip() for o in val.split(",") if o.strip()]

        return cls.model_validate(defaults)

    def public_capabilities(self) -> dict[str, object]:
        """Safe configuration summary exposed to frontend clients."""
        return {
            "env": self.env,
            "expose_internals": self.expose_internals,
            "diagnostic_endpoints": self.diagnostic_endpoints,
            "auth_required": self.auth_mode != "none",
            "billing_enabled": self.billing_enabled,
            "max_upload_bytes": self.max_upload_bytes,
            "allow_provider_selection": self.env != "production",
        }


def blender_path() -> Path:
    explicit = os.environ.get("VOXEL_FORGE_BLENDER")
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ValueError(f"VOXEL_FORGE_BLENDER does not exist: {path}")
        return path
    found = shutil.which("blender")
    if found:
        return Path(found)
    roots = [
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Blender Foundation",
        Path("/Applications/Blender.app/Contents/MacOS"),
        Path("/usr/bin"),
    ]
    for root in roots:
        candidates = sorted(root.glob("Blender*/blender.exe"), reverse=True)
        candidates += [root / "Blender", root / "blender"]
        for path in candidates:
            if path.is_file():
                return path
    raise ValueError("Blender not found; install Blender or set VOXEL_FORGE_BLENDER")
