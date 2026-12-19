# Changelog

All notable changes to Voxel Forge are documented in this file.
This project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- **Environment Configuration Separation (`AppConfig`)**: Explicit `development`, `testing`, and `production` modes in `voxel_forge.config`, plus `voxel-forge check-env` and `--env` flag on `voxel-forge serve`.
- **Job & Session Durability**: Persisted `.jobs/*.json` job metadata, startup orphan recovery (`interrupted`), per-session concurrency locks (`409 Conflict` on duplicate runs), cooperative cancellation (`.cancel-requested` + `/api/sessions/<id>/cancel`), session duplication (`/api/sessions/<id>/duplicate`), and targeted refinement (`/api/sessions/<id>/refine`).
- **Provider Abstraction & Deterministic Testing**: Unified `Provider` protocol, `MockProvider` (`--provider mock`), and `create_provider()` factory enforcing environment policy (Codex prohibited in `production`).
- **Per-Stage Cost Telemetry (`CostBreakdown`)**: Breakdown across image generation, AI reasoning, visual evaluation, rendering compute, export processing, and storage.
- **Security & Tenant Isolation**: `SignedTokenAuthProvider` (HMAC-SHA256 bearer tokens), `LocalDevAuthProvider`, tenant ownership checks, sliding-window `RateLimiter`, strict reference image upload validation (`/api/uploads`), error sanitization, and disabled diagnostics/internal files in `production`.
- **Storage & Billing Boundaries**: `SessionStore`, `ArtifactStore`, `JobQueue` protocols with local implementations, plus `PlanTier`/`Entitlements`, append-only idempotent `LocalLedgerBillingProvider`, and inactive `StripeBillingAdapter` stub.
- **Production vs Developer UI**: `/api/config`-driven frontend gating hiding engineering internals in `production`, stage-level progress stepper, reference image upload, Cancel/Duplicate/Refine/Export actions, and draft prompt / active job persistence across browser navigation.
- **CI/CD & Release Tooling**: Added `web` TypeScript/Vite build job to `.github/workflows/ci.yml` and `scripts/release_check.py`.

## [0.2.0] - 2026-11-17

### Added
- Core integer, right-handed X-right, Y-back, Z-up voxel engine (`64³` technical grid, `32³` effective `step=2` artistic alignment).
- Expressive modeling operations, `ModelingPlan` design contract, adaptive refinement with hard preset ceilings (`draft`, `standard`, `production`), plateau termination, and best-snapshot tracking.
- Blender Cycles orthographic/turntable rendering and GLB/FBX/VOX export profiles.
- Local Codex and OpenAI-compatible API providers with conservative token/cost reservation and telemetry reconciliation.
- React + Three.js local studio web UI and HTTP/SSE server.
