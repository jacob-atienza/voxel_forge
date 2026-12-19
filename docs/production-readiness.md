# Voxel Forge — Production Readiness and Release Architecture

Transition Voxel Forge from an engineering prototype toward a polished, production-ready application.

Read AGENTS.md, existing documentation, and the current implementation before making architectural changes.

## 1. Environment Configuration

Introduce explicit development, production, and testing configurations using centralized, strongly typed configuration management.

Maintain a single application codebase. Do not create separate implementations for development and production.

Implement environment-specific configuration for:

- Logging verbosity.
- Debugging capabilities.
- Diagnostic endpoints.
- Model and provider configuration.
- Generation budgets.
- Experimental features.
- Frontend feature visibility.
- Error reporting.
- Security settings.
- Storage paths.
- Job execution behavior.

Define predictable configuration precedence, validate configuration at startup, and fail clearly when required settings are invalid.

Provide documented development and production launch commands.

## 2. Development Experience

Preserve the existing engineering dashboard and expose appropriate diagnostic capabilities:

- Detailed provider usage.
- Raw generation events.
- Modeling commands.
- Architecture plans.
- Component metrics.
- Evaluation criteria.
- Iteration histories.
- Resource budgets.
- Model and reasoning configuration.
- Rendering diagnostics.
- Benchmarking tools.

Organize these features into a coherent developer workspace rather than cluttering the primary application interface.

## 3. Production User Experience

Design the release experience as a polished black-box voxel generation application.

Users should primarily interact with:

- Natural language prompt.
- Optional reference image uploads.
- Simple quality selection.
- Asset style selection where appropriate.
- Generate button.
- Generation progress.
- Interactive 3D model.
- Asset history.
- Export and refinement actions.

Automatically manage technical configuration through validated generation profiles.

Hide raw JSON, system prompts, modeling commands, token accounting details, internal architecture plans, provider events, and unrelated engineering diagnostics.

Expose useful advanced options only where they provide genuine user value.

Do not expose developer functionality merely through hidden production frontend routes. Enforce appropriate restrictions at the backend configuration and authorization layers.

## 4. Generation Lifecycle

Implement a reliable background job architecture independent of frontend navigation.

Starting a generation must create a new session and persist its exact prompt, references, and configuration.

Generation must continue when the user navigates away, refreshes, or closes the browser.

Separate the following actions:

- Create new generation.
- Open existing generation.
- Resume existing generation.
- Refine an existing model.
- Duplicate a generation.
- Cancel a generation.

Ensure resume operations use the correct session and explicitly allocated additional budgets when required.

Do not overwrite draft prompt state when opening existing sessions.

Implement durable checkpoints, incremental persistence, job recovery, and clear termination reasons.

Prevent duplicate job execution.

## 5. Production Progress and Results

Replace technical event streams in production with meaningful progress stages:

- Designing.
- Building model.
- Evaluating.
- Refining.
- Preparing exports.
- Complete.

Progress must reflect actual execution state. Do not fabricate percentage completion.

Display comprehensible errors with actionable recovery options.

Distinguish accepted models, models requiring review, canceled sessions, and failed generations.

Always preserve the best valid model when quality or resource ceilings are reached.

Allow users to request additional refinement without regenerating the entire asset.

## 6. Production Rendering Experience

Ensure the interactive viewport displays the actual exported GLB with correct orientation, transparency, materials, component transforms, lighting, and geometry.

Provide intuitive camera controls, reset view, zoom, and component visibility where useful.

Keep Blender multi-angle renders accessible without making them dominate the primary interface.

Prioritize viewing and exporting the generated asset.

## 7. Reliability and Security

Audit:

- Background job execution.
- Session persistence.
- Concurrent job handling.
- Input validation.
- File upload validation.
- Filesystem path safety.
- Credential handling.
- Subprocess execution.
- Codex authentication boundaries.
- Resource exhaustion.
- Error recovery.
- Dependency management.

Never expose authentication credentials, sensitive filesystem paths, or raw provider responses through production APIs.

Use safe subprocess arguments and prohibit arbitrary user-controlled shell execution.

Do not assume that hiding controls in the frontend constitutes security.

Preserve the existing local Codex authentication workflow.

## 8. Build and Release Engineering

Establish reproducible development and production builds.

Implement:

- Consistent dependency locking.
- Automated frontend production builds.
- Backend packaging.
- Environment validation.
- Automated linting and type checking.
- Unit and integration testing.
- End-to-end generation lifecycle testing.
- GitHub Actions CI.
- Semantic versioning.
- Changelog management.
- Release artifact generation.
- Dependency and security auditing.

Determine an appropriate distribution approach for the existing application architecture. Avoid unnecessary containerization or distributed infrastructure unless justified.

Document required external dependencies, including Codex and Blender.

## 9. Documentation

Inspect all existing documentation before introducing additional files.

Update the appropriate architecture, roadmap, requirements audit, verification, modeling, and agent workflow documents.

Maintain a persistent production-readiness checklist.

Distinguish implemented, verified, partially implemented, and outstanding requirements.

## 10. Acceptance Criteria

The application must support clearly defined development and production configurations from the same codebase.

Production must provide a simple, intuitive asset generation experience without unnecessary engineering details.

Generation must remain independent of frontend navigation.

Session creation, opening, resuming, refinement, cancellation, and duplication must have distinct and reliable semantics.

Production builds must be reproducible and pass applicable engineering checks.

Validate both configurations through automated tests and actual application execution.

Preserve all existing successful modeling functionality and continue improving first-pass quality, adaptive termination, context efficiency, and usage accounting.

Audit the current architecture, document findings, then implement these improvements autonomously.

Do not stop at recommendations or cosmetic changes. Verify the complete user experience and underlying production behavior.

## SaaS Architecture and Commercial Release Requirements

Voxel Forge is intended to eventually become a publicly hosted commercial application, not exclusively a local development tool.

Design the architecture accordingly while avoiding premature implementation of unnecessary commercial infrastructure.

### Provider Separation

Support interchangeable provider implementations:

- Local Codex provider for development.
- Server-side API providers for production.
- Deterministic mock providers for testing.

All providers must use the same modeling engine, orchestration contracts, and generation lifecycle.

Production must never depend on the developer's personal Codex subscription.

### Deployment Architecture

Establish clean interfaces for:

- Persistent database storage.
- Asset and image storage.
- Background job queues.
- Authentication and authorization.
- User ownership of assets.
- Provider usage accounting.
- Billing and credit management.

Support local implementations during development and production-grade implementations for hosted deployment.

Ensure generation workers can eventually scale independently of the frontend and API server.

### Billing Architecture

Design for a hybrid subscription and credit-based monetization model.

Support future integration with Stripe or an equivalent payment provider.

Establish requirements for:

- Monthly credit allocations.
- One-time credit purchases.
- Credit reservation before generation.
- Idempotent credit transactions.
- Credit reconciliation after execution.
- Refund policies for failed generations.
- Per-generation cost tracking.
- Subscription entitlements.
- Spending and resource limits.

Use an auditable transaction ledger rather than relying exclusively on a mutable credit balance.

### Production Security

Keep provider API credentials exclusively on the backend.

Implement appropriate tenant isolation, asset ownership, request validation, rate limiting, upload security, job isolation, and resource exhaustion protection.

Treat user prompts and AI-generated modeling commands as untrusted inputs.

Do not allow production users to execute arbitrary shell commands or unrestricted agent tools.

### Commercial Readiness

Track the actual operating cost of each generation, including:

- Image generation.
- AI reasoning.
- Visual evaluation.
- Rendering compute.
- Storage.
- Export processing.

Maintain sufficient telemetry to determine profitable pricing later.

Do not implement arbitrary pricing before collecting representative benchmark data.

### Implementation Priority

Prepare the architecture for commercial deployment now, but prioritize:

1. Asset quality and generation reliability.
2. Accurate provider accounting.
3. Durable background execution.
4. Development and production configuration separation.
5. Production API provider integration.
6. Authentication and tenant isolation.
7. Billing and public deployment.

Update the existing documentation and roadmap accordingly. Implement appropriate architectural boundaries now, but do not introduce unnecessary services or dependencies before they are needed.

## Direct provider extension — implementation status

Gemini and OpenRouter have initial direct HTTP adapters in `agent/direct_provider.py`.
Select explicitly with `--provider gemini|openrouter --agent-model <discovered-id>`.
Backend credentials: `GEMINI_API_KEY` and `OPENROUTER_API_KEY`. Never expose these
through frontend configuration. Codex remains available under existing policy.
OpenRouter requires advertised image input and tools. Free-only is the default:
all discovered pricing entries must be zero. No model substitution is performed,
and upstream provider fallback is disabled. Gemini account billing cannot be
proved by model discovery, so it fails closed under free-only policy; explicitly
approved billed use requires existing positive cost and token ceilings.

These adapters are NOT production qualified. Only local policy tests and static
analysis have run. No live Gemini/OpenRouter requests or comparative quality
measurements have been made. Gemini image generation is not implemented here;
use supplied references. API streaming, independent per-stage routing and pricing,
and the development benchmark UI remain outstanding. Existing concept behavior
must not be interpreted as Gemini/OpenRouter image generation support.

Official contracts consulted: https://ai.google.dev/gemini-api/docs/function-calling,
https://ai.google.dev/gemini-api/docs/thinking, and
https://github.com/OpenRouterTeam/docs/blob/main/guides/overview/models.mdx.

## Multi-model architecture status

`models.json` is the centralized server-owned registry. It starts empty deliberately:
no model IDs or capabilities are guessed. Populate entries using the `ModelSpec`
schema in `agent/registry.py`, provider discovery, and official capability documentation.
`GET /api/models` supplies the generation dropdown and configuration diagnostics;
production filters unavailable models and omits provider internals. Registry entries
include immutable pricing version/rates, environments, context and reasoning support.
A configured key indicates credential presence, not successful credential validation.
Live discovery is performed before generation; no credentialed calls were run here.

Backend environment keys are listed in `.env.example`; supply them manually to the
server process. The application does not automatically load `.env` files. Never put
keys in Vite variables. OpenAI and Anthropic now have direct structured tool adapters.
The native concept endpoint for those adapters remains incomplete: use existing
references rather than assuming image generation support. `APP_ENV` is supported.

New SQLite accounting primitives support durable idempotent holds, settlement and
release; they do not collect payments or yet enforce funded balances. Normalized
per-stage inference receipts persist in sessions. Unknown metrics remain null;
reasoning is a subset of output and cache hits a subset of input. Codex API charge
is zero and subscription quota is separate. Existing session cost accounting remains
an estimate and does not constitute a provider invoice.

Outstanding before acceptance: connect versioned registry pricing to every stage's
reservation/receipt, integrate credit holds and settlement into job completion and
failure/recovery, implement auxiliary-model/reasoning controls and defaults, add
credit estimates and detailed accounting UI, native concept adapters, and controlled
benchmark execution/UI. No fast/balanced/premium winner has been measured.

Official adapter references: https://platform.claude.com/docs/en/api/messages/create
and https://developers.openai.com/api/reference/chat-completions/overview, plus
Gemini/OpenRouter references above. Registry capability claims require review against
these contracts and actual account discovery before production enablement.

## Production Flash-Lite enablement

Gemini 3.1 Flash-Lite is selectable alongside Gemini 3.8 Flash using the same
GEMINI_API_KEY. Both use official SDK streaming with low thinking by default,
16,384 completion tokens, validated command batches, and the shared generation,
reference-upload, adaptive evaluation/refinement, Blender render/export lifecycle.
Standard retains a three-pass maximum and early acceptance/plateau termination.
No live asset generation was initiated during enablement; full visual acceptance
is pending the user's manual test.

Preview credit policy `preview-call-v1` reserves estimates of 3/7/13 request units
for Draft/Standard/High Craft. Each inference request consumes one preview unit;
these are experimental accounting units, not dollars or activated payments.
Completed request usage and consumed units persist in the session. Failed requests
may have unavailable provider token telemetry; no estimate is represented as an
invoice. Re-export does not issue an inference request.

SQLite per-model health records successes, overload, timeouts and consecutive
failures. Production exposes only a friendly service status. Neither SDK nor
orchestrator retries transport failures or changes models automatically. A recent
failure remains a warning rather than a permanent ban on manual selection.
Launch: `python -m uv run voxel-forge serve --env production`.

## Overlap audit and recovery

Same-component additions use a local deterministic merge and need no model call.
Strict policies remain strict; the old sanitizer can no longer rewrite ownership
across refinement targets. Full transactional simulation is preflight. All provider
planning/refinement requests receive the shared overlap policy instructions, and
Pydantic command schemas expose the enum/default/description. Genuine conflicts
retain the model and existing best snapshot; the bounded agent repair workflow can
request a surgical correction. Production session details and events hide raw
command errors and offer retry/refinement. Historical commands are not rewritten.
Validation: saved failing batch reproduces the cross-component conflict without
mutating the input, alongside 48 applicable unit/session/web tests passing.

## Analytics readiness

Development Plan & Usage now includes offline session/aggregate analytics and a
scenario profitability calculator. Versioned official pricing and persisted usage
are separate from provider invoices. Missing historical costs remain unavailable.
No provider requests populate analytics. Authenticated admins may access the endpoint;
anonymous production users cannot. See `generation-analytics.md` for accounting
basis, scope and historical limitations. Reconciliation against actual provider
invoices remains necessary before using estimates for commercial financial reporting.

## Deterministic planning boundary

Version-2 compilation derives feasible aligned placement from complete construction
extents, independent of unreliable model frame declarations. Full ownership,
material, bounds and transaction validation remains. Saved-plan failures use indexed
command patches rather than full-plan retries. Compilation diagnostics stay in
local developer artifacts; production retains actionable recovery messages and the
last valid model. See modeling-guide.md, version-2 compiler section. Latest saved
bounds failure executes successfully offline; no new generation/API request made.

## Gemini wire-schema compatibility (2026-11-18)

The complete recursive modeling schema cannot be used directly as Gemini's
ANY-mode constrained tool grammar. Bounded schema-only probes established two
provider errors: required recursive reference loops (Combine/Repeat), then excessive
constraint-state complexity after relaxing the recursive edges. Python SDK object
construction and mocked requests do not test those server-side constraints.

Gemini now receives a small native `document` object envelope with dynamic object
properties. This avoids JSON encoded inside a string and avoids compiling the
entire recursive command grammar into the provider decoder. The complete engine
schema remains in the instruction context and Pydantic validates every returned
plan/command before execution. No modeling operation or safety rule was removed.
Legacy string envelopes are parsed strictly; extra documents are not discarded.
Google accepted the lightweight object envelope in a bounded one-token schema probe
with no asset design. This establishes endpoint/schema compatibility, not full
asset generation or visual quality. No automatic model/provider fallback is used.
Provider rejection details are retained in development diagnostic events; production
filters these events. Keys are redacted from diagnostic strings.
