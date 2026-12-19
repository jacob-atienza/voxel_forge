# Live prompt-driven benchmarks

The authored example fixtures demonstrate the editor. These additional sessions
demonstrate actual prompt-driven inference through the installed, authenticated
Codex CLI. The inference process had shell/browser/app access disabled, received
generated concept images and geometry previews, and returned validated modeling
data. It did not read a hand-authored reactor or tree generator.

Both began through the public CLI, with a natural-language asset description:

```powershell
python -m uv run voxel-forge generate --prompt "Bubbling Slime Vat ..." --output outputs/autonomous-slime-reactor --export-profile roblox
python -m uv run voxel-forge generate --prompt "A charming stylized cubic campus tree ..." --output outputs/autonomous-campus-tree --export-profile roblox
```

The complete unabridged prompts are in each `session.json`. No API credential,
token-price or model flag was passed. Six visual rounds were retained per asset.
The reactor also exercised interruption/recovery: an invalid overlap was rejected
atomically, the recovery classifier was fixed and regression-tested, and the
saved session resumed without manually replacing its geometry.

| Session | Delivered best | Commands | Cells | Triangles | Exported meshes |
| --- | --- | --- | --- | --- | --- |
| autonomous-slime-reactor | iteration 005 of 006 | 174 | 52,223 | 6,078 | 13 |
| autonomous-campus-tree | iteration 003 of 006 | 48 | 35,180 | 3,264 | 2 |

Commands are composable general-purpose operations, including nested selections;
counts do not measure artistic quality or impose a minimum/maximum. Each command
history replays to exactly the delivered native state. `live-verification.json`
binds concept hashes, live inference receipts, evaluations, replay and exports.

## Review files

- `outputs/comparisons/live-overview.jpg`: final geometry for both assets.
- `live-reactor-views.jpg`, `live-tree-views.jpg`: all eight views.
- `live-reactor-iterations.jpg`, `live-tree-iterations.jpg`: meaningful iterations.
- `live-reactor-benchmark.jpg`: actual supplied FBX and new geometry in matched studio views.
- `live-reactor-roundtrips.jpg`, `live-tree-roundtrips.jpg`: saved geometry versus
  actual reimported FBX, OBJ and GLB appearance.
- `outputs/autonomous-slime-reactor/slime-isolation/`: independently grouped slime.

Inside each session: `references/concept.png`, `references/concept.json`,
`plan.json`, `initial.voxel.json`, `commands.json`, `model.voxel.json`,
`session.json`, `requests/`, immutable hidden model history and `iteration-*`.
`final/` contains all three exports, source state, manifest, Blender scene and
final/reimport previews. The native image tool's hidden image model ID is recorded
as unavailable; the discovered modeling model ID and observed usage are saved.

## Visual iteration findings

The reactor's first evaluation identified cloudy glazing, small controls, a tall
pointed slime, blank side areas and weak rear connections. Targeted edits improved
the face and pool, lowered/integrated the gauge, enlarged controls, added service
hardware, strengthened chamber framing and developed the beacon. The final sixth
proposal made the rotor less convincing and obscured roof details. Comparative
evaluation rejected it and restored iteration five for export.

The tree developed an intentional split trunk, visible fork, root toes, layered
coordinated foliage and surface lobes. Later additions made its crown busier and
did not consistently improve branching/root transitions, so the earlier third
iteration was kept. This is an observed rejection of degradation, not a guarantee
that every generation automatically improves.

Both models were inspected in the full contact sheets and format reimport sheets.
Remaining criticisms are preserved in session evaluations. Final human visual
approval remains authoritative. Live inference, successful export and numeric
scores are distinct from that artistic judgment.

## Controlled Optimization Benchmarks (Baseline vs Revised Pipeline)

All measurements below are computed from preserved session artifacts and receipts
via `scripts/audit_generation_benchmarks.py` and recorded in
`benchmarks/generation_benchmarks.json`.

### 1. Reconciled token accounting across baseline sessions

| Session | Passes / Best | Calls | Reported reserved tokens | Actual total tokens | Input (Cached / Uncached) | Output (Reasoning) | Active s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `slime--bae194` | 6 / 6 (7.4) | 13 | 3,293,315 (6.89x) | 477,670 | 458,292 (32,768 / 425,524, 7.2%) | 19,378 (0) | 859.3s |
| `slime--e8ab14` | 4 / 3 (7.2) | 9 | 2,020,316 (6.78x) | 297,810 | 283,061 (18,048 / 265,013, 6.4%) | 14,749 (0) | 534.0s |
| `autonomous-slime-reactor` | 6 / 5 (7.2) | 14 | 3,845,308 (6.06x) | 634,427 | 610,243 (73,600 / 536,643, 12.1%) | 24,184 (28) | n/r |
| `autonomous-campus-tree` | 6 / 3 (7.1) | 13 | 2,782,319 (5.83x) | 477,030 | 458,038 (18,048 / 439,990, 3.9%) | 18,992 (0) | n/r |

*Note:* `n/r` indicates earlier v2 sessions recorded prior to `active_seconds` checkpointing. `e8ab14` was interrupted mid-pass-4 (`7` tool receipts + `1` concept receipt). The `3,293,315` reported figure in `bae194` came from accumulating un-reconciled pre-call byte/32KB-image reservations rather than the `477,670` tokens actually reported by Codex `turn.completed`.

### 2. Provider context compaction (`bae194` and `e8ab14` receipts)

| Stage (`bae194`) | Baseline avg context | Revised context | Context reduction | Baseline avg payload | Revised payload | Payload reduction |
| --- | --- | --- | --- | --- | --- | --- |
| `apply_targeted_refinement` | 46,019 B (max 56,755 B) | 11,997 B | -73.9% | 61,780 B (max 72,516 B) | 26,405 B | -57.3% |
| `evaluate_actual_geometry` | 24,974 B (max 26,050 B) | 11,202 B | -55.1% | 27,038 B | 14,462 B | -46.5% |
| `submit_modeling_plan` | 2,112 B | 3,443 B | +63.0% | 20,430 B | 20,681 B | +1.2% |

Across `e8ab14`, `apply_targeted_refinement` context dropped from `51,100` B (max `59,578` B) to `11,514` B (`-77.5%`), and `evaluate_actual_geometry` context dropped from `25,183` B to `10,849` B (`-56.9%`).

### 3. Chunky 32³-on-64³ geometry (`step=2` + `panel`) vs `step=1`

| Configuration | Cells | Exposed faces | Vertices | Triangles | 2×2 glass alignment |
| --- | --- | --- | --- | --- | --- |
| `step_1_sculpted` | 36,044 | 16,478 | 1,341 | 2,156 | 66.0% |

## Latency & Orchestration Audit (`0e87a4` Forensic Breakdown)

Session `create-a-single-game-ready-3d-model-of-a-bubbling-slime--20261117-210957-0e87a4` (`standard` preset, `600s` limit) timed out at `600.05s` during iteration 2 evaluation (`calls: 6`, `model_turns: 5`, `tool_calls: 160`, `total_tokens: 161,532`, `cached_input_tokens: 0`, `render_seconds: 19.69s`):

| Phase | Provider / Tool | Duration | Tokens | Outcome / Finding |
| --- | --- | --- | --- | --- |
| `concept` | `codex exec --enable image_generation` | `74.4s` | `37,113` | Cold CLI spawn + native `image_gen` |
| `plan` (`submit_modeling_plan`) | `codex exec --ephemeral` | `130.3s` | `29,535` (`6,571` out) | Cold CLI spawn + 119 `initial_commands` |
| `build` + `render` (iter 1) | Local + Blender Cycles | `12.9s` | `0` | 5 views rendered cleanly |
| `evaluate` (iter 1) | `codex exec --ephemeral` | `43.9s` | `27,540` | Weighted score `7.61` |
| `refine` (iter 1 attempt 1) | `codex exec --ephemeral` | `35.9s` | `31,996` | **Wasted**: failed `apply()` on self-overlap `FinishingTrim` at `(33, 17, 40)` |
| `refine` (iter 1 attempt 2) | `codex exec --ephemeral` | `34.8s` | `35,348` | `106 KB` input payload (`rejected_edit`) |
| `build` + `render` (iter 2) | Local + Blender Cycles | `13.0s` | `0` | 5 views rendered cleanly |
| `evaluate` (iter 2) | `codex exec --ephemeral` | `253.7s+` | — | Hit `600s` session ceiling (`interrupted`) |

**Key Conclusions & Orchestration Comparison:**
1. **95.5% of wall-clock time (`~573s`) was spent in 6 cold `codex exec --ephemeral` subprocesses**, not Blender rendering (`19.69s`, `3.3%`).
2. **Zero prompt caching (`cached_input_tokens = 0`)**: `--ephemeral` discards thread state on every call, re-paying cold CLI startup and full uncached prefix processing.
3. **Deterministic validation waste**: `35.9s` + `35,348` tokens were wasted retrying a same-component `add` overlap. `sanitize_commands_for_apply()` now resolves same-component / targeted-component `add` overlaps locally in `< 1ms` (`0` tokens).
4. **Orchestration Alternatives Evaluated**:
   - **Direct API Structured Tool Calling (`CompatibleProvider`)**: Lowest latency for production SaaS — persistent HTTPS connection pooling, native structured JSON outputs, server-side prompt caching, zero subprocess/coding-agent harness overhead.
   - **Persistent Codex Sessions (`codex exec resume <thread_id>`)**: Implemented behind `CodexProvider(persistent_session=True)` / `VOXEL_FORGE_CODEX_PERSISTENT=1` with automatic fallback to fresh `codex exec` if resume fails; preserves KV/prefix cache across `plan -> evaluate -> refine`.
   - **Codex `app-server` / Codex SDK (stdio JSON-RPC)**: Eliminates per-turn CLI process startup by keeping one warm child process per session/worker; recommended as a future `CodexProvider` transport if local Codex throughput remains a bottleneck after `persistent_session`.
5. **Instrumented `standard` Benchmark (`MockProvider` + Real Blender, `phase_timings`)**:
   - `concept`: `0.031s`, `plan`: `0.031s`, `build`: `1.391s`, `render` (5 views): `10.109s`, `evaluate`: `0.328s`, `export` (6 views + 24-frame turntable + FBX/OBJ/GLB + reimport): `97.812s` (`total_elapsed_seconds: 109.75s`).
   - Because local `build + render + export` already consumes `~110s` for a full `standard` asset with 24-frame turntable + reimport, hitting the **3–5 minute (180–300s) Standard target** requires keeping total AI reasoning/evaluation/refinement under `~70–190s` (via direct API structured outputs or persistent Codex threads + zero overlap retries + concise batched commands).
| `step_2_chunky_32_on_64` | 36,592 | 16,888 | 528 (-60.6%) | 840 (-61.0%) | 100.0% |

### 4. Adaptive ceiling & live benchmark boundary

On the preserved `autonomous-campus-tree` trajectory (`6.8 → 7.0 → 7.1 → 7.0 → 7.0 → 7.0`), the `standard` 3-pass / 7-call ceiling captures the `7.1` peak while saving 6 wasted refinement/evaluation provider calls. End-to-end live Codex CLI re-runs of the full prompt suite were not executed in this environment because the `codex` CLI binary is unavailable in the offline sandbox; live multi-trial re-benchmarking should be executed on the authenticated host to measure revised first-pass visual scores with human review.
