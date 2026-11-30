# Avatar V2 — Final Integration Handoff & Candidate Evidence

**Disposition:** `FINAL_CANDIDATE_READY_FOR_INDEPENDENT_CLEARANCE`  
**Date:** 2026-11-30  
**Workstation:** Linux desktop · NVIDIA GeForce RTX 4070 Laptop GPU (`8,188 MiB` VRAM) · 62 GiB RAM · Python `3.14.4` · PyInstaller `6.22.3`  
**Notice:** This handoff is produced by the implementation agent for independent release clearance by Astra. No independent audit is claimed, no production binary was overwritten, no `main`-branch merge was performed, and no new models were downloaded.

---

## 1. Implementation Baseline, Reconciled Branches & Commits

| Reference | Commit SHA | Role |
|---|---|---|
| Independent RC8 audit | `d5ce313e0979d977538e476d3e71dad8ccf75bb0` (`audit/rc8-independent-clearance`) | Authoritative specification for the 6 open P1 findings (F09, F10, F13, F14, F16, F18) and 23-finding register |
| RC8 packaged build source | `20fee2210f50d9f137e2e4204f57181795bc8894` (`rc8-p1-remediation` parent) | Common merge base of `fix/rc8-video-routing-clarity-20261129` and `review/video-workflow-corrections` |
| Published video-routing branch | `aab54110e31fc5a4c83edd262775b820fce80bca` (`origin/fix/rc8-video-routing-clarity-20261129`) | Reconciled direct-Wan 9B non-commercial warning suppression and 3 studio routing tests (`cf2f103`) |
| Restored Wan paging-guard source | `ca49a85c34d35cad11b3e68b18b09681fc25eedb` (`review/video-workflow-corrections`) | Evidence-based memory/paging classifier (preserved intact) |
| Paging-guard restoration report | `48f79015108f9391937efbb404f8aed91c2be02a` (`review/video-workflow-corrections`) | Integration branch base; verified remote backup pushed to `origin/backup/video-workflow-corrections-20261130` |
| **Final integration branch** | `release/final-integration-20261130` (isolated worktree `/home/jd/avatar_final_rc`) | Clean release-integration branch |
| **Frozen candidate build source** | **`a517d28d951dc781d4bb0bdeb9389004a3f03418`** | Exact immutable source commit packaged into `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2` |

### Integration commit sequence (on `release/final-integration-20261130` above `48f7901`)

1. `cf2f103` — Reconcile direct-Wan 9B non-commercial warning scoping and routing tests from `fix/rc8-video-routing-clarity-20261129`.
2. `76f0204` — Add [AVATAR_V2_ARCHITECTURE_PRESERVATION_MATRIX.md](AVATAR_V2_ARCHITECTURE_PRESERVATION_MATRIX.md) accounting for all 19 architectural components (zero silent deletions).
3. `7639e9b` — Close RC8 **F13** (type-preserving canonical JSON graph comparison + mandatory matching graph digests in `inspection_contract.py`) and **F16** (frozen effective-contract decoded media validation + pre-join per-shot clip validation).
4. `9e57afe` — Close RC8 **F09** (correction eligibility: exact decoded dimensions/kind/frames, complete mandatory criteria, non-uncertain & fresh fingerprints, desktop caller fingerprint preservation) and **F14** (live renderer identity + CUDA torch VRAM residency verification before warm reuse).
5. `68ea240` — Close RC8 **F10** (authoritative late-seal readback / revocation consistency eliminating indeterminate-then-execute split-brain) and **F18** (unconditional SQLite recovery visibility for damaged/mismatched/empty records + idempotent terminal SQLite grant reconciliation + explicit `recovery_required` SQLite state for lost wire acks).
6. `a517d28` — Finalize F16 frozen-contract scoping (`effective_contract` / `expected_output`), 90 s cold-load VLM timeout headroom (preserving `qwen3-vl:8b-instruct` default), and full-suite test alignment.

---

## 2. Architecture Preservation & Frozen Model Configuration

Full inventory: [AVATAR_V2_ARCHITECTURE_PRESERVATION_MATRIX.md](AVATAR_V2_ARCHITECTURE_PRESERVATION_MATRIX.md) (`19` components across all 65 core modules, 2 provider modules, and 8 workflows; zero silent removals or disconnections).

- **Active still-image & keyframe default:** FLUX.2 Klein 9B Base Q4 (`flux-2-klein-base-9b-Q4_K_M.gguf`, 28 steps, CFG 3.5; non-commercial licensing notice preserved when FLUX 9B is used).
- **Active video default:** Wan 2.2 A14B Q4 Lightning (`Wan2.2-I2V-A14B-{High,Low}Noise-Q4_K_S.gguf`, 4 steps 2+2, CFG 1, shift 5, 81 frames @ 16 fps).
- **Existing optional video alternative:** Wan 2.2 5B Turbo Q5_K_M (`Wan2_2-TI2V-5B-Turbo-Q5_K_M.gguf`, preserved optional).
- **Retired by owner:** FLUX.2 Klein 4B remains retired from active UI, routing, and Script broker (historical weights on disk untouched; legacy descriptors kept read-only for saved history).
- **Preserved multi-reference & specialist architecture:** FLUX.2 multi-reference `ReferenceLatent` conditioning with adaptive budgets (`1.0 / 0.65 / 0.5 MP`), multi-view Character Profiles & provenance, Wan `WanFirstLastFrameToVideo` (`with_wan_end_frame`), masked localized editing (`builtin:flux2_masked_edit`), specialist registry/vision (`specialist_registry.py`, `specialist_vision.py`), H3 FL2VA/Ref2VA modules, and source-only A1111/Juggernaut modules remain preserved with honest operational boundaries.

---

## 3. Six-P1 Closure Matrix

| Finding | Root Cause in RC8 | Exact Fix (`a517d28`) | Source & Packaged Verification |
|---|---|---|---|
| **F09 · Automatic correction** | `_collect_hard_contract_defects` only checked aspect ratio (`>3%`) and `<50%` scale, skipped missing `deterministic_metrics` without decoding the file, ignored media kind/frames, ignored omitted/uncertain mandatory criteria and stale digests/hashes; `desktop.py` overwrote candidate `requirement_set_hash` with initial `req_set_hash`. | `avatar_v2/correction_engine.py` decodes candidate bytes via `validate_media()`, enforces exact frozen `(media_kind, width, height, frames)`, live `output_sha256`, `requirement_set_hash`, `reference_fingerprints`, complete declared mandatory criteria (zero omitted/uncertain), and locked/regression checks. `avatar_v2/desktop.py` preserves `att.actual_inspection_result.requirement_set_hash` and `output_sha256`. | `tests/test_rc9_p1_closure.py` (`test_f09_*` coordinator + desktop caller covering `768×768`, portrait missing metrics, video-for-still, omitted lamp, one uncertain criterion, stale digest, stale req hash + valid improvement); verified in source & frozen PYZ. |
| **F10 · Dispatch durability** | In `_authorize_dispatch`, if the final checkpoint `write_durable` threw after becoming visible on disk while SQLite revocation failed (writer contention) and `items/` was unwritable, `add_many` raised `AdmissionIndeterminate` even though both grants and both seals were executable on restart (2 POSTs). | `avatar_v2/render_queue.py`: `_set_recovery_hold` returns commit boolean; on seal `OSError`, attempts authoritative SQLite revocation first (guaranteed 0 POSTs -> `AdmissionIndeterminate`). If revocation fails AND `_checkpoints_all_sealed_on_disk(token, ids)` confirms all seals landed on disk after Step 1 SQLite commit, returns the original accepted IDs cleanly (eliminating split-brain). If any seal is missing, `held_tokens` guarantees 0 POSTs. | `tests/test_rc9_p1_closure.py` (`test_f10_late_checkpoint_seal_with_failed_revocation_never_splits_indeterminate_from_execution`) with real SQLite `BEGIN IMMEDIATE` contention and chmod `0o555` `items/`; verified in source & frozen PYZ. |
| **F13 · Graph & inspection provenance** | `comfy_graphs_equivalent` used Python `==` (`True == 1`, `False == 0`), allowing distinct JSON types with unequal SHA-256s to pass. `revalidate_item_inspections` only rejected `echoed_graph_verified is False`, allowing missing graph proof to display `Requirements verified`. | `avatar_v2/providers/comfyui.py`: `_canonical_comfy_json` serializes type-preserving JSON (`true` != `1`) for both `comfy_graphs_equivalent` and `comfy_graph_sha256`, and `render()` verifies matching nonempty digests. `avatar_v2/inspection_contract.py`: requires `echoed_graph_verified is True` and matching nonempty `submitted_graph_sha256 == echoed_graph_sha256` for local ComfyUI verification; legacy receipts stay reviewable as `Not inspected`. `desktop_studio.py` preserves `raw_shape` when normalized. | `tests/test_rc9_p1_closure.py` (`test_f13_*` bool-vs-int, `ComfyUIProvider.render`, missing/mismatched proof across History/Studio/viewer); verified in source, frozen PYZ, and physical Klein 9B + Wan A14B echoes. |
| **F14 · GPU admission** | `_is_verified_warm_same_model` relied solely on in-memory `_last_local_*` metadata and retention policy, misclassifying an evicted or restarted renderer as `verified_warm_reuse` (`1,280 MiB` floor). | `avatar_v2/providers/comfyui.py` adds loopback-safe `system_stats()`. `avatar_v2/render_queue.py` adds `_clear_warm_residency()`, `_renderer_instance_identity()`, and `_probe_live_warm_residency()` requiring live matching renderer identity AND live CUDA `torch_vram` residency (`>= 1,024 MiB` and `>= 55%` of post-render footprint); any eviction, restart, model switch, or telemetry error clears warm state and enforces `cold_load` (`5,632 MiB` for Klein 9B / Wan A14B). | `tests/test_rc9_p1_closure.py` (`test_f14_*`) + **physical RTX 4070 eviction proof**: warm before `/free` (`torch=4,290 MiB`, `warm=True`) → external `/free` → `torch=8 MiB`, `warm=False`. |
| **F16 · Final media validation** | `RenderQueue._execute` only checked `media["kind"] == expected`, letting an 8-frame or `160×96` MP4 complete an `832×480×81` contract. `_studio_finish_scene` joined clips without validating each shot's frozen contract. | `avatar_v2/render_queue.py` validates decoded `(kind, width, height, frames)` against the frozen `effective_contract` / `expected_output`, clearing `item.outputs` and preserving rejected files solely in `partial_outputs` on mismatch. `avatar_v2/desktop_studio.py` validates every individual shot clip against its frozen contract before FFmpeg concat and validates the joined frame count (`sum - (n - 1)`). | `tests/test_rc9_p1_closure.py` (`test_f16_*` 8-of-81 MP4, `160×96` MP4, positive 81-frame MP4, pre-join shot contract check); verified in source, frozen PYZ, and physical 81-frame Wan A14B run. |
| **F18 · Recovery visibility** | `_restore()` added every checkpoint stem to `seen_ids` before reconciliation, so invalid JSON structure or mismatched tokens were skipped forever; SQLite reconstruction skipped empty `payload_json`; interrupted cancellation left stale `dispatch_authorizations` grants; wire loss wrote `terminal_failed` with `hold=0`. | `avatar_v2/render_queue.py`: marks `reconciled_ids` ONLY after actual reconciliation; reconstructs every non-terminal SQLite admission regardless of empty payload / invalid structure / mismatched token; adds `_reconcile_terminal_sqlite()` retiring stale grants on terminal commit & restart; adds `recovery_required` SQLite state (`recovery_hold=1`) for lost remote acks. | `tests/test_rc9_p1_closure.py` (`test_f18_*` all 5 reproductions across repeated restarts and cancellation); verified in source & frozen PYZ. |

---

## 4. Video Workflow Completion Matrix

| Capability | Implementation | Verification |
|---|---|---|
| **Video routing (with / without starter)** | Supplied start image → Wan A14B directly (FLUX bypassed, starter selector hidden, 9B non-commercial warning suppressed). Without start image → FLUX.2 Klein 9B starter → Wan A14B automatic continuation (multi-view preparation requires explicit keyframe approval). | `tests/test_studio.py` (38 passed), `tests/test_video_workflow_review.py` (6 passed in source & frozen PYZ), packaged GTK/WebKit UI checks (`supplied_starter_hides_flux: true`, `automatic_starter_shows_flux: true`, `photo_hides_wan: true`). |
| **Multi-view references & Character Profiles** | Supports front, back, left/right side, three-quarter, face, detail, and environment roles (`subject_references.py`, `video_scene.py`, `ui/index.html`). Conditions keyframes via FLUX.2 `ReferenceLatent` (up to 4 slots, adaptive pixel budget); never claims Wan consumes multiple direct refs; displays used, held, and excluded views; saves/reloads Character Profiles with SHA-256 fingerprints. | `tests/test_video_workflow_review.py`, `tests/test_sprint5_multiview_and_adapter.py`, packaged GTK/WebKit UI checks (`subject_refs_roles: true`, `character_profiles_ok: true`). |
| **Shot planning ("Fill in a full video")** | Replaced hard-coded presenter template with `"Fill in a full video"` (`scene_planner.py`), expanding the owner's actual Shot 1 while preserving subjects, exclusions/negatives, references, and camera-motion intent without injecting unrelated people/hands/presenters; static examples kept separate (`sceneIdeas`/`forgeIdeas`); manual edits preserved; never auto-submits. | `tests/test_video_workflow_review.py`, `tests/test_simple_ui.py`, packaged GTK/WebKit UI checks (`make_expansion: true`, `forge_manual_kept: true`). |
| **Quality inspection (`qwen3-vl:8b-instruct`)** | Preserved default `qwen3-vl:8b-instruct` (no unapproved model swap); raised cold-load timeout from `45 s` to `90 s` in `VisualInspector.__init__`; timeouts continue to record explicit uncertainty (`Some requirements uncertain` / `Review recommended`) and never fabricate a pass. | **Live RTX 4070 Ollama qualification:** positive control (`red_circle` + `blue_square`) completed cold in **`15.85 s`** (`passed`/`passed`, `Review recommended`, VRAM released in `37.2 ms`); negative control (absent `green_triangle`) completed in **`12.27 s`** (`red_circle: passed`, `green_triangle: failed`, `Correction recommended`, VRAM released in `21.5 ms`). |

---

## 5. Wan Paging-Guard Preservation

The restored evidence-based memory/paging classifier (`ca49a85`, documented in [AVATAR_V2_WAN_PRECISION_BENCHMARK.md](AVATAR_V2_WAN_PRECISION_BENCHMARK.md)) is preserved completely intact in `avatar_v2/resource_monitor.py` and `avatar_v2/resource_planner.py`, including all `AVATAR_V2_GPU_*` controls and `AGENTS.md` GPU memory safety rules (`8/8` tests in `tests/test_paging_guard_classifier.py` passed in both source and frozen PYZ).

- Clean-start physical Wan A14B Q4 baseline replays in `48f7901` (`run1`: `313.28 s`, `run2`: `319.42 s`, `0` false emergencies, byte-identical 81-frame MP4 `3c2f5a10...`) remain preserved in [wan_q4_paging_guard_restoration.json](wan_q4_paging_guard_restoration.json).
- During today's physical Wan A14B run against the frozen candidate (`task-1036`), host available RAM dipped to `21,182 MiB` (`33.1% < 35%` threshold while swap occupancy was `~100%` and background swap-out occurred briefly; `ComfyUI VmSwap` remained `0 MiB` and `max_psi_some = 3.23%`), causing the passive sampler to record a brief `active_memory_pressure=True` / `emergency` sample while the job completed cleanly to 81 frames. This honest measurement is preserved in [final_candidate_physical_gpu_evidence.json](final_candidate_physical_gpu_evidence.json).

---

## 6. Automated, Packaged & Physical GPU Verification Results

### 6.1 Automated & Packaged Suite Results

| Verification Layer | Scope | Exact Result |
|---|---|---|
| **Full source pytest suite** (`a517d28`, isolated `HOME`, Python 3.14.4) | All unit, integration, adversarial, security, and live host Bubblewrap/prlimit tests | **`571 passed, 0 failed, 0 skipped`** (`1` PyGI deprecation warning) |
| **Frozen PYZ archive tests** (`AvatarV2.final/AvatarV2`, 62 frozen `avatar_v2.*` code objects loaded exclusively via `_PYZLoader`) | `test_rc9_p1_closure.py` (10), `test_paging_guard_classifier.py` (8), `test_video_workflow_review.py` (6), `test_rc8_p1_remediation.py` (13) | **`37 passed, 0 failed, 0 skipped`** |
| **Packaged GTK/WebKit executable self-test** (`AVATAR_V2_UITEST=1` running `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2` in isolated `HOME`) | All 4 views (`make`, `forge`, `library`, `settings`), all 7 recipes, Automatic/Guided/Script modes, Character Profiles, multi-view roles, shot expansion, Browse Local Files, Settings, missing-media refusal, viewer | **All 4 views, 7 recipes, 39/39 checks `true`, `js_errors: []`** |
| **Bundle correspondence verifier** (`scripts/verify_rc5_bundle.py`) | Frozen candidate vs immutable Git commit `a517d28d951dc781d4bb0bdeb9389004a3f03418` | **`63/63` app code objects matched, `15/15` assets (incl. all 8 heart icons) matched, `mismatches: []`, `required_modules_missing: []`** |

### 6.2 Physical GPU Results (RTX 4070 `8,188 MiB`, Frozen `AvatarV2.final` PYZ + Private Owned ComfyUI `--cache-ram 6 24`)

Full JSON receipt: [final_candidate_physical_gpu_evidence.json](final_candidate_physical_gpu_evidence.json)

| Physical Trial | Admission & Eviction | Timing & Hardware Peaks | Output & Provenance Verification |
|---|---|---|---|
| **FLUX.2 Klein 9B Base Q4** (`final_k9b_01`, seed `902101`, 28 steps, CFG 3.5) | `cold_load` (`6,674 >= 5,632 MiB`, Ollama `online / 0 MiB`) | `240.8 s` (`113` samples) · Peak GPU `7,325 MiB` (min free `456 MiB`, `79°C`, peak Torch `6,208 MiB`) · Min RAM `35,815 MiB` · RSS `13,952 MiB` · `VmSwap 0 MiB` · Max PSI `0.18%` | Decoded `1024×1024` PNG (`1,420,536 B`, SHA-256 `76362c3d...`) · `echoed_graph_verified=true` · Submitted == echoed SHA-256 `f05d7713...` |
| **F14 Physical Eviction Check** (same private ComfyUI after Klein 9B) | Before external `/free`: `torch_vram=4,290 MiB`, `warm_before=True`. After external `/free`: `torch_vram=8 MiB`, **`warm_after=False`** | Post-evict GPU: `1,084 MiB` used / `6,697 MiB` free (`67°C`) | Proves warm-reuse authorization immediately invalidates upon real eviction and reverts to cold `5,632 MiB` budget |
| **Wan 2.2 A14B Q4 Lightning** (`final_wan_01`, seed `902102`, 4 steps 2+2, CFG 1, shift 5) | `cold_load` (`6,711 >= 5,632 MiB`, Ollama `online / 0 MiB`) | `358.39 s` (`158` samples) · Peak GPU `6,120 MiB` (min free `1,661 MiB`, `81°C`, peak Torch `4,352 MiB`) · Min RAM `21,182 MiB` · RSS `34,478 MiB` · `VmSwap 0 MiB` · Max PSI `3.23%` | Decoded `832×480` MP4, **`81` frames**, `16.0 fps`, `5.0625 s`, `353,910 B`, `ffmpeg_decode_rc=0`, SHA-256 `f192fc7f...` · Starter untouched (`ad91eb47...`) · `echoed_graph_verified=true` · Submitted == echoed SHA-256 `13fff1f2...` |
| **Live `qwen3-vl:8b-instruct` VLM** (positive + negative synthetic shapes) | Sequential GPU VLM (`allow_sequential_gpu=True`, `keep_alive=0`) | Positive: `15.85 s` (`red_circle` + `blue_square` passed, `Review recommended`) · Negative: `12.27 s` (absent `green_triangle` failed, `Correction recommended`) | Post-unload VRAM verified released (`37.2 ms` / `21.5 ms`, `0` active Ollama VRAM models) |
| **Post-shutdown GPU state** | Private ComfyUI terminated cleanly | `1,356 MiB` used / `6,425 MiB` free (`67°C`, `1%` util) | Zero orphaned ComfyUI or Ollama GPU processes |

*Note on visual claims:* Output decoding, 81-frame verification, and matching canonical graph digests verify execution integrity and media contracts; they do **not** claim human-graded photorealism or semantic motion adherence on the generated synthetic tabletop clip.

---

## 7. Original 23-Finding Reconciliation (01–23)

| ID | Original Severity | RC8 Status | Final Candidate Status | Evidence & Notes |
|---|---|---|---|---|
| 01 | P0 | CLOSED | **CLOSED** | Process & renderer ownership gates preserved unchanged (`571` passing suite + owned private ComfyUI physical runs). |
| 02 | P0 | CLOSED | **CLOSED** | Safe descriptor-bound output publication & managed-asset deletion authority preserved unchanged. |
| 03 | P1 | CLOSED | **CLOSED** | Picker, reference staging, and settings allowlist preserved unchanged. |
| 04 | P1 | CLOSED | **CLOSED** | Local-first engine retention and explicit paid-provider authorization preserved unchanged. |
| 05 | P1 | MITIGATED | **MITIGATED** | Normal Forge options reach inspection; ordinary still routing passes `use_llm=False` (unchanged scope boundary). |
| 06 | P1 | CLOSED | **CLOSED** | Starter + multi-view references, budget enforcement, and fingerprints preserved and tested. |
| 07 | P1 | CLOSED | **CLOSED** | Intent compilation and typed criteria preserved unchanged. |
| 08 | P1 | CLOSED | **CLOSED** | Inspection anti-falsification strengthened further via F09 & F13 closures. |
| 09 | P1 | OPEN | **CLOSED** | Hard decoded contract, complete mandatory criteria, non-uncertain/fresh fingerprints, and desktop caller fix (`9e57afe`, `test_rc9_p1_closure.py` source + PYZ). |
| 10 | P1 | OPEN | **CLOSED** | Authoritative late-seal readback vs SQLite revocation eliminates indeterminate-then-execute split-brain (`68ea240`, `test_rc9_p1_closure.py` source + PYZ). |
| 11 | P1 | CLOSED | **CLOSED** | Correction lifetime budgets, stop, and durable charging preserved unchanged. |
| 12 | P1 | CLOSED | **CLOSED** | Masked FLUX edit & Wan corrective routing preserved (`AVATAR_V2_ARCHITECTURE_PRESERVATION_MATRIX.md`). |
| 13 | P1 | OPEN | **CLOSED** | Type-preserving canonical JSON (`true != 1`) and mandatory matching graph digests across History/Studio/viewer (`7639e9b`, source + PYZ + physical echoes). |
| 14 | P1 | OPEN | **CLOSED** | Live renderer instance identity + CUDA torch VRAM residency proof required before warm reuse (`9e57afe`, source + PYZ + physical `/free` eviction `4,290 -> 8 MiB`). |
| 15 | P1 | CLOSED | **CLOSED** | Script broker, capability negotiation, and Klein 4B refusal preserved (`571` passing suite). |
| 16 | P1 | OPEN | **CLOSED** | Frozen effective-contract decoded `(kind, width, height, frames)` validation + pre-join per-shot clip check (`7639e9b`, `a517d28`, source + PYZ + physical 81-frame clip). |
| 17 | P1 | MITIGATED | **MITIGATED** | All 5 live host Bubblewrap/prlimit tests passed on host; short AF_UNIX temp-path requirement remains a documented owner decision. |
| 18 | P1 | OPEN | **CLOSED** | Unconditional SQLite recovery visibility for damaged/mismatched/empty records + idempotent terminal grant retirement + explicit `recovery_required` SQLite state (`68ea240`, source + PYZ). |
| 19 | P2 | MITIGATED | **MITIGATED** | Reference staging/pin persistence intact; stale-pin reconciliation remains an explicit P2 owner decision. |
| 20 | P2 | CLOSED | **CLOSED** | GPU env controls (`AVATAR_V2_GPU_*`) and restored evidence-based paging guard (`ca49a85`) preserved & tested. |
| 21 | P2 | DEFERRED | **DEFERRED** | `a1111_adapter` remains source-only and excluded from packaged archive (explicitly documented in preservation matrix). |
| 22 | P2 | CLOSED | **CLOSED** | Offline startup makes zero external cloud calls; paid Runway stays opt-in. |
| 23 | P3 | DEFERRED | **DEFERRED** | Explicit mask provenance required; autonomous object localization/masking remains deferred. |

**Summary:** `18 CLOSED`, `3 MITIGATED` (F05, F17, F19), `2 DEFERRED` (F21, F23), **`0 OPEN` P0/P1**.

---

## 8. Current Limitations, Unverified Scope & Explicit Owner Decisions

### Unverified / excluded boundaries (recorded honestly)
- **Independent Astra clearance:** Not yet executed; required before any production promotion.
- **Live cloud Runway billing / balance panel:** Not exercised (strictly offline verification; owner-reported Runway credits display remains a separate live-key check if desired).
- **Uninstalled / weight-gated architectures:** H3 FL2VA/Ref2VA weights, Juggernaut XL weights, and deferred Sprint 9 specialists (GroundingDINO, SAM2, Florence-2, Wan-Fun-Control, Qwen-Image-Edit, Wan Q5_K_M) are not installed on disk and are explicitly non-operational.
- **Packaged A1111 adapter:** Preserved in source only; excluded from packaged archive (F21).
- **Physical multi-view human visual grading:** Physical Klein 9B and Wan A14B executions verified technical completion, contracts, and graph provenance; subjective likeness and motion fidelity require owner visual review.

### Explicit P2 owner decisions carried forward (unchanged from RC8)
1. **Reference-pin reconciliation (F19):** Accept conservative retention + explicit cleanup vs require durable unpin retry.
2. **Script temporary path (F17):** Accept short private temp-dir requirement (`< 108` byte AF_UNIX socket) vs require automatic short-path selection in broker.
3. **Packaged A1111 (F21):** Keep excluded from packaged support claims vs bundle and qualify in a future release.
4. **Reference import retry:** Accept documented index/provenance recovery when destination provenance pre-exists vs require automatic reconciliation on retry.

---

## 9. Frozen Candidate Hashes & Rollback Procedure

### Immutable candidate identity (DO NOT MODIFY AFTER HASHING)

- **Branch:** `release/final-integration-20261130`
- **Build source commit:** `a517d28d951dc781d4bb0bdeb9389004a3f03418`
- **Candidate path:** `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2`
- **Executable SHA-256:** `14d8d24613e2953a902ac5997c27db3cd2bc574a5c93ecbfbd190d294dda340f` (`11,802,248` bytes)
- **Full bundle SHA-256:** `48fc836bbc8462acf87a06da8d305242d6b88660973f984f692373c2bf8895f0` (`42,720` entries, `63` app code objects, `0` mismatches)
- **Original heart icon (512 px) SHA-256:** `fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5` (all 8 sizes `16–512 px` verified byte-identical)

### Preserved production & rollback hashes (verified untouched post-testing)

| Preserved Asset | Path | Verified SHA-256 |
|---|---|---|
| Installed production binary | `/home/jd/avatar_project/dist/AvatarV2/AvatarV2` | `8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893` |
| Immutable RC8 binary | `/home/jd/avatar_rc8/dist/AvatarV2.rc8/AvatarV2` | `dadf517661ebd846b8b73338c3aaadb69349c9fe4c05e7c119d11649f42ef8d4` |
| Owner configuration | `/home/jd/.avatar_v2/desktop.json` | `5dd11ff5d7dffc72a8542c9a67461aaf20501016c7cad1e13c4b256af7fbf043` |
| Remote pre-integration backup | `origin/backup/video-workflow-corrections-20261130` | `48f79015108f9391937efbb404f8aed91c2be02a` |

### Rollback procedure

Because the installed production directory (`/home/jd/avatar_project/dist/AvatarV2`), owner configuration (`~/.avatar_v2/desktop.json`), launcher, Desktop shortcuts, model weights, and rollback archives (`dist/AvatarV2-prev-*`, `avatar_rc5`..`avatar_rc8`) were never modified, **no rollback is currently required**. If the owner promotes `AvatarV2.final` after independent Astra clearance and later needs to revert:
1. Restore `/home/jd/avatar_project/dist/AvatarV2` from the verified backup (`8e71ad4d...`) or launch via the launcher's legacy rollback switch.
2. Verify `/home/jd/.avatar_v2/desktop.json` and Character Profiles remain intact; delete `/home/jd/avatar_final_rc` worktree only after archiving audit logs.

---

## 10. Independent Astra Audit Instructions

1. **Verify candidate & source correspondence:**
   - Checkout `release/final-integration-20261130` in a separate clean read-only review worktree.
   - Run `python scripts/verify_rc5_bundle.py /home/jd/avatar_final_rc/dist/AvatarV2.final a517d28d951dc781d4bb0bdeb9389004a3f03418` and confirm exact executable SHA-256 (`14d8d246...`), bundle SHA-256 (`48fc836b...`), `63` app code objects, and `0` mismatches.
2. **Adversarially re-execute all six RC8 P1 failures against `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2` in isolated disposable homes:**
   - **F09:** `768×768` vs `1024×1024`, portrait with missing metrics, video-for-still, omitted mandatory criterion, one uncertain mandatory criterion, stale digest/req-hash, plus valid improvement through both `CorrectionCoordinator` and `DesktopAPI._run_visual_inspection`.
   - **F10:** Two-job batch late checkpoint seal failure after durable write + unwritable `items/` + competing SQLite writer lock, across repeated binary restarts.
   - **F13:** Typed `batch_size=true` vs `1` echoed graph rejection, and persisted local ComfyUI receipt missing graph proof remaining `Not inspected` (reviewable) across History, Studio, and viewer.
   - **F14:** Same-model retained vs evicted (`POST /free`) and restarted renderer trials at `2,000 MiB` free VRAM (between `1,280` and `5,632 MiB`) using Klein 9B and Wan A14B.
   - **F16:** Playable 8-frame MP4 and `160×96` MP4 against an `832×480×81` Wan contract (both refused, preserved as partial evidence), pre-join per-shot contract check, plus 81-frame positive control.
   - **F18:** Empty SQL payload + missing checkpoint, valid JSON missing job structure, mismatched checkpoint token, interrupted cancellation after durable history write, and lost wire acknowledgement across repeated restarts and cancellations.
3. **Verify video workflow, architecture preservation & physical RTX 4070 behavior:**
   - Exercise supplied-starter and prompt-only video routes, multi-view references (`ReferenceLatent`), `"Fill in a full video"` shot expansion without presenter injection, Klein 9B + Wan A14B physical runs, and live `qwen3-vl:8b-instruct` inspection + timeout uncertainty behavior.
   - Confirm production (`8e71ad4d...`), RC8 (`dadf5176...`), owner settings (`5dd11ff5...`), and all 8 original heart icons remain byte-identical.
