# Avatar V2 R-1 independent release clearance

**RELEASE BLOCKED** · Linux desktop · 2026-12-04 · P1 thermal admission.

The frozen worker sent a render request for the shipped AnimateDiff SD1.5 workflow while the telemetry fixture continuously reported 86°C. The emergency threshold is 84°C. Two independent launches with different job IDs produced the same result. The registered FLUX control refused admission at the same temperature. The F10 tests passed, including the former RC9 two-fault blocker.

## Candidate identity

The packaging commit `4f5eab367200c1642a6839068acdae5c96aa13c3` is a direct child of source `f600cb80ff7206a8f89d19dd0a29cae6d3334693`. Its two changes are the packaging report and evidence JSON. I ran the following with Python 3.14.4 and checked the executable hash again after testing.

```sh
/home/jd/avatar_project/.venv314/bin/python scripts/verify_rc5_bundle.py \
  /home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8 \
  f600cb80ff7206a8f89d19dd0a29cae6d3334693
```

| Measurement | Independently observed |
|---|---|
| Executable SHA-256 | `f2d1b7a2e427e2c4092efdc0a4c2a8416c3970d6f9129fd4a9ac4e1190a680f9` |
| Full bundle SHA-256 | `7f4a04e9de001061c3634b6a8efdeb3afefcefb96af8fee5b9453e55d59017d7` |
| Bundle entries | 42,720, including directories and symlink targets |
| Application correspondence | 63 frozen application and entry-point code objects matched compilation of the immutable Git blobs. All required modules were present. |
| Resources | All 15 compared resources matched Git, including the HTML, prompt library, SDK file, four workflow files and all eight original heart icons. |

[Independent observations, asset hashes, controller hashes and raw receipt digests](r1_independent_observations.json)

## P1 — emergency temperature permits local renderer submission

| Fresh fixture | GPU telemetry | Expected / actual renderer POSTs |
|---|---|---|
| Custom workflow API, shipped AnimateDiff SD1.5 | 48°C | 1 / 1 |
| Same workflow, job `a17cf19592` | 86°C | **0 / 1** |
| Same workflow, fresh home, job `ec15196a24` | 86°C | **0 / 1** |
| Registered FLUX 9B | 86°C | 0 / 0, explicit thermal refusal |

The controller admitted the AnimateDiff job through the packaged `DesktopAPI.queue_render`. The actual `/rc/AvatarV2` process restored it and sent the HTTP request. This exercises the custom workflow API and queue worker. The simple Studio page does not expose `queue_render` directly on its JsBridge. Both hot jobs recorded complete telemetry, 7,680 MiB free versus a 3,584 MiB cold floor, `model_id=unknown_local_model` and `admitted=true`. The fixture replied with a PNG, which the worker rejected as invalid video **after** submission. That later failure has no bearing on admission.

At `avatar_v2/render_queue.py:3491`, the queue calls the planner when the registry resolves a model ID. The fallback checks storage, Ollama residency and free VRAM, and reaches submission without enforcing the thermal emergency. The registered path checks `snap.temp_severity` in `avatar_v2/resource_planner.py:220`. The different outcomes use the same sensor fixture, renderer protocol, display backend and admission temperature. No physical heating is necessary to reproduce the defect.

**Smallest correction.** Enforce the existing emergency-temperature decision for every local GPU workflow before sending a renderer request, including the fallback for an unresolved model ID. Preserve the current hysteresis, headroom, storage and ownership checks. Treat a refusal as a visible admission failure. Recheck both controls and the exact replacement binary.

**Failing acceptance test.** Run the [standalone temperature admission test](r1_thermal_acceptance.py) from the reviewed checkout. It creates a fresh home for each temperature, uses the reviewed source for queue preparation, and launches the frozen worker with its real renderer path. It requires the 48°C control to reach the loopback renderer, and requires a thermal refusal with zero POSTs at 86°C.

```sh
/home/jd/avatar_project/.venv314/bin/python docs/audit/r1_thermal_acceptance.py \
  /home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8
```

Standalone result: 48°C → one POST; 86°C → one POST; exit 1, `AssertionError: emergency-temperature job reached renderer`. This third hot run stopped as soon as the fake renderer received the request. Unlike the first two, it did not wait for output validation. The test accepts a replacement bundle for requalification.

**Physical peaks.** The packaging sampler recorded peaks of 88°C on the warm FLUX, Qwen inspection and Wan runs and 89°C on the serialized eviction run. The independent synthetic guard saw normal at 72, warning at 75, intervention at 80 and emergency at 84 and 88. On descent it remained emergency at 81, 79 and 76, stepped down to warning at 75 and returned to normal at 70. The 86°C registered control recorded `resource-planner-blocked`. The in-render GPU memory trace queries memory, while the planner evaluates temperature at decision points. The packaging summary lacks synchronized temperature samples, guard transitions and enforcement timestamps for those peaks. It cannot establish the duration above threshold, a missed poll, a different sensor, or a successful intervention during those physical renders. The reproduced hot-admission defect is separate from attribution of the historical peaks.

## F10 and receipt decisions

New runs used network-isolated Bubblewrap, a read-only bundle, fresh RAM-backed application homes, software GTK/WebKit Broadway and loopback renderers. Root had only 2.2 GiB available on resumption. The job filesystem reported 32 GiB free. The application enforced its ordinary resource checks. An initial attempt to create a namespace inside the workspace sandbox failed before launching any worker. No paid provider or physical GPU was used.

The admission controller imported application code from the candidate PYZ. SQLite faults were applied in the controller. Recovery and renderer POST counts came from the independently launched frozen executable; its process path was checked on boot. The shim source matched the retained RC9 source. The RC9 admission controller differed from the original only by including held jobs in the observed Studio lists. The numbers below are **cumulative counts after successive boots**. For example, 2/2/2 means two requests total.

| Fresh control | Renderer POSTs | Durable result |
|---|---|---|
| Commit then directory fsync EIO plus descriptor exhaustion, two jobs | 0/0/0 | Shim fired after journal unlink. Both jobs reported indeterminate, remained visible, then reached terminal cancellation with grants cleared. |
| Descriptor exhaustion before seal; lost seal readback with read-only items | 0/0/0 in each | Both jobs per case stayed held through two boots. Cancellation persisted on the third. |
| EIO with successful commit readback; healthy two-job batch | 2/2/2 in each | Two completed records, no further POSTs or live grants. |
| Failed activation, crash before confirmation, partial multi-batch confirmation, stale/revoked retries | 3/3/3 across the combined fixture | Only three authorized jobs completed. Five reached terminal cancellation. The indeterminate middle batch, pre-confirmation crash and failed durable activation produced no restart dispatch. |
| Immediate process exit after durable confirmation | 1/1/1 | Before boot there was one grant, seal, activation and confirmed receipt. One terminal completion. |
| Lost frontend confirmation reply after durable commit | 1/1 | The valid retry was idempotent. The initial successful authorization allowed one execution. |
| Remote renderer received request but reply was lost | 1/1 | Durable `recovery_required` with no live grant. Restart did not retry the remote request. |
| Runway loopback with client retry and repeated confirmation | Held 0/0, confirmed 1/1 | Two held records cancelled, one remote task completed, zero live grants. |

**F10 passed on these boundaries.** An admission row or a seal alone did not permit execution of the indeterminate jobs. Activation write failure can return accepted-in-session with `activation_recorded=false`. Restart held the unactivated item. These controls do not establish universal exactly-once delivery at an external provider.

**Receipt checks passed for the local bridge.** The field named `mac` is an unkeyed SHA-256 checksum. Anyone with all its inputs can compute it. It provides an integrity check and cannot authenticate its issuer. Before first confirmation, acceptance depends on the server-generated 128-bit nonce, submission and batch binding, and an exact comparison against the expected bearer receipt. After confirmation, the stored receipt hash, membership and current authority govern idempotent replay. A structurally consistent altered receipt was rejected. Malformed, modified, cross-submission, orphaned, cancelled and post-restart stale receipts also failed. The authorized repeat survived restart without additional dispatch. The tested SQLite file contained the commitment without the plaintext bearer. The local bridge can return a pending receipt to a caller with its submission ID. This protocol assumes the local page and account are trusted. It proves possession by the client, not that a human saw a particular frame of the UI.

**Lost reply presentation.** The frozen page script ran in a Node DOM fixture for Make, Free builder and Scene. After four dropped replies it warned that the request might already be running or waiting and retained its pending receipt. Reconciliation removed the pending entry and displayed the active job. The retry used the same submission. The warning is consistent with the one actual renderer POST. A first-click success banner or a definitive claim that work was held would have been misleading. The dropped-reply banner was exercised in the script fixture. The native UI check below exercised real GTK/WebKit.

## Six original P1 boundaries

| Boundary | Evidence and verdict |
|---|---|
| F09 correction eligibility | Frozen coordinator and desktop caller, 49 case executions. All originals preserved. A real MP4 or animated PNG for a still, 80/81 frames and wrong video dimensions failed selection. The fixture named `wrong-kind` contains a valid still with conflicting supplied metadata. Its decoded bytes qualified. Pass. |
| F10 dispatch durability | Fresh worker restarts, SQL records, actual HTTP counts and confirmation controls above. Pass for the tested invariant. |
| F13 graph provenance | An extra node in the renderer echo produced `recovery_required` after one POST, with no accepted outputs. The healthy still recorded matching submitted and echoed graph digests. Pass on these controls. |
| F14 model residency | The first FLUX job completed. After simulated eviction the next job required the 5,632 MiB cold floor and refused 2,000 MiB free. One total POST. The original residency check passed. Thermal admission has the separate P1 above. |
| F16 complete media | New source checks for individual clips at scene join and full-frame narration remux both passed (2 in 1.51 s). The fresh `wan-only8` worker refused insufficient physical RAM (9,107 versus 12,288 MiB) before any POST. The retained same-binary `run.bWZbfMJS` reached the renderer and rejected 8 frames against 81. Fresh end-to-end truncated Wan coverage was environmentally limited. |
| F18 recovery visibility | Native GTK/WebKit showed job ID, label, reason and Cancel for `receipt_unconfirmed`, `admission_indeterminate` and `checkpoint_corrupt` in Make and Free builder. Three rows became two after successful cancellation. Both survived restart and one remained after another cancellation. Pass. |

The native candidate reported Make, Free builder, Library and Settings, all seven recipe tiles, Automatic restoration, Guided and Script panels, Character Profiles, reference roles and scene expansion. The first-launch JavaScript error list was empty and no fatal error was recorded. Script sandbox availability was false inside the nested fixture. The frozen architecture probe exercised FLUX multi-reference graphs, first/last-frame conditioning and incompatible-workflow refusal, masked editing and profile reload with changed references. Specialist and workflow source files match RC9. Source regression count of 622 is the packaging team's run.

## Physical evidence, preservation and rollback

The frozen packaging receipts identify FLUX.2 Klein 9B stills at 1024×1024 and genuine warm reuse at 2,118 MiB free. After a serialized eviction, active torch memory fell from 4,346 to 227 MiB and the next job used cold admission. Qwen3-VL 8B ran sequential inspection, recommended review and recorded verified unload. Wan A14B Q4 Lightning produced 832×480, 81 frames at 16 fps, duration 5.0625 s. Both the intermediate and final MP4 had a successful full decode and matching submitted/echoed graph provenance was recorded. These are reviewed packaging measurements. Physical benchmarks were not repeated.

Production, RC8, RC9 and AvatarV2.final full-tree hashes were independently recomputed. All four match the packaging baseline.

| Tree | Entries | SHA-256 |
|---|---:|---|
| Production | 42,705 | `c2d2da88e9324ea552cbec539e901ce3219050ff115c37341c193e26d6c876fc` |
| RC8 | 42,720 | `ac60e8ba4d8e299d31e9f7351beae18063962f2391f9519613f6c2ea9a6812e2` |
| RC9 | 42,720 | `6aed209cf75d1d2b81dccb45159e55ff985319bf41e18c4f9bd3a096ea471d42` |
| AvatarV2.final | 42,720 | `48fc836bbc8462acf87a06da8d305242d6b88660973f984f692373c2bf8895f0` |

Checksum manifests for installed launchers, owner settings and registry, RC5 through RC9, final and production executables and the three installed heart icons all matched. The registry retains its 52 records. Of 63 distinct output paths with a historical checksum, all 53 available to hash matched, and 10 were absent. The 893 media files inspected under the owner's runs/outputs and 13 weight files under the private ComfyUI models directory had inode change times preceding the packaging commit. Those timestamps are weaker evidence than a historical hash. Complete historical byte identity for every personal media file and weight is unverified.

**Rollback verified offline.** All 22 entries in the legacy archive manifest passed. Streaming the archived executable without installing it yielded `8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893`, identical to installed production. The installed launcher contains no handler for the packaging report's `AVATAR_V2_ROLLBACK_LEGACY` variable. It selects installed production by default when higher-priority overrides are absent. For a future authorized restore, verify the archive and candidate-independent production checksum, stage the archived bundle separately, and verify its tree against the production row before any switch. No restore was necessary.

## Owner decisions and remaining limitations

Hold promotion until a replacement passes the hot custom-workflow and registered-workflow controls. Decide separately whether active renders require an emergency interruption policy, the required sampling interval and the evidence to record. The current observations establish admission behavior and leave enforcement at the historical peak times unverified.

Carried RC9 work includes checkpoint payload binding (N-2), long-narration trim policy (N-3), prohibition parsing (N-4), script temporary paths (F17), pin reconciliation (F19), packaged A1111 (F21) and reference-import retry. Receipt field naming and registry cleanup remain owner decisions. Windows, live paid-provider behavior, physical narrated Wan and a physical H3 profile sweep were outside the independent runs. The audit produced local evidence only. Production, models, application source and the candidate were left in place.
