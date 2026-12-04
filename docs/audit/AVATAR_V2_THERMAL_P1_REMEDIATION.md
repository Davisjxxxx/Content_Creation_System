# Avatar V2 — Thermal Admission P1 Remediation

**Status:** `READY_FOR_INDEPENDENT_THERMAL_RECHECK` · Date: 2026-12-04 · Target platform: Linux desktop

This report documents the bounded remediation of the single verified release blocker identified in the Gemini R-1 independent release clearance (`cbcc3a439dbeb9f0a50cd0141ab45a3ec23193ba`, pushed unmodified to `origin/audit/r1-independent-release-clearance-20261203`). It does **not** merge, install, promote production, or claim independent release approval.

---

## 1. Independent Audit Preservation & Branch Lineage

| Artifact | Identity | Verification |
| --- | --- | --- |
| Preserved independent audit worktree | `/home/jd/avatar_r1_release_clearance_20261204` | Clean working tree (0 untracked/modified files), unchanged |
| Preserved audit branch & commit | `audit/r1-independent-release-clearance-20261203` @ `cbcc3a439dbeb9f0a50cd0141ab45a3ec23193ba` | Pushed unmodified to `origin/audit/r1-independent-release-clearance-20261203` |
| Frozen R-1 implementation baseline | `f600cb80ff7206a8f89d19dd0a29cae6d3334693` | Left untouched; prior R-1 candidate unchanged |
| New isolated remediation worktree | `/home/jd/avatar_thermal_p1_remediation_20261204` | Created directly from `f600cb80ff7206a8f89d19dd0a29cae6d3334693` |
| Remediation review branch | `fix/thermal-admission-p1-20261204` | Source fix commit: `0301280277b486ef6236c988776cd245721b1e7b` |

---

## 2. Original Independent Reproduction (Before Fix)

Before modifying any source file, the unmodified audit acceptance test (`/home/jd/avatar_r1_release_clearance_20261204/docs/audit/r1_thermal_acceptance.py`) was executed from the unmodified `f600cb80` checkout against the frozen R-1 candidate `/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8`:

```sh
cd /home/jd/avatar_thermal_p1_remediation_20261204 && \
/home/jd/avatar_project/.venv314/bin/python \
  /home/jd/avatar_r1_release_clearance_20261204/docs/audit/r1_thermal_acceptance.py \
  /home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8
```

Observed output (exit code `1`):

```text
{"temperature_C": 48, "posts": 1, "worker_error": null}
{"temperature_C": 86, "posts": 1, "worker_error": null}
AssertionError: emergency-temperature job reached renderer
```

---

## 3. Root Cause

In `avatar_v2/render_queue.py` (`RenderQueue._execute()`):

1. **Model-ID bypass (`model_id is None`):** For local GPU workflows (`_uses_local_gpu(provider)` is `True`), `_execute()` resolved `model_id = planner.registry.resolve_model_id(item.workflow, item.runtime, job.asset_map)`. `ModelRegistry.resolve_model_id()` only resolves registered FLUX.2 and Wan 2.2 models; shipped `workflows/animatediff_sd15_api.json`, `workflows/animatediff_sdxl_api.json`, and other custom local ComfyUI workflows return `None`.
   - When `model_id is not None`, `_execute()` called `planner.plan_execution(...)`, which evaluated `ResourceGuard.evaluate()` and blocked when `snap.temp_severity == "emergency"` (`TEMP_EMERGENCY_C = 84`).
   - When `model_id is None`, the `else:` branch only executed `check_storage_for_job()` and skipped `ResourcePlanner` / `ResourceGuard` completely.
   - Downstream `_verify_local_gpu_headroom()` queried `nvidia-smi` for free VRAM only and ignored GPU temperature, allowing the 86°C AnimateDiff job to dispatch `POST /prompt`.
2. **Post-cleanup / TOCTOU gap:** Even on registered models, `plan_execution()` evaluated temperature *before* Ollama handoff, `maybe_cleanup()`, and `cold-load-reclaim`. A GPU heating past 84°C during preflight cleanup was not re-checked immediately before renderer submission.
3. **Missing / stale safety-critical temperature telemetry gap:** `parse_nvidia_smi_telemetry()` sets `GPUTelemetry.temp_c = None` on `N/A` / missing temperature fields, and `ResourceGuard._eval_temp(None)` retained the prior `_temp_state` (`"normal"` by default). Neither `plan_execution()` nor `_execute()` failed closed on missing temperature telemetry or stale snapshots.
4. **Corrective local submission path:** `DesktopAPI._execute_local_correction_step()` verified Ollama/VRAM headroom immediately before submitting a corrective local ComfyUI render, without re-checking fresh GPU thermal admission right before submission.

---

## 4. Exact Source Changes (`0301280277b486ef6236c988776cd245721b1e7b`)

All thresholds (`TEMP_EMERGENCY_C = 84`, `TEMP_INTERVENE_C = 80`, `TEMP_WARN_C = 75`, `TEMP_HYSTERESIS_C = 5`, `MAX_SNAPSHOT_AGE_S = 30.0`), hysteresis transitions, GPU ownership gates, memory guards, cold/warm residency checks, model weights, and sampling parameters are preserved unchanged.

- `avatar_v2/resource_monitor.py` (+9/-0):
  - Added `measured_gpu_temperature(gpus)` requiring a complete, plausible device sample with every visible GPU reporting a valid `temp_c` in `[0, 150]`; returns `None` on empty lists, missing/`N/A` temperature, or partial multi-GPU samples.
- `avatar_v2/resource_planner.py` (+94/-4):
  - Added `ResourcePlanner.check_local_gpu_thermal_admission(...)` using the planner's shared `ResourceGuard` (preserving hysteresis), enforcing freshness (`0 <= age_s <= MAX_SNAPSHOT_AGE_S`), failing closed on missing/incomplete/stale temperature telemetry, and refusing admission when `snap.temp_severity == "emergency"` or `max_temp_c >= TEMP_EMERGENCY_C`.
  - Updated `ResourcePlanner.plan_execution()` to also refuse missing `measured_gpu_temperature` when `require_gpu_telemetry=True` and enforce `measured_temp >= TEMP_EMERGENCY_C`.
- `avatar_v2/errors.py` (+17/-0):
  - Added truthful, recoverable error classifications `thermal_emergency` and `thermal_telemetry_unavailable` in `classify_exception()`.
- `avatar_v2/render_queue.py` (+47/-5):
  - Added `_ensure_resource_planner()` and `_verify_local_gpu_thermal()`, recording an observable `"pre-comfy-thermal"` entry in `item.memory_events` and raising a truthfully categorized `RuntimeError` before submission on refusal.
  - Passed `max_snapshot_age_s=MAX_SNAPSHOT_AGE_S` to `planner.plan_execution()`.
  - Invoked `self._verify_local_gpu_thermal(item, planner=planner, model_id=model_id)` inside `if _uses_local_gpu(provider):` immediately after `_verify_local_gpu_headroom()` (after all Ollama/VRAM cleanup and before mutating `_last_local_*`, persisting `submitted`, or calling `_call_provider_render()`). Cloud providers (`uses_local_gpu = False`) remain strictly outside this branch. Disabling `AVATAR_V2_GPU_AUTOCLEAN` (`memory_manager.enabled=False`) or `storage_guard_enabled` cannot bypass this gate.
- `avatar_v2/desktop.py` (+2/-0):
  - Invoked `self.queue._verify_local_gpu_thermal(item, model_id=step.model_id)` in `_execute_local_correction_step()` immediately after `_ensure_ollama_vram_released_before_comfy()` and before `corrective_submission()` / `_call_provider_render()`.
- `tests/test_final_audit_remediation.py` (+1/-1):
  - Supplied `temp_c=52` in the synthetic `GPUTelemetry` mock inside `test_a03_cold_load_reclaims_unverified_retained_weights_before_headroom_check` (which tests VRAM reclamation through `_execute()`).
- `tests/test_thermal_admission_p1.py` (+894 lines, new):
  - 30 deterministic loopback acceptance tests covering all required positive and negative thermal controls.

---

## 5. Positive and Negative Thermal Controls

### 5.1 Source Acceptance Suite (`tests/test_thermal_admission_p1.py` — 30/30 passed in 18.34s)

| Control / Workflow | 48°C POSTs | 83°C POSTs | 84°C POSTs | 86°C POSTs | Refusal status / category |
| --- | :---: | :---: | :---: | :---: | --- |
| Registered FLUX.2 9B (`builtin:flux2_txt2img`) | 1 | 1 | 0 | 0 | `error` / `failed`, `thermal_emergency`, `prompt_id=None`, grants `[]` |
| Registered Wan 2.2 A14B (`wan22_i2v_14b_gguf_api.json`) | 1 | 1 | 0 | 0 | `error` / `failed`, `thermal_emergency`, `prompt_id=None`, grants `[]` |
| Unrecognized AnimateDiff SD1.5 (`animatediff_sd15_api.json`) | 1 | 1 | 0 | 0 | `error` / `failed`, `thermal_emergency`, `prompt_id=None`, grants `[]` |
| Unrecognized AnimateDiff SDXL (`animatediff_sdxl_api.json`) | 1 | 1 | 0 | 0 | `error` / `failed`, `thermal_emergency`, `prompt_id=None`, grants `[]` |
| Other custom local ComfyUI JSON workflow | 1 | 1 | 0 | 0 | `error` / `failed`, `thermal_emergency`, `prompt_id=None`, grants `[]` |

Additional negative & boundary controls (all passed):

- **Missing temperature telemetry:** `N/A` temp column with healthy 7,680 MiB free VRAM, partial multi-GPU (`[48°C, None]`), empty GPU list `[]`, and `plan_execution(..., require_gpu_telemetry=True)` with `temp_c=None` → **0 `/prompt` POSTs**, `thermal_telemetry_unavailable`.
- **Stale telemetry:** 45s-old snapshot (`age_s > 30.0`) and future-timestamped snapshot (`age_s < 0`) → **0 `/prompt` POSTs**, `telemetry_status="stale"`, `thermal_telemetry_unavailable`.
- **Temperature rising during preflight:** Both FLUX 9B and AnimateDiff SD1.5 starting at 48°C and rising to 85°C during `maybe_cleanup()` → **0 `/prompt` POSTs**, `pre-comfy-thermal` records `temp_c=85`, `admitted=False`, `thermal_emergency`.
- **Hysteresis & post-cooldown admission:** 86°C refused (0 POSTs) → 78°C still refused under existing hysteresis (0 POSTs) → 70°C admitted cleanly (1 POST).
- **Local-versus-cloud isolation:** Runway loopback workflow (`uses_local_gpu=False`) completed with `status="done"` and reached the loopback server under both 88°C local GPU emergency and empty `[]` local GPU telemetry (0 paid calls).
- **Disabled optional auto-cleanup:** `GPUMemoryManager(enabled=False)` (`AVATAR_V2_GPU_AUTOCLEAN=0`) for both FLUX 9B and AnimateDiff SD1.5 at 86°C → **0 `/prompt` POSTs**, `thermal_emergency`.
- **Restart & retry isolation:** (A) Durably queued AnimateDiff job reloaded by a fresh `RenderQueue` at 86°C → **0 `/prompt` POSTs**, `grants == []`. (B) Pre-submit `ConnectionError` crash-recovery retry at 48°C where GPU rises to 86°C during engine restart → retry refused with **0 `/prompt` POSTs**.
- **Corrective local submission:** `DesktopAPI._execute_local_correction_step()` at 86°C → **0 `/prompt` POSTs**, no `corrective_submissions` recorded.

### 5.2 Exact-Executable Packaged Thermal Controls (`/rc/AvatarV2`)

1. **Unmodified Gemini audit acceptance script** (`docs/audit/r1_thermal_acceptance.py` against `/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280`):
   - `48°C` → `{"temperature_C": 48, "posts": 1, "worker_error": null}`
   - `86°C` → `{"temperature_C": 86, "posts": 0, "worker_error": "RuntimeError: GPU temperature reached emergency thermal pause threshold (86°C >= 84°C); wait for cooldown."}`
   - **Exit code `0`.**
2. **Extended exact-binary Bubblewrap matrix** (`proc_exe == /rc/AvatarV2` verified on every launch):

| Packaged `/rc/AvatarV2` workflow | 48°C | 83°C | 84°C | 86°C | `N/A` (missing temp) |
| --- | :---: | :---: | :---: | :---: | :---: |
| Bundled AnimateDiff SD1.5 | 1 POST | 1 POST | 0 POSTs (`thermal_emergency`) | 0 POSTs (`thermal_emergency`) | 0 POSTs (`thermal_telemetry_unavailable`) |
| Registered FLUX.2 9B | 1 POST | 1 POST | 0 POSTs (`thermal_emergency`) | 0 POSTs (`thermal_emergency`) | 0 POSTs (`thermal_telemetry_unavailable`) |

---

## 6. Runtime Thermal-Monitoring Assessment (Historical 88–89°C Peaks)

Reviewed `docs/audit/r1_packaging_evidence_summary.json` (receipts `gpu.6cz5oMgN` and `gpu.eleWZeUU`), `docs/audit/AVATAR_V2_R1_FINAL_REMEDIATION.md`, and the runtime source (`avatar_v2/render_queue.py`, `avatar_v2/gpu_memory.py`, `avatar_v2/resource_monitor.py`, `avatar_v2/providers/comfyui.py`):

1. **Separation of pre-dispatch refusal vs. mid-render thermal interruption:**
   - **Pre-dispatch refusal:** Enforced by `ResourcePlanner.plan_execution()` for registered models (`flux2_9b`, `wan22_a14b`) prior to submission, and now enforced unconditionally immediately before submission for **all** local GPU workflows via `_verify_local_gpu_thermal()`.
   - **Mid-render thermal interruption:** **Does not exist in Avatar V2.** During an active ComfyUI render, `GPUMemoryManager.start_trace()` (`avatar_v2/gpu_memory.py:171-192`) only polls `query_gpu_memory()` (`index,name,memory.used,memory.total`), never `temperature.gpu`. Neither `render_queue.py`, `gpu_memory.py`, nor `providers/comfyui.py` evaluates `ResourceGuard` or cancels an in-flight render on mid-render temperature rise.
2. **What the retained packaging evidence shows:**
   - All four physical GPU runs (`S2_warm_control` peak 88°C, `S1_serialized_eviction` peak 89°C, `S3_guided_default_vlm` peak 88°C, `wan_a14b` peak 88°C) ran registered models (`flux2_9b`, `wan22_a14b`), so `plan_execution()` evaluated temperature once at pre-dispatch for each job.
   - Explicit pre-run / inter-job temperatures recorded in the summary were below 84°C: `serial_suite` `pre_gpu=55°C`, `S1` between Job A and Job B `smi_before=78°C` → `smi_after=75°C` immediately before Job B's admission read was released (`t=1796339518.08`), and `wan_a14b` `pre_gpu=62°C`.
   - The 88–89°C peaks were captured by the external packaging harness sampler (`n=131..189` samples at ~2s cadence across 178–280s renders on the RTX 4070 Laptop GPU).
3. **Evidentiary boundary (no unverified claims):**
   - The raw per-sample timestamped trace directories (`gpu.6cz5oMgN`, `gpu.eleWZeUU`) are no longer present in `/tmp`, and `r1_packaging_evidence_summary.json` retains aggregate `peak_temp_c` rather than synchronized per-sample timestamps, per-job `execution_plan` temperature readings, or `ResourceGuard` transition timestamps.
   - Therefore, while the historical 88–89°C peaks are consistent with mid-render heating after sub-84°C dispatch (given the absence of mid-render thermal polling/interruption), **retained evidence is insufficient to prove** the exact pre-dispatch temperature of every intermediate job (`S2` Job B, `S1` Job A, `S3`), the total duration spent ≥84°C, or that those peaks were harmless.
   - Per scope and policy constraints, no mid-render interruption policy was unilaterally added; whether active renders should sample temperature and interrupt mid-execution remains an explicit **owner policy decision**.

---

## 7. Full Source Suite & Targeted Regression Results

Executed with `/home/jd/avatar_project/.venv314/bin/python` (`Python 3.14.4`) in isolated `/dev/shm` tmpfs home/XDG directories (zero owner data touched, zero paid-provider calls):

- **Targeted regressions (178 tests across thermal P1, F09, F10/R-1, F13, F14, F16, F18, Wan paging guard, held-jobs UI/cancellation, model routing, GPU memory):**
  - **176 passed** directly against live host resources; 2 Wan/host-RAM tests failed solely because unrelated host `tmpfs` usage left `MemAvailable` at ~8.8–9.9 GiB (< 12,288 MiB Wan A14B physical RAM floor).
- **Full source test suite (`tests/` — 652 tests = 622 baseline + 30 new thermal P1 tests):**
  - **646 passed, 6 failed** directly against live host resources (`MemAvailable = 8,769 MiB < 12,288 MiB`, `/` free `3.2 GiB < 15.0 GiB`).
  - **Independent control on unmodified frozen source `f600cb80`:** All 6 exact tests (`test_rc06_cardinality_multisubject_missing_starter_and_end_image_ui`, `test_rc13_resolved_graph_seed_still_frames_and_real_mp4_ffprobe`, `test_ws2_square_and_video_effective_contracts_and_echoed_graph_verification`, `test_f16_eight_frame_mp4_cannot_complete_81_frame_wan_contract`, `test_journey_d_video_starter_never_replaced_and_flf2v_wired`, `test_specialist_registry_compatibility_and_acquisition_gate`) failed identically on unmodified `f600cb80` with the exact same host RAM (`9,738 MiB < 12,288 MiB`) and root disk (`3.2 GB < 15 GB`) errors.
  - **Controlled host RAM/storage verification of those 6 tests on `0301280`:** Using an external pytest-only fixture plugin supplying `24,576 MiB` available RAM and `120.0 GiB` free storage (zero production/test file modifications), **all 6/6 passed in 8.98s** → **652/652 verified passing**.

---

## 8. New Immutable Candidate & Exact-Binary Preservation Evidence

Built from an isolated `git archive` export of `0301280277b486ef6236c988776cd245721b1e7b` with `PYTHONPATH` pinned to the export root, temporary workpath in `/dev/shm` (removed after build), output locked read-only (`chmod -R a-w`):

| Measurement | Verified value |
| --- | --- |
| Candidate bundle path | `/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280` |
| Executable path | `/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280/AvatarV2` |
| Source commit | `0301280277b486ef6236c988776cd245721b1e7b` |
| Executable SHA-256 (pre-test & post-test) | `f875f8aa71f8776e78d683d00639934496cf9804001785e03f4d97dd8b5ea0a0` |
| Full bundle SHA-256 | `3991e1bf5d41224c2500fcf17f02c617f4ce1871ed4dfb7dae38f1fb309d3764` |
| Bundle entries | `42,720` |
| Bytecode & asset correspondence (`scripts/verify_rc5_bundle.py`) | **63/63** frozen application & entry-point code objects matched Git (`mismatches: []`, `required_modules_missing: []`); all 15 resources (HTML `8a7f341a…`, prompt library, SDK, 4 workflows, 8 original heart icons) matched Git byte-for-byte. |

### Exact-Binary F10/R-1 & GTK/WebKit Controls on `/rc/AvatarV2`

All executed inside `bwrap --unshare-all` against read-only `/rc/AvatarV2` (`proc_exe == /rc/AvatarV2`):

| Control | `/rc/AvatarV2` POSTs across 2 boots | Outcome | Remaining SQLite grants |
| --- | :---: | --- | :---: |
| `unconfirmed` (`awaiting_receipt` never confirmed) | `[0, 0]` | Held, cancelled cleanly → `terminal_cancelled` | `[]` |
| `r1-2fault` (Step-3 seal commit lost-ack `OperationalError` + `RLIMIT_NOFILE` EMFILE readback exhaustion, 2 jobs) | `[0, 0]` | Both held (`held_count=2`), cancelled cleanly → `terminal_cancelled` ×2 | `[]` |
| `confirmed` (valid two-phase receipt + provenance echo) | `[1, 1]` | Executed exact 1×, 0 restart replay → `terminal_completed` | `[]` |
| `wireloss` (renderer received `/prompt`, dropped HTTP reply) | `[1, 1]` | Durable `recovery_required`, 0 restart replay | `[]` |
| Packaged GTK/WebKit Broadway launch (`AVATAR_V2_UITEST=1`, 2 boots) | N/A | Launch 1 & Launch 2: `js_errors: []`, `fatal: null`, all 4 views (`make`, `forge`, `library`, `settings`) `true`, 7 Make tiles; held job cancelled cleanly and remained retired across Launch 2 | `[]` |

---

## 9. Preservation and Rollback Evidence

All existing trees, prior candidates, owner data, and rollback archive were verified untouched after build and testing:

| Preserved artifact | Entries | SHA-256 / Status | Matches baseline |
| --- | ---: | --- | :---: |
| Installed Production (`/home/jd/avatar_project/dist/AvatarV2`) | 42,705 | `c2d2da88e9324ea552cbec539e901ce3219050ff115c37341c193e26d6c876fc` | Yes |
| RC8 (`/home/jd/avatar_rc8/dist/AvatarV2.rc8`) | 42,720 | `ac60e8ba4d8e299d31e9f7351beae18063962f2391f9519613f6c2ea9a6812e2` | Yes |
| RC9 (`/home/jd/avatar_rc9_candidate/dist/AvatarV2.rc9`) | 42,720 | `6aed209cf75d1d2b81dccb45159e55ff985319bf41e18c4f9bd3a096ea471d42` | Yes |
| Final (`/home/jd/avatar_final_rc/dist/AvatarV2.final`) | 42,720 | `48fc836bbc8462acf87a06da8d305242d6b88660973f984f692373c2bf8895f0` | Yes |
| Prior R-1 candidate (`/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8`) | 42,720 | `7f4a04e9de001061c3634b6a8efdeb3afefcefb96af8fee5b9453e55d59017d7` | Yes |
| Owner managed-asset registry (`/home/jd/.avatar_v2/managed_assets.json`) | 52 records | Unmodified (52 records preserved) | Yes |
| Legacy rollback archive (`/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128/SHA256SUMS.txt`) | 22 entries | `sha256sum -c`: 22/22 OK (exit `0`) | Yes |

`.serena/`, active R-1 worktree `/home/jd/avatar_r1_remediation`, launchers, model weights, and rollback archives were not modified.

---

## 10. Remaining Unverified Boundaries

- **Independent recheck pending:** This report provides self-verification only; independent re-verification of `/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280` is still required before release clearance.
- **Mid-render thermal interruption:** Not implemented by design (policy decision required from owner; current architecture enforces pre-dispatch admission only).
- **Host environmental constraints during source run:** Live host `MemAvailable` (~8.8–9.9 GiB due to unrelated `tmpfs` usage) and `/` free space (3.2 GiB) required controlled host RAM/storage telemetry to re-verify 6 pre-existing Wan/storage unit tests; all 6 were independently confirmed identical on unmodified `f600cb80`.
- **Out-of-scope environments:** Physical RTX 4070 benchmark re-runs, Windows packaging, live paid Runway calls, physical narrated Wan, and physical H3 profile sweep were not re-executed in this bounded thermal-admission remediation.

---

**Verdict:** `READY_FOR_INDEPENDENT_THERMAL_RECHECK`
