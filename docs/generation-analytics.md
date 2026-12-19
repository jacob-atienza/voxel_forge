# Generation analytics and profitability

Open an asset's **Plan & Usage** tab in development. The analytics panel shows the
selected session and aggregates every saved session by provider/model and provider.
No inference or discovery requests are issued. Recalculate applies scenario inputs
without changing historical sessions or charging credits.

## Accounting basis

Pricing lives in `src/voxel_forge/billing/pricing.json`, with immutable version,
effective dates, model IDs and official sources. Google Developer API rates and
OpenAI Standard short-context rates are estimates, not invoices. New inference
receipts snapshot applicable pricing; historical sessions use dated lookup and are
marked historical estimates. Unknown model/rate combinations remain unavailable.
Do not edit existing versions to update prices; append an effective-dated version.

Uncached input = input minus cache hits. Reasoning is a subset of output, never
added twice. Calls and reservations are not token usage. Failed attempts remain in
aggregate denominators and known cost sums. New requests save usage before plan
validation, so malformed completed provider responses can still be costed.
Historical responses never persisted cannot be reconstructed as actual token counts.

Actual charges appear only from explicit provider charge receipts. Free Gemini
access does not prove an invoice was zero; Codex quota is subscription access and
never an actual API charge. API-equivalent estimates use documented paid rates.
They are a conservative economic comparison, not cash accounting. Infrastructure
uses configurable render/compute hours, storage GB-months, retention and per-attempt
fixed costs. Initial rates are zero until configured, clearly displayed as assumptions.
Subscription allocation is revenue allocated to each attempt, including failures;
credit revenue uses recorded consumed credits. No commercial pricing is activated.

Total estimated operating cost uses actual charges if available, otherwise paid
API equivalents, plus infrastructure assumptions. Missing call/concept costs make
the complete total and profit unavailable. Known subtotal remains visible as a lower
bound. An explicit scenario estimate for unknown concept-board cost can fill that
assumption; image usage is never priced using the text model's rates.

Success rate means final manifest plus GLB exist, not human visual acceptance.
Cost per delivered asset includes all failed-attempt operating costs; it remains
unavailable if any session costs are incomplete. Average known cost is explicitly
a lower bound. Quality scores are model evaluations. Final score uses the selected
best delivery's score where available, rather than a rejected later iteration.
Per-phase duration uses persisted timings; a missing historical phase is not zero.
Exact per-call connection latency is unavailable in older telemetry.

## Access and verification

`GET /api/analytics` permits development or authenticated administrators. Anonymous
production access is denied, including when production auth is disabled. Production
session responses expose estimated/consumed credits, not analytics or provider bills.
The existing detailed Plan & Usage tab remains development-only; an authenticated
admin can use the analytics endpoint without exposing it to ordinary customers.

Run `python -m uv run voxel-forge serve` for development, or use `--port 8766`
alongside production. Production: `python -m uv run voxel-forge serve --env production`.

Verified offline across 17 historical sessions. Regression tests cover token overlap,
cache pricing, Codex equivalent/invoice separation, unknown reservations, failed
attempt delivery costs and anonymous production denial. No provider calls made.
Official sources: https://ai.google.dev/gemini-api/docs/pricing and
https://developers.openai.com/api/docs/pricing.
