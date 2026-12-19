# Project conventions

Use Python 3.12+, uv, Pydantic boundary schemas, Ruff, Pyright, and Pytest.
Run `uv sync --locked`, `uv run ruff check .`, `uv run ruff format --check .`,
`uv run pyright`, and `uv run pytest`. Blender integration tests must run on a
machine with Blender; do not replace them with mocks or claim skipped tests passed.

Core owns integer, right-handed X-right, Y-back, Z-up voxel data. No provider,
Blender, or game code belongs in core. Mesh derives from saved occupancy. Export
profiles own target conversions. Agent commands must be validated and transactional.
All geometric ranges are half-open. No paid calls in normal tests. Never log keys.

Separate internal technical grid resolution (`64³`) from effective artistic
resolution (`32³`, 2-voxel major alignment via `step=2`) in art profiles. Reserve
1-voxel details for focal exceptions (buttons, indicators, vents, needles, facial
features, fasteners, thin glass shells). Distinguish `chunky-voxel`,
`rounded-cubic-low-poly`, and `high-res-sculpted-voxel` styles explicitly. Never
reward higher voxel/triangle counts, smoother curves, or decorative noise by
themselves.

Generation presets (`draft`: 1 pass / 3 calls / 5 min; `standard` default: 3 passes
/ 7 calls / 10 min; `production`: 5 passes / 13 calls / 20 min) are hard ceilings
enforced at the orchestration layer, not iteration targets. Terminate immediately
when weighted acceptance criteria pass (`>= 8.5/10` overall, `>= 8.5/10` style
adherence, `>= 7.0/10` per criterion, independent engineering pass) or when no
meaningful improvements remain, stop on a 2-pass improvement plateau (`< 0.2`),
always keep the best valid snapshot, return `needs-review` if a ceiling is reached
below threshold, and support manual `resume` budget extension.

Art acceptance: inspect references; write a 3D design contract (`ModelingPlan`);
apply validated commands; save a snapshot; render actual mesh views; inspect
previews; record component/angle deficiencies; apply surgical edits; preserve
unrelated approved components; re-render and round-trip exports. Engineering checks
do not establish visual acceptance. Human approval is authoritative. Keep the
best-known snapshot distinct from the latest iteration.

Prompt generation must be tested as a complete workflow, not inferred from mocked
provider tests. The Codex backend uses native image generation and structured
multimodal CLI requests with the existing ChatGPT login. Strip parent runtime
daemon/session variables, disable shell/browser/apps, never read auth files, and
never permit an API-key CLI login to bypass explicit spending limits. Real Codex
tests require VOXEL_FORGE_TEST_CODEX=1; normal tests must remain service-free.
Verify actual reference image inputs before calls, compact contexts without
duplicating full command histories, reconcile token reservations to authoritative
provider telemetry (never adding cached input to input or reasoning to output, and
never equating raw tokens with ChatGPT quota), preserve receipts, and avoid
hardcoding example assets into engine code.

Do not automatically commit outputs, supplied third-party FBX files, reference
images, Blender scenes, secrets, or API responses. Retain small authored command
histories, plans, benchmark measurements, and fixtures for reproduction. Output
directories are local deliverables.
