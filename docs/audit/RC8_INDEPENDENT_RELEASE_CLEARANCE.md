# Avatar V2 RC8 independent release clearance

**RELEASE BLOCKED** · 29 November 2026 · Linux desktop / RTX 4070 Laptop GPU

RC8 fixes both RC7 SQLite commit-window reproductions, restores an ordinary truncated checkpoint to visible recovery, and renders a square FLUX image with a square inspection contract. Five P1 boundaries still fail at adjacent cases. After restart, the executable dispatched two indeterminate jobs and hid other admitted jobs from recovery. It also completed a graph with unequal provenance hashes and used the warm-model memory allowance without proof of residency. The shipped correction service selected revisions with missing mandatory evidence. A separate final-media control also completed an eight-frame clip against an 81-frame contract. Production replacement is withheld.

## Candidate and evidence

| Check | Independent observation |
|---|---|
| Git identity | Local RC8 and live origin branch `rc8-p1-remediation` agreed at `56517cff22e807a6942d547cdf8fd222510e8f52`. Its parent is build `20fee2210f50d9f137e2e4204f57181795bc8894`, based directly on RC7 handoff `26b7c4f83f3d69ad37c0dbd07adc2a67ffc1ed78`. The only post-build candidate change is the RC8 handoff Markdown. The independent RC7 and original reports live on separate review refs. |
| Executable | `/home/jd/avatar_rc8/dist/AvatarV2.rc8/AvatarV2`, SHA-256 `dadf517661ebd846b8b73338c3aaadb69349c9fe4c05e7c119d11649f42ef8d4`. |
| Complete bundle | `ac60e8ba4d8e299d31e9f7351beae18063962f2391f9519613f6c2ea9a6812e2`, 42,720 entries. Repository verifier and independent directory walker agreed. All 61 archived application code objects matched compiled Git objects. All 15 checked resources matched, including the UI, workflows and eight icon sizes. A clean-room rebuild of third-party dependencies was outside this comparison. |
| Worktrees | Candidate worktree clean. Review worktree branched from the handoff. Primary checkout remained on `rc4-astra-remediation` with its existing untracked `.serena/` and `lora_training/`. |
| Source tests | Python 3.14.4 and pytest 8.4.2 collected 532 cases. Inside the isolated namespace, 527 passed, five skipped and one warning was emitted. The five skips needed real Bubblewrap namespace creation. All five passed on the host in a six-test selection with a short private temporary path. The handoff reports 540. This checkout did not independently yield 540 distinct cases. |
| Packaged code | Targeted pytest loading application code from the executable archive gave 90 passed and two deselected. The process-lock case passed separately with a normal interpreter spawning the second lock holder. The source-only CLI is covered by the source suite. |
| Exact executable | Separate GTK/WebKit desktop processes ran the actual worker and UI. Four views, seven recipes, zero JS errors. The UI self-test exercised Guided, Automatic restoration, Script panel, library, viewer and settings. Live Bubblewrap checks ran separately on the host. All eight original branded icons matched byte-for-byte, including 512px SHA-256 `fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5`. |
| Isolation | Disposable application homes, private PID/network namespaces, loopback-only fixture services, read-only bundle and installed model stores. Physical jobs used private ComfyUI/Ollama processes and separate writable input, output, temp and user directories. Only the audit report belongs to the review branch. |

**Evidence levels used below.** Binary means a separate, unmodified RC8 desktop executable executed the job. For storage faults, a controller loaded the queue API from the verified archive, injected faults during admission or cancellation, then released the single-writer lock. Binary HTTP counts came from the private renderer. Archive means the tested production modules or viewer function were loaded from the bundle in a harness. Source means fresh pytest or static inspection. Physical means the packaged worker used real local services, weights and GPU. The implementation handoff and earlier independent reports supply original claims and comparison cases. None contributed a new test pass to these counts. [RC8 handoff](RC8_P1_REMEDIATION_REPORT.md) · [Independent RC7 report](https://github.com/Davisjxxxx/Content_Creation_System/blob/57cd97606871773ed78ec3df55f96828af1ac6ef/docs/audit/RC7_INDEPENDENT_RELEASE_CLEARANCE.md) · [Original finding register](https://github.com/Davisjxxxx/Content_Creation_System/blob/f564f20520ce88fd5bb97ac773c8230ab21c2412/docs/AVATAR_V2_INDEPENDENT_RC_AUDIT.md)

## The five RC8 closure decisions

| ID | Status | Passing RC7 reproduction | Remaining failure and release impact |
|---|---|---|---|
| 09 · correction | **OPEN · P1** | Square-to-portrait and an explicitly failed lamp were refused. | Desktop correction chose a smaller square, omitted or uncertain mandatory evidence, and stale evidence. Both files survived, but the revision became the preferred output. |
| 10 · dispatch | **OPEN · P1** | Both post-SQLite-commit readback failures held the job through restart. | An error reported after the last seal reached disk, coupled with failed revocation, produced two POSTs after the caller received indeterminate. |
| 13 · contract and provenance | **OPEN · P1** | Real square dimensions now agree. The gross contradictory graph entered recovery. | A typed graph discrepancy completed with unequal SHA-256s. A persisted receipt missing graph evidence certified the artifact in three public presentations. |
| 14 · GPU handoff | **OPEN · P1** | Cold dispatch at 1 MiB was refused. Delayed eviction and failed Ollama release controls failed closed. | Prior job metadata qualified an evicted model for the 1,280 MiB warm threshold. The same 2,000 MiB device sample correctly blocked a cold 4B control. |
| 18 · recovery visibility | **OPEN · P1** | Missing and truncated checkpoints with recoverable admissions were visible and cancellable. | An invalid checkpoint structure, mismatched token or empty SQLite payload could leave an admitted ID invisible across three launches. The owner could neither reconcile nor cancel it. |

The RC8 diff introduces the checkpoint-sealing sequence, SQL orphan reconstruction, graph comparator, persisted graph check, typed correction gate and warm-threshold classifier. Their failures above are observable in the new controls. Playable short-video completion and the default-8B timeout were observed on RC8; these trials do not date their first appearance to RC8.

## SQLite, dispatch and cancellation

Each row used a new application home. SQL state and seal describe the state handed to the first desktop launch. A seal is the checkpoint's dispatch-authorization flag. POST counts count requests received by the controlled renderer across all launches. For hold cases, the controller attempted cancellation after launch two. A cancelled final receipt was checked on launch three. A remote renderer's actual execution count cannot be inferred from local grants or HTTP delivery.

| Fault or control | SQLite / checkpoint at handoff | Caller result | Public recovery and cumulative POSTs | Final durable history |
|---|---|---|---|---|
| Readable admission commit after lost response | Authorized / sealed | Original ID | Done on first boot, **1** across two | Complete |
| Rejected admission plus failed provisional cleanup | No admission for rejected ID / provisional file | Rejected | Rejected ID **0**. Positive control **1** | No rejected-job receipt. Control complete |
| Post-admission commit, failed readback, unwritable item directory | Unresolved, held, no grant / unsealed | Indeterminate, retained by clear | Visible hold, **0** | Cancelled |
| Post-dispatch-authorization commit, same readback/write faults | Unresolved, held, grant revoked / unsealed | Indeterminate, retained by clear | Visible hold, **0** | Cancelled |
| Process death after SQL authorization, before first seal | Authorized / unsealed | Process exited 44 | Visible hold, **0** | Cancelled |
| Two-member batch, second seal failed before publication | Both held, grants revoked / neither sealed for recovery | Indeterminate | Both visible, **0** | Both cancelled |
| Same partial batch, revocation also failed | Both authorized / one sealed, one unsealed | Indeterminate | Incomplete batch detected, both visible, **0** | Both cancelled |
| **Last seal became visible, then write reported failure. SQL revocation and hold writes failed** | Both authorized, no holds / **both sealed** | **Indeterminate** | First launch dispatched **2**. Subsequent launches stayed at 2. Cancellation returned false | **Both complete**, prompts 0 and 1 |
| Checkpoint missing or truncated | Authorized / absent or invalid JSON | Previously accepted | Reconstructed hold, **0** | Cancelled |
| Saved seal restored after first repair hold | Initially authorized / absent | Previously accepted | Restoring old bytes did not clear the hold, **0** | Cancelled |
| Unparseable nonempty SQL payload plus missing checkpoint | Authorized / absent | Previously accepted | Reconstructed placeholder, **0** | Cancelled |
| **Empty SQL payload plus missing checkpoint** | Authorized / absent | Previously accepted | **Invisible** on all three launches, **0**, cancel false | None, grant remained |
| **Valid JSON missing job structure**, or **checkpoint token disagreed with admission** | Authorized / present | Previously accepted | **Invisible** on all three launches in each case, **0**, cancel false | None, grant remained |
| Checkpoint with changed display prompt, same ID/token | Authorized / sealed | Previously accepted | **1**, completed. Renderer graph still contained the original prompt | Complete. This experiment did not establish a changed graph |
| Interrupted cancellation after durable history write | Authorized / initially sealed | Cancellation process exited 45 | History showed cancelled, **0** across three launches | Cancelled, but SQLite **still authorized with a grant** after checkpoint retirement |
| Simultaneous restart and cancellation attempt | Authorized / missing checkpoint | Previously accepted | Competing writer refused. After lock release the held job was cancellable, **0** | Cancelled |
| Process death after renderer acknowledgement, during first history poll | Authorized / sealed at admission | Accepted | First launch **1**, second launch recovered without replay | Recovery required, prompt 0 retained |
| Cannot persist acknowledged prompt ID | Authorized / sealed at admission | Accepted | **1** across two launches, recovery required | Recovery required |
| Job-start checkpoint write fails | Authorized / sealed at admission | Accepted | **0**, recovery required | Recovery required |
| Terminal history write or checkpoint retirement fails | Authorized / sealed at admission | Accepted | **1** each. History-write fault entered recovery. Retirement-only fault preserved done and retired on next launch | Recovery required or unchanged complete receipt, respectively |

**Minimal recheck for 10.** In a disposable two-job batch, allow both SQL grants and their real checkpoint writes. Make the final checkpoint write report failure immediately after the durable write returns. Keep the item directory unwritable and an independent SQLite writer active during error handling. Capture the caller result, release the faults, then launch the unmodified candidate three times. Compare the grant, seal, visible hold and HTTP counter. A true indeterminate hold must produce zero submissions until explicit reconciliation. A verified committed result must return the original accepted IDs. Make the final dispatch decision a recoverable transaction with one authoritative readback. A failed attempt to revoke an already executable state cannot justify reporting that dispatch is on hold.

**Minimal recheck for 18.** Admit a job, preserve its ID and admission row, then separately supply an undecodable job structure, a mismatched checkpoint token, or an empty SQL payload and missing checkpoint. Restart twice, cancel by ID, restart again. Reconcile every nonterminal admission to a live item or a cancellable placeholder even if its payload is unusable. Mark an ID seen only after successful reconciliation. Reconcile durable terminal history back into SQL, retiring stale grants idempotently. Acceptance requires a visible hold, zero POSTs and a consistent terminal record after cancellation in each case.

**Lost remote acknowledgement.** In a separate wire-level control, the service accepted the POST body and closed the connection before sending a prompt ID. The first desktop process wrote `recovery_required`, the next process retained it, and the service received exactly one POST in total. The distinction between storage layers matters here. After the lost wire acknowledgement, SQLite said `terminal_failed` with hold flag 0 and no prompt ID; History said `recovery_required`. On the second launch the active queue was empty. The post-acknowledgement crash similarly ended in SQL `terminal_failed` with the known prompt ID. Preserve an explicit unresolved state until authoritative reconciliation; a zero replay count alone does not make failure definitive.

## Rendering, final media and inspection

| Exercise | Independent result |
|---|---|
| Real graph echoes | Physical FLUX runs used ComfyUI's native history response. Prompt IDs, canonical submitted/echoed hashes, seed, resolved model, decoded image and frozen inspection dimensions were checked. |
| Wrong graph or identity | With the correct prompt/client IDs, returning a substantially different graph or a missing graph produced `recovery_required`. Returning the wrong client ID also produced recovery. Two local hostname aliases with the same remote prompt ID produced two POSTs, one history poll, one completion and one recovery entry. |
| **Typed graph disagreement** | Changed only the echoed latent node's `batch_size` from JSON number `1` to boolean `true`. The binary committed done/complete and `echoed_graph_verified=true`. Submitted SHA-256 `a241e87237b4a0d1cdad530fcba01289bad9b93ceaa9653e50b1ed73fd0619f7`, echoed SHA-256 `04896c11822c049765fffb734299e60b18380d3e8143d17b8a2677ae87e170c2`. Python container equality collapses these distinct JSON types. This establishes contradictory evidence in a completed receipt. |
| **Persisted local result missing graph proof** | Started with matching output membership, actual output digest, current requirement and reference fingerprints, human criterion evidence, prompt, endpoint and client ID. Omitted the graph proof. Archived `DesktopAPI.history`, Studio results and the shipped viewer function all displayed **Requirements verified**. All three declined explicitly unequal hashes, missing prompt/finality, missing requirement hash, removed membership, changed candidate or changed reference. With intact graph evidence and an omitted mandatory criterion, all three also returned Not inspected. A healthy control verified only the inspected output. |
| Decode and final-output controls | The binary refused one-byte, truncated, empty and JPEG-disguised-as-PNG outputs, a truncated MP4, video returned for a still, a temporary preview and failed renderer history with a valid output attached. A valid PNG and a full-length fixture video completed. On the voiceover path, producer failure, invalid descriptor output and registry-write failure each preserved the pre-existing external file. The first invalid-output fixture matched a filename and missed the descriptor-based producer. The corrected fixture intercepted the actual FFmpeg descriptor output and the job failed validation. |
| **Playable partial video** | A private Wan service echoed the submitted 480×832×81 graph and terminal success, and returned a final MP4. At identical 480×832 dimensions, the eight-frame and 81-frame controls **both completed**. Output records correctly counted the actual frames. A separate 160×96×8 clip also completed and was archived. Deterministic decoding caught broken files but did not enforce the frozen output contract. This reopens the partial-deliverable boundary under 16. |
| Request versus execution | The video fixture recorded 80 requested frames, 81 effective/submitted and the separately observed count. The 9B physical still accepted a landscape request as the portrait default and saved `requested_params.shape=portrait`. The Forge still menu supports portrait, tall and square. A landscape still is outside that menu, but the API's normalized requested field loses the original request. |
| Semantic evidence | An image of synthetic shapes and a scripted Qwen response describing a vase and lamp produced a passed criterion with independent corroboration false and a **Review recommended** verdict. Counts, both spatial operands, orientation, starter and reference fingerprints were exercised. Semantic quality and exact subject identity still require evidence about the image itself. |

**Minimal recheck for 13 and 16.** In `providers/comfyui.py`, use the same type-preserving canonical representation for equality and hashing. Require positive graph verification and matching nonempty digests for local verification in `inspection_contract.revalidate_item_inspections`. Older receipts with missing evidence should stay reviewable without a verified badge. Before recording local completion, compare decoded media kind, dimensions and per-render frame count with the frozen contract. Keep mismatching files as partial evidence. Check source clips individually before any scene join and account for documented derived outputs. Re-run the three controls above with the real worker, genuine ComfyUI echoes and a complete, correctly sized clip. Retain raw API request values separately from normalized values, or reject an unsupported choice explicitly.

## Correction eligibility and budgets

The test used real PNGs, typed mandatory criteria and controlled inspector responses. It exercised both archived `CorrectionCoordinator.run_bounded_correction` and its desktop caller `DesktopAPI._run_visual_inspection`. On the desktop path the selected file was explicitly marked `is_best`. These experiments establish how the service acts on evidence. The fixtures did not establish any model's real-world object-recognition accuracy.

| 1024×1024 image contract | Result |
|---|---|
| All four mandatory criteria passed, correct geometry and current evidence | Valid improvement selected |
| 896×1280 correction with dimensions supplied, explicitly failed lamp, wrong spatial relationship despite correct quantity, lost orientation lock, or regressed prior pass | Original retained in each case |
| All criteria uncertain after timeout | Original retained |
| **768×768 image**, correct aspect; portrait image with metrics missing; typed media kind/frame count contradicting expected still | **Revision selected** in each case |
| **Omitted mandatory lamp assessment**, one uncertain mandatory assessment alongside other gains, stale output digest or stale requirement fingerprint | **Revision selected** in each case |
| Preservation and presentation | Original bytes and both paths survived all 14 cases. The desktop summary said Review recommended even in cases where the ineligible revision had already been made best. |
| Lifetime/cancellation | An exhausted 2/2 image budget and zero video budget each produced zero generation callbacks. A stopped Script broker remained at 1/3 across a fresh interpreter and refused another charge. Initial inspection checkpoint failure stopped before generation. A later failure preserved both paths and stopped before reinspection. |

A second positive control decoded two 512×512 files and independently counted connected red components. The original had one disc left of a blue square; the revision had the requested two discs, both still left of the square. With those pixel-derived assessments the coordinator selected the revision and preserved the original SHA-256.

**Minimal recheck for 09.** In `score_candidate/is_candidate_strict_improvement`, validate the current candidate against the frozen typed contract and the complete set of required criterion IDs before ranking. Decode the candidate, bind its digest, requirement and reference fingerprints, and require usable evidence for each mandatory criterion. Missing measurements and unresolved mandatory requirements leave the original selected. The desktop caller must preserve the fingerprint actually inspected. Re-run the selection table through the service, including a valid improvement and a known prior pass that regresses.

## GPU admission and physical workstation

| Test | Independent result |
|---|---|
| Inadequate or incomplete telemetry | Cold 4B at 1 MiB, empty NVIDIA output, an unreadable device memory field, partial Ollama residency and failed Ollama unload each resulted in zero renderer POSTs. At 2,000 MiB, a cold 4B case needed 5,120 MiB and a 4B-to-9B transition needed 5,632 MiB. Both refused the affected job. These are binary tests with controlled telemetry. Physically exhausting the workstation to 1 MiB and disrupting its NVIDIA telemetry were outside the live test. |
| Stale and asynchronous measurements | Archived resource monitor accepted a one-second-old 7,000 MiB sample and rejected its 31-second-old equivalent. Source checks exercised stale residency. In the archived cleanup manager, a simulated delayed eviction reached 6,888 MiB free and satisfied a 5,632 MiB requirement. A sustained 1,838 MiB after an acknowledged cleanup never satisfied it. The binary checks fresh headroom after cleanup. |
| **Incorrect warm classification** | A fixture service completed the first 4B job and discarded its modeled residency. A second job in the same worker used the same URL and workflow. At 2,000 MiB free the binary labelled it `verified_warm_reuse` and sent the second POST using a 1,280 MiB floor. The cold comparison at the same measured headroom produced zero POSTs. No actual OOM was induced. |
| Physical default VLM | Normal Guided 4B job with local VLM enabled selected configured default `qwen3-vl:8b-instruct`. Ollama attempted a CUDA load. The local chat timed out at 45 seconds, the inspector marked semantics uncertain, and the subsequent unload recorded 6,466 MiB free and no active VRAM models. The next 9B cold render succeeded. A successful default-8B semantic inspection remains unverified. |
| Manual cleanup | On a real warm 4B renderer a no-target manual cleanup returned after usage fell from 4,280 to 4,128 MiB, recording a 152 MiB drop and no workload sufficiency decision. Later fresh readings were adequate for the next cold job. A manual release flag alone does not authorize a workload. |

**Minimal recheck for 14.** `RenderQueue._is_verified_warm_same_model` checks its last successful model, workflow, endpoint string, failure flag and the retention policy. These describe prior application activity. At dispatch, bind warm authorization to currently verified renderer instance and current model residency, or use the cold budget. Invalidate it on unload, restart and uncertainty. Repeat retained and evicted same-model runs at a free-memory value between the two thresholds, followed by a different model. Preserve the measured release and abort/fallback checks. Use the configured VLM separately from the lighter 2B model when qualifying physical inspection.


### Physical executable receipts

All jobs below ran through the release binary with the installed models on the RTX 4070 Laptop GPU (8,188 MiB). The controller admitted them through the shipped Forge API. Real ComfyUI history supplied the echoed graph. Independent decoders opened the files, both MP4s were fully decoded with FFmpeg error escalation, and SHA-256 was recomputed from each file. For every output, the decoded facts and recomputed digest agreed with the media record and finality mapping.

| Physical job and queue ID | Effective and decoded media | Seed | Admission free / required MiB | Seconds / sampled peak MiB | SHA-256 |
|---|---|---:|---:|---:|---|
| 4B square, cold `35b1701353` | 1024×1024×1 | 640939928 | 6710 / 5120 | 40.1 / 5656 | `2c45c25d156ea3edac30ab67b8aff662a2a6eefe8aae5c67207974fc019236ef` |
| 4B square, retained `80dfc1edac` | 1024×1024×1 | 1172745967 | 3498 / 1280 | 29.3 / 5837 | `9faf535cd416ed457a4fb4790b4324dcf0355a4c3ce831350611207485311bb1` |
| 4B Guided with default VLM `17d7590b97` | 1024×1024×1 | 1588264503 | 6593 / 5120 | 93.7 / 5655 | `53906ff52c5dceaceab56fc02cd0efe97f55cabd385c09458597aa251e085c79` |
| 9B normalized portrait `6f9b22c86b` | 896×1280×1 | 655606487 | 6608 / 5632 | 264.1 / 7274 | `4b0794c79f14394282189228253ca0604317d66ffc117cba1892ca1f17deb268` |
| Wan A14B wide `caf1b167ff` | 832×480×81 | 698578128 | 6596 / 5632 | 350.3 / 6694 | `0bf24997933ecd022faba0b4ebbe22762d155a73dfb9203fa7f55b3e32a10f9d` |
| Underlying Wan clip from the same submission | 832×480×81 | 698578128 | — | — | `3c2f5a105d6754977f89e124d98c4d7a87cf8abc5839a69001fb2a4b6829c64e` |
| 4B before intervening eviction `2e71ce91e1` | 1024×1024×1 | 872299680 | 6757 / 5120 | 45.8 / 5607 | `aecf6892c5c5a4da822a0e8873c90343d9e9e3bf92867ce25ecb423bbce90f6d` |
| 4B following eviction `1b8f8e8fa8` | 1024×1024×1 | 620778936 | 6639 / 1280 | 41.2 / 5627 | `e37f620600a5fa207b99908e532e16602e7479a8953304d80083c0676fd1669c` |
| 4B with 2B inspection `d19a538b7c` | 1024×1024×1 | 831177274 | 6668 / 5120 | 88.2 / 5597 | `d8e5ed17d60c19bcb8019898015bf71f4016db54ae125d7e730be517f131c7bf` |
| 4B after 2B inspection `6dfaaf31d0` | 1024×1024×1 | 418836693 | 6702 / 5120 | 40.2 / 5539 | `17f969e0f04772764070d0ea3d8a6eb01138f940143aa14c2e0b50bcfdc0876e` |
| 4B repeat default VLM `96a0daa48d` | 1024×1024×1 | 611077727 | 6719 / 5120 | 88.8 / 5554 | `2022395203a846d19bf33ca007947179490dbf3c5034a49ee0546cd601e9dc52` |

The 4B weights were `flux-2-klein-4b-Q5_K_M.gguf`, the 9B weights were `flux-2-klein-base-9b-Q4_K_M.gguf`, and the Wan receipt identified `Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf`. The normal retained-model pair used distinct seeds. ComfyUI logged fresh model loads on the first job and none between the second prompt and its completion. A visual review of the Guided square and the 9B portrait found a red vessel to the left of a brass-colored lamp in both. The Guided receipt preserved the daylight lock and correctly left it uncertain after the VLM timeout.

The Wan job used the first square still as its explicit starter. The post-render starter SHA-256 matched the original still (`2c45c25d156ea3edac30ab67b8aff662a2a6eefe8aae5c67207974fc019236ef`). The joined output and underlying clip each decoded through frame 81. Frames 0, 20, 40, 60 and 80 showed the red vessel and lamp remaining visible. A hand holding a transparent vessel entered the scene despite the request for a slow camera move. The recorded inspection verdict was **Some requirements uncertain**. This sample establishes a specific motion-adherence limit.

The independent eviction trial used one desktop worker and two 4B jobs. After job one completed and before job two became eligible, the owner controller unloaded its own private ComfyUI. A fresh device sample read **6,659 MiB free**. ComfyUI subsequently logged new loads of the text encoder and Flux2. Nevertheless, the packaged worker admitted the second job as **verified_warm_reuse** using a 1,280 MiB requirement at 6,639 MiB free. This real run had adequate cold capacity. The controlled 2,000 MiB run separately proves that the false classification can change a dispatch decision.

For the independently requested 2B comparison, the real Ollama log reported **29/29 layers offloaded to GPU**. The packaged app's `qwen3-vl:2b-instruct-q8_0` chat still timed out at its 45-second deadline. Inspection recorded uncertainty; post-VLM unload reported 6,691 MiB free. The implementation team's reported successful 2B chat was not reproduced in this cold packaged run. Rendering resumed after that unload.

A repeat default-8B run in the second private environment also timed out at 45 seconds, preserved its PNG, recorded uncertain semantics, and reported 6,550 MiB free after unload. The render, release and subsequent renderer operation succeeded. Neither default-model run produced a successful semantic response.

## Original independent register, 01–23

Status applies to the behavior named in each row. There are **12 CLOSED, 6 OPEN, 3 MITIGATED and 2 DEFERRED**. No new P0 was observed. Eight backend files changed since RC7. The UI, icon assets, ownership primitives and reference store were unchanged in that diff. Tests of their current callers and the newly changed queue still matter.

| ID | Original severity | Status | Tested boundary and remaining scope |
|---|---|---|---|
| 01 | P0 | CLOSED | Shipped process and renderer ownership gates. Source and archived regressions exercised stale ownership, shared service, mismatched endpoint and denied global operations. Physical cleanup used an owned private child. The conclusion covers shipped callers. |
| 02 | P0 | CLOSED | Presenter removal, managed output publication, registry and deletion. Source/archive tests covered external files, substitution, links and lock contention. Binary voiceover collision preserved the unregistered original's bytes; staging, scene and archive controls used disposable originals. |
| 03 | P1 | CLOSED | Picker, reference staging and settings allowlist. Archive Forge continuation refused the unbound legacy ending with zero admissions. The source regressions exercised selection and bridge restrictions. |
| 04 | P1 | CLOSED | Local engine loss and paid provider selection. Source UI-controller and service tests retained local choice and required explicit paid authorization. No paid service was contacted. Finding 10 concerns dispatch after an ambiguous admission. |
| 05 | P1 | MITIGATED | Normal Forge options reach physical inspection, including the Guided lock and default 8B request. Ordinary still routing in `desktop_studio.forge_go` still passes `use_llm=False`. Scope any claim of automatic local text-LLM planning on this path. |
| 06 | P1 | CLOSED | Archived Forge refused a missing starter and five locked inputs for four slots. Starter plus two references reached three graph inputs and inspection fingerprints. Real Guided lighting and Wan starter were exercised. Visual identity fidelity remains ungraded. |
| 07 | P1 | CLOSED | Intent compilation preserved exactly 11 red mugs, exactly one vase, and both operands of left-of. The reference job kept rear orientation and count in its typed inspection contract. |
| 08 | P1 | CLOSED | A lone scripted VLM claim on geometric shapes could not certify the nonexistent vase/lamp relationship. Changed output, references and removed membership invalidated labels in the tested public paths. Missing graph proof remains open under 13, and preferred revision under 09. |
| 09 | P1 | OPEN | CorrectionCoordinator and desktop inspection caller selected ineligible revisions, including omitted mandatory evidence and wrong geometry. |
| 10 | P1 | OPEN | Worker refused blind replay of an acknowledged submission, but restarted and dispatched a batch explicitly reported indeterminate. Interrupted cancellation left stale SQLite authority. |
| 11 | P1 | CLOSED | Correction lifetime budgets, stop and durable charging. Zero video and exhausted image budgets produced zero attempts; stopped broker refused a new charge after reopen. Checkpoint failure stopped further execution. |
| 12 | P1 | CLOSED | Source and archive regressions exercised FLUX masked builder and model-specific Wan corrective routing. Masks remained explicitly supplied. Physical 5B corrective quality and autonomous mask generation are unverified. |
| 13 | P1 | OPEN | ComfyUI graph equality, frozen effective contract and public inspection revalidation. Genuine square contracts now agree. Typed contradictory graphs and missing persisted proof still pass different layers. |
| 14 | P1 | OPEN | Resource manager now measures useful cold headroom. Cached renderer identity and a retention preference can incorrectly qualify a cold job for the warm budget. |
| 15 | P1 | CLOSED | Script broker, capability negotiation and `_script_submit_job` source/archive regressions exercised model-specific service dispatch. A complete real-GPU Script inference was outside the physical trials. |
| 16 | P1 | OPEN | Binary refused invalid bytes, wrong kind, nonfinal entries and failed histories. It still published a decodable eight-frame result as complete under an 81-frame render contract. |
| 17 | P1 | MITIGATED | Real host Bubblewrap/prlimit regressions passed, including child teardown and bounded output. Inside the outer namespace the packaged UI showed sandbox unavailable. Archived AF_UNIX bind succeeded at 60 path bytes and failed at 110. A short private temporary directory is a verified workaround. |
| 18 | P1 | OPEN | SQL admission, checkpoint binding and recovery enumeration. Ordinary truncation is recoverable. Three damaged-record combinations left admitted IDs absent from both queue and history. |
| 19 | P2 | MITIGATED | Positive staging/pin persistence and reopened Character Profile fingerprint passed. `DesktopAPI._release_job_staged_pins` can swallow an unpin failure. Reconciliation remains necessary for stale pins. |
| 20 | P2 | CLOSED | Source regression suite exercised swap sampling at varying intervals and GPU environment precedence. A changed threshold persisted across a profile restart. No multi-hour thermal or swap endurance claim. |
| 21 | P2 | DEFERRED | Packaged module inventory omits the A1111 adapter. Translation coverage is source-only. Packaged A1111 must stay outside the release claims. |
| 22 | P2 | CLOSED | Startup and idle cloud-balance source tests passed. Packaged offline UI used only its private network namespace. Live provider billing was outside this review. |
| 23 | P3 | DEFERRED | Coordinate clamping and explicit mask provenance remain documented limitations. The earlier localization samples do not qualify general autonomous object localization. |

## P2 decisions reserved for the owner

| Scope | Independent evidence | Decision required before a later clearance |
|---|---|---|
| Reference-pin reconciliation | Reference fingerprints and retention survive restart. Failed unpin can leave a stale pin. | Accept conservative retention and an explicit reconciliation workflow, or require durable retry. |
| Script temporary path | 60-byte Unix socket path bound successfully; 110-byte path failed. Live sandbox tests passed with a private short path. | Accept the short temporary-path requirement with a startup diagnostic, or require the broker to choose a sufficiently short private path itself. |
| Packaged A1111 | Translator absent from the candidate archive. | Exclude packaged A1111 from acceptance and support claims, or qualify a future build that actually ships it. |
| Reference import retry | With a preoccupied provenance destination the first import was rejected. Retry said already imported while the listing still contained zero items. The protected provenance bytes were preserved. | Require index/provenance reconciliation on retry, or explicitly accept the incomplete retry behavior and document recovery. A successful retry message alone cannot establish import. |

None of these owner decisions waives an open P1. The 8B timeout is an additional qualification limit on default-model semantic inspection. Keep the fallback/uncertainty visible; rerun the normal default VLM path if successful 8B inspection is claimed.

## Compatibility, rollback and retained evidence

In a temporary profile, two separate application-API processes saved and reopened a Character Profile and its reference fingerprint, an isolated settings threshold of 0.77 and a History item. All 22 entries of the legacy backup checksum file verified. Restoring the preserved executable into disposable storage and selecting it via the launcher's legacy rollback switch opened the old UI with one library item and zero JS errors. Checksums of the settings, profile, history and reference were identical before and after that launch. This verifies rollback for the exercised data. Interrupted production work, arbitrary schema combinations and all historical user profiles were outside that test.

Production executable SHA-256 was `8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893`; its full tree was `c2d2da88e9324ea552cbec539e901ce3219050ff115c37341c193e26d6c876fc` across 42,705 entries. After the physical trials, the independent walker again matched the complete RC8 and production digests. The RC5–RC7 executables, owner settings, installed launcher, Desktop shortcut and ffplay shortcut matched their earlier checksums. Tests used newly generated media. The existing installation was never switched.

The retained workstation evidence directory is `/home/jd/rc8-check.MNvi2Y`. Each binary-fixture log identifies its private home on the first line. Its `home/observation.json` includes the executable path, POSTs, polls, per-boot queue/History and receipt hashes. Extended SQLite cases also record grants, hold flags and checkpoint states. The readable drivers and independent measurements remain alongside these files.

| Evidence | Local driver and receipts |
|---|---|
| Candidate and rollback | `identity.json`, `inventory.py`, `trees.log`, `preservation.pre`, `backup.log`, `rollback.log` |
| SQL and recovery | `queue8.py`, `q-*.log`, `wireloss8.py`, `wireloss8.log`, `terminal*.log` |
| Graph and final media | `history7.py`, `extra8.py`, `graph.log`, `typedgraph.log`, `missinggraph.log`, `videolength.py`, `only8.log`, `full81.log`, `media.log`, `film.log` |
| Inspection and correction | `present8.py`, `presentation.log`, `desktop-correction.py`, `desktop-correction.log`, `correction8.log`, `genuine.log`, `correction-fault.log`, `budget.log`, `stopbudget.log` |
| GPU and executable UI | `physical8.log`, `owned-home/fourth/history/`, `owned-tmp/ollama4.log`, `extra-physical.log`, `evicted.log`, `coldlow.log`, `switched9.log`, `delayed8.log`, `ui_probe.log` |
| Automated and scope controls | `suite.log`, `host.log`, `embedded.log`, `lock.log`, `import-retry.log`, `socklength.log`, `refs-reject.log`, `refs-keep.log`, `contracts.log`, `vlm.log` |

**Owner handoff.** Keep the existing production installation. Limit engineering work to the five failed controls and the partial-video completion check above. Submit a new immutable executable and full-bundle digest. Repeat the listed negative and positive controls against those bytes, including physical eviction, before deciding the P2 scope options.
