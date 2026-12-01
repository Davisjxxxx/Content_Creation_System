# Avatar V2 — RC9 Independent Final Recheck

**RELEASE BLOCKED** · 1 December 2026 · Linux desktop · RTX 4070 Laptop GPU (8,188 MiB)

rc9 fixes most of what the final audit found, and its six former P1 boundaries hold in the cases it was built for. One release blocker remains, in F10. When the final dispatch seal commits but its acknowledgement is lost, and the follow-up writes then fail, the caller is told the outcome is unknown, yet the next launch runs the batch.

That takes **two** operating-system faults on the exact executable, with no queue code stubbed:

- a directory fsync error that SQLite reports after the transaction is already committed;
- descriptor exhaustion beginning at that moment.

This is not an unavoidable limit of the storage layer. Restart dispatch is authorized by the same record whose acknowledgement can be lost. A 27-line activation fence removes the failure without weakening any other guarantee.

## 0. Independence and scope

- **Who did this.** The recheck was performed by the same Claude Code session that wrote the final independent audit and then closed out agy's remediation, including writing `AVATAR_V2_FINAL_AUDIT_REMEDIATION.md`. It is therefore **not organizationally independent**.
- **How the risk was handled.**
  - No conclusion from the remediation report was reused.
  - Every claim was re-derived from the `3fb372a` source and the exact executable.
  - The recheck started by re-testing the remediation report's own residual R-1, and overturns it. That report called R-1 a "fundamental lost-ack-plus-no-readback limit" and P2. That was wrong: R-1 is a removable protocol defect and a P1.
  - A separate reviewer should still confirm §3 before the fix is accepted.
- **Concurrent activity.** During this recheck, the implementation agent (agy, conversation `c13b9c9f`) resumed at about 07:52 CST. It ran its own rc9 GPU scripts between 07:53 and 08:04 in temporary homes, writing render outputs into the owner's ComfyUI `output/` folder. This recheck did not use agy's receipts as evidence. Physical runs started only after checking that no foreign GPU job was present. During each run, GPU memory was sampled every 2 seconds; the peak shows whether another render job overlapped (§6.1). agy made no commits or pushes during the recheck (§9).
- **Constraints kept.**
  - No application code was modified, rebuilt, merged, promoted or deployed.
  - No paid cloud service was called.
  - The managed-assets cleanup script was not run.
  - The proposed correction was tested only in a throw-away scratch copy (§3.5).

## 1. Verdict

**RELEASE BLOCKED.** F10 (unauthorized execution after an indeterminate result) remains open as a **P1**.

The smallest correction is in §3.5, and a failing acceptance test is committed with this report (§3.6). No broad sprint is needed: the fix is one table, one write after acceptance, and one restart check.

Everything else in this recheck is either a pass or a bounded owner decision (§5, §8).

## 2. Candidate identity (independently recomputed)

| Item | Value |
|---|---|
| Repository / branch | `Davisjxxxx/Content_Creation_System` · `fix/final-audit-remediation-20261130` |
| Handoff commit | `9766a2d658128ae8a30afa5039c761112f680d13` (docs only on top of the build source; no `avatar_v2/` change) |
| Build source | `3fb372ac24f251903cd3d3581be0bce817177667` |
| Executable | `/home/jd/avatar_rc9_candidate/dist/AvatarV2.rc9/AvatarV2`, 11,811,600 bytes, SHA-256 **`23a71e0e6e0b659ace66deb850780f04923c33a4419132be248a29e346fd1336`**. It was re-hashed before every exact-binary run and was unchanged throughout. |
| Full bundle | **`6aed209cf75d1d2b81dccb45159e55ff985319bf41e18c4f9bd3a096ea471d42`**, 42,720 entries |
| Archive ↔ source | 63 code objects in 62 modules are strictly identical, on every `co_*` field, to `3fb372a` (0 mismatches). 62/62 archived modules have source. The same five modules are deliberately not bundled: `a1111_adapter`, `adherence_benchmark`, `cli`, `sdk`, `specialist_vision`. |
| Data files | 15/15 bundled data files match Git (0 mismatches), including the original heart icons (512 px `fc51c0ce…`). |

## 3. Priority 1 — R-1, the remaining F10 dispatch ambiguity

### 3.1 How rc9 decides what runs after a restart

`add_many` (`render_queue.py:491`) admits a batch in three dispatch steps after the admission commit:

1. **Step 1:** SQLite `dispatch_authorizations`, plus `admission_records.state='dispatch_authorized'`.
2. **Step 2:** each item checkpoint is rewritten with `dispatch_authorized=True` (`write_durable`).
3. **Step 3:** one SQLite row in `dispatch_sealed_batches` (`render_queue.py:873-882`).

The docstring calls Step 3 "the SOLE activation point that makes the batch executable on restart". At restart, `_restore` (`render_queue.py:1545`) dispatches a queued item when all of these hold:

- its checkpoint says `dispatch_authorized=True`;
- `_dispatch_authorized_members` (`:898`) finds the seal row with the right member count, the grant, and a non-held record;
- no hold marker is set.

The schema sets `PRAGMA synchronous=EXTRA` (`:566`) and keeps SQLite's default rollback journal. In that mode SQLite commits by unlinking the journal and then fsyncs the directory. If that fsync fails, `commit()` raises `SQLITE_IOERR_DIR_FSYNC` even though the transaction is committed. The same SQLite version the bundle ships (3.46.1) shows this outside the app: `docs/audit/rc9_recheck/selftest.out` records the raised error, and the row is present after reopening. **A lost acknowledgement on the Step-3 commit therefore needs only one real fault.**

### 3.2 The seven points, as observed on the exact executable (`r1-2fault`)

| # | Point | rc9 code | Observed (receipts `run.uKQJTfe1` and, with the same result, `run.z22mPJqU`; trace in order) |
|---|---|---|---|
| 1 | Seal commit point | `render_queue.py:873-882`. The single row is the only difference between "executable" and "held" at restart. | The row `[token, 2]` is present after the call. In the control `r1-emfile-preseal` the durable state is identical except that this row is absent, and nothing runs. |
| 2 | Successful durable commit, then an exception | `:883`. `batch_sealed_committed` stays `False`. | `commit_raised OperationalError: disk I/O error (SQLITE_IOERR_DIR_FSYNC)`, produced by SQLite itself after the journal unlink |
| 3 | Failed commit readback | `:884-889`. `_is_batch_sealed` opens a new read-only connection; errors are swallowed. | `batch_seal_readback_error: unable to open database file` (kernel EMFILE) |
| 4 | Failed authorization revocation | `_set_recovery_hold(..., revoke_auth=True)` at `:891` and again at `:550` | Both return `False`: neither the grant nor the seal is withdrawn. |
| 5 | Failed checkpoint / hold-marker persistence | `_show_indeterminate_admission` (`:948`) swallows the `write_durable` errors. `_persist` (`:1124`) never rewrites items whose status is `error`, and nothing retries. | Both hold markers and `queue_state.json` fail with errno 24. The checkpoints stay `queued`, `dispatch_authorized=True`. |
| 6 | Caller-visible state and UI message | `AdmissionIndeterminate.public()`. `queue.list()` shows `error / recovery_required / admission_indeterminate`. | Caller: *"Admission outcome unknown for … Reconcile these job IDs before retrying."* The items appear as holds through the bridge API only. In the shipped Studio they are in neither `jobs` nor `results` (`studio_after_admit` = `{'jobs': [], 'results': []}`), and the shipped UI has no cancel or reconcile control for them (§5, N-1). |
| 7 | Restart-dispatch authorization | `_restore` → `authorized = …` (`:1545`) | First launch of `/rc/AvatarV2`: **2 `/prompt` POSTs**, both jobs `done`. SQLite ends `terminal_completed`. Cancel after the launch returns `False`, because the work has already run. |

### 3.3 Reproductions on the exact executable

Each scenario admits two jobs from the archive-loaded rc9 bytecode. The unmodified `/rc/AvatarV2` is then launched three times against a loopback renderer that counts `/prompt` POSTs. "R" marks a real fault; "inj" marks a method-level injection.

| Scenario | Faults | Receipt | Caller | `/prompt` POSTs per launch (cumulative) | Restart outcome |
|---|---|---|---|---|---|
| `r1-eio-only` | R: Step-3 commit durable, then SQLITE_IOERR_DIR_FSYNC (lost acknowledgement) | `run.E905kxSx` | accepted 2 | [2, 2, 2] | ran once each (consistent with the caller); final SQLite terminal_completed |
| `r1-emfile-preseal` | R: descriptor exhaustion after Step 2, before the Step-3 connect (seal never committed) | `run.kaRnS6Yh` | indeterminate | [0, 0, 0] | held, 0 runs; final SQLite terminal_cancelled |
| `step3-lostack` | inj: lost ack + readback raises; R: independent SQLite writer lock | `run.QJg5sSNt` | indeterminate | [0, 0, 0] | held, 0 runs; final SQLite terminal_cancelled |
| `step3-lostack-ro` | the remediation report's four faults: inj lost ack + readback raises; R writer lock + read-only `items/` | `run.YoTPvGVD` | indeterminate | [2, 2, 2] | **ran both jobs**; final SQLite terminal_completed |
| `r1-2fault` | R: lost acknowledgement (SQLITE_IOERR_DIR_FSYNC), plus descriptor exhaustion from that instant | `run.uKQJTfe1`, `run.z22mPJqU` | indeterminate | [2, 2, 2] | **ran both jobs**; final SQLite terminal_completed |
| `r1-2fault-cancel` | same two real faults, then an in-session cancel by ID through the bridge API | `run.g4ofKJYR` | indeterminate | [0, 0, 0] | held, 0 runs; final SQLite terminal_cancelled |

What the table shows:

- **One fault is handled.** A lost acknowledgement alone is rescued by the readback (`r1-eio-only`), and descriptor exhaustion before the seal holds (`r1-emfile-preseal`).
- **The documented four-fault case** (`step3-lostack-ro`) reproduces, but it is not the minimum.
- **Two real faults are enough.** A lost acknowledgement plus descriptor exhaustion at that instant splits the caller's truth from the restart's truth (`r1-2fault`, 2 of 2 runs).
- **Cancel is the only defence.** An in-session cancel through the bridge API prevents the run (`r1-2fault-cancel`, 0 POSTs), but the shipped UI never shows these items, so the owner cannot issue that cancel.
- **Faults only need to overlap briefly.** They must coincide only for the milliseconds of error handling. After that, nothing repairs the durable state, so the batch runs at any later launch, however long afterwards.

### 3.4 Unavoidable, or a removable protocol defect?

The lost acknowledgement itself cannot be removed. Any commit can report failure after it became durable. Taking each option the brief names in turn:

| Approach | Guarantees "indeterminate ⇒ never auto-dispatched"? | Why |
|---|---|---|
| More fallbacks (readback, revocation, hold markers): **rc9 today** | **No** | Each fallback is another write or read that the same fault can defeat. The four-fault and two-fault reproductions defeat all three. |
| Single authoritative transaction (fold Steps 1–3 into one commit) | **No** | It removes partial states, but that one commit's acknowledgement can still be lost. If the read and writes that follow fail, it remains the restart authority. |
| Revised acknowledgement semantics (say "may run after restart") | Only by **weakening** the invariant | This is the alternative product contract described below. It is honest, but it allows unrequested and duplicate execution, including paid Runway work (`desktop.py:3150` uses the same `add_many`). |
| Never auto-dispatch after any restart | Yes | A broad contract change: every crash or restart needs owner action for all pending work. |
| **Durable activation fence** | **Yes** | Restart dispatch also requires an activation row, written only *after* the caller result is fixed as accepted. No indeterminate or rejected path ever attempts that write, so no combination of storage faults can create it. |

**Decision.** R-1 is a removable protocol defect: the record whose commit can be ambiguous is also the restart authority. It is not an inherent storage limit.

The fence keeps every documented guarantee:

- **F10:** indeterminate work never runs on its own.
- **F09 / F18:** nothing is lost or silently dropped.
- **Cost:** if the post-acceptance activation write fails, or the app dies in the milliseconds between acceptance and that write, that *accepted* batch is held at the next launch instead of resuming automatically. It never runs without the owner, and it stays in the queue, cancellable.

Because of N-1, the fence should ship with a minimal hold list in the UI (§5). Otherwise such a held batch would be invisible in the product.

**Alternative contract (only if the owner declines the fence).** "If the app cannot record a hold, a batch reported as *outcome unknown* may still run at the next launch." The caller message and UI would have to say so and offer cancel. Consequences:

- unrequested execution of work the owner believed failed;
- duplicate runs after the natural retry;
- possibly Runway credit spend.

This recheck does not recommend it, and it must not be adopted without the owner's explicit authorization.

### 3.5 Smallest concrete correction (proposed, not applied to the candidate)

The patch is `docs/audit/rc9_recheck/r1_activation_fence.diff`: 27 added lines in `avatar_v2/render_queue.py`, no other file.

1. `_ensure_admission_schema`: `CREATE TABLE IF NOT EXISTS dispatch_activations (token TEXT PRIMARY KEY, activated_at REAL NOT NULL DEFAULT 0)`.
2. `add_many`: immediately after `_authorize_dispatch` returns (the caller result is now *accepted*), call `self._activate_batch(token)`. This is a best-effort `INSERT OR IGNORE`. No branch that raises `AdmissionIndeterminate` or `AdmissionRejected` reaches it.
3. `_dispatch_authorized_members(require_batch_sealed=True)`: when the seal table exists, also require the activation row. `_restore` is unchanged: a sealed but unactivated batch takes the existing, cancellable `admission_indeterminate` hold path.
4. `_set_recovery_hold(revoke_auth=True)`: also delete the activation row.

**Validation (scratch copy of `9766a2d` only).** With the diff applied:

- the acceptance test below passes;
- all 115 tests (the 3 acceptance tests plus 112 existing tests) pass across the existing queue and durability suites (RC1–RC9, final remediation, render-queue lifecycle).

The candidate branch and the rc9 bytes were not changed.

### 3.6 Failing acceptance test

`tests/test_rc9_recheck_r1_acceptance.py`, committed with this report. It runs against the `3fb372a` source.

- `test_rc9_r1_indeterminate_batch_is_never_dispatchable_after_restart` **fails on rc9**: `AssertionError: R-1: the caller was told indeterminate, yet restart restored ['r1-a', 'r1-b'] as dispatchable: {'r1-a': ('queued', 'queued', ''), 'r1-b': ('queued', 'queued', '')}`. It must pass after the fix.
- `test_rc9_r1_control_lost_ack_with_readable_seal_is_accepted_and_dispatchable` passes on rc9 and must keep passing.
- The exact-binary acceptance is `af.py r1-2fault` in the evidence directory, which must show `[0, 0, 0]`, plus `r1-eio-only`, which must still show `[2, 2, 2]`.

### 3.7 Severity: P1

- **Impact.** Work reported as *outcome unknown* runs at the next launch without any owner action. The shipped UI hides it in the meantime, and a retry duplicates it. The same admission path carries paid Runway batches (analysed from code, not executed).
- **Reproducibility.** Deterministic, 2 of 2 runs, with two real OS-level faults, on the exact executable.
- **Removable** with a bounded change (§3.5).
- **Consistency.** This is the same shape as RC8's F10 P1: the last authorizing write lands, its acknowledgement is lost, revocation and hold writes fail, and the first launch dispatches 2. RC8's acceptance criterion still applies verbatim: *"A failed attempt to revoke an already executable state cannot justify reporting that dispatch is on hold."*
- **Rarity.** On healthy hardware the two faults rarely coincide. Per the brief, that is not accepted as a reason to lower the severity.

## 4. Priority 2 — six-P1 regression on the exact executable

All runs used the exact executable (`/rc/AvatarV2`, re-hashed before every run) as the worker, against a loopback renderer that counts `/prompt` POSTs. Disposable homes were used throughout.

- **Archive-loaded checks:** the exact rc9 bytecode loaded from the bundle's PYZ.
- **Re-executed:** all 50 historical scenarios.
- **New this recheck:** `r1-2fault`, `r1-2fault-cancel`, `r1-eio-only`, `r1-emfile-preseal`, `extranode`, `dropnode`, `wan-voice-long`, the five adversarial multi-shot cases, and the Guided model-selection check.

### 4.1 Summary

| Former P1 | Risk | Result on rc9 | Positive control |
|---|---|---|---|
| **F10** dispatch durability | Unauthorized execution | **FAIL, R-1 (§3).** Every single-fault and every three-fault hold case keeps 0 POSTs, is cancellable, and ends `terminal_cancelled`, including the final audit's A-01 single-cause EMFILE case. A lost acknowledgement plus descriptor exhaustion runs both jobs. | `healthy2` and `r1-eio-only`: each job runs exactly once. `ack-loss` and `wireloss` (lost remote acknowledgement): 1 POST across 2 launches, then `recovery_required`, with no resubmission. |
| **F18** recovery visibility | Lost or invisible admitted work | **PASS at the queue / bridge level.** All 13 damaged-checkpoint cases stay at 0 POSTs, appear in `queue.list()`, cancel by ID, and reconcile to `terminal_cancelled` with grants retired. **At the shipped-UI level, the Studio showed 0 of 34 held IDs across all 22 held scenarios** (N-1, §5). | `rc8-changedjob` runs once, but with the edited content (N-2). |
| **F13** graph provenance | False *Requirements verified* | **PASS.** Type change, missing echo, link-head int, float noise, seed shift, and the new extra-node and dropped-node echoes are all refused (`recovery_required`, never verified). In the three shipped presentations, A-04's non-hex and resolved-hash-mismatch records now read *Not inspected*. | `photo-ok`: verified, 1024×1024. |
| **F09** correction eligibility | Ineligible correction promotion | **PASS.** 49 case runs across the coordinator and desktop paths. Selected: `valid`, `valid-with-ref`, `video-81-valid`, `wrong-kind`. 0 originals were lost. A real MP4 or APNG submitted for a still, wrong video dimensions, and 80-of-81 frames are refused. | `valid` and `valid-with-ref` are selected; the original bytes are kept. |
| **F14** warm-model admission | Incorrect warm admission | **PASS (safety).** With the stand-in renderer, every warm-candidate second job is classified `cold_load` and refused at 2,000/5,632 MiB: retained, evicted, restarted, foreign prompt, inconsistent telemetry, total-only telemetry. No false warm admission. | **Not exercised** (§6, §7). A warm positive control needs an app-owned renderer identity, and the physical run had too little VRAM. |
| **F16** frozen media contract | Incomplete video marked complete | **PASS.** 8-of-81 frames, 160×96, and an extra 8-frame output all fail. A post-validation clip swap is caught at the scene join. Narration preserves 81 frames with both a short (1 s) and a long (9 s) voiceover. | `wan-full81` and `scene-ok`: 81 frames, and a 161-frame join. |

### 4.2 F10 dispatch scenarios

| Scenario | Receipt | Caller result | `/prompt` POSTs (cumulative per launch) | Hold in `queue.list()` before cancel | Held IDs in Studio `jobs`/`results` | Cancel by ID | Final SQLite (state,hold) / grants | Final history |
|---|---|---|---|---|---|---|---|---|
| `rc8-allsealed` | `run.eiBAUZAM` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 2 | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `allsealed-emfile` | `run.s9y53Wck` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 2 | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `allsealed-readfail` | `run.o79CrW4z` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 2 | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `rc8-revokefail` | `run.lJp2EsG2` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 2 | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `rc8-partial` | `run.C4uJuJLs` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 2 | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `rc8-sealcrash` | `run.2u42bu6M` | crashed:44 | [0, 0, 0] | admission_indeterminate | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `allsealed-revokeok` | `run.PLUNG25v` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 2 | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `allsealed3` | `run.Luf4aVj0` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 3 | True,True,True | terminal_cancelled,0; terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `midseal3` | `run.xeCEAMSO` | indeterminate | [0, 0, 0] | admission_indeterminate | 0 of 3 | True,True,True | terminal_cancelled,0; terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled |
| `healthy2` | `run.vDFdJtZ6` | accepted 2 | [2, 2, 2] | none | n/a (none held) | False,False | terminal_completed,0; terminal_completed,0 / 0 | done |
| `ack-loss` | `run.duYBZsPH` | accepted 1 | [1, 1] | - | - | - | recovery_required,1 / 0 | error |
| `wireloss` | `run.0khmnSO4` | accepted 1 | [1, 1] | - | - | - | recovery_required,1 / 0 | error |
| `terminal` | `run.T9IY5Uqg` | accepted 1 | [1, 1] | - | - | - | terminal_completed,0 / 0 | done |

### 4.3 F18 recovery scenarios

| Scenario | Receipt | Caller result | `/prompt` POSTs (cumulative per launch) | Hold in `queue.list()` before cancel | Held IDs in Studio `jobs`/`results` | Cancel by ID | Final SQLite (state,hold) / grants | Final history |
|---|---|---|---|---|---|---|---|---|
| `rc8-emptypayload` | `run.kL72yipW` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `rc8-badstruct` | `run.jFZAJSlz` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `rc8-wrongtoken` | `run.8vFsMcxu` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `rc8-missing` | `run.KG7JWxQh` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `rc8-badpayload` | `run.RNThMJmh` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `rc8-repair` | `run.WathAV44` | accepted 1 | [0, 0, 0] | admission_indeterminate | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `rc8-changedjob` | `run.YTjgdNBH` | accepted 1 | [1, 1, 1] | none | n/a (none held) | False | terminal_completed,0 / 0 | done |
| `rc8-cancelcrash` | `run.ndrjnnxF` | accepted 1 | [0, 0, 0] | none | n/a (none held) | False | terminal_cancelled,0 / 0 | cancelled |
| `rc8-cancelrace` | `run.3iDyh0Kp` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `placeholder-cancel` | `run.0rcXrFo9` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `corrupt-history` | `run.XRLzY0b3` | accepted 1 | [0, 0, 0] | persistence_failed | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `sqlrecovery` | `run.y4cnzMuu` | accepted 1 | [0, 0, 0] | admission_indeterminate | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |
| `badtokenfmt` | `run.Go9RvEl3` | accepted 1 | [0, 0, 0] | checkpoint_corrupt | 0 of 1 | True | terminal_cancelled,0 / 0 | cancelled |

### 4.4 F13 / F14 / F16 scenarios

| Scenario | Receipt | Job: status/phase (error_category) | Graph echo verified | Admission (mode, free/required MiB) | Frozen contract (kind w×h frames) | Decoded output (w×h frames) | Echo mutation / note |
|---|---|---|---|---|---|---|---|
| `photo-ok` (a) | `run.MGvwfKgj` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `typedgraph` (a) | `run.niV1DENW` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - |  |
| `missinggraph` (a) | `run.7CDgUc6p` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - |  |
| `linkint` (a) | `run.pezHyo1M` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - | CLIPTextEncode.clip: ['2', 0] -> [2, 0] |
| `floatnoise` (a) | `run.uxgFBxm4` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - | CFGGuider.cfg: 3.5 -> 3.5000004 |
| `seedshift` (a) | `run.hRLlsiFl` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - | RandomNoise.noise_seed += 1 |
| `extranode` (a) | `run.QTKwsP2N` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - | extra node 1013 (copy of SaveImage) |
| `dropnode` (a) | `run.enz9OGub` | error/recovery_required (render_failed) | None | cold_load, 7680/5632 | image 1024×1024 1 | - | dropped node 1 (UnetLoaderGGUF) |
| `cold-low` (a) | `run.BtxHp3lq` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `warm-retained` (a) | `run.FNWcxxF3` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `warm-retained` (b) | `run.FNWcxxF3` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `warm-evicted` (a) | `run.RnFrGYzw` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `warm-evicted` (b) | `run.RnFrGYzw` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `warm-restarted` (a) | `run.hy8DFgHH` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `warm-restarted` (b) | `run.hy8DFgHH` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `warm-foreign` (a) | `run.GppUSGZM` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `warm-foreign` (b) | `run.GppUSGZM` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `warm-inconsistent` (a) | `run.3QC5ilF4` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `warm-inconsistent` (b) | `run.3QC5ilF4` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `warm-totalonly` (a) | `run.YhR8wLkN` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 1 |  |
| `warm-totalonly` (b) | `run.YhR8wLkN` | error/failed (render_failed) | None | cold_load, 2000/5632 refused | None None×None None | - |  |
| `wan-full81` (a) | `run.YLMhM56y` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81 |  |
| `wan-only8` (a) | `run.g0jl4yj0` | error/failed (render_failed) | True | cold_load, 7680/5632 | video 832×480 81 | 832×480 8 |  |
| `wan-tiny` (a) | `run.9bTtStjE` | error/failed (invalid_h3_dims) | True | cold_load, 7680/5632 | video 832×480 81 | 160×96 8 |  |
| `wan-fps8` (a) | `run.hWEjpKbf` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81 |  |
| `wan-rotated` (a) | `run.cB2ZM2mj` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81 |  |
| `wan-two` (a) | `run.hiXb1Nia` | error/failed (render_failed) | True | cold_load, 7680/5632 | video 832×480 81 | 832×480 81; 832×480 8 |  |
| `wan-plus-image` (a) | `run.lNR1h4eA` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81 |  |
| `still-apng` (a) | `run.iNb2t1ie` | done/complete (-) | True | cold_load, 7680/5632 | image 1024×1024 1 | 1024×1024 2 |  |
| `wan-voice` (a) | `run.tDDKViF8` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81; None×None 81 |  |
| `wan-voice-long` (a) | `run.ItJVZJUm` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81; None×None 81 |  |
| `scene-ok` (a) | `run.iOd4szIj` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81 |  |
| `scene-ok` (b) | `run.iOd4szIj` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 161; None×None 81 |  |
| `scene-swap` (a) | `run.9szlULWH` | done/complete (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 8 |  |
| `scene-swap` (b) | `run.9szlULWH` | error/failed (-) | True | cold_load, 7680/5632 | video 832×480 81 | None×None 81 |  |

Reading notes:

- **"Decoded output"** is the post-run `ffprobe -count_frames` value. For `scene-swap` it shows the 8-frame clip the harness substituted *after* shot A was validated. The join then refused it ("shot 1 violated frozen contract frame count (8 != 81)").
- **`wan-fps8`, `wan-rotated`, `wan-plus-image`, `still-apng`** completing is the unchanged P3 A-10.
- **The `invalid_h3_dims` label** on `wan-tiny` is the unchanged P3 A-11.

### 4.5 F13 presentation, VLM uncertainty, Guided model, multi-shot expansion (archive-loaded)

- **F13 across History, Studio and the shipped viewer JS:** every damaged or contradictory record reads *Not inspected* on all three surfaces. Only the healthy control, the matching-params control and a trailing-whitespace copy of the same 64-hex digest read *Requirements verified*. The last is the same digest after trimming and is not reachable from a genuine receipt; it is an observation, not a finding.
- **Qwen3-VL uncertainty:** a reply slower than the timeout, an instant all-passed claim, and malformed JSON each end in *Correction recommended*, never *Requirements verified*.
- **Guided inspection model:** `DesktopAPI._run_visual_inspection`, the queue's candidate-QA hook, takes the model from the shipped settings. The receipt shows which model the loopback Ollama received:
  - normal headroom: `qwen3-vl:8b-instruct` (`sequential_gpu_vlm`);
  - 2,000 MiB headroom: `qwen3-vl:8b-instruct` (`cpu_vlm`), with no silent downgrade to the 4B;
  - owner-configured 4B: `qwen3-vl:4b-instruct`, honoured.
- **"Fill in a full video":** 8 retained cases pass, and 5 new adversarial cases pass:
  - shot 1 is kept verbatim;
  - no terms are injected;
  - every user subject (two-subject, named-subject, camera-clause and two-people prompts) appears in every generated shot;
  - every user prohibition appears in every generated shot, including action bans ("must not run", "Do not show his face", "Never let her fall").
  The one gap is N-4: "must not run" is kept verbatim in the shot text but not extracted into the negative list.


## 5. Remaining P2/P3 findings

| ID | Severity | Finding | Evidence | Smallest fix / decision |
|---|---|---|---|---|
| **R-1** | **P1** | §3. An indeterminate admission executes at the next launch. | `r1-2fault` ×2, `step3-lostack-ro` | Activation fence (§3.5) |
| **N-1** | P2 (pre-existing) | **The shipped UI never shows recovery holds and cannot cancel them.** `studio_state()` lists only `queued` and `running` jobs (`desktop_studio.py:2761`), and History lists only terminal receipts. The only Cancel control is on queued Free-builder jobs (`ui/index.html:1295`, `:1380`). Every hold that RC8, the final audit and this recheck call "visible, cancellable" is visible and cancellable only through the bridge API. The owner sees a 15-second note at submission and nothing after a restart. The UI is unchanged since the final candidate, and production has no hold view either. | Studio showed 0 of 34 held IDs in 22 held scenarios, while `queue.list()` showed all of them. | List holds (`error` / `recovery_required` / `RECOVERY_HOLD_CATEGORIES`) in `studio_state()` with the existing `cancel_queue_item`. Required with the R-1 fence, which can create holds for accepted work. |
| **N-2** | P3 | Restart does not bind a queued checkpoint's `job` to the admitted snapshot in `admission_records.payload_json`. A structurally valid but edited checkpoint runs with the edited content. Reaching this needs write access to `~/.avatar_v2`. | `rc8-changedjob`: the history receipt contains the edited prompt ("yellow bench") and not the admitted one. | Compare on restore; hold on mismatch. |
| **N-3** | P3 / owner | The narration fix pads a *short* voiceover. A *longer* voiceover is silently cut to the clip length (9 s → 5.06 s audio), with no notice in the receipt. The frame contract is kept. | `wan-voice-long`: video 81 frames / 5.062 s, audio 5.062 s | Owner decision: trim silently, warn, or refuse. |
| **N-4** | P3 | "X must not &lt;verb&gt;" is not extracted as a prohibition, so it never reaches the Wan negative prompt. It survives verbatim in the shot text. "No …", "Don't …", "Do not …" and "Never …" are extracted. | `adv_two_subjects_action_ban`: prohibitions `['kissing']` | Widen the negation patterns. |
| A-05 | closed | The short narration no longer truncates the deliverable. | `wan-voice`: 81 frames, audio padded | — |
| A-09 | owner | `~/.avatar_v2/managed_assets.json` still holds the 52 test records (SHA-256 `6d996af6…`, unchanged). The cleanup script was **not** run. | §9 | Approve or decline `docs/audit/a09_owner_registry_cleanup_plan.sh`. |
| A-10, A-11, A-12 | P3 (unchanged) | fps and rotation missing from the contract, a still listed first, a 2-frame APNG accepted as a still; the `invalid_h3_dims` label for Wan; `specialist_vision` unbundled but advertised. | §4.4, archive listing | As in the final audit |
| A-14 | P3 (repeated) | The implementation agent's physical scripts this morning again ran the queue in-process through a private PYZ loader (`verify_rc9_physical_gpu.py`), not as the executable's own worker. Its receipts are not used here. | agy scratch directory | Note for handoffs |
| Carried | owner | F19 pin reconciliation, F17 script temp path, F21 packaged A1111, reference-import retry: not re-tested; unchanged from the final audit. | — | As before |


## 6. Priority 3 — physical GPU and workflow checks

### 6.1 Physical runs (the exact executable as the queue worker; receipts `runs/gpu.ErUMhAeM`)

Each run used a private, app-owned ComfyUI 0.46 (restarted before each run), private Ollama, real weights mounted read-only, and private ComfyUI input, output, temp and user directories. Nothing was written to the owner's ComfyUI folders.

| Run | Purpose | Jobs: admission (mode, free/required MiB) | Outcome |
|---|---|---|---|
| `S2_warm_control` | Positive warm control: 2 photos, same session, no eviction | cold_load 5298/5632; cold_load 5295/5632 | every job refused before dispatch: *Insufficient local GPU headroom for cold_load (flux2_9b)* |
| `S1_serialized_eviction` | Fully serialized eviction: `/free` on job A's completion; job B's first admission read held until the unload is confirmed (≤1.2 s) | cold_load 5263/5632; cold_load 5340/5632 | every job refused before dispatch: *Insufficient local GPU headroom for cold_load (flux2_9b)* |
| `S3_guided_default_vlm` | Guided 9B render + default VLM through the executable | cold_load 5340/5632 | every job refused before dispatch: *Insufficient local GPU headroom for cold_load (flux2_9b)* |

**What blocked the renders.**

- The desktop session holds about 1.4 GB of VRAM: Chrome's GPU process 1.0–1.2 GB, Blender 0.29 GB, plus small clients.
- With the private renderer idle, free memory measured 5,243–5,354 MiB. The cold Klein 9B floor is 5,632 MiB.
- The executable therefore refused every cold load before dispatch, with the measured numbers. The paging guard failed closed as designed, and no job was admitted on a false warm classification.
- Peak GPU use stayed at 2.4–2.6 GB during each run, so no foreign render job overlapped. The implementation agent's last GPU task ended at 08:04 CST.
- The implementation agent's own run at 07:56 shows the same limit: job A loaded at 5,690 MiB free, then later jobs were refused at 5,288–5,503 MiB.

**R2c and the overlap question.** The close-out's R2c fired `/free` when ComfyUI's `/history` showed job A finished, but the executable had already started job B's admission. B's telemetry was read about 0.6 s before the unload completed. R2c therefore shows a cold classification under a *mid-unload* reading. It does not show a decision taken after a *completed* eviction, where everything else (owned instance, model id, last prompt id) still looks warm and only torch residency differs. **A fully serialized case is still needed.**

S1 above was built to provide it. The proxy holds job B's first admission read (the Ollama `/api/ps` handoff, which precedes every warm/cold telemetry read) until the eviction is confirmed. It could not be exercised: job A never rendered, so there was nothing to evict, and the hold timed out (`eviction_confirmed_before_release: False`). The stand-in `warm-evicted` case is serialized by construction and classifies B `cold_load` (§4.4), but it is not physical evidence.

### 6.2 Workflow checks

| Check | Result | Basis |
|---|---|---|
| Physical warm→cold transition after a completed eviction | **Not verified** | VRAM headroom (above) |
| Configured Qwen3-VL 8B in Guided mode | **Verified on the exact bytecode.** The Guided hook requests `qwen3-vl:8b-instruct`, including under low headroom (CPU mode), and honours an owner-configured model. **Not verified physically** through the executable: the render was refused before inspection. | §4.5, `runs/run.MUNErm68` |
| Narrated video keeps its frame contract | **Verified on the exact executable** with a stand-in renderer: 81 frames, 832×480, 5.062 s for both short and long voiceovers. A physical Wan narration was not run. | `wan-voice`, `wan-voice-long` |
| Multi-shot expansion keeps subjects and prohibited actions | **Verified, archive-loaded**, 13 cases (N-4 aside) | §4.5 |
| Klein 9B and Wan A14B Q4 Lightning remain the approved defaults | **Verified on the exact bytecode:** `DEFAULT_PHOTO_MODEL='9b'` (offered ids: `9b` only); video `a14b` "Wan 2.2 A14B + Lightning", `Wan2.2-I2V-A14B-{High,Low}Noise-Q4_K_S.gguf`, listed first, with `5b` Turbo as an option; `vision_classifier_model='qwen3-vl:8b-instruct'` | `runs/run.a2CFFycb` |
| GPU memory manager controls (project rule) | **Verified:** `AVATAR_V2_GPU_AUTOCLEAN`, `…_THRESHOLD` and `…_CHECK_INTERVAL` default to on / 85% / 5 s and are honoured when overridden | `runs/run.5s3xbTPZ` |
| Original architecture | **Preserved:** multi-reference `ReferenceLatent` (0–8 nodes for 0–4 references), FLF2V (`WanFirstLastFrameToVideo`, incompatible workflow refused), masked edit, Character Profiles across processes with relink detection, H3 (`h3_access`, `h3_runtime`) and `specialist_registry` bundled | `runs/run.5s3xbTPZ`, PYZ listing |


## 7. Unverified boundaries

1. **Physical GPU.**
   - The warm→cold decision after a fully completed eviction, and the physical warm positive control, were not exercised: there was not enough free VRAM for a cold 9B load.
   - The Guided 8B inspection was not run physically through the executable.
   - No physical Wan A14B narrated render was run.
   - None of these affects the verdict. They can be completed in a 20-minute window with Chrome and Blender closed (§8).
2. **Paid Runway path.** That R-1 reaches Runway batches is established from code (`desktop.py:3105`, `:3150`). No paid call was made.
3. **UI.** Hold visibility (N-1) rests on the shipped `index.html` rendering code plus `studio_state()` output from the exact bytecode. No screenshot-level test was taken.
4. **Fault models.**
   - SQLite's directory-fsync error came from an `LD_PRELOAD` shim. SQLite itself produced `SQLITE_IOERR_DIR_FSYNC`; the shim also performed the real fsync, so the commit really was durable.
   - Descriptor exhaustion came from `RLIMIT_NOFILE`.
   - No failing disk was used.
5. **The proposed fence** was validated only in a scratch copy, against 115 tests. The full suite was not run on it and no binary was built. The candidate was not changed.
6. **Full source suite.** It was not re-run in this recheck: the GPU was in use, and some tests read real GPU telemetry. The acceptance file was run against `3fb372a`.
7. **Platform.** Linux only.
8. **Independence.** §0.


## 8. Required owner decisions

1. **R-1 correction.**
   - Recommended: approve the activation fence (§3.5). Its consequence: an *accepted* batch whose post-acceptance activation could not be recorded is held at the next launch instead of resuming on its own.
   - Alternatively, explicitly authorize the weaker contract in §3.4. This recheck does not recommend it.
2. **N-1.** Require a minimal hold list with Cancel in the shipped UI before release. Recommended, and needed for the fence to be usable.
3. **A-09.** Approve or decline the managed-assets cleanup (52 test records). It was not executed.
4. **N-3.** Decide how a narration longer than the clip should be handled.
5. **N-2.** Decide whether to bind restored checkpoints to the admitted payload (P3).
6. **Carried P2 decisions:** F19, F17, F21, reference-import retry.
7. **Physical completion.** Optionally allow a GPU window with Chrome and Blender closed to finish §6.1.


## 9. Rollback and preservation status

| Item | 2026-11-30 13:22 baseline | Now | Status |
|---|---|---|---|
| `/home/jd/.avatar_v2/desktop.json` | `5dd11ff5d7dffc72…` | `5dd11ff5d7dffc72…` | ✅ unchanged |
| `/home/jd/.avatar_v2/managed_assets.json` | `6d996af61b735a7f…` | `6d996af61b735a7f…` | ✅ unchanged |
| `/home/jd/.local/share/applications/avatar-v2.desktop` | `c12a013fa99a377a…` | `c12a013fa99a377a…` | ✅ unchanged |
| `/home/jd/Desktop/avatar-v2.desktop` | `c12a013fa99a377a…` | `c12a013fa99a377a…` | ✅ unchanged |
| `/home/jd/.local/share/applications/avatar-v2-ffplay.desktop` | `76e415df9d5aed74…` | `76e415df9d5aed74…` | ✅ unchanged |
| `/home/jd/avatar_project/dist/AvatarV2/AvatarV2` | `8e71ad4d409f38c6…` | `8e71ad4d409f38c6…` | ✅ unchanged |
| `/home/jd/avatar_rc8/dist/AvatarV2.rc8/AvatarV2` | `dadf517661ebd846…` | `dadf517661ebd846…` | ✅ unchanged |
| `/home/jd/avatar_rc5/dist/AvatarV2.rc5/AvatarV2` | `d9f22e7e171f3fb9…` | `d9f22e7e171f3fb9…` | ✅ unchanged |
| `/home/jd/avatar_rc6/dist/AvatarV2.rc6/AvatarV2` | `ce3fe4e40d7e1ba4…` | `ce3fe4e40d7e1ba4…` | ✅ unchanged |
| `/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2` | `99b1f6d0212b37ad…` | `99b1f6d0212b37ad…` | ✅ unchanged |
| `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2` | `14d8d24613e2953a…` | `14d8d24613e2953a…` | ✅ unchanged |
| `/home/jd/avatar_project/scripts/launch_avatar_v2.sh` | `d2a5077d3b24b9b7…` | `d2a5077d3b24b9b7…` | ✅ unchanged |
| `/home/jd/avatar_project/dist/AvatarV2` full tree | `c2d2da88e9324ea5…` (42705 entries) | `c2d2da88e9324ea5…` (42705 entries) | ✅ unchanged |
| `/home/jd/avatar_rc8/dist/AvatarV2.rc8` full tree | `ac60e8ba4d8e299d…` (42720 entries) | `ac60e8ba4d8e299d…` (42720 entries) | ✅ unchanged |
| `/home/jd/avatar_final_rc/dist/AvatarV2.final` full tree | `48fc836bbc8462ac…` (42720 entries) | `48fc836bbc8462ac…` (42720 entries) | ✅ unchanged |

- **Rollback archive:** the legacy production archive `avatar_v2_prod_legacy_20261128`'s `SHA256SUMS.txt` gives 22 OK, 0 not OK.
- **Owner files:** `desktop.json` was last modified 2026-11-24 12:15 and `managed_assets.json` 2026-11-30 12:05, both unchanged. The 52 test records are untouched, and the A-09 cleanup script was not executed.
- **Original heart icons (8 sizes):**
  - rc9 bundle 8/8, final bundle 8/8, RC8 bundle 8/8, `3fb372a` source 8/8;
  - installed theme icons 128/256/512 all match.
  - The 24 November production bundle predates the RC7 icon restoration and has no `assets/icons`. Its full-tree digest above is unchanged.
- **Worktrees:**
  - `avatar_final_rc`: clean at `c33b481`.
  - `avatar_final_remediation`: clean at `9766a2d`, the same as the remote.
  - The primary checkout is unchanged: `rc4-astra-remediation` at `5987859`, with the user's untracked `.serena/`, `=` and `lora_training/` left alone.
- **Production:** nothing was promoted. Production is still `dist/AvatarV2` (`8e71ad4d…`), and rollback needs no action.


## 10. Evidence and how to re-run

Evidence directory: `/home/jd/rc9-recheck.77zed0`

| What | Where |
|---|---|
| Identity | `identity-rc9-recheck.json`, `codecmp-rc9-recheck.json` |
| Lost-acknowledgement proof (SQLite 3.46.1, no app code) | `shim/dirsync_eio.c`, `shim/selftest.py`, `shim/selftest.out` (copies under `docs/audit/rc9_recheck/`) |
| Exact-binary harness | `af.py` (new scenarios `r1-*`, `extranode`, `dropnode`, `wan-voice-long`); `isolate`; `runbatch.sh` (re-hashes the executable before each run and preloads the shim only into the controller, never into `/rc/AvatarV2`) |
| Receipts | `runs/<scenario>.log` → `runs/run.*/home/observation.json`; summaries `runs/r1.summary`, `runs/regress.summary` |
| Archive-loaded checks | `defaults.py`, `f09.py`, `f13p.py`, `fillvideo.py`, `arch.py`, `vlmtimeout.py`, `guided8b.py` → `runs/drivers.summary`, `runs/guided8b.log` |
| Physical | `phys.py serial` → `runs/gpu.ErUMhAeM/home/phys.json` |
| Preservation | `preservation/check.sh` and its outputs; `preservation/heart-icons.json` |
| Tables | `table2.py` (every table in §3.3 and §4 is generated from receipts by `merge_recheck.py`) |

Re-run commands:

- R-1 on the exact executable: `runbatch.sh <name> r1-2fault r1-eio-only r1-emfile-preseal`
- Source acceptance: `PYTHONPATH=<worktree> python -m pytest -o addopts='' tests/test_rc9_recheck_r1_acceptance.py`


---

**RELEASE BLOCKED**
