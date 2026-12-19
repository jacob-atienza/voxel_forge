# Roadmap

## Completed Foundations & Pipeline Implementation

- [x] **1. Foundation**: independent `uv` project, Pydantic v2 boundary schemas, Ruff/Pyright/Pytest conventions, pre-commit, and Windows/Linux CI configuration.
- [x] **2. Core Modeling**: sparse unique-ownership grid, materials/palettes, composable half-open selections (`box`, `cylinder`, `ellipsoid`, `pipe`, `mask`, `sweep`, `combine`, `repeat`, `voxels`), transforms, boolean/hollowing, and atomic write-ahead workspace history.
- [x] **3. Geometry & Exporting**: material-aware greedy meshing, Cycles multi-angle rendering, FBX/OBJ/GLB export with Blender round-trip reimport validation, palette-atlas option, and manifests.
- [x] **4. Authored Benchmarks**: supplied `slime_reactor.fbx` inspection, authored `slime-reactor` (12 meshes) and `campus-tree` (3 meshes) command histories, and matched comparison sheets.
- [x] **5. Autonomous Codex Backend**: native `image_gen` concept boards, structured multimodal CLI integration, isolated environment handling, atomic validation, and preserved live runs (`autonomous-slime-reactor`, `autonomous-campus-tree`).
- [x] **6. Web Studio & GLB Viewport**: local HTTP/SSE server (`voxel-forge serve`), React UI, and interactive Three.js GLB viewport with component visibility toggles.

## Generation Optimization & Audit Checklist

- [x] **7. First-Pass Design Contract**: expand `ModelingPlan` with explicit 3D design contract fields (`dominant_silhouette`, `component_hierarchy`, `major_geometric_masses`, `relative_dimensions`, `spatial_relationships`, `effective_artistic_resolution`, `detail_hierarchy`, `animatable_components`, `gameplay_attachment_requirements`, `prohibited_visual_characteristics`) and `contract_summary()`.
- [x] **8. Technical vs. Artistic Resolution**: separate `technical_resolution` (`64³`) from `artistic_resolution` (`32³`), `minimum_feature_size`, `major_alignment` (`2`), `fine_detail_exceptions`, and `voxel_style` (`chunky-voxel` / `rounded-cubic-low-poly` / `high-res-sculpted-voxel`) in `ArtProfile`, `mutate-a-lab.json`, and `generic.json`.
- [x] **9. Expressive Chunky Modeling Tools**: add `step` block quantization on `Box`, `Cylinder`, `Ellipsoid`, and `Pipe`; add `Panel` (`frame`, `recess`, `slots`) for compact vents/hatches; add `Clear` command and `Edit.clear_component` for surgical replacement; add `Project.compact_summary()`.
- [x] **10. Concept Reference Integrity & UI Bugfix**: filter non-image files (`concept.json`) from `/api/sessions/<id>` `references`, verify image attachments via `verify_images()` before provider calls, and explicitly track `reference_mode` (`text-only`, `user-reference`, `multi-view-reference`, `generated-concept`) and `reference_status`.
- [x] **11. Adaptive Lifecycle & Hard Resource Ceilings**: implement `draft` (`1` pass / `3` calls / `300s`), `standard` default (`3` passes / `7` calls / `600s`), and `production` (`5` passes / `13` calls / `1200s`) presets; support pass-1 early acceptance, 2-pass `< 0.2` improvement plateau detection, `needs-review` fallback, best-snapshot preservation, and manual `resume` budget extension.
- [x] **12. Weighted Visual Evaluation**: separate `EngineeringValidation` from weighted `CriterionScores` (25/20/20/15/10/10), structured `Deficiency` objects, acceptance thresholds (`>= 8.5` overall & style adherence, `>= 7.0` minimum criterion), and anti-bloat scoring guidance.
- [x] **13. Context Compaction**: compact schemas (`_compact_schema`), drop `initial_commands` and duplicated `current_commands` from evaluator/refiner payloads, and reduce intermediate refinement renders to the 5 evaluation angles (`-73.9%` context on `refine`, `-55.1%` on `evaluate`).
- [x] **14. Reconciled Token & Usage Accounting**: reconcile `Usage.tokens` reservations to authoritative telemetry (`Usage.record_actual`), separate cached/uncached input and reasoning/output tokens without double-counting, handle duplicate/cumulative Codex events (`parse_codex_events`), and record active/render/export/elapsed timings.
- [x] **15. Rendering & UI Telemetry Parity**: enforce flat shading in Cycles and Three.js, disable Cycles cast shadows on transparent-only components, reduce glass specular glare, resolve 2/3-digit iteration GLBs, and expose preset/score/token/time telemetry in the Web UI.

## Production Readiness & SaaS Architecture Checklist

- [x] **16. Durable Jobs & Session Lifecycle**: persisted `.jobs/*.json` metadata, startup orphan recovery, per-session concurrency lock (`409`), cooperative cancellation, `/duplicate`, `/refine`, and frontend job/draft persistence across navigation.
- [x] **17. Environment Configuration Separation**: `AppConfig` (`development`, `testing`, `production`), `voxel-forge check-env`, `serve --env`, and `/api/config` capability gating.
- [x] **18. Per-Stage Cost Telemetry**: `CostBreakdown` tracking image, AI reasoning, evaluation, rendering compute, export processing, and storage costs.
- [x] **19. Clean Provider Abstraction**: unified `Provider` protocol, `MockProvider` (`--provider mock`), `CompatibleProvider.generate_concept`, and `create_provider()` policy enforcement.
- [x] **20. Production vs. Developer UI**: clean black-box Production UI with stage progress stepper, reference upload, Cancel/Duplicate/Refine/Export, and hidden engineering internals (`expose_internals=false`), while preserving Developer Workspace in `development`.
- [x] **21. Storage & Worker Boundaries**: `SessionStore`, `ArtifactStore`, `JobQueue` protocols and local implementations (`voxel_forge.storage`).
- [x] **22. Security & Tenant Isolation**: `SignedTokenAuthProvider`, tenant ownership checks, `RateLimiter`, `validate_image_upload` (`/api/uploads`), error sanitization, and disabled diagnostics/internal files in `production`.
- [x] **23. Billing & Credit Ledger Architecture**: `PlanTier`/`Entitlements`, idempotent append-only `LocalLedgerBillingProvider`, and inactive `StripeBillingAdapter` stub (`voxel_forge.billing`).
- [x] **24. CI/CD & Release Engineering**: `web` TypeScript/Vite build job in `.github/workflows/ci.yml`, `CHANGELOG.md`, and `scripts/release_check.py`.
- [x] **25. Latency & Orchestration Instrumentation & Local Repair**: per-phase `phase_timings` & `provider_seconds` telemetry in `Usage`, `sanitize_commands_for_apply()` deterministic self/targeted-component overlap repair (`0` extra LLM calls), compact batching instructions, and `CodexProvider(persistent_session=True)` (`codex exec resume`) with fallback.

## Next / Pending Verification & Future Work

- [ ] **3–5 Minute Standard Target Live Validation**: benchmark `standard` preset with `VOXEL_FORGE_CODEX_PERSISTENT=1` and/or direct API (`--provider api`) on the slime reactor reference to measure live `provider_seconds` and total end-to-end completion within the 180–300s target.
- [ ] **Codex `app-server` Transport (Optional Dev)**: evaluate long-lived stdio JSON-RPC `codex app-server` if `codex exec resume` process startup still dominates local Codex dev runs.

- [ ] **Hosted Infrastructure Adapters**: implement Postgres `SessionStore`, S3/R2 `ArtifactStore`, and Redis/Celery `JobQueue` behind the `voxel_forge.storage` protocols when deploying multi-instance cloud workers.
- [ ] **Live Billing Activation**: configure Stripe API keys/webhooks and activate `StripeBillingAdapter` only after explicit commercial authorization.

- [ ] **Live Host Multi-Trial Benchmarking**: run fresh live `standard`-preset Codex generations (`slime reactor`, `campus tree`, and a third machine category) on the authenticated Codex host, inspect rendered previews for human visual acceptance, and compare first-pass visual scores against baseline runs.
- [ ] **Paid HTTP Adapter Live Check**: exercise `--provider api` against configured credentials/rates if billed HTTP API execution is required.
- [ ] **Target-Engine Review**: verify Roblox Studio 3D importer appearance (`asset.fbx` stud scale, glass alpha, and emission).
- [ ] **Core Scaling & DCC Interop**: evaluate packed hybrid voxel storage for larger `128³+` solids, delta snapshot history, and optional topology stitching or MCP server wrappers if future workloads justify them.

## Direct API comparison work remaining

- Complete independent server-owned concept/model/evaluate/refine routing with
  immutable session configuration and per-stage price reservations.
- Implement native image output and capability checks for concept providers.
- Stream bounded API responses with cancellation and authoritative usage receipts.
- Add development-only benchmark UI/API, inaccessible in production; freeze prompt,
  image hashes, grid, render settings and evaluator criteria for each comparison.
- Record first/final visual evaluations, provider vs render vs orchestration latency,
  input/output/reasoning tokens, costs, command validity and refinement counts.
- Compare direct native structured generation to Codex on identical fixtures;
  report measured attribution rather than assuming subprocess overhead dominates.
- Exercise actual credentialed providers before making production-readiness claims.

Multi-model follow-up: finish lifecycle credit integration, stage-specific registry
routing, production selection/default policy, capability refresh, development
benchmark interface and actual credentialed qualification. Initial registry,
dropdown, direct adapters and accounting primitives are implemented; these alone
do not establish completion of multi-provider generation accounting.

## Offline economics and generation analytics

Implemented development Plan & Usage analytics, provider/model aggregates including
failed attempts, versioned official API-equivalent prices, scenario infrastructure
and revenue allocation, and authenticated-admin endpoint access. Historical missing
usage/charges remain unavailable with known-cost lower bounds. Remaining financial
readiness: actual provider-invoice reconciliation, versioned long-context/regional
price tiers, native image-service billing receipts, and production payment integration
(which remains disabled). See `generation-analytics.md`.
