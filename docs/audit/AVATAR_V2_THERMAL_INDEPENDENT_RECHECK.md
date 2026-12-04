# Avatar V2 — Independent Thermal P1 Release Recheck

**Disposition:** `CONDITIONAL_APPROVAL` · Date: 2026-12-04 · Platform: Linux desktop

The original Gemini R-1 release blocker (P1 unguarded thermal admission on unrecognized local GPU workflows, recorded in `cbcc3a439dbeb9f0a50cd0141ab45a3ec23193ba`) is **independently verified closed** on the immutable replacement candidate `/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280`. No reproducible P0 or P1 source defect was found across the original acceptance test, the adversarial thermal matrix, the F10/R-1 durability controls, or the packaged GTK/WebKit UI self-test.

Release remains **conditional** rather than unconditionally approved because (1) **live host-readiness gates are currently failing** on this machine (`/` has only 2.0 GiB free vs. the 15 GiB protected reserve; `MemAvailable` is 6,608 MiB vs. the 12,288 MiB Wan A14B floor with swap 100% exhausted; 6 host-sensitive source tests fail live), and (2) **owner policy gates remain open** regarding mid-render thermal monitoring/interruption (Scope B remains unmonitored during active renders, after historical physical runs recorded 88–89°C peaks).

No application source was modified, no executable was rebuilt, no destructive cleanup was performed, no paid API calls were made, and production was not installed.

---

## 1. Candidate Identity, Lineage, and Independent Hash Verification

| Artifact | Frozen / Observed Identity | Independent Verification |
| --- | --- | --- |
| Original audit commit (preserved unchanged) | `cbcc3a439dbeb9f0a50cd0141ab45a3ec23193ba` on `audit/r1-independent-release-clearance-20261203` | Ref verified unchanged; `r1_thermal_acceptance.py` executed unmodified from this checkout before switching branch |
| Corrected source commit | `0301280277b486ef6236c988776cd245721b1e7b` | Ancestor of remediation commit; source diff audited |
| Remediation report commit | `68ea45aa011df410d6bdd888b576f5d4b882fa13` on `fix/thermal-admission-p1-20261204` | Ref verified unchanged |
| Independent recheck documentation branch | `audit/thermal-p1-independent-recheck-20261204` | Created directly from `68ea45aa011df410d6bdd888b576f5d4b882fa13` without creating a new worktree or copying the candidate |
| Packaged candidate path | `/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280/AvatarV2` | Read-only permissions (`-r-xr-xr-x`, dir `dr-xr-xr-x`) |
| Executable SHA-256 (pre-test & post-test) | `f875f8aa71f8776e78d683d00639934496cf9804001785e03f4d97dd8b5ea0a0` | **Exact match** before and after all recheck runs |
| Full bundle SHA-256 (pre-test & post-test) | `3991e1bf5d41224c2500fcf17f02c617f4ce1871ed4dfb7dae38f1fb309d3764` | **Exact match** (`42,720` tree entries) before and after all recheck runs |
| Frozen bytecode & resource correspondence | `scripts/verify_rc5_bundle.py` against `0301280277b486ef6236c988776cd245721b1e7b` | **63/63** application & entry-point code objects matched Git (`mismatches: []`, `required_modules_missing: []`); all 15 compared assets (HTML `8a7f341a…`, prompt library, SDK, 4 workflows, 8 heart icons) matched Git byte-for-byte |

---

## 2. Exact Original Independent Thermal Test Result

Executed the **original, unmodified** test script from `cbcc3a439dbeb9f0a50cd0141ab45a3ec23193ba` against the new packaged candidate while the working tree was still checked out at `cbcc3a439dbeb9f0a50cd0141ab45a3ec23193ba`:

```sh
sha256sum /home/jd/avatar_r1_release_clearance_20261204/docs/audit/r1_thermal_acceptance.py
/home/jd/avatar_project/.venv314/bin/python \
  /home/jd/avatar_r1_release_clearance_20261204/docs/audit/r1_thermal_acceptance.py \
  /home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280
```

- Script SHA-256: `9f0ef6b311c55f0ec6781b36895fe11d1646fbc5edb84be33d37288f7696330e` (unmodified `cbcc3a4` blob).
- Observed stdout:
  - `48°C` → `{"temperature_C": 48, "posts": 1, "worker_error": null}`
  - `86°C` → `{"temperature_C": 86, "posts": 0, "worker_error": "RuntimeError: GPU temperature reached emergency thermal pause threshold (86°C >= 84°C); wait for cooldown."}`
- **Exit code:** `0`.
- **Frozen-executable proof:** `r1_thermal_acceptance.py` strips `PYTHONPATH` before launching `/rc/AvatarV2` inside `bwrap --unshare-all` and asserts `os.readlink(f"/proc/{worker.pid}/exe") == "/rc/AvatarV2"`. Furthermore, because the checkout during this run was `cbcc3a4` (whose development `avatar_v2/` source predates `0301280` and lacks the thermal fix entirely), the 86°C refusal and diagnostic string could only have been executed by the frozen `/rc/AvatarV2` binary.

---

## 3. Adversarial Thermal Boundary Matrix

All frozen-worker cases ran inside network-isolated `bwrap --unshare-all` against read-only `/rc/AvatarV2` with `PYTHONPATH` stripped, verifying `proc_exe == /rc/AvatarV2`, durable SQLite `dispatch_authorizations == []` after refusal, and exact loopback renderer POST counts. Because live host `MemAvailable` was 6,608 MiB (borderline for `flux2_9b`'s 6,144 MiB floor and below `wan22_a14b`'s 12,288 MiB floor), controlled positive-admission runs for registered FLUX 9B and Wan A14B used a read-only `bwrap` `/proc/meminfo` overlay (`24,576 MiB` available RAM) alongside a live-host `/proc/meminfo` Wan 86°C check. API-level boundaries that require injecting stale snapshot timestamps or invoking `_execute_local_correction_step` / mock-transport cloud completion were executed directly against the **candidate's embedded PYZ bytecode** (`/rc/AvatarV2!PYZ/avatar_v2`, zero source checkout on `PYTHONPATH`).

No physical GPU heating tests were performed.

### 3.1 Exact Frozen Executable (`/rc/AvatarV2`) Boundary Runs

| Scenario / Workflow | Telemetry / Condition | Renderer POSTs | Durable Status & Error Classification | Verdict |
| --- | --- | :---: | --- | :---: |
| AnimateDiff SD1.5 (`unknown_local_model`) | 83°C | 1 | Permitted under existing `< 84°C` policy | Pass |
| AnimateDiff SD1.5 | 84°C | 0 | `error` / `failed` · `thermal_emergency` | Pass |
| AnimateDiff SD1.5 | 86°C | 0 | `error` / `failed` · `thermal_emergency` | Pass |
| AnimateDiff SD1.5 | Missing temp (`N/A` column, 7,680 MiB free) | 0 | `error` / `failed` · `thermal_telemetry_unavailable` | Pass |
| AnimateDiff SD1.5 | Missing GPU telemetry (`nvidia-smi` exit 1 / empty) | 0 | `error` / `failed` · `render_failed` (failed closed earlier in `pre-comfy-headroom`: unavailable GPU telemetry) | Pass |
| AnimateDiff SD1.5 | Partial multi-GPU (`[48°C, N/A]`) | 0 | `error` / `failed` · `thermal_telemetry_unavailable` | Pass |
| AnimateDiff SD1.5 | Rising during preflight (`48°C → 85°C` before thermal gate) | 0 | `error` / `failed` · `thermal_emergency` (`pre-comfy-thermal` recorded `temp_c=85`, `admitted=false`) | Pass |
| AnimateDiff SD1.5 | Cooling & valid retry in same live `/rc/AvatarV2` process (3 queued jobs: `86°C → 78°C → 70°C`) | 1 total (`0, 0, 1`) | Job 1 refused (`86°C`, `thermal_emergency`); Job 2 refused under hysteresis (`78°C`, `severity=emergency`, `thermal_emergency`); Job 3 admitted at `70°C` (1 POST) | Pass |
| AnimateDiff SD1.5 | `AVATAR_V2_GPU_AUTOCLEAN=0` + `gpu_autoclean=false` at 86°C | 0 | `error` / `failed` · `thermal_emergency` | Pass |
| AnimateDiff SDXL (`unknown_local_model`) | 83°C / 84°C / 86°C / `N/A` | `1 / 0 / 0 / 0` | 83°C admitted; 84°C & 86°C `thermal_emergency`; `N/A` `thermal_telemetry_unavailable` | Pass |
| Unknown custom local JSON (`unknown_local_model`) | 83°C / 84°C / 86°C / `N/A` | `1 / 0 / 0 / 0` | 83°C admitted; 84°C & 86°C `thermal_emergency`; `N/A` `thermal_telemetry_unavailable` | Pass |
| Registered FLUX.2 9B (`builtin:flux2_txt2img`, 24 GiB overlay) | 83°C / 84°C / 86°C / `N/A` | `1 / 0 / 0 / 0` | 83°C admitted; 84°C & 86°C `thermal_emergency`; `N/A` `thermal_telemetry_unavailable` | Pass |
| Registered FLUX.2 9B (24 GiB overlay) | Rising during preflight (`48°C` at `plan_execution()` → `85°C` at `_verify_local_gpu_thermal()`) | 0 | `plan_execution()` passed at 48°C; `pre-comfy-thermal` refused at 85°C (`thermal_emergency`) before `/prompt` | Pass |
| Registered FLUX.2 9B (24 GiB overlay) | `AVATAR_V2_GPU_AUTOCLEAN=0` + `gpu_autoclean=false` at 86°C | 0 | `error` / `failed` · `thermal_emergency` | Pass |
| Registered Wan 2.2 A14B (`wan22_i2v_14b_gguf_api.json`, 24 GiB overlay) | 83°C / 84°C / 86°C / `N/A` | `1 / 0 / 0 / 0` | 83°C admitted; 84°C & 86°C `thermal_emergency`; `N/A` `thermal_telemetry_unavailable` | Pass |
| Registered Wan 2.2 A14B (live host `/proc/meminfo`) | 86°C (live 6,608 MiB RAM) | 0 | `error` / `failed` · `thermal_emergency` (thermal block triggered before RAM check) | Pass |
| Cloud Runway (`uses_local_gpu=False`) | 86°C and empty GPU (`nvidia-smi` exit 1) | 0 ComfyUI POSTs | Bypassed local thermal gate (`thermal_events: []`); entered `RunwayProvider.render()`, which enforced official-host API key pinning (`cloud_not_configured` on loopback URL, 0 paid calls) | Pass |

### 3.2 Candidate Embedded PYZ Bytecode (`/rc/AvatarV2!PYZ/avatar_v2`) Boundary Runs

| Scenario | Condition | Renderer / Cloud Calls | Observed Result & Classification | Verdict |
| --- | --- | :---: | --- | :---: |
| Stale temperature snapshot | `age_s = 45.0 > 30.0` and future `age_s = -5.0 < 0` | 0 `/prompt` POSTs | `admitted=false`, `telemetry_status="stale"`, `error_category="thermal_telemetry_unavailable"`; both `plan_execution()` and `_verify_local_gpu_thermal()` refused | Pass |
| Local corrective submission (`_execute_local_correction_step`) | 83°C | 1 `/prompt` POST | Admitted; `corrective_submissions=1`, output written | Pass |
| Local corrective submission | 84°C / 86°C | `0 / 0` POSTs | Refused (`thermal_emergency`), `corrective_submissions=0` | Pass |
| Local corrective submission | Missing temp (`N/A`) | 0 POSTs | Refused (`thermal_telemetry_unavailable`), `corrective_submissions=0` | Pass |
| Cloud Runway completion (`httpx.MockTransport`, 0 paid calls) | 86°C and empty GPU (`nvidia-smi` exit 1) | `1` synthetic `/v1/text_to_image` each | Both completed with `outputs_count=1`, `memory_events` marked cloud-skipped (`no local GPU work`), 0 local thermal refusals | Pass |

Every refusal across all 37 tested cases produced **zero** renderer `/prompt` requests and accurate, recoverable error classification.

---

## 4. F10 / R-1 Preservation Evidence (Exact Executable)

All controls used `/rc/AvatarV2!PYZ` for admission-phase setup/fault injection and booted the exact frozen `/rc/AvatarV2` process (`proc_exe == /rc/AvatarV2`) inside `bwrap --unshare-all`, inspecting `~/.avatar_v2/queue/admissions.sqlite3` and cumulative loopback `/prompt` counts across successive boots:

| Control | Cumulative `/prompt` POSTs across Boots | Durable SQLite & Queue State | Verdict |
| --- | :---: | --- | :---: |
| Unconfirmed submission (`awaiting_receipt` never confirmed), restart with held job, stale confirmation, and cancel | `[0, 0, 0]` (3 boots) | `dispatch_activations=[]` pre-boot. Held across Boots 1 & 2 (`dispatch_unresolved`, `recovery_hold=1`, `admission_indeterminate`), visible in queue. Post-restart confirmation rejected (`confirmation_revoked`, state `held`). Cancelled cleanly (`ok=true`); post-cancel confirmation rejected (`confirmation_revoked`, state `cancelled`). Final: `dispatch_authorizations=[]`, `terminal_cancelled`. | Pass |
| SQLite Step-3 seal commit acknowledgement loss (`OperationalError`) + `RLIMIT_NOFILE` EMFILE exhaustion (2 jobs) | `[0, 0, 0]` (3 boots) | Fault fired after Step-3 commit (`dispatch_sealed_batches` had 1 row for 2 jobs) while `EMFILE` blocked readback/revocation; `dispatch_activations=[]` (activation fence held). Both jobs held across Boots 1 & 2 (`held_visible_count=2`), both cancelled cleanly (`ok=true`). Final: `dispatch_authorizations=[]`, 2× `terminal_cancelled`. | Pass |
| Confirmed submission without duplicate replay + tampered/idempotent receipt checks | `[1, 1]` (2 boots) | Tampered receipt rejected (`malformed_receipt`). Valid confirmation recorded `dispatch_activations` (`client_receipt`, `activation_recorded=true`); repeat confirmation idempotent (`idempotent=true`). Executed exact 1× on Boot 1, 0 replay on Boot 2. Confirmed 512×512 FLUX still reached `status="done"`, `phase="complete"`, SQLite `terminal_completed`, `dispatch_authorizations=[]`; post-completion tampered receipt rejected (`malformed_receipt`). | Pass |
| Renderer response loss (wireloss after `POST /prompt`) | `[1, 1]` (2 boots) | Loopback server received `POST /prompt` (`1`) and dropped socket before reply. Boot 1 persisted `status="error"`, `phase="recovery_required"` (`RendererSubmissionError`), SQLite `recovery_required` + `recovery_hold=1`, `dispatch_authorizations=[]`. Boot 2 sent 0 additional POSTs. | Pass |

No F10 or R-1 regression was detected.

---

## 5. Packaged GTK/WebKit UI Result

Executed `AVATAR_V2_UITEST=1` on the exact frozen `/rc/AvatarV2` executable under software GTK/WebKit Broadway (`broadwayd`, `bwrap --unshare-all`) across **2 boots** with one pre-seeded held unconfirmed job (`8ff43b146b`):

- **Boot 1 (`proc_exe == /rc/AvatarV2`):**
  - `js_errors: []`, zero fatal errors, `posts: 0`.
  - All 4 primary views rendered (`make: true`, `forge: true`, `library: true`, `settings: true`); all 7 Make recipe tiles (`look`, `photos`, `voice`, `talk`, `act`, `move`, `scene`) present; `automatic_restored: true`, `character_profiles_ok: true`, `script_panel_shown: true`, `library_ok: true`, `settings_limits: true`.
  - Held job `8ff43b146b` rendered cleanly in both **Make** (`make_visible: true`, `make_visible_in_recipe: true`, Cancel button present) and **Free builder** (`forge_visible: true`), excluded from active running rows (`held_in_active_jobs: []`).
  - In-app UI self-test clicked Cancel on `8ff43b146b` → `"Cancelled 8ff43b146b. It will not run."`, `still_listed: false`, `after: []`, `forge_after: []`.
- **Boot 2 (`proc_exe == /rc/AvatarV2`):**
  - `js_errors: []`, all 4 views and 7 tiles clean, `posts: 0`.
  - Held job remained retired (`held_ui.api_held: []`, `make: []`, `forge: []`); final SQLite `dispatch_authorizations: []`, `admission_records: [["8ff43b146b", ..., "terminal_cancelled", 0]]`.

---

## 6. Runtime Thermal-Monitoring Scope Audit (A vs. B)

### Scope A — Emergency temperature detected before dispatch

- **Status: Closed for all local ComfyUI renderer submissions.**
- `RenderQueue._execute()` (`avatar_v2/render_queue.py:3548-3682`) enforces `planner.plan_execution(..., max_snapshot_age_s=MAX_SNAPSHOT_AGE_S)` for registered models and unconditionally invokes `_verify_local_gpu_thermal()` immediately after Ollama handoff, `maybe_cleanup()`, `cold-load-reclaim`, and `_verify_local_gpu_headroom()`, and immediately before persisting `submitted`/`remote_submitted` or calling `_call_provider_render()`.
- `DesktopAPI._execute_local_correction_step()` (`avatar_v2/desktop.py:978`) also invokes `_verify_local_gpu_thermal()` immediately before `corrective_submission()` and `_call_provider_render()`.
- Automatic crash-recovery retries (`_handle_failure`, lines 3418–3470) do not retry thermal failures and re-enter `_execute()` from the top (re-checking `_verify_local_gpu_thermal()`) for pre-submit engine crashes.
- **Minor non-renderer observation (outside renderer `/prompt` path):** `avatar_v2/ollama_client.py` (`choose_llm_execution_schedule` lines 435–462, `choose_vision_execution_schedule` lines 499–537) downgrades local Ollama LLM/VLM to CPU-only (`num_gpu=0`) when `snapshot.temp_severity == "emergency"` (≥84°C), but gates `sequential_gpu` on `recent_gpu_headroom(snapshot)` without checking `measured_gpu_temperature(snapshot.gpus)`. If temperature is `None` while VRAM is valid, sequential GPU VLM would not fail closed to CPU. This does not affect ComfyUI renderer admission, but should be harmonized if Ollama sequential GPU mode is used in production.

### Scope B — Temperature rising during an active render

- **Status: Unmonitored and unmitigated during active execution.**
- Verified directly in source: `GPUMemoryManager.start_trace()` (`avatar_v2/gpu_memory.py:171-192`) polls only `query_gpu_memory()` (`index,name,memory.used,memory.total`), never `temperature.gpu`. Neither `render_queue.py`, `gpu_memory.py`, nor `providers/comfyui.py` (`wait()` loop, lines 560–609) samples GPU temperature, logs thermal excursions, updates `ResourceGuard`, or sets `cancel_event` while a render is in flight.
- **Historical 88–89°C peaks:** Prior physical RTX 4070 Laptop GPU packaging runs recorded peak temperatures of 88°C (warm FLUX, Qwen VLM inspection, Wan A14B) and 89°C (serialized eviction) across 178–280s renders. As recorded in both the original audit and the remediation report, raw per-sample timestamped traces are absent from the repository; retained evidence cannot establish how long the GPU remained ≥84°C or prove that those 88–89°C peaks were harmless.
- **Practical implications for long-running or unattended GPU workloads:**
  - Single long Wan 2.2 video renders (~3–5 minutes each) or multi-shot scene chains on an RTX 4070 Laptop GPU can enter cool (<70°C) at dispatch and heat to 88–89°C+ mid-render with zero observability in Avatar V2's per-job trace and zero thermal tripwire until the current render completes.
  - Under unattended batch execution or degraded laptop cooling (dust, blocked vent, high ambient temperature), pre-dispatch checks only protect the boundary *between* jobs, not sustained thermal runaway *within* an active render.
- **Recommendation:**
  - **Before unrestricted or unattended GPU production use, runtime thermal monitoring IS required** as an explicit owner-approved follow-up policy:
    1. **Minimum mandatory step (observability):** Extend `GPUMemoryManager.start_trace()` to poll `temperature.gpu` alongside VRAM on the same interval (`AVATAR_V2_GPU_CHECK_INTERVAL`), recording peak/max temperature, time-above-80°C/84°C, and timestamps in `item.gpu_trace` while updating `ResourceGuard` state so post-render cooldown hysteresis reflects real in-render heating.
    2. **Owner policy decision (interruption):** Have the owner explicitly authorize a sustained mid-render emergency policy (for example, cancelling the active prompt via prompt-scoped `POST /interrupt` after *N* consecutive samples ≥ a sustained emergency ceiling such as 88°C or ≥84°C for *T* seconds, vs. finish-current-job + mandatory cooldown pause) rather than assuming 88–89°C laptop peaks are harmless.

---

## 7. Host Storage, Memory Constraints, and Source Suite Reality

Live host conditions verified independently on 2026-12-04 (read-only; no files deleted, no processes terminated, 15 GiB reserve untouched):

| Host Resource | Live Observed Value | Required Threshold | Live Status |
| --- | --- | --- | --- |
| Root filesystem `/` (`/dev/nvme0n1p2`) | **2.0 GiB free** (`2,100,367,360` B, 100% used, 895G/915G) | ≥15.0 GiB emergency / ≥30.0 GiB normal reserve | **FAIL (worse than 3.2 GiB in remediation report)** |
| `/tmp` (`tmpfs`) | **8.1 GiB free** (`8,681,103,360` B, 75% used, 24G/32G) | ≥15.0 GiB reserve (affects pytest `tmp_path` storage checks) | **FAIL** |
| `/dev/shm` (`tmpfs`) | 24 GiB free (7.6G/32G used) | — | Contributes to shared RAM consumption |
| Physical RAM (`MemAvailable`) | **6,608 MiB** (`6,766,048` kB of 63,911 MiB total; 26,655 MiB shared) | ≥6,144 MiB (`flux2_9b`), ≥8,192 MiB (`wan22_5b`), ≥12,288 MiB (`wan22_a14b`) | **FAIL for Wan 5B & Wan A14B; borderline for FLUX 9B** |
| Swap | **0 MiB free** (`8,191 / 8,191` MiB, 100% used) | Headroom required | **EXHAUSTED** |
| Local GPU (`nvidia-smi`) | `0, NVIDIA GeForce RTX 4070 Laptop GPU, 1571/8188 MiB used, 6210 MiB free, 56°C, 41% util` | `nvidia-smi` memory & temp readable | **OK** |

### Live Host Test Results vs. Controlled-Fixture Results (Explicitly Separated)

- **`tests/test_thermal_admission_p1.py` under LIVE host conditions** (isolated `/dev/shm` HOME, zero host mocks): **30/30 passed** in 19s.
- **The 6 host-sensitive source tests under LIVE host conditions** (isolated `/dev/shm` HOME, zero host mocks): **0/6 passed, 6/6 FAILED**:
  1. `test_rc06_cardinality_multisubject_missing_starter_and_end_image_ui` → `KeyError: 'verification_record'` (Wan submission affected by live host RAM/storage gating).
  2. `test_rc13_resolved_graph_seed_still_frames_and_real_mp4_ffprobe` → `AssertionError: Expected resolved Wan seed 1428693541, got 41001` (Wan path blocked/altered under live RAM/storage).
  3. `test_ws2_square_and_video_effective_contracts_and_echoed_graph_verification` → `TypeError: 'NoneType' object is not subscriptable` (Wan item record absent under live RAM/storage).
  4. `test_f16_eight_frame_mp4_cannot_complete_81_frame_wan_contract` → `RuntimeError: Storage emergency stop: 8.1 GB free is below the 15 GB protected reserve.` (live `/tmp` free space < 15 GiB).
  5. `test_journey_d_video_starter_never_replaced_and_flf2v_wired` → `AssertionError: assert 'error' == 'done'` (Wan A14B refused under live 6,608 MiB `MemAvailable` < 12,288 MiB).
  6. `test_specialist_registry_compatibility_and_acquisition_gate` → `AssertionError` — returned `Blocked by protected storage reserve (15.0 GB emergency / 30.0 GB normal): Storage emergency stop: 1.8 GB free is below the 15 GB protected reserve.` (live `/` free space < 15 GiB).
- **Those exact 6 source tests under controlled host RAM/storage telemetry** (external pytest `-p` plugin supplying `24,576 MiB` `MemAvailable` and `120.0 GiB` free storage; zero source/test edits): **6/6 passed**.
- **Accurate test accounting:** All 652 tests did **NOT** pass under live host conditions. The remediation report's 646/652 live + 6/6 controlled split is independently corroborated for the 30 new thermal tests (30/30 live) and the 6 host-constrained tests (0/6 live, 6/6 controlled). Live-host Wan A14B and storage-guarded execution gates remain **unverified / blocked by host resources** on this machine until disk space and RAM are reclaimed by the owner.

---

## 8. Host Artifact Preservation Checks

All existing builds, owner data, assets, launchers, model weights, and rollback archives were independently verified intact after testing:

| Preserved Artifact | Observed Measurement / Hash | Matches Baseline |
| --- | --- | :---: |
| New Thermal P1 candidate (`/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280`) | Exe `f875f8aa71f8776e78d683d00639934496cf9804001785e03f4d97dd8b5ea0a0` · Bundle `3991e1bf5d41224c2500fcf17f02c617f4ce1871ed4dfb7dae38f1fb309d3764` (42,720 entries) | Yes |
| Previous R-1 candidate (`/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8`) | Exe `f2d1b7a2e427e2c4092efdc0a4c2a8416c3970d6f9129fd4a9ac4e1190a680f9` · Bundle `7f4a04e9de001061c3634b6a8efdeb3afefcefb96af8fee5b9453e55d59017d7` (42,720 entries) | Yes |
| Installed Production (`/home/jd/avatar_project/dist/AvatarV2`) | Exe `8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893` · Bundle `c2d2da88e9324ea552cbec539e901ce3219050ff115c37341c193e26d6c876fc` (42,705 entries) | Yes |
| Prior RC8 / RC9 / Final executables | RC8 `dadf5176…` · RC9 `23a71e0e…` · Final `14d8d246…` | Yes |
| Legacy rollback archive (`/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128/SHA256SUMS.txt`) | `sha256sum -c`: **22/22 OK** (exit `0`) | Yes |
| Desktop launchers (`~/Desktop/avatar-v2.desktop`, `~/.local/share/applications/avatar-v2.desktop`, `/home/jd/avatar_project/scripts/launch_avatar_v2.sh`) | All 3 match rollback archive byte-for-byte (`c12a013f…` for `.desktop` files) | Yes |
| Heart icons | All 3 installed hicolor icons (`128`, `256`, `512`) and all 8 candidate bundled icons (`16`–`512`) match rollback archive & Git byte-for-byte | Yes |
| Owner managed-asset registry (`/home/jd/.avatar_v2/managed_assets.json`) | **52 records**, `mtime 2026-11-30T18:05:58Z`, SHA-256 `6d996af6…` | Yes |
| Owner settings (`/home/jd/.avatar_v2/desktop.json`) | `mtime 2026-11-24T18:15:13Z`, SHA-256 `5dd11ff5…` | Yes |
| Model weights (`/home/jd/AvatarForge/comfyui/models`) | **13 weight files** (45.85 GiB total), `max_ctime 2026-11-24T15:53:33Z` (timestamp check only; historical full-file hashes not stored) | Intact |
| Owner media (`/home/jd/.avatar_v2/runs/outputs`) | **906 files**, `max_ctime 2026-11-28T15:38:32Z` (timestamp check only; historical full-file hashes not stored) | Intact |

No paid API calls were made. Production was not modified or installed.

---

## 9. Explicit Remaining Release Conditions & Controlled-Installation Readiness

The candidate executable itself (`/home/jd/avatar_thermal_p1_candidate/dist/AvatarV2.thermal_p1_0301280/AvatarV2`) has **no demonstrated remaining P0/P1 source defects** and closes the pre-dispatch thermal admission P1 completely while preserving F10/R-1 and packaged UI behavior.

However, **controlled installation on this host MUST wait** until the following explicit gates are satisfied:

1. **Host storage readiness (blocking for live operation on this machine):** Reclaim root filesystem `/` free space above the 30 GiB normal operating floor (minimum >15 GiB protected reserve; currently **2.0 GiB free**) and reclaim `/tmp` `tmpfs` space (currently 24 GiB / 32 GiB used).
2. **Host memory readiness (blocking for Wan 2.2 / live full-suite verification):** Reclaim host `MemAvailable` well above 12,288 MiB (currently **6,608 MiB** with swap 100% full at 8,191/8,191 MiB) and re-verify the 6 host-sensitive tests live without controlled RAM/storage fixtures.
3. **Owner policy decision on Scope B (mid-render thermal monitoring/interruption):** Explicitly decide whether to (a) require continuous in-render thermal telemetry and/or an emergency mid-render interruption threshold before unrestricted or unattended GPU production use, or (b) formally accept pre-dispatch-only thermal gating for supervised staging only, acknowledging historical 88–89°C physical GPU peaks.
4. **Post-host-recovery physical smoke & carried scope gates:** Once disk and RAM are healthy, run a supervised physical RTX 4070 staging verification (including `POST /free` cleanup observability and per-job VRAM/thermal traces per `AGENTS.md`) and track previously carried out-of-scope gates (Windows packaging, live paid Runway verification, physical narrated Wan, H3 profile sweep, and carried RC9 items N-2/N-3/N-4/F17/F19/F21/registry cleanup).

---

## Final Disposition

**CONDITIONAL_APPROVAL**
