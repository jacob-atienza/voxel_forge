# Verification — Voxel Forge 0.2.0

Verified locally on Windows 11, Python 3.12.11, and Blender 5.1.2. Normal unit
tests remain service-free; Blender integration tests execute real Cycles rendering
and FBX/OBJ/GLB round-trip reimports; live Codex sessions and receipts are
preserved under `outputs/`.

## Executed checks

- `python -m uv sync --locked`: verified locked dependency environment.
- `python -m uv run ruff check .`: **All checks passed**.
- `python -m uv run ruff format --check .`: **All files formatted cleanly**.
- `python -m uv run pyright`: **0 errors, 0 warnings, 0 informations**.
- `npm --prefix web run build` (`tsc -b && vite build`): compiled production bundle
  in `web/dist/` cleanly.
- Pytest (`VOXEL_FORGE_TEST_BLENDER=1 python -m uv run pytest --junitxml=outputs/test-results.xml`):
  **69 passed, 0 failures, 0 errors, 1 skipped**.
  - Two real Blender tests (`test_blender.py`) execute Cycles rendering and
    FBX/OBJ/GLB round-trip reimport checks (including palette atlas UVs).
  - Unit regression suites cover `parse_codex_events` (cached/reasoning subsets,
    duplicate events, cumulative counters), `Usage.record_actual` reconciliation,
    adaptive pass-1 acceptance, 2-pass `< 0.2` plateau stopping, hard ceilings &
    `needs-review`, manual `resume` budget extension, `step=2` quantized selections,
    `Panel` / `Clear` operations, compact context payloads, and Web UI reference
    filtering + legacy usage reconciliation.
  - `test_codex_live.py` was **skipped** because the `codex` CLI executable is
    not present on PATH inside the isolated sandbox environment.
- `python -m uv run python scripts/verify_live_sessions.py`: verified deterministic
  command replay and SHA-256 export/concept integrity for preserved
  `autonomous-slime-reactor` and `autonomous-campus-tree` sessions (`outputs/live-verification.json`).
- `python -m uv run python scripts/audit_generation_benchmarks.py`: recorded
  reconciled token usage, context compaction reductions, and `step=2` mesh
  metrics in `benchmarks/generation_benchmarks.json`.
- `python -m uv run python scripts/measure_core.py`: recorded core load/meshing
  performance in `benchmarks/performance.json`.

## Preserved prompt-driven assets

| Asset | Rounds / best | Replay commands | Cells | Vertices | Triangles | Meshes |
| --- | --- | --- | --- | --- | --- | --- |
| autonomous-slime-reactor | 6 / 5 | 174 | 52,223 | 3,927 | 6,078 | 13 |
| autonomous-campus-tree | 6 / 3 | 48 | 35,180 | 2,357 | 3,264 | 2 |

## Boundaries and next steps

- **Human visual approval remains authoritative.** Engineering checks and weighted
  numeric scores remain advisory progress indicators.
- **Live Codex re-benchmarking**: Because `codex` CLI is unavailable in the offline
  sandbox, fresh multi-trial live Codex generations using the revised `standard`
  preset (`3` passes / `7` calls / `600s`) and `step=2` modeling prompts remain to
  be executed on the authenticated host.
- **Separate HTTP API adapter**: Contract/transport tests run mocked; billed HTTP
  verification requires explicit credentials and rates.
- **Roblox Studio & CI**: Remote GitHub CI and Roblox Studio importer appearance
  (stud scale, alpha, emission) remain outside local sandbox checks.

## Production-Readiness & SaaS Verification

- `python -m uv sync --locked`: resolved and checked 28 packages.
- `python -m uv run ruff check .`: passed.
- `python -m uv run ruff format --check .`: 84 files already formatted.
- `python -m uv run pyright`: 0 errors, 0 warnings, 0 informations.
- `npm --prefix web run build`: `tsc -b && vite build` succeeded (`dist/index.html`, `dist/assets/index-B66nOqlJ.css`, `dist/assets/index-BFZ98MqY.js`).
- `$env:VOXEL_FORGE_TEST_BLENDER='1'; python -m uv run pytest --junitxml=outputs/test-results.xml`: **78 passed, 1 skipped** (`tests/integration/test_codex_live.py`, skipped because `VOXEL_FORGE_TEST_CODEX=1` is not set), including real Blender integration tests and `tests/unit/test_production_readiness.py` (9/9).
- `python -m uv run voxel-forge check-env --env development` and `--env production` (with `VOXEL_FORGE_AUTH_SECRET` set): both exited 0 and discovered Blender 5.1.2.
- `python -m uv run python scripts/release_check.py`: validated `AppConfig` policies, `web/dist/index.html`, and Blender discovery.
- `python -m uv run voxel-forge generate --provider mock --preset draft --prompt "A chunky voxel chest"`: exited 0 with real Blender rendering and `fbx,obj,glb` export, producing `first_pass_score: 8.66`, `termination_reason: quality_threshold_reached`, reconciled `tokens: 3180`, and `cost_breakdown`.
- `python -m uv build`: failed in the offline sandbox because `hatchling` build-system resolution requires PyPI network access (`No such host is known`).
