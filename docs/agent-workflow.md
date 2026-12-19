# Agent workflow and provider verification

## Codex-assisted mode

Inspect references; plan complete 3D masses and hidden surfaces; create a native
project; apply validated commands; render actual geometry; inspect all views;
record criticism; edit weak areas; preserve the best snapshot. Both benchmark
assets were built locally this way without API calls.

## Prompt-driven Codex backend: live verified

`generate --prompt "..."` automatically uses the installed Codex CLI when no
explicit HTTP provider is configured. It discovers modeling IDs through the CLI's
account-scoped model cache and verifies actual access by executing requests.
No auth file is read. The existing ChatGPT login is reused; API-key CLI logins
are rejected so they cannot bypass spending limits. This consumes Codex account
quota and does not imply API credits or unlimited service access.

Native `image_gen` creates a fresh multi-view concept board. Its actual artifact
is copied into the session and hashed. The native image service does not expose
an image model ID, so metadata records that fact instead of inventing one. Modeling
IDs, CLI usage, prompts, parameters and validated responses are preserved.
The provider disables shell, browser, computer-use and connected-app tools.
Only the parent engine executes validated voxel edits.

Parent Codex session/daemon variables are stripped when launching the child CLI.
Without this, a child launched from the app can hang waiting on its parent runtime.
Each request is ephemeral, uses a temporary working directory, and returns a
structured JSON envelope. No existing project examples are read by the inference
process. Native concept creation and both benchmark modeling workflows were run
against the actual signed-in service, not mocked inference.

Current and previous-best renders are supplied together for comparative evaluation.
`prefer_current` and its explanation guide snapshot selection; scores remain
tracking information. Invalid schema/geometry calls get bounded corrective retries.
Validated completed results are cached by request/context/image hashes so a saved
response is not needlessly regenerated after interruption.

Defaults are in `voxel-forge.toml` (`standard` preset): 3 max modeling passes
(initial pass + up to 2 refinements), 7 provider invocations, 600s active execution
time, and zero direct API spending. These are hard ceilings enforced at the
orchestration layer, not required iteration targets.

### Generation presets and adaptive lifecycle

| Preset | Max passes | Max calls | Max active seconds | Acceptance threshold | Render (iter / final) |
| --- | --- | --- | --- | --- | --- |
| `draft` | 1 | 3 | 300s (5m) | 8.0 / 10 | 384@16 / 640@32 |
| `standard` (default) | 3 | 7 | 600s (10m) | 8.5 / 10 | 512@24 / 900@64 |
| `production` | 5 | 13 | 1200s (20m) | 8.7 / 10 | 640@32 / 1024@64 |

Select via `--preset`, or override with `--iterations`, `--max-calls`,
`--session-seconds`, `--concept-mode`, or `--limits`.

```powershell
python -m uv run voxel-forge generate --prompt "A charming voxel microscope" --preset standard
python -m uv run voxel-forge generate --prompt "A chunky lab console" --preset draft --concept-mode none
python -m uv run voxel-forge resume --session outputs/SESSION --iterations 5 --max-calls 12
python -m uv run voxel-forge resume --session outputs/SESSION --limits examples/codex-limits.json
```

Adaptive termination evaluates each pass immediately after deterministic
validation and rendering:
- `quality_threshold_reached`: passes immediately on pass 1 (or any pass) when
  `EngineeringValidation.passed` is true, weighted score `>= acceptance_threshold`
  (default `8.5`), `voxel_style_adherence >= style_adherence_threshold` (`8.5`),
  and every individual criterion is `>= minimum_criterion_threshold` (`7.0`).
- `no_meaningful_improvements_remaining`: evaluator signals `stop_refining=True`
  with no remaining `corrections` or non-cosmetic `deficiencies`.
- `improvement_plateau`: two consecutive refinement passes improve the weighted
  score by less than `min_improvement` (`0.2` points), unless a critical
  validation/visual defect remains and sufficient budget (`>= 2` calls + time)
  is available.
- `max_iterations_reached` / `resource_budget_reached`: hard ceiling reached below
  threshold; restores the highest-quality valid `best` snapshot, exports it, and
  records `review_status = "needs-review"`.
- `human_acceptance` / `unrecoverable_validation_failure`: manual approval or
  unrecoverable engineering/reference failure.

Resume preserves consumed resources and allows extending `--iterations`,
`--max-calls`, `--session-seconds`, `--preset`, or `--limits` without losing
prior geometry or restarting generation.

### First-pass design contract & weighted visual evaluation

Before generating initial commands, `ModelingPlan` establishes a concise 3D design
contract (`dominant_silhouette`, `component_hierarchy`, `major_geometric_masses`,
`relative_dimensions`, `spatial_relationships`, `effective_artistic_resolution`,
`palette`, `materials`, `detail_hierarchy`, `visible_surfaces`,
`inferred_hidden_surfaces`, `animatable_components`,
`gameplay_attachment_requirements`, `prohibited_visual_characteristics`).
`ModelingPlan.contract_summary()` passes this contract to evaluation and refinement
without duplicating raw `initial_commands`.

`Evaluation` separates deterministic `EngineeringValidation` (non-empty geometry,
valid materials, palette compliance, required/animated components, mesh validity)
from subjective `CriterionScores` weighted per art profile (`mutate-a-lab` initial
calibration: `voxel_style_adherence` 25%, `silhouette_and_proportions` 20%,
`artistic_craftsmanship` 20%, `concept_fidelity` 15%, `palette_and_materials`
10%, `multi_angle_completeness` 10%). Criticisms require structured `Deficiency`
records (`component`, `view_angle`, `problem`, `severity`, `suggested_correction`,
`expected_benefit`). Evaluators never reward higher voxel/triangle counts,
smoother curves, extra decorative details, or additional iterations by themselves.
AI scores remain advisory; human approval is authoritative.

### Concept modes and context efficiency

`reference_mode` explicitly records `"text-only"`, `"user-reference"`,
`"multi-view-reference"`, or `"generated-concept"`. Every image attachment is
verified readable (`verify_images`) before inference; sessions fail explicitly
rather than proceeding silently if an expected reference image is missing or
corrupt.

Provider contexts use compacted JSON schemas (`_compact_schema`), compacted art
profiles, `ModelingPlan.contract_summary()`, `Project.compact_summary()`, surgical
`refinement_objective`/`target_components`, and `command_history_summary` instead
of dumping raw occupancy or duplicating full `initial_commands` and
`current_commands` across passes. Stateless compact refinement requests paired with
server-side prefix caching avoid quadratic multi-turn history growth while keeping
the evaluator independent from the modeling agent to reduce self-confirmation bias.
Intermediate passes render only the 5 evaluation angles; final export renders all
8 views plus reimport previews.

### Web UI telemetry

The local studio (`voxel-forge serve`) displays preset/concept selectors, Max Pass
Ceiling vs current pass, first-pass/current/best scores, score history, active
refinement objective, termination reason, `Needs Review` badge, verified concept
reference status (filtering out non-image metadata like `concept.json`), artistic
vs technical resolution (`32³ / 64³`), reconciled provider token/duration
breakdowns, and one-click budget extension (`Refine (+2 Passes)`).

## Separate HTTP API backend

Select `--provider api`. An explicit OpenAI-compatible adapter uses `/models`, `/chat/completions`, and
optional `/images/generations`. Official protocol references:
[models](https://developers.openai.com/api/reference/resources/models/methods/list),
[chat](https://developers.openai.com/api/reference/resources/chat),
[images](https://developers.openai.com/api/reference/resources/images).
Discovery verifies the configured ID is visible; it does not prove image input or
tool capabilities. Unsupported requests fail and preserve state. No model ID or
ChatGPT subscription credit is assumed.

```powershell
$env:VOXEL_FORGE_API_BASE = 'https://YOUR-PROVIDER/v1'
$env:VOXEL_FORGE_API_KEY = 'YOUR-KEY'
$env:VOXEL_FORGE_MODEL = 'A-DISCOVERED-MODEL-ID'
uv run voxel-forge models
uv run voxel-forge generate --prompt 'A voxel microscope' --reference concept.png --profile mutate-a-lab --max-cost 2 --input-price 1 --output-price 4 --output outputs/microscope
```

These prices are example inputs, not claims about any provider. Supply documented
USD per million tokens. Without references, also configure
`VOXEL_FORGE_IMAGE_MODEL` and a positive `--image-cost` worst-case reservation.
The HTTP concept adapter supports one 1024² base64 image. The Codex backend requests
a coherent multi-view board through native image generation. Exact multi-view
consistency remains a visual assessment, not a guaranteed geometric constraint.

`ModelingPlan` captures proportions, visible/inferred surfaces, symmetry, hollow
regions, components, materials, attachment locations, spatial constraints and
validated initial commands. Responses are forced named function tool calls whose
JSON-string payloads are validated locally against recursive Pydantic schemas.
The envelope avoids assuming every endpoint supports strict recursive schemas.

The state machine persists concept/plan/build/render/evaluate/refine/apply/export
phases. Evaluations contain explicit multi-view criticism and targeted corrections.
Lower-scoring iterations restore best geometry and preview pointers. Scores track
progress only; final status remains `awaiting-human-visual-review`.

```powershell
uv run voxel-forge refine --model model.voxel.json --reference concept.png --output outputs/refinement --max-cost 2 --input-price 1 --output-price 4
uv run voxel-forge resume --session outputs/refinement
```

Resume retains the original model and consumed budget. Credentials are environment-only.
Uncertain concept requests are never repeated automatically; use
`resume --session PATH --reference recovered-concept.png` to reconcile. Invalid
edits preserve geometry and allow corrective refinement on resume. Refusals and
transport failures preserve state and reservations.

## Resource accounting

`--limits limits.json` configures iterations, provider calls, modeling tool calls,
reserved tokens, dollars, wall-clock seconds, grid axis limit, output bytes, token
prices and completion allowance. `examples/limits.json` is disabled by default.

Before requests, a persisted conservative reservation covers text bytes, encoded
image size (at least 32,768 tokens per image), and full completion allowance so
interrupted or billable requests never undercount spending limits. Once a call
completes with authoritative provider telemetry, `Usage.record_actual()` reconciles
`Usage.tokens` from the conservative byte/image reservation to actual reported
tokens (`reserved_tokens` remains preserved separately for auditing).

`Usage` distinguishes `input_tokens`, `cached_input_tokens`,
`uncached_input_tokens`, `output_tokens`, `reasoning_tokens`, `total_tokens`,
`reserved_tokens`, `token_source` (`provider`, `estimated`, `mixed`, `none`),
`calls`, `model_turns`, `tool_calls`, `active_seconds`, `provider_seconds`,
`render_seconds`, `export_seconds`, `total_elapsed_seconds`, and per-phase
`phase_timings`. `sanitize_commands_for_apply()` resolves safe same-component or
targeted-component `add` overlaps deterministically before `apply()` to avoid
wasted repair calls. `CodexProvider(persistent_session=True)` (or
`VOXEL_FORGE_CODEX_PERSISTENT=1`) reuses `codex exec resume <thread_id>` with
automatic fallback to fresh `codex exec`. `parse_codex_events()` deduplicates
repeated `turn.completed` events and treats `token_count.info.total_token_usage`
and `cumulative: true` snapshots as cumulative rather than independent increments.
`cached_input_tokens` is a subset of `input_tokens` and `reasoning_tokens` is a
subset of `output_tokens`; they are never double-added. Raw token counts are
never equated with ChatGPT subscription quota consumption. Correct prices and
billing assumptions remain the operator's responsibility: this is local
accounting, not a provider billing cap. Do not use separately billed or unbounded
features through this adapter.

Active execution time is checkpointed and retained on resume; offline pauses do
not consume the remaining execution budget. Blender receives remaining time. Grid/output limits
are checked before edits and requests; completed rendering/export phases are staged
before quota-checked commit. Scratch storage and native image-service artifact
storage are separate from the persisted session quota. No paid tests run automatically.

Normal mocked tests verify configuration, refusals, reservations, recovery and best
snapshot retention. `MockProvider` (`--provider mock` and `testing` env) provides
deterministic, zero-cost end-to-end execution without network or provider logins.
`create_provider()` enforces `AppConfig` environment policies (forbidding `codex`
in `production`, where server-side `CompatibleProvider` APIs are required).
`Usage.cost_breakdown` (`CostBreakdown`) tracks per-stage operating costs across
`image_generation_usd`, `ai_reasoning_usd`, `visual_evaluation_usd`,
`rendering_compute_usd`, `export_processing_usd`, and `storage_usd`, feeding the
idempotent `BillingProvider` / `CreditLedgerEntry` boundary without activating live
charges until explicitly configured.
`VOXEL_FORGE_TEST_CODEX=1` explicitly enables a real structured
vision test. Full live image/planning/evaluation/refinement runs are preserved for
both benchmarks. The paid HTTP adapter was not exercised against a billed account
because no API credentials or rates were configured; its transport/contract tests
are separate from the live Codex proof.
