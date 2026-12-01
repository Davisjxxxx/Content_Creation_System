# Avatar V2 — Final Audit Remediation (close-out)

**READY_FOR_INDEPENDENT_RECHECK** · 30 November 2026 · Linux desktop · RTX 4070 Laptop GPU (8,188 MiB)

This closes out the targeted remediation of the independent final audit (`docs/audit/AVATAR_V2_FINAL_INDEPENDENT_CLEARANCE.md`, pushed on `audit/final-independent-clearance-20261130`, `e5775f4`). It does **not** claim independent release approval. Nothing was merged or promoted. `AvatarV2.final`, RC8 and production are untouched.

## 1. How this sprint was closed out

- **agy (conversation `c13b9c9f…`), 14:51–16:10 CST.**
  - Phase 1: committed and pushed the audit report, then branched `fix/final-audit-remediation-20261130` from the frozen candidate `c33b481`.
  - Phases 2–5: six commits.
  - Ran the source suite.
  - Built `AvatarV2.rc9` at 15:18.
  - Started the bundle verification and a packaged UI self-test, which returned at 16:10. It then stopped (token limit) before Phases 6–7 and this deliverable.
- **Claude Code, 18:12–18:50 CST.**
  - Re-ran every audit reproduction (A-01…A-16 and the six RC8 P1s) against the exact rc9 executable, with the audit's retained drivers re-targeted (evidence `/home/jd/final-remediation-check.Vxy0HO`).
  - Added adversarial variants for the new F10 commit point.
  - Ran physical checks only for the changed GPU boundaries.
  - Wrote this report.
- **Independence.** The model that wrote the independent audit also closed out this remediation. This document is implementation-side verification. **A fresh independent recheck of rc9 is still required** before any release decision.

## 2. Candidate identity (rc9)

| Item | Value |
|---|---|
| Branch / source | `fix/final-audit-remediation-20261130` @ **`3fb372ac24f251903cd3d3581be0bce817177667`** (descends from `c33b481`; worktree `/home/jd/avatar_final_remediation` clean at verification time) |
| Executable | `/home/jd/avatar_rc9_candidate/dist/AvatarV2.rc9/AvatarV2`, 11,811,600 bytes, SHA-256 **`23a71e0e6e0b659ace66deb850780f04923c33a4419132be248a29e346fd1336`**, built 15:18 CST, after `3fb372a` (15:15) |
| Full bundle | **`6aed209cf75d1d2b81dccb45159e55ff985319bf41e18c4f9bd3a096ea471d42`**, 42,720 entries. The audit's independent walker and `scripts/verify_rc5_bundle.py` agree. agy's ad-hoc digest `7c5bc1b1…` is a different, files-only algorithm and is not comparable. |
| Source ↔ archive | 63/63 code objects strictly identical (every `co_*` field) to `3fb372a`. 62/62 archived modules have source. 15/15 bundled data files, including all 8 heart icons (512 px `fc51c0ce…`), match Git. Same 5 deliberately unbundled modules as the final candidate. |

## 3. Findings, fixes and results on the exact rc9 executable

| Finding (audit severity) | agy commit | Fix | rc9 evidence | Result |
|---|---|---|---|---|
| **A-01** F10 split-brain (P1) | `4a65cfd` | New SQLite `dispatch_sealed_batches` row committed **after** every checkpoint seal. This is the sole activation point for restart dispatch. `write_durable` now distinguishes post-rename failure (`PostReplaceSyncError`). | Binary `allsealed-emfile` (real `EMFILE`, identical fault trace to the audit) and `allsealed-readfail`: caller *indeterminate*, restart holds, **0 POSTs ×3 launches**, visible, cancellable, `terminal_cancelled`, grants retired. Healthy 2-job batch: accepted, exactly one POST each, nothing on relaunch. | **Closed** |
| A-06 damaged history uncancellable (P2) | `4a65cfd` | `persistence_failed` added to recovery-hold categories; damaged file preserved. | Binary `corrupt-history`: visible on launch 2, **cancel True**, `terminal_cancelled`. | **Closed** |
| A-02 F14 identity dead code / false warm (P2) | `b831924`, `3fb372a` | Identity from the app's ownership record (`owned:pid:start_ticks:boot_id`, endpoint-pinned) **required** for warm. Torch telemetry fails closed when missing or inconsistent. Residency band 85–125 % of the post-render footprint. A foreign prompt in ComfyUI `/history` refuses warm. | Binary at 2,000 MiB: foreign residency, impossible telemetry and reserved-only telemetry are all `cold_load` → refused (audit: falsely warm). **Physical R1:** owned renderer `verified_warm_reuse` at a real **2,582 MiB** after a `cold_load` at 6,221 MiB. | **Closed** |
| A-03 retention vs cold-admission conflict (P2) | `b831924` | Cold admission reclaims unverifiable retained weights (authorized `/free`) before the headroom check. | **Physical R2b:** new session with R1's 9B still resident → `cold-load-reclaim` event → `cold_load` at 6,553 MiB → completed (audit: refused at 2,306 MiB). | **Closed** |
| A-15 queue Ollama URL ignored config (P3) | `b831924` | Queue handoff resolves the configured `vision_classifier_url`. | **Physical:** the proxy on the configured URL (port 18190) received both of the queue's handoff calls (audit: bypassed). | **Closed** |
| A-05 narration remux truncated output (P2) | `d543ce5` | Shorter audio is padded instead of `-shortest`; the post-remux output is validated against the frozen contract. | Binary `wan-voice`: `outputs[0]` narration file **81 frames** (audit: 14). | **Closed** |
| A-08 planner subject loss / removal reassertion (P2) | `fdbea98` | Subjects kept across camera clauses; removed descriptors stripped; negations normalised. | Archive: "A red vase and a blue lamp stand on a wooden table." preserved; removal continuation "A man stands by a door."; "Don't include any people or hands" → prohibitions `people, hands`; `WAN_NEGATIVE … people, hands`. Shot 1 verbatim; no injection; manual shots kept; hostile model replies → deterministic. | **Closed** |
| A-16 Guided inspection used 4B (P2) | `064c9fe` | The desktop path passes the configured `vision_classifier_model`. Lightweight threshold 6,200 → 5,600 MiB. Any substitution is disclosed in `limitations`. | **Physical R4:** Guided job inspected by **`qwen3-vl:8b-instruct`** (audit: 4B), *Review recommended*, VLM VRAM released in 51.9 ms. | **Closed** |
| A-04 lossy canonical graph JSON (P2) | `064c9fe` | Strict canonical JSON; 64-hex digests and resolved == submitted required in revalidation. | Binary `linkint` (`['2',0]→[2,0]`) and `floatnoise` (`3.5→3.5000004`) → `recovery_required` (audit: verified). Archive: non-hex tokens and resolved≠finality → *Not inspected* on History/Studio/viewer; healthy control verified. | **Closed** |
| A-07 missing reference not bound (P2) | `064c9fe` | A missing reference asset makes a candidate ineligible. | Archive, coordinator and desktop paths: `ref-missing-stale` and `ref-missing-match` → original retained (audit: revision selected). | **Closed** |
| A-09 owner registry polluted by tests (P2) | `064c9fe` | Test fixture now redirects `MANAGED_ASSETS_PATH`. | Owner file hash unchanged throughout (`6d996af6…`). Cleanup is **plan only** (§9). | **Closed for tests**; owner cleanup pending approval |
| A-13 raw ValidationError on invalid role (P3) | `064c9fe` | Returns `{ok:false}`. | Regression test in `tests/test_final_audit_remediation.py`. | **Closed** |
| A-10, A-11, A-12, A-14 (P3) | — | Not in the remediation brief. | rc9 unchanged: 8 fps / rotated / still-first / APNG still complete; `invalid_h3_dims` label; `specialist_vision` claim. | **Open (P3)** |

## 4. Six original RC8 P1 findings on rc9

- **F09.** Archive, coordinator and desktop caller: all 14 RC8 cases correct. Valid image and 81-frame video revisions are still selected. RC8's `wrong-kind` fixture is selected by design: the decoded bytes are contract-conformant.
- **F10.** Binary: every RC8 hold control has 0 POSTs, is visible and cancellable. The RC8 split case now returns *indeterminate* and restart holds, which is the new commit-point semantics (agy updated `tests/test_rc9_p1_closure.py` to assert this across two restarts). A-01 is closed and the healthy batch runs exactly once.
- **F13.** Binary: typed `batch_size 1→true`, missing echo and shifted seed are refused, and a faithful echo is verified. Archive: missing or contradictory graph proof shows *Not inspected* on all three surfaces.
- **F14.** Binary at 2,000 MiB: evicted, restarted and cold-low are refused. Physical warm reuse with owned identity works. R2c is in §7.
- **F16.** Binary: 8-of-81, 160×96, valid+partial and a tampered pre-join shot are refused. A full 81-frame clip completes, and a 2-shot join gives 161 frames.
- **F18.** Binary: empty payload, invalid structure, wrong or upper-case token, missing or unparseable checkpoint, interrupted cancellation, placeholder cancel/restart, `recovery_required` SQL, lost wire ack and post-ack crash all behave as at the audit: visible, 0 POSTs, cancellable, consistent terminal records, grants retired, `recovery_required` hold 1 for lost acks.

## 5. All exact-executable scenarios on rc9 (generated from receipts)

| Scenario | Receipt dir | Caller result | POSTs per launch | Visible hold before cancel | Cancel | Final SQLite (state, hold) / grants | Final History |
|---|---|---|---|---|---|---|---|
| `rc8-allsealed` | `run.qSF74VB9` | indeterminate:['allsealed-a', 'allsealed… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `allsealed-emfile` | `run.tGSKpCX1` | indeterminate:['allsealed-emfile-a', 'al… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `allsealed-readfail` | `run.aDqNWPuM` | indeterminate:['allsealed-readfail-a', '… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-revokefail` | `run.yBcCDeU4` | indeterminate:['revokefail-a', 'revokefa… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-partial` | `run.VArikzI0` | indeterminate:['partial-a', 'partial-b'] | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `step3-lostack` | `run.KlYgCSOu` | indeterminate:['step3-lostack-a', 'step3… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-sealcrash` | `run.2QQojG3Q` | crashed:44 | [0, 0, 0] | admission_indeterminate | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `step3-lostack-ro` | `run.ZpLimOKp` | indeterminate:['step3-lostack-ro-a', 'st… | [2, 2, 2] | none | False,False | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `allsealed-revokeok` | `run.RkikSr7o` | indeterminate:['allsealed-revokeok-a', '… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `allsealed3` | `run.xefSeCjG` | indeterminate:['allsealed3-a', 'allseale… | [0, 0, 0] | admission_indeterminate | True,True,True | terminal_cancelled,0; terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `midseal3` | `run.TRFSo8Ky` | indeterminate:['midseal3-a', 'midseal3-b… | [0, 0, 0] | admission_indeterminate | True,True,True | terminal_cancelled,0; terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-emptypayload` | `run.DBapctkd` | emptypayload-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-badstruct` | `run.ytkkZQ3s` | badstruct-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-wrongtoken` | `run.yq5xgKg9` | wrongtoken-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-cancelcrash` | `run.9J2yPf6e` | cancelcrash-a | [0, 0, 0] | none | False | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-missing` | `run.Nq8Gdxnh` | missing-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-badpayload` | `run.NDVffzLc` | badpayload-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-repair` | `run.Erpnx6DW` | repair-a | [0, 0, 0] | admission_indeterminate | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `healthy2` | `run.JOUiLtkw` | accepted 2 | [2, 2, 2] | none | False,False | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `rc8-cancelrace` | `run.s5VA5tES` | cancelrace-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-changedjob` | `run.B9HdUchE` | changedjob-a | [1, 1, 1] | none | False | terminal_completed,0 / 0 | done/complete |
| `placeholder-cancel` | `run.poC1jJ2U` | placeholder-cancel-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `corrupt-history` | `run.UOcUJ4Sl` | corrupt-history-a | [0, 0, 0] | persistence_failed | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `sqlrecovery` | `run.NAboUWYG` | sqlrecovery-a | [0, 0, 0] | admission_indeterminate | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `badtokenfmt` | `run.nDhStU3H` | badtokenfmt-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `wireloss` | `run.GL0Xgh2q` | accepted 1 | [1, 1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `ack-loss` | `run.iOThU6JU` | accepted 1 | [1, 1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `photo-ok` | `run.6WVCj3dD` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `typedgraph` | `run.4dImbFKZ` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `missinggraph` | `run.5b1lmRzf` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `linkint` | `run.ctErmrlz` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `floatnoise` | `run.8liyj25n` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `seedshift` | `run.py72Ilp8` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `cold-low` | `run.LQmFdEIe` | accepted 1 | [0] | - | - | terminal_failed,0 / 0 | error/failed |
| `warm-retained` | `run.e1jlpOSc` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-evicted` | `run.CrmQqpU4` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-restarted` | `run.hqaQiVQv` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-foreign` | `run.UBXMBcLL` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-inconsistent` | `run.9Dfx5fjP` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-totalonly` | `run.c0esg4e2` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `wan-full81` | `run.aPydT7hg` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-only8` | `run.cVI6aMUz` | accepted 1 | [1] | - | - | terminal_failed,0 / 0 | error/failed |
| `wan-tiny` | `run.2VsWwZ6c` | accepted 1 | [1] | - | - | terminal_failed,0 / 0 | error/failed |
| `wan-fps8` | `run.LTi9IoF2` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-rotated` | `run.UITxOmsn` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-two` | `run.HoxLXoQe` | accepted 1 | [1] | - | - | terminal_failed,0 / 0 | error/failed |
| `wan-plus-image` | `run.LqBf8YYJ` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `still-apng` | `run.4FHMrJL7` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-voice` | `run.ksg6elea` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `scene-ok` | `run.i2VAfPtD` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `scene-swap` | `run.fBC0WlyR` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `terminal` | `run.rEHMviud` | accepted 1 | [1, 1] | - | - | terminal_completed,0 / 0 | done/complete |

## 6. Archive, source and packaged checks

| Layer | rc9 result |
|---|---|
| Source suite at `3fb372a` | **583 passed, 0 failed, 0 skipped**: 571 audit-era tests plus 12 new regressions in `tests/test_final_audit_remediation.py`. Run in an isolated HOME on an idle GPU. A concurrent run while a physical render held the GPU produced 11 failures, all "Insufficient free GPU working memory … 150–176 MiB free". Some tests read the host's real GPU telemetry, which is a pre-existing non-hermetic test dependency (P3). |
| Changed pre-existing tests | `test_rc9_p1_closure.py` (F10 now asserts indeterminate + restart hold), `test_rc8_p1_remediation.py` (warm positive control supplies identity), `test_sprint10_acceptance.py` (redirects `MANAGED_ASSETS_PATH`). None weakened. |
| Correction (archive) | 26 cases × coordinator and 23 × desktop caller. Only `valid`, `valid-with-ref`, `video-81-valid` and the by-design `wrong-kind` select a revision. |
| Provenance presentation (archive) | 16 cases × History / Studio / shipped viewer. Only the healthy control, the whitespace-only variant and the params-supplied matching digest show *Requirements verified*. |
| Planner and routing (archive) | §3 A-08. A supplied starter → Wan A14B directly. Prompt-only → Klein 9B still + continuation. |
| VLM uncertainty (archive) | Timeout at 90.2 s → `uncertain`. Malformed → `uncertain`. Scripted false pass is not *verified*. |
| Architecture (archive) | `ReferenceLatent` 0/2/4/6/8 for 0–4 refs. FLF2V upgrade and incompatible-graph refusal. Masked-edit node set. Photo models `['9b']`. Video `a14b`, `5b`. Script models exclude 4B. GPU env overrides honoured. Character Profiles flag a changed reference `changed — relink`. |
| Packaged UI self-test | `AVATAR_V2_UITEST=1` on the exact rc9 executable (`/proc` exe `/rc/AvatarV2`), disposable home. 4/4 views, 7/7 recipes, 42 entries, `js_errors: []`. `supplied_starter_hides_flux`, `automatic_starter_shows_flux`, `photo_hides_wan`, `subject_refs_roles`, `character_profiles_ok`, `make_expansion` and `forge_manual_kept` are all true. Only `script_sandbox_available` is false, because nested namespaces are unavailable, as at the audit. `index.html` is unchanged since `c33b481`. |

## 7. Physical evidence (rc9 executable as the queue worker)

The setup matches the audit:

- One GPU namespace, with real `nvidia-smi` and read-only weights.
- A private, app-owned ComfyUI 0.46 started by the frozen code (`owned_private`) and a private Ollama.
- Receipts are in `runs/gpu.2gfTJvz5/home/phys.json` and `runs/gpu.rgNCoeSU/home/phys.json`.

| Run · job | Admission (free / required MiB) | Seconds | Result |
|---|---|---:|---|
| R1 · `2037990bbb` Klein 9B | `cold_load` 6,221 / 5,632 | 232 | done; 1024×1024 PNG |
| R1 · `e1cbd64749` same model, same worker | **`verified_warm_reuse` 2,582 / 1,280** (owned identity) | 226 | done |
| R2b · `59095ca0f4` new session, R1's model still resident | `cold-load-reclaim`, then `cold_load` 6,553 / 5,632 | 236.3 | done (A-03) |
| R2b · `98290ad41e` | — | — | **Not classified.** The proxy held B's Ollama handoff for the 2.55 s eviction. That exceeded the executable's 1.5 s timeout, and B failed closed (`Cannot verify local Ollama VRAM release`). The eviction itself was real: torch 4,277 → 8 MiB. Harness artifact. |
| R4 · `5e5eda443b` Klein 9B Guided + VLM | `cold_load` 6,453 / 5,632 | 332.1 | done; inspector **`qwen3-vl:8b-instruct`**, *Review recommended*, VLM released in 51.9 ms (A-16) |
| R2c · `b57443e610` Klein 9B, clean start | `cold_load` 6,519 / 5,632 | 230.6 | done |
| R2c · *real eviction* | ComfyUI completion detected → `POST /free {unload_models}` → torch 4,126 → 227 MiB in 1.9 s | — | Real eviction on the owned renderer |
| R2c · `c48731c8ca` same model, same worker, after the eviction | **`cold_load`** 6,413 / 5,632, with a `cold-load-reclaim` event | 234.6 | done. **Never classified warm** after a real eviction. The eviction overlapped the start of this job's admission (job started 0.63 s before the unload completed). |

Hardware peaks (independent 2 s sampler): R1 peaked at 7,632 MiB VRAM with as little as 149 MiB free, 80 °C, and no less than 29.1 GB of RAM available. No out-of-memory errors occurred.

## 8. Preservation

| Asset | Audit baseline | After rc9 recheck |
|---|---|---|
| `/home/jd/.avatar_v2/desktop.json` | `5dd11ff5d7dffc72…` | `5dd11ff5d7dffc72…` ✅ unchanged |
| `/home/jd/.avatar_v2/managed_assets.json` | `6d996af61b735a7f…` | `6d996af61b735a7f…` ✅ unchanged |
| `/home/jd/.local/share/applications/avatar-v2.desktop` | `c12a013fa99a377a…` | `c12a013fa99a377a…` ✅ unchanged |
| `/home/jd/Desktop/avatar-v2.desktop` | `c12a013fa99a377a…` | `c12a013fa99a377a…` ✅ unchanged |
| `/home/jd/.local/share/applications/avatar-v2-ffplay.desktop` | `76e415df9d5aed74…` | `76e415df9d5aed74…` ✅ unchanged |
| `/home/jd/avatar_project/dist/AvatarV2/AvatarV2` | `8e71ad4d409f38c6…` | `8e71ad4d409f38c6…` ✅ unchanged |
| `/home/jd/avatar_rc8/dist/AvatarV2.rc8/AvatarV2` | `dadf517661ebd846…` | `dadf517661ebd846…` ✅ unchanged |
| `/home/jd/avatar_rc5/dist/AvatarV2.rc5/AvatarV2` | `d9f22e7e171f3fb9…` | `d9f22e7e171f3fb9…` ✅ unchanged |
| `/home/jd/avatar_rc6/dist/AvatarV2.rc6/AvatarV2` | `ce3fe4e40d7e1ba4…` | `ce3fe4e40d7e1ba4…` ✅ unchanged |
| `/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2` | `99b1f6d0212b37ad…` | `99b1f6d0212b37ad…` ✅ unchanged |
| `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2` | `14d8d24613e2953a…` | `14d8d24613e2953a…` ✅ unchanged |
| `/home/jd/avatar_project/scripts/launch_avatar_v2.sh` | `d2a5077d3b24b9b7…` | `d2a5077d3b24b9b7…` ✅ unchanged |
| `/home/jd/avatar_project/dist/AvatarV2` full tree | `c2d2da88e9324ea5…` (42705) | `c2d2da88e9324ea5…` (42705) ✅ unchanged |
| `/home/jd/avatar_rc8/dist/AvatarV2.rc8` full tree | `ac60e8ba4d8e299d…` (42720) | `ac60e8ba4d8e299d…` (42720) ✅ unchanged |
| `/home/jd/avatar_final_rc/dist/AvatarV2.final` full tree | `48fc836bbc8462ac…` (42720) | `48fc836bbc8462ac…` (42720) ✅ unchanged |

- **Legacy rollback archive:** `SHA256SUMS.txt` 22/22 OK.
- **Owner home:** registry mtime still 12:05:58, the last pre-audit test write.
- **Worktrees:** the candidate worktree is clean at `c33b481`; the primary checkout is unchanged (`rc4-astra-remediation`, pre-existing untracked files only).
- **rc9:** the executable re-hashed `23a71e0e…` after all runs.
- **Physical isolation:** the runs bound only read-only weights and private engine directories.

## 9. Phase 6 items

1. **R2b clean physical eviction recheck.**
   - R2b established the A-03 reclaim, the A-15 configured URL, and a real eviction (4,277 → 8 MiB).
   - B's classification was masked by the harness timing.
   - R2c retried with the eviction triggered on ComfyUI's own completion record, with no delay on the Ollama path. Outcome: the same-model second job was classified **`cold_load`** (with `cold-load-reclaim`) after a real eviction (4,126 → 227 MiB), and completed. R1 shows that warm reuse is granted when the model is genuinely retained, so the cold decision is attributable to the eviction. The eviction overlapped the start of B's admission by about 0.6 s; a fully serialized eviction-then-admission ordering was not separately produced.
2. **A-16 trace.** Root cause: `_run_visual_inspection` passed only `item.runtime["visual_inspection_model"]`, never the configured `vision_classifier_model`. The planner then preferred a lightweight model below 6,200 MiB free, and the audit run had about 6.1 GB free with Chrome open. Fixed and verified physically (R4 used the 8B). The owner's configured default is unchanged.
3. **A-09 registry provenance and cleanup plan.**
   - All 52 records in `~/.avatar_v2/managed_assets.json` are keyed by `/tmp/pytest-of-jd/…` test paths written by `tests/test_sprint10_acceptance.py` runs without HOME isolation, from 2026-11-27 18:54 UTC (the file's creation) to 2026-11-30 18:05:58 UTC. None is a genuine owner asset.
   - Nothing was deleted, rewritten or detached.
   - The owner-approval plan is in [`a09_owner_registry_cleanup_plan.sh`](a09_owner_registry_cleanup_plan.sh). It refuses to run if the file changed (hash pin), keeps a byte-for-byte backup, removes only `/tmp/pytest-of-` keys, and asserts exactly 52.
4. **R5 positive-control note.** At the audit, R5 ran: the 8B passed both present shapes and failed the absent one. Its overall *Correction recommended* label driver was not captured, and that limitation is preserved.

## 10. Residuals disclosed for the independent recheck

| ID | Severity (proposed) | Exact reproduction | Assessment |
|---|---|---|---|
| R-1 | **P2 (theoretical)** | `af.py step3-lostack-ro` (`runs/run.ZpLimOKp`) | Four simultaneous faults: (1) the Step-3 `dispatch_sealed_batches` commit becomes durable and the call then reports failure; (2) the read-back is unavailable; (3) an independent writer blocks revocation; (4) `items/` is unwritable, so hold markers cannot be written. Result: caller *indeterminate*, **restart executes both jobs (2 POSTs)**. With `items/` writable (`step3-lostack`), the batch is held (0 POSTs). SQLite only reports failure after its commit point on a directory-fsync I/O error; a failed directory open (e.g. `EMFILE`) is ignored. So no single-cause descriptor-exhaustion path reaches this, and the audit's A-01 path is closed. No protocol can make a final commit with a lost acknowledgement *and* no readback both consistent and definite. Recommended mitigation: bounded readback retry before reporting, and indeterminate wording that does not promise non-execution. The independent rechecker must decide acceptance against RC8's strict "indeterminate ⇒ zero submissions" rule. |
| R-2 | P3 | Source suite run concurrently with a physical render | Some tests read the host's real GPU telemetry. |
| R-3 | P3 | Audit A-10/A-11/A-12/A-14 | Unchanged; not in the remediation brief. |

## 11. What remains

1. **Independent recheck of rc9** (not this report), with R-1 as an explicit decision item.
2. Owner decisions:
   - approve or decline the A-09 registry cleanup plan;
   - the carried-over P2 owner decisions from the audit §10 (F19 pin reconciliation, F17 temp path, F21 packaged A1111, reference-import retry, narration policy, foreign ComfyUI clients).
3. No merge, promotion, production replacement or deployment was performed. Production remains `dist/AvatarV2` (`8e71ad4d…`), and the rollback path is unchanged.

---

**READY_FOR_INDEPENDENT_RECHECK**
