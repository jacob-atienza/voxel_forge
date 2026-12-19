# Voxel Forge

Headless Python tooling for agents to create, inspect, refine, render, and export
editable voxel assets. No accounts, web app, Roblox runtime, or API credits are
needed for local modeling.

**Prompt generation works through the signed-in Codex CLI.** It generates native
concept art, interprets images, builds editable voxels, renders real geometry,
evaluates and refines it, then exports FBX/OBJ/GLB with reimport checks. This backend
uses the existing ChatGPT/Codex login and account quotas, not assumed API credits.
The separate HTTP API adapter requires explicit credentials and spending limits.
See [verification](docs/verification.md) and [requirements audit](docs/requirements-audit.md).

## Enter a prompt

On this machine, open PowerShell and run:

```powershell
cd C:\Users\jacob\Documents\voxel-forge
python -m uv run voxel-forge generate --prompt "A charming voxel slime reactor"
```

Progress appears as stage events. The final JSON prints the model and delivery
directory. Each run gets a new directory under `outputs/`. No provider, model ID,
API key, token price or spending flag is needed for the signed-in Codex backend.
Keep the terminal open through the inference/rendering stages. The output is
editable geometry, not just concept artwork.

On a fresh machine install Codex CLI, run `codex login` using ChatGPT, and install
Blender. `doctor` checks readiness. AI inference consumes the account's available
quota. Geometry editing remains local. Configure defaults in `voxel-forge.toml`,
or select `--provider api` for an explicitly budgeted HTTP provider.

Prompt-driven benchmarks are in `outputs/autonomous-slime-reactor/` and
`outputs/autonomous-campus-tree/`, with generated concepts, plans, replayable
commands, evaluations, iterations, native data and `final/` exports/previews.
Earlier authored Codex-assisted examples remain available below.

## Windows setup

Install uv and Blender 5.1.2, then run:

```powershell
uv sync --locked
uv run voxel-forge doctor
uv run pre-commit install
```

If uv was installed as a Python module outside PATH, substitute `python -m uv` for
`uv`. Blender is discovered automatically; override when necessary:

```powershell
$env:VOXEL_FORGE_BLENDER = 'C:\Program Files\Blender Foundation\Blender 5.1\blender.exe'
```

## Local modeling

```powershell
uv run voxel-forge init --directory outputs/my-asset
uv run voxel-forge apply --model outputs/my-asset/model.voxel.json --commands outputs/my-asset/commands.json
uv run voxel-forge inspect --model outputs/my-asset/model.voxel.json
uv run voxel-forge snapshot --model outputs/my-asset/model.voxel.json --name before-details
uv run voxel-forge render --model outputs/my-asset/model.voxel.json
uv run voxel-forge export --model outputs/my-asset/model.voxel.json --profile roblox
uv run voxel-forge validate --asset outputs/my-asset/export
```

Output is JSON by default; `--json` is accepted before the subcommand. Errors use
exit code 2. `schema` prints every validated command field. `--help` lists options.
See the [modeling guide](docs/modeling-guide.md).

## Reproduce both benchmarks without an API

```powershell
uv run python examples/author_benchmarks.py
uv run python examples/refine_reactor.py
uv run python examples/refine_tree.py
uv run python scripts/deliver.py
uv run python scripts/comparison_sheets.py
```

The author script initializes the example output paths. Preserve existing edits
elsewhere before intentionally regenerating them. JSON initial projects and
command histories are the portable source of truth; no asset generator is built
into the engine. Replay source data into any new directory:

```powershell
Copy-Item examples/slime-reactor.initial.json outputs/my-reactor.voxel.json
uv run voxel-forge apply --model outputs/my-reactor.voxel.json --commands examples/slime-reactor.commands.json
uv run voxel-forge apply --model outputs/my-reactor.voxel.json --commands examples/slime-reactor.refine-02.json
```

Deliverables are in `outputs/slime-reactor/final/` and `outputs/campus-tree/final/`:
`asset.fbx`, `asset.obj`, `asset.mtl`, `asset.glb`, `source.voxel.json`,
`manifest.json`, eight PNG views, and `render-report.json`. Editable models live
at the asset roots; adjacent hidden `.history` directories retain snapshots,
commands and undo/redo. Comparison sheets are in `outputs/comparisons/`.
Generated outputs and third-party references are ignored by Git.

## Concepts and autonomous mode

```powershell
uv run voxel-forge concept --prompt 'A toy science reactor' --reference concept.png --output outputs/concept
```

Manual references require no provider. Paid HTTP API mode requires explicit
environment configuration, discovered model IDs, token prices and spending limits.
No HTTP model or API credit is assumed. The CLI does not load
`.env` automatically. See [agent workflow](docs/agent-workflow.md) for supported
protocols, budgets, recovery and separate backend verification status.

## Checks

```powershell
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest
$env:VOXEL_FORGE_TEST_BLENDER = '1'
$env:VOXEL_FORGE_TEST_CODEX = '1'
uv run pytest --junitxml=outputs/test-results.xml
uv build
```

Normal tests mock inference transport. Blender and live Codex tests opt in and
perform real renders/reimports and actual structured image-input inference.
CI configures Windows/Linux local checks and a pinned Blender job;
configuration does not imply remote CI has run.

Read [architecture](docs/architecture.md), [exporting](docs/exporting.md),
[roadmap](docs/roadmap.md), and [benchmark findings](benchmarks/slime_reactor/README.md).

## Web application modes

`python -m uv run voxel-forge serve` explicitly defaults to development, even if
APP_ENV/VOXEL_FORGE_ENV in .env says production. Development exposes diagnostics,
advanced generation controls, configured API models and Local Codex. Local Codex
uses account model discovery (registry model `auto`), not a hardcoded CLI model ID.

`python -m uv run voxel-forge serve --env production` exposes API models only,
quality, model selection and design input (prompt or uploaded reference). Provider
credentials/routing and developer diagnostics stay on the backend. Codex registry
entries are unconditionally unavailable in production. Production shares the same
frontend build; runtime public capabilities control the visible features.
