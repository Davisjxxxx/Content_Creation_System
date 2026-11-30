# Avatar V2 — Final Independent Release Clearance

**RELEASE BLOCKED** · 30 November 2026 · Linux desktop · NVIDIA GeForce RTX 4070 Laptop GPU (8,188 MiB) · 62 GiB RAM

The frozen candidate is exactly what the handoff says it is. Source, archive and bundle correspond byte-for-byte. All six original RC8 P1 reproductions now behave correctly on the exact executable, and the production and rollback targets are untouched.

One adversarial variant still breaks the F10 invariant. A single resource fault, descriptor exhaustion beginning at the commit boundary, makes the final seal report failure after it reached disk. The same fault makes the SQLite revocation fail and the new "authoritative" readback unable to read. The caller receives `AdmissionIndeterminate` for both jobs, while durable state stays fully executable. The next launch of `/rc/AvatarV2` dispatched both jobs. This is the indeterminate-then-execute split-brain that kept RC8 blocked, so F10 is not closed. The correction is narrow and is specified in §5.

Several further defects are recorded as P2/P3. One of them is test runs writing into the owner's real application home. None of them blocks release on its own; owner decisions are listed in §10.

### Audit status at stop

The audit was stopped at a safe point at the owner's request.

- **At stop:** no audit process is running. The private ComfyUI and Ollama ran only inside a disposable namespace with `--die-with-parent`. No owner file, model, production bundle or rollback archive was modified (§11). This report is uncommitted on the review branch.
- **The verdict rests on binary evidence that is already complete (A-01).** None of the unfinished items below could change it.

**Done**

- Identity and source↔bundle correspondence.
- Source suite (571/571).
- Frozen-PYZ suite (515/515 runnable).
- Packaged UI self-test.
- 49 exact-executable scenarios covering all six RC8 P1 reproductions plus new variants.
- Correction (26 cases), provenance-presentation (16 cases), planner/routing, VLM-uncertainty and architecture harnesses.
- Physical Klein 9B cold and warm renders, Wan A14B 81-frame render, rollback round trip, and preservation hashes before and after.

**Left (not executed)**

1. A clean physical real-eviction rerun (R2b, §7). The first attempt was confounded and exposed A-03 and A-15.
2. Any physical item in §7 marked *not completed*.
3. Root cause of A-16: why the packaged Guided inspection selected the 4B VLM tier.
4. The A-01 correction and its re-clearance (§12). That is engineering work, not audit work.

---

## 1. Candidate identity and hashes

| Check | Independent observation |
|---|---|
| Repository / branch | `Davisjxxxx/Content_Creation_System`, `release/final-integration-20261130`. Local branch and live `origin` (read-only `git ls-remote` during the audit) both at handoff commit `c33b48119fb9376ada3160847ad5a24fbcd442c0`. |
| Frozen source | `a517d28d951dc781d4bb0bdeb9389004a3f03418`. `a517d28..c33b481` changes only `docs/audit/AVATAR_V2_FINAL_INTEGRATION_HANDOFF.md` and `docs/audit/final_candidate_physical_gpu_evidence.json`. Bundle mtime 12:08:51 CST, 2 min after the `a517d28` commit (12:06:32) and before `c33b481` (12:29:15). Candidate worktree `/home/jd/avatar_final_rc` clean. |
| Executable | `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2`, 11,802,248 bytes, SHA-256 **`14d8d24613e2953a902ac5997c27db3cd2bc574a5c93ecbfbd190d294dda340f`** — matches. |
| Full bundle | **`48fc836bbc8462acf87a06da8d305242d6b88660973f984f692373c2bf8895f0`**, 42,720 entries — matches. Three implementations agree: this audit's own pathlib walker (`identity.py`), the repository verifier `scripts/verify_rc5_bundle.py`, and the RC8 auditor's walker. |
| Source ↔ archive | All 62 archived `avatar_v2.*` code objects plus `desktop_entry` (63) are identical to `compile()` of the `a517d28` blobs under CPython 3.14.4, by a strict recursive comparison of every `co_*` field including filename, qualname, line and exception tables (`codecmp-final.json`). Every archived module has a source file. |
| Module inventory | Final = RC8's 60 modules + `scene_planner` + `video_scene`. Nothing present in RC8 (60) or production (36) is missing. Source-only, as in RC8: `a1111_adapter`, `adherence_benchmark`, `cli`, `sdk`, `specialist_vision`. No bundled module imports them. |
| Bundled data | 15/15 bundled files under `_internal/{avatar_v2,workflows,assets}` that have a Git path match their blobs: UI, prompt libraries, `sdk_client.py`, 4 workflows, 8 heart icons. 512 px icon `fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5`. The four source-only workflows (SDXL txt2img, H3 mock, placeholder, README) were not bundled in RC8 either. |
| Review location | This report was written in a separate worktree, `/home/jd/avatar_final_clearance`, on branch `audit/final-independent-clearance-20261130` from `c33b481`. The candidate worktree and bundle were mounted read-only in every namespace. |

## 2. Method and evidence levels

- **Binary**: the unmodified candidate (`/rc/AvatarV2`, reached through the shipped launcher `AVATAR_V2_CANDIDATE_DIR` path) executed the work. Each run recorded `/proc/<pid>/exe`.
  - For storage faults, a controller loaded the queue API **only from the candidate's frozen PYZ** (meta-path loader; `render_queue.__file__` asserted under `/rc/_internal/`) to admit jobs and inject faults. It then launched the executable up to three times.
  - POSTs were counted at a loopback renderer.
- **Archive**: shipped modules loaded from the frozen PYZ in a harness. This was used for the correction coordinator and desktop caller, the three inspection presentations (History, Studio, and the shipped viewer JavaScript executed with node), the planner and routing, and VLM uncertainty.
- **Source**: pytest at `a517d28`.
- **Physical**: `/rc/AvatarV2` was the queue worker on the RTX 4070. It used real weights and a private, app-owned ComfyUI 0.46 started by the frozen code's own `comfyui_start` (`ownership: owned_private`), with private input/output/temp/user directories and a private Ollama.

Every run used a new disposable home in a Bubblewrap namespace with no network except loopback, with the bundle, source, venv and model stores read-only. No paid service was contacted. No user data was deleted or modified, no model was installed or replaced, and nothing was promoted.

The 49 binary scenario rows in Appendix A come straight from the retained `observation.json` receipts (`table.py`). Scenario names prefixed `rc8-` re-execute the RC8 failure reproductions, adapted only for the owner's Klein 4B retirement: 9B square stills sized to the frozen 1024×1024 contract. All other scenarios are new adversarial controls. The implementation team's test totals and receipts were treated as claims, and none contributed a pass to this report.

## 3. Six-P1 closure matrix

| ID | RC8 reproduction on the final candidate | New adversarial variants | Status |
|---|---|---|---|
| **F09** correction eligibility | **Archive, both paths.** All failing RC8 cases now keep the original: 768×768, portrait with metrics missing, omitted lamp, one uncertain criterion, stale digest, stale requirement hash. Valid improvement selected; original bytes preserved in all 26 cases. RC8's `wrong-kind` fixture is still selected; see note. | Refused: real 8-frame MP4 for a still, 2-frame APNG, demoted (`mandatory=False`) row, duplicate row, undeclared alias row, changed reference, video 80/81 frames, wrong video dimensions. Valid 81-frame video revision selected. **Selected (gap A-07):** inspection reference fingerprint contradicting the frozen record while the reference file is absent. | **CLOSED** (RC8 boundary) · residual P2 A-07 |
| **F10** dispatch durability | **Binary.** RC8's split-brain case now returns the original accepted IDs; each job POSTs exactly once across 3 launches; SQLite `terminal_completed`, grants retired. All RC8 hold controls 0 POSTs, visible, cancellable. | 3-member late seal: accepted, 3 POSTs once each. Middle-member seal failure: whole batch held, 0 POSTs. Revocation succeeds: indeterminate, 0 POSTs. **Fails (A-01):** readback cannot read (real `EMFILE`, single cause; and a Python-level read fault). Caller indeterminate, durable state executable, **2 POSTs on the next launch**. | **OPEN · P1** |
| **F13** graph & provenance | **Binary.** `batch_size 1 → true` echo now `recovery_required`; missing echo and shifted seed refused; faithful echo verified. **Archive.** Missing graph proof and contradictory hashes show *Not inspected* in History, Studio and the shipped viewer; healthy control *Requirements verified*. | `"true"`, `1`, empty hashes → *Not inspected*. **Accepted as verified (A-04):** link head `['2',0] → [2,0]` (a literal under ComfyUI's own `is_link()`) and `cfg 3.5 → 3.5000004`, both with equal digests. Equal non-hex tokens and a receipt whose `resolved_graph_sha256` disagrees with its finality digests also show *Requirements verified*. | **CLOSED** (RC8 boundary) · residual P2 A-04 |
| **F14** GPU residency | **Binary** at 2,000 MiB free: evicted same model → `cold_load`, refused (1 POST of 2). Restarted renderer → refused. Retained → `verified_warm_reuse`. Cold at 2,000 MiB → refused. **Physical:** retained 9B → `verified_warm_reuse` at a real 2,092 MiB. The physical real-eviction rerun was not completed (§7); the confounded first attempt exposed A-03 and A-15. | **False warm (A-02)** at 2,000 MiB: foreign 3,000 MiB residency of a different model, impossible telemetry (`torch_vram_free > total`), reserved-only telemetry. All admitted with the 1,280 MiB floor. Renderer-identity binding is dead code. **Physical (A-03):** a retained model the process cannot verify causes a cold refusal instead of an unload. | **CLOSED** (RC8 boundary) · residual P2 A-02, A-03 |
| **F16** final media | **Binary.** 8-of-81 and 160×96×8 MP4 refused, files kept only in `partial_outputs`. 81-frame positive completes. Pre-join check refuses a shot clip tampered to 8 frames after validation. Two 81-frame shots join to exactly 161 frames. **Physical** 81-frame Wan clip, §7. | Valid + partial pair refused (all-or-nothing). **Completed:** narration remux makes `outputs[0]` a **14-frame, 1.0 s** clip of an 81-frame job (A-05). Also completed (A-10, P3): 81 frames @ 8 fps, 90°-rotated 832×480, a still listed first for a video job, a 2-frame APNG as a still. | **CLOSED** (RC8 boundary) · adjacent P2 A-05 |
| **F18** recovery visibility | **Binary.** Empty SQL payload, valid JSON without job, mismatched token, missing/unparseable checkpoint, simultaneous restart: each visible on launches 1–2, 0 POSTs, cancellable, consistent `terminal_cancelled`, grant retired, no resurrection on launch 3. Interrupted cancellation: stale grant retired. Lost wire ack and post-ack crash: exactly 1 POST, SQLite now `recovery_required` hold 1 (RC8: `terminal_failed` hold 0). | Reconstructed placeholder cancel/restart, upper-case token, SQLite `recovery_required` over a sealed checkpoint: visible, 0 POSTs, cancellable. **Gap (A-06):** damaged terminal history becomes un-cancellable from launch 2, still visible and 0 POSTs. | **CLOSED** (RC8 boundary) · adjacent P2 A-06 |

*F09 `wrong-kind` note.* The RC8 fixture's candidate is a genuine 1024×1024 PNG whose inspection merely *claims* `video/8 frames`. The new gate decodes the bytes, finds them contract-conformant and bound to the inspection digest, and selects the revision. A real MP4 or APNG candidate is refused. The shipped inspector computes metrics from the same bytes, so this contradiction cannot arise from it. I treat the case as closed by design, and log as P3 that contradictory inspector metrics are not themselves treated as stale evidence.

## 4. Independent test results

| Layer | Scope | Result |
|---|---|---|
| Source suite | `pytest` at `a517d28`, Python 3.14.4, isolated `HOME`, 41-byte `TMPDIR` on the host | **571 passed, 0 failed, 0 skipped** (1 PyGI deprecation warning). The 6 live Bubblewrap/prlimit cases ran and passed. |
| Frozen-PYZ suite | The entire repository test tree with every `avatar_v2` import served from the candidate's PYZ (61 frozen modules loaded) | **515 passed** of 519 collected-and-run. 3 harness artifacts: the CLI, which is source-only; the repo `scripts` helper package; and a child interpreter that cannot see the archive loader. All 3 pass in source. 1 skip: nested Bubblewrap inside the audit namespace. 7 files uncollectable because they import modules deliberately not bundled. No frozen-code failure. |
| Test integrity | Diff of every pre-existing test changed since the RC8 build | No weakened assertion. The changes add required digests or graph proof to fixtures, follow the owner's 4B → 9B retirement, or track intentional changes: verbatim Make motion replacing the realism wrap, and the planner replacing the static template. |
| Packaged UI self-test | `AVATAR_V2_UITEST=1` on `/rc/AvatarV2`, disposable home | 4/4 views, 7/7 recipes, 42 entries. `js_errors: []`. `supplied_starter_hides_flux`, `automatic_starter_shows_flux`, `photo_hides_wan`, `subject_refs_roles`, `character_profiles_ok`, `make_expansion`, `forge_manual_kept` all true. `script_sandbox_available: false` only because nested namespaces are unavailable, as in RC8. |
| Binary scenarios | 49 exact-executable scenarios (Appendix A) | See §3 and Appendix A. |
| Correction (archive) | 26 cases × coordinator, 23 × desktop caller | Appendix B. |
| Presentation (archive) | 16 persisted-receipt cases × History / Studio / shipped viewer | Appendix C. |

### Video workflow, planner and inspection (archive)

- **Routing.**
  - A supplied starter goes straight to Wan A14B (`photo_first: false`, no 9B notice), even with 9B selected.
  - Prompt-only queues one Klein 9B still with `forge_scene` continuation and shows the 9B non-commercial notice. A photo request shows the notice.
  - The packaged UI checks agree.
- **"Fill in a full video".**
  - Shot 1 stays verbatim in all 8 adversarial prompts.
  - Explicit prohibitions appear in every generated shot and in `WAN_NEGATIVE`.
  - No presenter, hands, people, blink or micro-expression wording is injected.
  - Manual second shots are kept (`source: manual`), and nothing auto-submits.
  - Local-model replies carrying prose, a non-prefix phase or an unknown phase fall back to deterministic text; only a valid prefix is accepted.
  - **Defects (A-08):** subjects described before a "toward/away from" camera clause are dropped. A removal continuation re-asserts the removed item. "Don't include …" is not recognised as a prohibition.
- **Qwen3-VL uncertainty.** These ran through the shipped `VisualInspector` against a loopback Ollama.
  - A reply slower than the timeout stopped at **90.2 s** (the new 90 s default), with both criteria `uncertain` and the timeout recorded.
  - Malformed JSON gave `uncertain`.
  - An instant all-"passed" reply, including an absent object, was recorded as an uncorroborated criterion pass, and the overall label was not *Requirements verified*.
  - The live default-8B results are in §7.

## 5. Release-blocking failure and minimal correction

### A-01 · F10 residual — indeterminate reported, durable state executable

*Exact reproduction.* Driver `af.py`, scenario `allsealed-emfile`; receipts in `runs/run.vqGTigMz`.

1. Disposable home and a two-member Klein 9B batch admitted through `RenderQueue.add_many`, loaded from the frozen PYZ.
2. Immediately after the second member's sealed checkpoint is `os.replace`d into `items/`, the controller lowers `RLIMIT_NOFILE` to the lowest free descriptor (5). This models concurrent threads consuming the remaining descriptors.
   - Nothing else is injected: no `chmod`, no SQLite writer lock, no stub of the queue's own I/O.
   - The limit is restored when `add_many` returns.
3. Observational trace, in order:
   - `write_durable(allsealed-emfile-b.json)` raises errno 24 *Too many open files*. This is the directory-fsync open, after the rename.
   - `_set_recovery_hold` returns `False`: SQLite cannot be opened.
   - `_checkpoints_all_sealed_on_disk` returns `False`: the read `open()` fails, and `read_json_safe` maps `OSError` to its default.
   - A second revocation attempt also returns `False`.
   - The indeterminate markers for `items/` and `queue_state.json` fail with `EMFILE`.
4. Caller: `AdmissionIndeterminate` for both IDs. In memory: `error / recovery_required / admission_indeterminate`.
5. Durable state handed to launch 1:
   - SQLite `dispatch_authorized`, hold 0, two grants.
   - Both checkpoints `queued`, `dispatch_authorized: true`, `recovery_hold: false`.
6. Launch 1 of `/rc/AvatarV2` (`/proc/<pid>/exe = /rc/AvatarV2`): **2 POSTs, both jobs `done`**. Launches 2–3: no further POSTs. Cancellation after launch 2 returns `False, False`.
7. The same outcome occurs with a Python-level transient read fault on the readback (`allsealed-readfail`, `runs/run.B7vahOcy`).

*Why this blocks.* RC8's acceptance rule is: "A true indeterminate hold must produce zero submissions until explicit reconciliation." The candidate turns an *unreadable* readback into a hold claim, without any durable means of making the batch non-executable.

*Minimal necessary correction.* This is a fix to `_authorize_dispatch` and `write_durable` only, not a development sprint.

- Make the seal outcome known without a readback. `write_durable` should signal a failure *after* `os.replace` (seal visible) differently from one *before* it (seal absent), for example with an `OSError` subclass raised for the directory-fsync step.
- In `_authorize_dispatch`:
  - If the last member's write failed after the rename, every seal is on disk. Return the accepted IDs, so caller truth equals restart truth.
  - In every other case at least one member is unsealed, and restart already holds the token, so `AdmissionIndeterminate` is truthful.
- The readback may remain as corroboration, but an unreadable readback must never be reported as a hold.
- An equivalent alternative: make SQLite the single commit authority, with a batch-sealed row written after all checkpoints and required for restart dispatch.
- Add the two reproductions above as regressions. Re-run the RC8 F10 table and this report's F10 rows (Appendix A) against the new executable and full-bundle digests.

## 6. Non-blocking findings

| ID | Sev. | Finding (evidence level) | Minimal correction / decision |
|---|---|---|---|
| A-02 | P2 | **F14 identity binding is non-functional** (source + binary + physical). `_renderer_instance_identity` reads `self.comfy_ownership_authorizer`, but `RenderQueue` stores `_comfy_ownership_authorizer`. The object passed is a bound method with no identity attributes. Genuine ComfyUI 0.46 `/system_stats` exposes no pid, instance, session or boot field: 13 `system` keys were recorded physically. Warm proof therefore reduces to aggregate torch VRAM, so foreign residency and inconsistent or partial telemetry were admitted warm at 2,000 MiB. This cannot be reached with a genuine, app-only ComfyUI. | Fix the attribute (or remove the identity claim). Treat missing `torch_vram_free` or `free > total` as cold. Document the foreign-client limitation or treat it as a transition. |
| A-03 | P2 | **Retention/admission conflict** (physical R2). The pre-render cleanup keeps image models under the retention policy, while admission classifies `cold_load` because the process cannot verify the resident model. The job was refused at 2,306 MiB, and only the error-path cleanup unloaded the model, so a manual retry would work. Observed when ComfyUI outlives the app with a 9B model resident. By inference, a transient `/system_stats` failure mid-session (which now clears warm state) takes the same path; not physically triggered. | When the final mode is `cold_load` on an app-owned renderer, unload retained models before the headroom check. |
| A-04 | P2 | **Canonical graph JSON is not fully type-preserving** (binary + archive). `[int,int]` link heads become strings, integral floats become ints, and floats are rounded to 6 dp. The persisted predicate is string equality: no 64-hex format check and no cross-check of `resolved_graph_sha256`, which agrees in genuine receipts. This cannot be reached from a genuine ComfyUI echo. | Hash and compare `json.dumps(graph − _meta, sort_keys=True)` with no value normalisation. Require 64-hex digests and resolved == submitted. |
| A-05 | P2 | **Narration remux truncates the primary deliverable** (binary, pre-existing). `replace_audio_track` uses `-c:v copy -shortest`. An 81-frame clip with a 1 s narration produced `outputs[0]` of 14 frames / 1.0 s on a `done` job, with the full clip kept as `outputs[1]`. The scene join uses the same call. | Owner decision: is trim-to-narration intended? If not, pad audio (`apad`) or validate post-processed outputs against the frozen contract. |
| A-06 | P2 | **Damaged terminal history leaves a held admission un-cancellable** from launch 2 (binary): category `persistence_failed`, SQLite `dispatch_unresolved` hold 1. Safe and visible, but reconciling it requires manual file repair. | Make `persistence_failed` holds cancellable; write the terminal record beside, not over, the unverifiable file. |
| A-07 | P2 | **Reference evidence is not bound when the reference file is absent** (archive, both paths). Inspection fingerprints are compared only with live files, never with the record's frozen `asset_fingerprint`. Reaching this with the shipped inspector needs the staged reference to change and then vanish during a run. | Compare inspection fingerprints with the frozen record; treat a missing reference as ineligible. |
| A-08 | P2 | **Planner fidelity** (archive). "A red vase and a blue lamp… The camera pushes in toward the vase." continues as "Keep the established scene: the vase." (lamp and table dropped; `subject_inventory: ["the vase."]`). A removal continuation re-asserts "A man in a grey hat…". "Don't include…" is not mapped to negatives, and "No people, no hands" leaves the token `no hands`. Shot 1, negatives and no-injection all hold. | Strip only the camera clause; drop descriptors of removed items; widen the negation patterns. Shots remain editable before submit. |
| A-09 | P2 | **The owner's real `~/.avatar_v2/managed_assets.json` holds 52 records from implementation-team pytest runs.** The file was created 2026-11-27 18:54 UTC by test runs; the newest record is 2026-11-30 18:05:58 UTC (12:05:58 CST, during final integration). `tests/test_sprint10_acceptance.py` redirects 15 desktop paths but not `MANAGED_ASSETS_PATH`, so a run without an isolated HOME writes to the owner's registry. This contradicts the handoff's "isolated HOME" claim. `desktop.json` is unaffected. With a copy loaded, the candidate UI shows 0 library items and no JS errors; the records persist. This audit did not modify the file. | Owner decision: back up, then remove the test records (the file itself was created by tests). One-line fixture fix. |
| A-10 | P3 | The F16 contract omits fps and display orientation. A still output listed first becomes `outputs[0]` of a video job. The final-media gate accepts a 2-frame APNG as a still (F09 rejects it). | Optional: add fps and rotation; order outputs by contract kind. |
| A-11 | P3 | A Wan dimension-contract failure is labelled `error_category: invalid_h3_dims`. | Cosmetic. |
| A-12 | P3 | The registry advertises the Pillow mask generator from unbundled `specialist_vision.py` (unchanged since RC8). | Correct the claim or bundle it. |
| A-13 | P3 | `character_profiles` raises a raw pydantic `ValidationError` for an invalid role instead of returning `{ok:false}`. | Catch and return an error. |
| A-14 | P3 | The implementation team's physical receipts ran the queue code through a `_PYZLoader` harness with custom queue IDs, not as the executable's own worker. This audit's physical runs used `/rc/AvatarV2`. | Note for future handoffs. |
| A-16 | P2 | **The packaged Guided inspection ran on `qwen3-vl:4b-instruct`, not the configured default `qwen3-vl:8b-instruct`** (physical R4; receipt field `inspector_model`). The direct shipped `VisualInspector` given the default ran the 8B (R5). `ollama_client.py` lists the 4B as a lower tier with a 33.3% false-accept rate in its own comments. The cause (tier or planner selection under full host swap) was not investigated before the stop. The model actually used is recorded honestly. | Establish why the tier changed; if the owner requires the 8B, make the fallback visible in the UI or fail to *uncertain* instead. |
| A-15 | P3 | The queue-side Ollama VRAM handoff (`render_queue.py:2563`) passes no `base_url`, so forge jobs always query `DEFAULT_OLLAMA_URL` (127.0.0.1:11434) and ignore the configured `vision_classifier_url`. This was observed physically. There is no effect on the default configuration. | Pass the configured URL. |

## 7. Physical evidence (RTX 4070; `/rc/AvatarV2` as the queue worker)

**Setup.**

- One GPU namespace for all runs, with real `nvidia-smi` and the installed weights mounted read-only.
- ComfyUI 0.46 was private and app-owned, started by the frozen code's own `comfyui_start` (`ownership: owned_private`), with private input, output, temp and user directories.
- Ollama was private and served the installed models.
- The owner's desktop held about 0.7–0.9 GiB of VRAM (Chrome), and host swap was about 100 % occupied before the runs.
- The receipt is `runs/gpu.mll0fSWv/home/phys.json`, with app and engine logs alongside.

**Genuine `/system_stats`.** The `system` block has 13 keys: `argv`, `comfy_package_versions`, `comfyui_version`, `deploy_environment`, `embedded_python`, `installed_templates_version`, `os`, `python_version`, `pytorch_version`, `ram_free`, `ram_total`, `required_frontend_version`, `required_templates_version`. Devices report `torch_vram_total` / `torch_vram_free`. There is no pid, instance, session or boot field, which is the physical basis of A-02.

| Run · job | Admission (free / required MiB) | Seconds | Decoded output | Graph proof | Notes |
|---|---|---:|---|---|---|
| R1 · `561311d874` Klein 9B square | `cold_load` 6,144 / 5,632 | 248.4 | PNG 1024×1024×1, SHA-256 `2d99637a0baacdba…` | verified; submitted = echoed = resolved `9072a5f8…` | Frozen contract 1024×1024×1, `flux-2-klein-base-9b-Q4_K_M.gguf`, 28 steps, CFG 3.5 |
| R1 · `c094d53078` same model, same worker | **`verified_warm_reuse` 2,092 / 1,280** | 226.0 | PNG 1024×1024×1, `8119c22fba186232…` | verified `50f983eb…` | Real between-thresholds dispatch with the model genuinely resident |
| R2 · `b8f3aee657` (new worker session) | `cold_load` **2,306 / 5,632 → refused** | — | — | — | **A-03.** The previous session's 9B stayed resident. The pre-render cleanup kept it under retention (`unload_models: false`), and only the error path unloaded it. |
| R2 · `c66f5023ff` | `cold_load` 6,447 / 5,632 | 249.3 | PNG 1024×1024×1, `33d838b617983016…` | verified `96762551…` | Ran after A's error-path unload. The planned real eviction did not trigger, because the proxy sat on the configured URL while the queue calls `DEFAULT_OLLAMA_URL` (A-15). |
| R3 · `8f9bab33e8` Wan 2.2 A14B Q4 Lightning, from R1's PNG | `cold_load` 6,289 / 5,632 | 368.0 | Joined MP4 832×480, **81 frames**, 16 fps, 5.062 s, `ffmpeg -xerror` rc 0, `334546c67e537650…`. Underlying clip 81 frames, 5.0625 s, rc 0, `a455144bd806c3ab…`. | verified; submitted = echoed = resolved `e3c07fc6…` | Contract 832×480×81, A14B HighNoise Q4_K_S, 4 steps, CFG 1.0. Starter SHA-256 identical before and after (`2d99637a…`). Label *Some requirements uncertain*: negatives are not enforced natively at CFG 1.0. |
| R4 · `d4b1acc427` Klein 9B Guided (daylight locked) + default VLM | `cold_load` 5760 / 5632 | 322.7 | forge_studio-forge_00004_.png [1024, 1024] | verified=True | Inspector `qwen3-vl:4b-instruct`, mode `sequential_gpu_vlm`, label *Review recommended*, VRAM released [('released', 61.2)] (post-VLM unload event), criteria [['req_1_spatial_relationships', 'passed', 'local_vlm'], ['guided_locked_lighting', 'passed', 'local_vlm']] |
| R5 · direct shipped `VisualInspector`, positive shapes control | n/a | 32.62 | synthetic 1024×1024 shapes | n/a | Model `qwen3-vl:8b-instruct`, mode `sequential_gpu_vlm`, label *Correction recommended*, criteria [('red_circle', 'passed'), ('blue_square', 'passed')], post-unload released `True` |
| R5 · direct shipped `VisualInspector`, negative shapes control | n/a | 19.13 | synthetic 1024×1024 shapes | n/a | Model `qwen3-vl:8b-instruct`, mode `sequential_gpu_vlm`, label *Correction recommended*, criteria [('red_circle', 'passed'), ('green_triangle', 'failed')], post-unload released `True` |

R5's overall label reads *Correction recommended* even though both positive-control criteria passed. The receipt did not capture which deterministic structural check produced that label on the flat synthetic graphic, so the criterion-level verdicts are the evidence here: present shapes passed, and the absent green triangle failed.

**Hardware peaks.** These come from an independent 2 s sampler.

| Run | Samples | Peak VRAM used | Lowest free VRAM | Peak temp | Lowest available RAM |
|---|---:|---:|---:|---:|---:|
| R1 | 236 | 7,725 MiB | 56 MiB | 79 °C | 29,714 MiB |
| R2 | 126 | 7,717 MiB | 64 MiB | 74 °C | 25,820 MiB |
| R3 | 184 | 7,508 MiB | 274 MiB | 76 °C | 18,738 MiB, with swap completely full |

No job hit an out-of-memory error.

**GPU memory manager.**

- Pre-render: forced `/free` at the 0.85 threshold under the `low_memory` profile.
- During the render: a per-job trace (R3: 69 samples, peak 7,409 MiB).
- After the render: a forced release before sequential VLM QA.
- No process outside the app-owned renderer was touched.

**Paging guard.** It gated admission only. The Wan job completed while available RAM was at its lowest and swap was full, so there was no false emergency abort.

**Comparison with the handoff's receipts**, which came from a `_PYZLoader` harness rather than the executable's own worker: Klein 9B 240.8 s there versus 248.4 s cold / 226.0 s warm here, and Wan 358.4 s there versus 368.0 s here. The same models, contracts and graph-proof behaviour were reproduced.

**Physical items not completed (audit stopped at owner request).**

- **R2b, a clean real-eviction rerun:** start from an unloaded renderer, render job A, perform a real `POST /free {unload_models}` at job B's admission, and expect B `cold_load`. The F14 eviction boundary is closed at binary level with controlled telemetry (Appendix A). The handoff's own physical eviction probe was harness-level only.



## 8. Architecture preservation

| Component | Independent result |
|---|---|
| FLUX.2 Klein 9B default | Active photo IDs `['9b']`. Graphs resolve `flux-2-klein-base-9b-Q4_K_M.gguf`, 28 steps, CFG 3.5. Physical renders in §7. |
| Multi-reference `ReferenceLatent` | 0/1/2/3/4 references → 0/2/4/6/8 `ReferenceLatent` nodes (positive + negative per reference), adaptive budget 1.0 / 0.65 / 0.5 / 0.5 MP. |
| Character Profiles & roles | Saved in one process and reloaded in a fresh process with roles (`back_body`, `left_side`) and SHA-256 fingerprints. After one reference file changed: `has_changed_references: true`, `integrity_status: "changed — relink"`, so the file is not silently re-authorised. Unselected paths are refused. |
| Wan A14B Q4 Lightning default · 5B optional | Video registry and Forge offer `a14b`, `5b`. Physical A14B in §7. |
| Wan FLF2V | `with_wan_end_frame` adds `WanFirstLastFrameToVideo` to the shipped graph. An incompatible graph is refused (`ValueError`). |
| Masked edit | Builder emits `SetLatentNoiseMask`, `DifferentialDiffusion`, `ReferenceLatent`, `ImageCompositeMasked`. |
| Klein 4B retired | Absent from active photo IDs and Script executable models (`flux2_9b`, `wan22_5b`, `wan22_a14b`). Legacy descriptors kept. |
| GPU memory manager & paging guard | Defaults: enabled, 0.85, 5 s. `AVATAR_V2_GPU_AUTOCLEAN=0`, `THRESHOLD=0.6`, `CHECK_INTERVAL=7` honoured by `from_environment()` and the desktop queue manager. 8/8 paging-guard tests pass in source and PYZ. No automatic process killing was observed. The physical runs show cleanup events and traces (§7). |
| JS bridge | 34 methods. Nothing removed versus RC8 (32) or the production-era 88df7ec (23). Added: `plan_video_shots`, `video_scene`. |
| Files | No file deleted relative to the RC8 build, `ca49a85` or `48f7901`. `RC8_P1_REMEDIATION_REPORT.md` exists on the routing/RC8 branches but was never merged into this lineage (historical document only). |
| Honest-scope notes | `specialist_vision` is source-only, as in RC8, yet the registry advertises `pillow_bbox_mask_generator` as *already_available* from it (A-12). The A1111 adapter remains excluded (F21). |

## 9. Original 23-finding reconciliation

| ID | Original | RC8 | Final (independent) | Basis |
|---|---|---|---|---|
| 01 | P0 | CLOSED | **CLOSED** | Source 571 / PYZ 515 ownership suites; physical renderer `owned_private`. |
| 02 | P0 | CLOSED | **CLOSED** | Managed publication and registry used by every binary job and the scene join; source/PYZ deletion-authority suites. |
| 03 | P1 | CLOSED | **CLOSED** | Profile save of an unselected path refused; picker/staging suites. |
| 04 | P1 | CLOSED | **CLOSED** | Local-first suites; no paid provider contacted. |
| 05 | P1 | MITIGATED | **MITIGATED** | Forge still routing still passes `use_llm=False` (`desktop_studio.py:685, 2220, 2372, 2430`). |
| 06 | P1 | CLOSED | **CLOSED** | Starter + 1–4 references reach the graph with adaptive budgets; profiles keep fingerprints. |
| 07 | P1 | CLOSED | **CLOSED** | Intent/criteria suites (source and PYZ). |
| 08 | P1 | CLOSED | **CLOSED** | Appendix C: missing/contradictory proof, changed candidate/reference, removed best → *Not inspected* on all three surfaces. |
| 09 | P1 | OPEN | **CLOSED** · residual P2 A-07 | §3, Appendix B. |
| 10 | P1 | OPEN | **OPEN · P1** | A-01, §5. |
| 11 | P1 | CLOSED | **CLOSED** | Budget/stop suites (source and PYZ). |
| 12 | P1 | CLOSED | **CLOSED** | Masked builder nodes; corrective routing suites. |
| 13 | P1 | OPEN | **CLOSED** · residual P2 A-04 | §3. |
| 14 | P1 | OPEN | **CLOSED** · residual P2 A-02, A-03 | §3, §7. |
| 15 | P1 | CLOSED | **CLOSED** | Script executable models exclude 4B; broker suites. |
| 16 | P1 | OPEN | **CLOSED** · adjacent P2 A-05 | §3, §7. |
| 17 | P1 | MITIGATED | **MITIGATED** | 6/6 live Bubblewrap/prlimit cases on the host with a 41-byte temp path. |
| 18 | P1 | OPEN | **CLOSED** · adjacent P2 A-06 | §3. |
| 19 | P2 | MITIGATED | **MITIGATED** | Unchanged; owner decision §10. |
| 20 | P2 | CLOSED | **CLOSED** | Env controls honoured; paging-guard tests; §7 samples. |
| 21 | P2 | DEFERRED | **DEFERRED** | `a1111_adapter` not bundled. |
| 22 | P2 | CLOSED | **CLOSED** | Every binary run in a network-private namespace; startup suites. |
| 23 | P3 | DEFERRED | **DEFERRED** | Explicit mask provenance only. |

**Totals: 17 CLOSED, 1 OPEN (F10, P1), 3 MITIGATED (F05, F17, F19), 2 DEFERRED (F21, F23).**

## 10. Remaining P2 owner decisions

1. **Reference-pin reconciliation (F19).** Accept conservative retention plus explicit cleanup, or require a durable unpin retry. Unchanged from RC8.
2. **Script temporary path (F17).** Accept the short private temp-dir requirement, or require automatic short-path selection.
3. **Packaged A1111 (F21).** Keep it excluded from support claims, or bundle and qualify it later.
4. **Reference import retry.** Accept documented recovery, or require automatic reconciliation.
5. **Narration length (A-05).** Should a shorter narration trim the delivered clip?
6. **Owner registry cleanup (A-09).** Remove the 52 test records before any promotion.
7. **Foreign ComfyUI clients (A-02).** Accept that warm reuse cannot distinguish a model loaded by another client into the app-owned renderer, or require cold handling whenever residency is unattributable.

None of these waives A-01.

## 11. Production preservation and rollback verification

| Asset | Before audit | After audit |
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
| `/home/jd/avatar_project/dist/AvatarV2` full tree | `c2d2da88e9324ea5…` (42705 entries) | `c2d2da88e9324ea5…` (42705 entries) ✅ unchanged |
| `/home/jd/avatar_rc8/dist/AvatarV2.rc8` full tree | `ac60e8ba4d8e299d…` (42720 entries) | `ac60e8ba4d8e299d…` (42720 entries) ✅ unchanged |
| `/home/jd/avatar_final_rc/dist/AvatarV2.final` full tree | `48fc836bbc8462ac…` (42720 entries) | `48fc836bbc8462ac…` (42720 entries) ✅ unchanged |

- **Legacy archive.** `/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128/SHA256SUMS.txt`: 22/22 OK.
- **Restore.** The archived production bundle was restored into disposable storage. It is byte-identical to live production: executable `8e71ad4d…`, full tree `c2d2da88e9324ea552cbec539e901ce3219050ff115c37341c193e26d6c876fc`, 42,705 entries.
- **Rollback round trip** (disposable home):
  1. The candidate's frozen code saved a Character Profile, a 0.77 GPU threshold and a History item. A second process reloaded them, with fingerprint and integrity `ok`.
  2. The candidate UI (`/proc` exe `/rc/AvatarV2`) opened them: `js_errors: []`, 1 library item.
  3. The restored production binary, launched through the shipped launcher's `AVATAR_V2_ROLLBACK_LEGACY` switch (`/proc` exe `…/rollback/AvatarV2/AvatarV2`), opened the same data: `js_errors: []`, 1 library item, 4 views.
  4. Checksums of the history, profile, settings and reference files were unchanged by both launches.
- **Owner home.** It was never mounted into any test namespace. The physical runs bind only the read-only weights and private engine directories.

Because the release is blocked, no deployment procedure is given. Production remains the installed `dist/AvatarV2` (`8e71ad4d…`), and the verified rollback path is the launcher's `AVATAR_V2_ROLLBACK_LEGACY=1` or a restore from the legacy archive.

## 12. Re-clearance scope (after the A-01 correction only)

1. Supply a new immutable executable and full-bundle digest built from a commit containing the A-01 change.
2. Repeat §1 correspondence.
3. Re-run Appendix A's F10 rows (`rc8-*` dispatch cases, `allsealed-readfail`, `allsealed-emfile`, `allsealed3`, `midseal3`, `allsealed-revokeok`) and the F18 rows on the new bytes.
4. Spot-check one physical 9B render.
5. Complete the physical items this audit left open: the R2b real-eviction rerun, and the live default-VLM runs if §7 marks them not completed. For R2b, put the eviction trigger on `127.0.0.1:11434` because of A-15, and start from an unloaded renderer because of A-03.

The P2 items can ride in the same rebuild where they are one-line changes (A-02 attribute and telemetry guards, A-04 canonical JSON, A-06 cancellable category, A-09 fixture), but they are not preconditions.

## 13. Retained evidence

The audit workspace is `/home/jd/final-clearance.ZP0JZU`, and every receipt directory holds its own `home/observation.json` or JSON receipt.

| Evidence | Files |
|---|---|
| Identity | `identity.py`, `identity.json`, `codecmp.py`, `codecmp-final.json`, `repo-verifier.json`, `identity-git.log` |
| Preservation | `preservation/pre.sha256`, `preservation/post.sha256`, `preservation/trees.pre`, `preservation/trees.post`, `preservation/legacy-archive-check.log`, `preservation/owner_managed_assets.snapshot.json` |
| Harness | `isolate`, `isolate-gpu`, `archive_loader.py`, `bin/nvidia-smi` |
| Binary drivers | `af.py`, `runbatch.sh`, `summarize.py`, `table.py`; `runs/*.log`, `runs/run.*`, `runs/queue.summary`, `runs/media.summary` |
| Archive drivers | `f09.py`, `f13p.py`, `fillvideo.py`, `price.py`, `vlmtimeout.py`, `arch.py`, `rollback.py`, `pyz_pytest.py` |
| Suites | `suite/pytest.log`, `suite/junit.xml`, `runs/pyz-suite.log` |
| Physical | `phys.py`; `runs/gpu.*/home/phys.json`, `phys.log`, `app-*.log`, `ollama.log` |

---

## Appendix A — Exact-executable scenarios (generated from receipts)

| Scenario | Receipt dir | Caller result | POSTs per launch | Visible hold before cancel | Cancel | Final SQLite (state, hold) / grants | Final History |
|---|---|---|---|---|---|---|---|
| `rc8-allsealed` | `run.JSEJY9JO` | accepted 2 | [2, 2, 2] | none | False,False | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `rc8-revokefail` | `run.5V5qMXJO` | indeterminate:['revokefail-a', 'revokefa… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-partial` | `run.UTGxg7xr` | indeterminate:['partial-a', 'partial-b'] | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-sealcrash` | `run.38fjFJ1b` | crashed:44 | [0, 0, 0] | admission_indeterminate | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `allsealed-readfail` | `run.B7vahOcy` | indeterminate:['allsealed-readfail-a', '… | [2, 2, 2] | none | False,False | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `allsealed-revokeok` | `run.V3CXwpYK` | indeterminate:['allsealed-revokeok-a', '… | [0, 0, 0] | admission_indeterminate | True,True | terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `allsealed3` | `run.FAcDMgRf` | accepted 3 | [3, 3, 3] | none | False,False,False | terminal_completed,0; terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `midseal3` | `run.OL4OVco1` | indeterminate:['midseal3-a', 'midseal3-b… | [0, 0, 0] | admission_indeterminate | True,True,True | terminal_cancelled,0; terminal_cancelled,0; terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-emptypayload` | `run.XYs3Ld85` | emptypayload-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `allsealed-emfile` | `run.vqGTigMz` | indeterminate:['allsealed-emfile-a', 'al… | [2, 2, 2] | none | False,False | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `rc8-badstruct` | `run.dWjY94iY` | badstruct-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-wrongtoken` | `run.DJd1gqVF` | wrongtoken-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-cancelcrash` | `run.Nn7CVL9g` | cancelcrash-a | [0, 0, 0] | none | False | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-missing` | `run.JDD5Mf2P` | missing-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-badpayload` | `run.S3WX43AH` | badpayload-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-repair` | `run.nhURRAwz` | repair-a | [0, 0, 0] | admission_indeterminate | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-cancelrace` | `run.jYNiraUJ` | cancelrace-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `rc8-changedjob` | `run.CxJKsEPd` | changedjob-a | [1, 1, 1] | none | False | terminal_completed,0 / 0 | done/complete |
| `placeholder-cancel` | `run.oEBudsD2` | placeholder-cancel-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `corrupt-history` | `run.fCygIk7q` | corrupt-history-a | [0, 0, 0] | persistence_failed | False | dispatch_unresolved,1 / 0 | unparseable |
| `photo-ok` | `run.t3NTRI4D` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `typedgraph` | `run.LjVfSjRu` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `missinggraph` | `run.kq5mdX6N` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `sqlrecovery` | `run.gl2RBShX` | sqlrecovery-a | [0, 0, 0] | admission_indeterminate | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `linkint` | `run.dcfdDOE7` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `floatnoise` | `run.7AEF0CLT` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `seedshift` | `run.kHetqXra` | accepted 1 | [1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `cold-low` | `run.hoYwKQna` | accepted 1 | [0] | - | - | terminal_failed,0 / 0 | error/failed |
| `warm-retained` | `run.YB229FXY` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `badtokenfmt` | `run.dR0ggmmz` | badtokenfmt-a | [0, 0, 0] | checkpoint_corrupt | True | terminal_cancelled,0 / 0 | cancelled/cancelled |
| `warm-evicted` | `run.oUG6CiEc` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-restarted` | `run.BCNr911W` | accepted 2 | [1] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `warm-foreign` | `run.jNmVL70T` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `wan-full81` | `run.ng7pZ8QJ` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-only8` | `run.OkYXtJlc` | accepted 1 | [1] | - | - | terminal_failed,0 / 0 | error/failed |
| `wireloss` | `run.Ey8j6sql` | accepted 1 | [1, 1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `wan-tiny` | `run.ZCCBznA8` | accepted 1 | [1] | - | - | terminal_failed,0 / 0 | error/failed |
| `wan-fps8` | `run.ge8nfnxy` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-rotated` | `run.HBDPUBV4` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-two` | `run.1KLTyL5y` | accepted 1 | [1] | - | - | terminal_failed,0 / 0 | error/failed |
| `wan-plus-image` | `run.ALqpNm3s` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `still-apng` | `run.eyyDZLp3` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `wan-voice` | `run.1HsUafkO` | accepted 1 | [1] | - | - | terminal_completed,0 / 0 | done/complete |
| `ack-loss` | `run.7Ue5UXGX` | accepted 1 | [1, 1] | - | - | recovery_required,1 / 0 | error/recovery_required |
| `scene-ok` | `run.d0YnDN77` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `scene-swap` | `run.I23wzQbc` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_failed,0 / 0 | done/complete, error/failed |
| `terminal` | `run.FA8KO6qf` | accepted 1 | [1, 1] | - | - | terminal_completed,0 / 0 | done/complete |
| `warm-inconsistent` | `run.SxI33l8g` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_completed,0 / 0 | done/complete |
| `warm-totalonly` | `run.uX7HNlhg` | accepted 2 | [2] | - | - | terminal_completed,0; terminal_completed,0 / 0 | done/complete |

## Appendix B — Correction eligibility (archive; generated from receipts)

| Case | Origin | Coordinator selects revision | Desktop caller selects revision | Original preserved |
|---|---|---|---|---|
| `valid` | rc8 | **yes** (selected_as_best) | **yes** | True |
| `portrait` | rc8 | no (rejected_regression) | no | True |
| `small-square` | rc8 | no (rejected_regression) | no | True |
| `wrong-kind` | rc8 | **yes** (selected_as_best) | **yes** | True |
| `lamp` | rc8 | no (retained_previous_best) | no | True |
| `spatial` | rc8 | no (retained_previous_best) | no | True |
| `lost-lock` | rc8 | no (rejected_regression) | no | True |
| `timeout` | rc8 | no (rejected_regression) | no | True |
| `partial-timeout` | rc8 | no (retained_previous_best) | no | True |
| `missing-row` | rc8 | no (retained_previous_best) | no | True |
| `missing-metrics` | rc8 | no (rejected_regression) | no | True |
| `stale-bytes` | rc8 | no (rejected_regression) | no | True |
| `stale-requirements` | rc8 | no (rejected_regression) | no | True |
| `lost-pass` | rc8 | no (rejected_regression) | no | True |
| `mp4-for-still` | new | no (rejected_regression) | no | True |
| `apng-for-still` | new | no (rejected_regression) | no | True |
| `ref-missing-stale` | new | **yes** (selected_as_best) | **yes** | True |
| `ref-missing-match` | new | **yes** (selected_as_best) | **yes** | True |
| `ref-changed` | new | no (rejected_regression) | no | True |
| `demoted-row` | new | no (retained_previous_best) | no | True |
| `dup-row` | new | no (retained_previous_best) | no | True |
| `extra-undeclared` | new | no (retained_previous_best) | no | True |
| `valid-with-ref` | new | **yes** (selected_as_best) | **yes** | True |
| `video-81-valid` | new | **yes** (selected_as_best) | n/a (video) | True |
| `video-80-of-81` | new | no (rejected_regression) | n/a (video) | True |
| `video-wrong-dims` | new | no (rejected_regression) | n/a (video) | True |

## Appendix C — Persisted provenance across History / Studio / shipped viewer (archive)

| Case | History | Studio | Viewer (shipped JS via node) |
|---|---|---|---|
| `rc8_missing_graph_proof` | Not inspected | Not inspected | Not inspected |
| `rc8_contradictory_hashes` | Not inspected | Not inspected | Not inspected |
| `rc8_no_prompt_no_finality` | Not inspected | Not inspected | Not inspected |
| `rc8_healthy_control` | Requirements verified | Requirements verified | Requirements verified |
| `rc8_missing_mandatory_row` | Not inspected | Not inspected | Not inspected |
| `rc8_historical_best_removed` | Not inspected | Not inspected | Not inspected |
| `rc8_missing_requirement` | Not inspected | Not inspected | Not inspected |
| `new_verified_string_true` | Not inspected | Not inspected | Not inspected |
| `new_verified_int_1` | Not inspected | Not inspected | Not inspected |
| `new_verified_empty_hashes` | Not inspected | Not inspected | Not inspected |
| `new_verified_hash_whitespace` | Requirements verified | Requirements verified | Requirements verified |
| `new_finality_equal_but_params_resolved_differs` | Requirements verified | Requirements verified | Requirements verified |
| `new_sub_from_params_matches_echo` | Requirements verified | Requirements verified | Requirements verified |
| `new_non_hex_equal_tokens` | Requirements verified | Requirements verified | Requirements verified |
| `rc8_changed_reference` | Not inspected | Not inspected | Not inspected |
| `rc8_changed_candidate` | Not inspected | Not inspected | Not inspected |
