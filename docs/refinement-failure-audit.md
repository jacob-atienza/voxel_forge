# Refinement failure audit — 2026-11-18

Session: `a-short-glass-test-tube-on-a-dark-gray-metal-base-with-b-20261118-012655-6aacf1`.
Backend: Gemini 3.1 Flash-Lite. Phase: apply, first refinement after iteration 1.
The first pending command (zero-based index 0) adds four voxels to `liquid` at
(30,30,30), (34,34,30), (30,34,30), and (34,30,30). Palette/material were omitted.
There was no cross-component conflict. The executor created cells with `matte`,
but only `metal`, `glass`, `liquid`, and `cork` were defined. `Project.integrity`
correctly rejected the unknown material at (30,30,30). The command-level default,
not the model validator, was wrong. Multi-angle renders represented valid iteration
1; the later uncommitted refinement was what failed.

Omitted add materials now inherit a uniform component material; palette inherits
its uniform component index. Empty/mixed components can use a defined matte or a
single project material; otherwise material must be explicit. Existing strict
ownership and palette/material validation remains. The saved command replay now
passes with `liquid`, palette 2, without changing the input digest. Reproducible
fixtures live in `tests/fixtures/material-refinement`.

A refinement failure restores the named best snapshot and command history, records
full technical diagnostics, and attempts final exports with no provider repair call.
Export failure retains valid geometry and offers retry-export. Recovery is marked
partial-success/needs-review; provider failure and quality-rejection are distinct
outcomes. There is no claim that technical success equals artistic acceptance.
Cross-component connections still require adjacent cells, keep, deliberate carving,
or explicit replacement. Merely touching component faces is valid; overlapping
ownership is not silently reassigned. No asset-specific geometry changes were added.

Verification: 36 applicable tests passed, including saved replay, rejected batch
rollback, best restoration before export, production message redaction, core,
overlap and generation session tests. No API request or asset generation performed.
