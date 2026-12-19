"""Pre-release verification script for Voxel Forge environments, assets, and tooling."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from voxel_forge import __version__
from voxel_forge.config import AppConfig, blender_path


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    print(f"Voxel Forge v{__version__} release check")

    # 1. Verify environment configs
    dev = AppConfig.for_environment("development")
    test = AppConfig.for_environment("testing")
    os.environ.setdefault("VOXEL_FORGE_AUTH_SECRET", "release-check-dummy-secret-16chars")
    prod = AppConfig.for_environment("production")
    assert dev.expose_internals is True
    assert test.provider_mode == "mock"
    assert prod.expose_internals is False and prod.diagnostic_endpoints is False
    print("OK: AppConfig development, testing, and production policies validated")

    # 2. Verify built frontend assets
    dist_index = root / "web" / "dist" / "index.html"
    if not dist_index.is_file():
        print(f"ERROR: Missing built frontend bundle at {dist_index}", file=sys.stderr)
        return 1
    print(f"OK: Frontend bundle present at {dist_index}")

    # 3. Verify Blender availability
    try:
        blender = blender_path()
        print(f"OK: Blender discovered at {blender}")
    except ValueError as error:
        print(f"WARN: {error}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
