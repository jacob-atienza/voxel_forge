"""Record actual local runtime/memory; does not enforce artistic budgets."""

import json
import platform
import time
import tracemalloc
from pathlib import Path

from voxel_forge.core.grid import atomic_json, load
from voxel_forge.mesh.mesher import mesh_project, metrics

root = Path(__file__).resolve().parents[1]
report = {"python": platform.python_version(), "platform": platform.platform(), "assets": {}}
for name in ("slime-reactor", "campus-tree", "autonomous-slime-reactor", "autonomous-campus-tree"):
    tracemalloc.start()
    started = time.perf_counter()
    project = load(root / "outputs" / name / "model.voxel.json")
    loaded = time.perf_counter()
    meshes = mesh_project(project)
    finished = time.perf_counter()
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    result = metrics(project, meshes)
    result.update(
        {
            "load_seconds": loaded - started,
            "mesh_seconds": finished - loaded,
            "tracemalloc_peak_bytes": peak,
            "current_bytes": current,
            "occupancy_fraction": result["occupied_voxels"]
            / (project.shape[0] * project.shape[1] * project.shape[2]),
            "packed_dense_6byte_reference_bytes": project.shape[0]
            * project.shape[1]
            * project.shape[2]
            * 6,
        }
    )
    report["assets"][name] = result
atomic_json(root / "benchmarks/performance.json", report)
print(json.dumps(report, indent=2))
