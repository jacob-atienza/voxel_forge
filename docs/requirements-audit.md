# Requirements audit — Voxel Forge 0.2

This audit separates implemented behavior, executed verification, and judgments
that belong to a human reviewer. The working prompt path uses the existing
authenticated Codex CLI. It does not rely on a mock generator or the authored
example assets. Its concepts, inference receipts, plans, geometry, evaluations,
edits, exports and reimports are preserved under `outputs/autonomous-*`.

| Original section | Implementation and evidence |
| --- | --- |
| 1. Objective | Full text → native concept image → multimodal plan → editable voxels → Blender render → visual evaluation → targeted edits → FBX/OBJ/GLB run for two different assets. |
| 2. Repository | Independent Python 3.12+ uv package, CLI entry point, conventions, Ruff/Pyright/Pytest, pre-commit and Windows/Linux CI. |
| 3. Structure | Concrete core/agent/concept/render/mesh/export/profile boundaries; shared format logic consolidated rather than duplicated into empty modules. Generated files/references/secrets ignored. |
| 4. Philosophy | Arbitrary cells, masks, paths, boolean composition, independent components and explicit overlap control. No built-in reactor/tree generator or universal artistic polygon cap. |
| 5. Investigation | Actual supplied FBX imported with Blender: 95 meshes, 2,958 vertices, 1,620 triangles. Measured report and matched multi-angle renders retained. Internal algorithm/grid resolution not inferred as fact. |
| 6. Concepts | Native image-generation backend live exercised; manual references and explicit HTTP image adapter available. Prompts, parameters, profile, modeling model, source hashes and actual image saved. Native hidden image model ID is honestly recorded as unavailable. |
| 7. Interpretation | ModelingPlan records full 3D proportions, surfaces, inferred hidden geometry, symmetry, materials, component bounds, attachment notes, constraints, objectives and validated commands. Actual concept images passed into inference. |
| 8. Core | Configurable cubic/noncubic grids; sparse layers with palette/material/owner; voxel and region queries; bulk edit, mask/path extrusion, shells, bevels, rounding, booleans, resampling, transforms, repeats, hollowing, remapping, undo/redo and snapshots. |
| 9. Agent tools | Typed Pydantic command schema, reusable Python API, JSON CLI, batched edits, compact inspection, paginated slices/regions, isolation, render/export/validation. MCP remains optional. |
| 10. Modes/loop | Codex-assisted editing and live prompt-driven provider mode. Persisted phases, references, command history, evaluation history, best snapshots, bounded repair, usage limits and recovery. Current/best renders compared directly. |
| 11. Rendering | Actual saved voxel-derived meshes through discovered headless Blender. Five orthographic views, perspective quarters and transparent thumbnail. Configurable camera, background, lighting, shadows, clay/material mode, resolution and samples. |
| 12. Evaluation | Structured visible criticisms and corrections, multiple actual views, comparative preference plus explanation. Scores are progress indicators; final status explicitly awaits human visual review. |
| 13. Meshing | Internal-face elimination, material-aware greedy rectangles, winding/normals, distinct animation components, scaled pivots, validators and measured metrics. No individual cube-object export. |
| 14. Export | FBX, OBJ/MTL, GLB and native project data. Palette atlas option. Actual reimport comparisons include world vertices, material surface areas, colors, opacity, dimensions, triangle counts, names, volumes/winding and supported pivots. Reimport appearance renders also saved. |
| 15. Manifests/profiles | Stable identity, description, effective scale, bounds/origin/pivots, palette/materials, components/transforms, attachments, metrics, source refs, settings, generation usage and format hashes. Generic/Roblox/custom JSON profiles. |
| 16. Animation | Named independently movable reactor parts; pivots, animated flags and attachments. Isolation preview and transform/orientation tests. Skeletal animation intentionally outside initial scope. |
| 17. Art profiles | Generic and mutate-a-lab presets plus validated user JSON profiles; preferred resolution, palette restrictions, geometry/material/detail instructions, export and evaluation direction. No gameplay dependency. |
| 18. Reactor | Authored baseline plus a completely prompt-generated version, six visual iterations, 13 exported mesh components, best-state restoration, actual benchmark comparison, native data, replay commands and all requested formats. |
| 19. Tree | Completely different prompt-generated cubic tree through the same tools; six visual rounds, branching wood and layered foliage, replayable plan/edits, identical renderer/exporter. No dedicated tree generator. |
| 20. CLI | doctor/init/concept/generate/create/apply/inspect/query/slice/render/refine/snapshot/restore/undo/redo/export/validate/resume/models/schema, JSON output and useful failures. One-prompt generation auto-selects the configured/available provider and a unique output path. |
| 21. Testing | Core, geometry, transforms, palettes/materials, history, CLI, configuration, budgets, recovery, best restoration, request cache and authored replays. Real Blender and explicitly enabled live structured vision tests separate from normal mocked tests. See verification for executed counts. |
| 22. Standards | Typed validated boundaries, deterministic geometry, explicit failures, structured events, atomic/write-ahead persistence, isolated provider/Blender boundaries, reproducible packaging and documented tradeoffs. |
| 23. Security/cost | Environment-only API credentials; no auth-file access, no logged headers/raw error bodies. Native CLI must use ChatGPT login; API-key CLI login cannot bypass paid budgets. No subscription purchase or paid HTTP call. |
| 24. Milestones | Foundation → core → actual rendering/export → authored craft → generalization → live inference loops → verification and bundled delivery have been executed. |
| 25. Failure conditions | Delivered geometry is editable, actually rendered/reimported, preserves components and is not concept-only. Full prompt runs are live inference, not mocked test claims. Visual criticism remains visible. |
| 26. Deliverables | Source/CLI/tests/docs/conventions, both authored and prompt-driven benchmarks, editable native files, all exports, eight-view previews, reimport previews, comparison sheets, manifests, command histories, session/evaluation receipts and test report. |
| 27. Execution | Work continued locally and through the already available signed-in provider. No new credentials/subscriptions or game changes were required. |

## Verification boundaries

- The Codex image/planning/evaluation/refinement backend was exercised live.
  The separate billed HTTP adapter has contract/transport tests but was not run
  against a paid account because no API credentials/pricing were configured.
  The requirements explicitly make real-provider exercise conditional on access
  and approved budgets; this is not used to excuse the missing prompt path.
- Artistic equivalence cannot be certified by code or scores. Actual source,
  benchmark, all-angle and iteration images are included for authoritative human
  review. The reports retain the remaining visual criticisms.
- Blender export/reimport is verified; importer-specific Roblox appearance and
  any downstream animation/gameplay implementation are not claimed as tested.
- Remote CI is configured and matching checks ran locally. No remote GitHub run is claimed.
- Greedy meshes can contain T junctions and nearest-neighbor transforms can remove
  thin features. These documented representation/format properties are not hidden
  behind claims of CAD or subdivision suitability.

## Generation Optimization Audit (0.2 → Current)

An audit of the baseline pipeline and preserved session receipts (`autonomous-slime-reactor`,
`autonomous-campus-tree`, `create-a-single-game-ready-3d-model-of-a-bubbling-slime--20261117-063052-e8ab14`,
`create-a-single-game-ready-3d-model-of-a-bubbling-slime--20261117-151646-bae194`)
classified each requirement against the prior codebase:

| Area | Prior status | Root cause & evidence | Resolution implemented |
| --- | --- | --- | --- |
| First-pass 3D design contract | Partially implemented | `ModelingPlan` lacked explicit silhouette/hierarchy/resolution/prohibition contract fields. | Added structured 3D contract fields + `contract_summary()` in `planner.py` and first-pass contract prompt. |
| Technical vs artistic resolution | Missing | `mutate-a-lab.json` set `preferred_resolution=64` only; `Cylinder`/`Ellipsoid`/`Pipe`/`Box` rasterized at 1-voxel centers causing serrated teeth. | Added `technical_resolution` (`64`), `artistic_resolution` (`32`), `major_alignment` (`2`), `voxel_style` (`chunky-voxel`), and `step` quantization in `operations.py` + `art.py`. |
| Modeling operations & surgical edits | Partially implemented | Lacked compact panel/vent builders and full/bounded component reset commands. | Added `Panel` (`frame`, `recess`, `slots`), `Clear`, and `Edit.clear_component`. |
| Concept image handling & Web UI bug | Contradictory / Bug | `server.py` listed all `references/` files sorted alphabetically; `"concept.json" < "concept.png"` broke the UI `<img>`. No pre-call image verification or `reference_mode` tracking. | Filtered `references` to image extensions in `server.py`, added `verify_images()` before provider calls, and tracked `reference_mode`/`reference_status`. |
| Fixed iterations vs adaptive lifecycle | Contradictory | `voxel-forge.toml` enforced 6 iterations (`minimum_iterations=3`) and ignored `--iterations` on UI resume; `campus-tree` peaked at pass 3 and regressed in 4–6. | Replaced with `Draft`/`Standard`/`Production` presets (`Standard` default 3 passes / 7 calls / 600s), pass-1 early acceptance, 2-pass `<0.2` plateau stopping, `needs-review`, and budget resume. |
| Weighted visual evaluation | Partially implemented | `Evaluation` used single unweighted `score` and prose lists without independent `EngineeringValidation`. | Added `CriterionScores` (25/20/20/15/10/10), `Deficiency` schema, `EngineeringValidation`, `check_acceptance` (`>=8.5` overall & style, `>=7.0` min criterion), and anti-bloat instructions. |
| Context efficiency | Contradictory | `evaluate` sent `plan.initial_commands`; `refine` sent both `plan.initial_commands` AND `current_commands` (up to `59.6 KB` context / `75.3 KB` payload in `e8ab14`). | Stripped schema titles (`_compact_schema`), replaced raw command dumps with `contract_summary()`, `compact_summary()`, and `command_history_summary`. |
| Token & usage accounting | Contradictory (6.89x inflation) | `Session.ask` kept byte/32KB-image reservations in `Usage.tokens` (`3,293,315` reported vs `477,670` actual in `bae194`); discarded `cached_input_tokens` and `reasoning_tokens`. | Added `Usage.record_actual()` reconciliation, non-overlapping token fields, `parse_codex_events()` duplicate/cumulative protection, and stage timing breakdown. |
| Rendering consistency | Bug | Transparent `Glass` cast Cycles shadows (`visible_shadow=True`) and had 0.5 specular, darkening interior slime (`Three.js` already disabled transparent shadows). | Disabled `visible_shadow` on transparent-only components, lowered glass specular (`0.2`), pinned `use_smooth=False`, `flatShading=true`, `AgX`/`None`, and fixed 2/3-digit iter GLBs. |
| Generation UI telemetry | Missing | Web UI lacked presets, first/current/best/history scores, active objective, termination reason, `Needs Review`, token/time breakdown, and budget extension. | Updated `GeneratePanel.tsx`, `SessionDetail.tsx`, `App.tsx`, and `server.py` and rebuilt `web/dist`. |

## Production-Readiness & SaaS Architecture Audit (`docs/production-readiness.md`)

| Pillar | Prior status | Resolution implemented |
| --- | --- | --- |
| 1. Job execution & session durability | Partial / In-memory only | Persisted `.jobs/*.json` metadata, startup orphan recovery (`interrupted`), per-session concurrency lock (`JobConflictError` / HTTP 409), cooperative cancellation (`/api/sessions/<id>/cancel`), `/duplicate`, `/refine`, and frontend job/draft persistence. |
| 2. Environment separation (`dev` / `test` / `prod`) | Missing | Added `AppConfig` (`config.py`), `--env` on `serve`, `voxel-forge check-env`, and `/api/config`; `production` forbids `codex`, disables `/api/doctor`, hides internals, and enforces `VOXEL_FORGE_AUTH_SECRET` for bearer auth. |
| 3. Usage & per-stage cost tracking | Partial | Added `CostBreakdown` (`image_generation_usd`, `ai_reasoning_usd`, `visual_evaluation_usd`, `rendering_compute_usd`, `export_processing_usd`, `storage_usd`) in `budgets.py`. |
| 4. Provider abstraction | Partial (`isinstance` Codex checks) | Unified `Provider` protocol, added `MockProvider` (`--provider mock`), `CompatibleProvider.generate_concept`, and `create_provider()` factory. |
| 5. Production vs Developer UI | Developer-only | `/api/config` gates internal telemetry, prompt/contract JSON, and provider/debug controls in `production` while preserving the full Developer Workspace in `development`. |
| 6. Storage & worker interfaces | Direct filesystem coupling | Added `SessionStore`, `ArtifactStore`, `JobQueue` protocols and local implementations in `voxel_forge.storage`. |
| 7. Auth, tenant isolation & security | Missing | Added `SignedTokenAuthProvider`, `LocalDevAuthProvider`, tenant ownership checks, `RateLimiter`, `validate_image_upload`, `/api/uploads`, internal file blocking, and `sanitize_error()`. |
| 8. Billing & entitlements boundary | Missing | Added `PlanTier`/`Entitlements`, idempotent append-only `LocalLedgerBillingProvider`, and inactive `StripeBillingAdapter` stub in `voxel_forge.billing`. |
| 9. CI/CD & release engineering | Python-only CI | Added `web` build job to `.github/workflows/ci.yml`, `CHANGELOG.md`, and `scripts/release_check.py`. |
