# Gemini latency investigation — 2026-11-17

Independent Google SDK 3.4.0, Developer API v1beta, API-key header,
low thinking, timeout 20,000 milliseconds, one attempt/no retries per case.
Two models tested concurrently per case. No full asset benchmark was resumed.
Raw measurement receipt: `outputs/gemini-diagnostics/sdk-results.json`.
Reproduction: `.venv/Scripts/python.exe scripts/diagnose_gemini.py` (credentialed calls).

| Identical case | Gemini 3.8 Flash | Gemini 3.1 Flash-Lite |
|---|---|---|
| Minimal text | 503 high demand, 7.47 s | 200, 1.80 s |
| Streaming text | read timeout, 20.36 s | 200, first output 1.53 s, total 1.55 s |
| Minimal JSON schema | read timeout, 20.36 s | 200, 1.13 s |
| Image, simple response | read timeout, 20.61 s | 200, first output 3.09 s, total 3.16 s |
| Actual schema/context plus image | read timeout, 20.63 s | 200, 5.72 s, incomplete tool payload |

The modeling probe was capped at 1,024 output tokens to bound resource use. It
returned usage but no completed function call. This is not evidence of a valid
modeling plan or visual quality. The reference is the retained campus-tree board;
the failing user's session was text-only and had no reference to reuse.

## Finding

Model-specific service unavailability is the strongest observed explanation:
Google explicitly returned high demand on 3.8, and 3.1 Lite succeeded using the
same account, network, SDK, request categories and low-thinking configuration.
The old 300-second read timeout hid the absence of provider output. This does not
establish Google's internal queue timing or explain every prior timeout exactly.

A fresh TCP connection took 31 ms and TLS handshake 47 ms. Authentication works;
there were no HTTP(S)/ALL proxy environment overrides. SDK uses v1beta at
`generativelanguage.googleapis.com`; old urllib timeout was seconds, SDK timeout
is milliseconds. Native SDK serialization succeeds on Lite. Gemini 2.5 Flash's
previous 404 was separately confirmed as model retirement for new users.

## Measurement limits

One sample per case. SDK chunk arrival is measured, not individual token arrival.
Nonstreaming TTFT, per-request connection timing, and rate-limit headers were not
available. No 429 response was seen. Token throughput is not meaningful for tiny
batched responses; those entries remain null rather than reporting inflated rates.
Recorded provider usage includes input, output and thinking counts. No raw image,
key, system prompt or response text is published in the measurement receipt.

## Schema audit

The compact modeling schema is 16,116 bytes with 23 reusable definitions. It
already omits titles/descriptions/defaults through `_compact_schema` and reuses
`$defs` rather than duplicating shapes. Its operation variants encode essential
editing capabilities. A failed seven-token request rules out schema complexity as
the primary cause of these 3.8 delays. No modeling operations were removed. The
string envelope avoids recursive native-schema incompatibilities; it still needs
full downstream ModelingPlan validation. Further schema compaction should follow
successful bounded modeling measurements, not precede fixing provider availability.

## Transport changes

Gemini now uses official SDK native function-call streaming, low thinking by
default, explicit millisecond conversion and one attempt (no hidden SDK retries).
Progress events distinguish waiting from receiving without publishing output text.
No partial commands execute; completed payloads pass existing Pydantic validation.
Production forwards only safe progress fields. UI renders waiting/receiving state.
Tests mock SDK streaming and verify timeout, retries, accounting and payload assembly.
Flash-Lite is a diagnostic comparison, not a silent fallback or benchmark winner.
Server workers must load the updated code before using the new transport.
