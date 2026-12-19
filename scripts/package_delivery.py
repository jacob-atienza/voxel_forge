"""Bundle source and local asset deliverables; exclude secrets and large intermediates."""

import json
import subprocess
import zipfile
from pathlib import Path

from voxel_forge.cli import validate_asset
from voxel_forge.core.grid import atomic_json

root = Path(__file__).resolve().parents[1]
report = {
    "assets": {},
    "paid_api_calls": 0,
    "provider_integration": "Codex native image/vision/modeling/refinement live verified",
    "paid_http_adapter": "not exercised with billed credentials",
    "human_visual_approval": "pending",
    "remote_ci": "not executed",
}
names = ("slime-reactor", "campus-tree", "autonomous-slime-reactor", "autonomous-campus-tree")
for name in names:
    folder = root / "outputs" / name / "final"
    report["assets"][name] = validate_asset(folder)
    report["assets"][name]["export_sizes"] = {
        p.suffix: p.stat().st_size for p in folder.iterdir() if p.suffix in (".fbx", ".obj", ".glb")
    }
atomic_json(root / "outputs/delivery-report.json", report)
archive = root / "outputs/voxel-forge-delivery.zip"
tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True)
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zip_:
    for relative in tracked.stdout.splitlines():
        path = root / relative
        if path.is_file():
            zip_.write(path, "voxel-forge/" + relative)
    for name in names:
        for path in (root / "outputs" / name).rglob("*"):
            if not path.is_file() or path.suffix in (".blend", ".blend1", ".log"):
                continue
            if path.name == "geometry-job.json":
                continue
            zip_.write(path, "voxel-forge/" + path.relative_to(root).as_posix())
    for path in (root / "outputs/comparisons").iterdir():
        if path.is_file():
            zip_.write(path, "voxel-forge/" + path.relative_to(root).as_posix())
    for name in ("test-results.xml", "delivery-report.json", "live-verification.json"):
        path = root / "outputs" / name
        zip_.write(path, "voxel-forge/outputs/" + name)
print(
    json.dumps(
        {"archive": str(archive), "bytes": archive.stat().st_size, "report": report}, indent=2
    )
)
