# Avatar V2 video workflow corrections

**VIDEO_WORKFLOW_BLOCKED** pending physical generation and visual acceptance. The review build exercises local references, explicit keyframe approval and prompt-preserving video planning. An owner-observed unwanted subject or surface remains a visual failure even when the video decodes and the submitted graph matches the receipt.

## Candidate and authority

| Item | Evidence |
|---|---|
| Baseline | `rc8-p1-remediation` packaged source `20fee2210f50d9f137e2e4204f57181795bc8894` |
| Review branch | `review/video-workflow-corrections` |
| Implementation and tested source | `4dd2b8e4e10c766f6c68f5ac7847e0f7e7ad6ce5`; includes workflow implementation `36bdbb00bf95c5ee8e8cb37ad4a5661063dddf96` |
| Isolated candidate | `/home/jd/avatar_video_checks/final-dist/AvatarV2/AvatarV2` |
| Executable SHA-256 | 373178082f53f2e3df815991cec78626c4bda0687fe21ec916847d702233e314 |
| Bundle | `6c9868fbfdc23a21cad0cba1eeaee6c370ba538300334dff0e89aaf45e10b17a`, 42,720 entries; algorithm in the JSON receipt. |
| Correspondence | Compared the eight changed Python modules compiled from the checkout against the candidate's embedded PYZ code objects. Compared the packaged HTML byte-for-byte. Icon source tree matches the baseline. |
| Incumbent | The running preview resolved through `/proc/154852/exe` to `/home/jd/avatar_rc8/dist/AvatarV2.rc8/AvatarV2`, SHA-256 `dadf517661ebd846b8b73338c3aaadb69349c9fe4c05e7c119d11649f42ef8d4`. |

Reviewed the independent RC8 clearance at `d5ce313e0979d977538e476d3e71dad8ccf75bb0`. Its six P1 findings remain open: 09 correction eligibility, 10 uncertain dispatch, 13 graph and inspection evidence, 14 warm GPU admission, 16 short-video completion and 18 damaged admission recovery. The controlled successes below cover specific video product paths. No promotion, shortcut switch, model installation, paid API, push or merge was performed.

## Owner incidents

**Three mugs and a lamp.** Preview job `2c340593dc` and renderer history `74d23707-9f7d-49a0-8132-f594ece50389` agreed on the submitted graph, SHA-256 `098c86dae107c74b4f351e2d71f9ebea527189fe42a9912cd63ffd99bf67f2b5`. Its sole starting image matched the owner's prior still `d5835ed50c`, SHA-256 `5cc5a0c1246322839c63e1ee057b574e0ee40aab470ce53fcd8c2bd4b6435b74`. The job used Wan 2.2 A14B Q4_K_S, seed 1936662971, 832 × 480, 81 frames. I sampled the saved video at one-second intervals. The opening shows the tabletop, hair appears behind the notebook at 1 s, and a face is visible at 2 s. Owner media were read locally. The repository evidence contains synthetic fixtures only.

| Hypothesis from the brief | Evidence and conclusion for that job |
|---|---|
| A · static presenter template | Confirmed destructive editor behavior in baseline source. Its presenter sequence is absent from this submitted shot. |
| B · stale presenter shot | The submitted action starts with the owner's camera push and exclusions. No additional presenter shot appears in the graph. |
| C · wrong character references | The graph consumed the sole starter. No supplemental character view was bound. |
| D · compilation or negative loss | **Confirmed.** Make's `_local_wan_item` appended generic instructions for blinking, breathing, facial expressions and head movement. Node 8 included those alongside “No people, hands.” Node 9 used only the generic Wan negative. |
| E · wrong starter | Recorded and staged starter hashes match the prior mugs image. |
| F · Wan hallucination | The model's contribution is unresolved. The original graph contained conflicting cues. A matched physical render with corrected inputs is still required. |

**Tape-like detail after a wardrobe change.** The owner reported this separately. Recent completed Make-scene jobs `05f835020a`, `a2cf6ff8e7` and `b17fc3d6a1` are a likely matching sequence. The submitted graphs from the live renderer contain no tape instruction. The middle job uses a general clothing-change instruction, with the old app's appended facial-motion text. The exact shot and frame containing the reported artifact were not confirmed. Neither model invention nor a conditioning-image defect can be assigned as its cause from that evidence. No private prompts or sampled wardrobe footage are included here.

A separate, reproducible application defect affected removal edits. With “Remove the paper sleeve from a glass jar. Reveal clear glass,” expanding the next shot repeated the removal imperative even though its first frame would already show the result. Two new regressions failed before correction. Continuations now hold the result, carry an explicitly described final appearance forward, retain prohibitions, and preserve a specifically requested replacement. The fallback never infers what a concealed surface should look like. This synthetic finding does not establish the cause of the owner's wardrobe artifact.

## Workflow and conditioning

| Selected inputs | FLUX.2 graph | Wan 2.2 graph and receipt |
|---|---|---|
| One explicit starter, no supplemental views | Bypassed | First shot consumes `INIT_IMAGE`. |
| No supplied picture | One starter generated from Shot 1 | A validated FLUX starter automatically enqueues Wan. A user approval step applies to multi-view preparation. See the [routing investigation](AVATAR_V2_VIDEO_ROUTING_REGRESSION.md). |
| Starter plus selected views, or views alone | Up to four active images total. Actual `REF_IMAGE_n` slots are checked against selected fingerprints. Each source gets positive and negative reference-latent branches. | Wan receives the approved keyframe. Supplemental photographs do not directly enter its graph. |
| Saved set larger than the graph budget | Full set remains reusable. A job over budget is refused. The owner can deselect individual unlocked views. | No Wan dispatch until the selected preparation is complete and approved. |
| Optional ending picture | Kept separately from the four conditioning slots | Only the last shot receives `LAST_FRAME`. The shipped Wan I2V templates can be upgraded to `WanFirstLastFrameToVideo`. An incompatible graph raises an error. |
| Subsequent shots | No new FLUX job | Actual last frame of the preceding clip becomes the next `INIT_IMAGE`. The receipt records its digest and predecessor. Joining drops one duplicated boundary frame. |

Both editors use the same planner and video submission service. Local files and My Stuff support primary and final frames plus front, back, side, three-quarter, detail, environment and other saved roles. Supplemental pictures can be reordered, locked, deselected and removed. Saved sets retain fingerprints. Queue admission pins staged graph inputs. Graph selection, excluded views, keyframe approval, predecessor and actual conditioning slots are available in job records. A missing or changed selected source blocks approval. The current editors show pipeline and total time before submission; filling a plan has no queue side effect. The older single-purpose programmatic photo-first API keeps its existing continuation behavior for compatibility.

## Shot expansion example

Previously, filling a full video replaced the scene with twelve presenter actions, including standing and waving. Given the following Shot 1, the conservative planner produces three shots. The original text stays intact.

1. A slow camera push toward three red mugs on a wooden table. A brass lamp stands to their right. Keep everything stationary. No people, hands, pouring or new objects.
2. Continue the approach at the established pace from the preceding framing. Keep the established scene: three red mugs on a wooden table. A brass lamp stands to their right. Keep everything stationary. No people, hands, pouring or new objects.
3. Ease to the closest framing along that same camera path. Keep the established scene: three red mugs on a wooden table. A brass lamp stands to their right. Keep everything stationary. No people, hands, pouring or new objects.

Local prompt intelligence can choose an ordered prefix of safe camera phases. Free-form model text cannot enter a shot. The planner retains explicit typed requirements, source clauses, lock data, prohibition terms and frame relationships. Ambiguous instructions yield a short conservative continuation. Existing multi-shot drafts are preserved. On a private CPU-only Ollama server using the installed `qwen3:8b`, the cold request exceeded the eight-second budget and used the deterministic three-shot fallback. Valid model selection was exercised with a controlled response. A successful live model-selected plan remains unverified.

## Regression results

| Scenario | Tested boundary and observed result |
|---|---|
| 1 · one picture | Direct 5B service admission created one Wan item. The supplied primary bypassed FLUX. |
| 2 · multi-view character workflow | Front/side-equivalent image inputs entered two FLUX reference slots and four reference-latent nodes. The actual HTTP fixture verifies selection, staging and graph wiring. Character likeness still needs a physical render. |
| 3–5 · object-only, no people, no new objects | Captured A14B positives preserved the owner instructions and contained no added presenter motion. The negative branches contained people, hands and new objects on both shots. |
| 6–7 · manual drafts and empty Shot 1 | Source tests rejected an empty first shot. The packaged editors preserved manually edited shots and left the queue untouched during expansion. |
| 8 · local intelligence | Invalid phases, malformed replies and unavailable model used deterministic continuations. A valid restricted reply selected a phase. Cold local CPU behavior is recorded above. |
| 9 · unsupported locked inputs | Over-capacity selections and an unsupported end-frame graph were explicitly refused. A saved five-supplement set plus endpoints survived reload. |
| 10 · missing or changed files | Changed bytes at the same path and a missing selected file blocked the public service. Unapproved preparation could not enqueue video. |
| 11–12 · continuity, model, geometry and join | The packaged worker posted FLUX and two Wan graphs. Both fixture clips decoded at 832 × 480, 81 frames each. Joined result decoded at 832 × 480, 161 frames. The second shot used the extracted frame's hash. These clips contain fixture pixels. Recorded results validate media flow and geometry, not visual identity. |
| 13 · optional final frame | First submitted Wan graph used start-only I2V. Second used first/last conditioning. The same distinction appeared in their inspection reference records. |
| 14 · cancel and restart | A separate job was cancelled before dispatch. Its durable result was cancelled. Preparation finished in one binary launch; two Wan shots ran in another after explicit approval. Exactly three renderer POSTs were observed in this normal fixture. |
| Completed removal | Neutral jar-and-sleeve case preserved the final appearance, protected requested exclusions and did not replay the removal imperative. A deliberately requested tape replacement remained allowed. The second actual Wan HTTP positive retained “clear glass” and omitted the removal imperative. The negative retained labels, tape, bands and new objects. |

Full source suite: 542 passed, 5 skipped, 1 warning in 95.71s. Five skips concern nested Bubblewrap/prlimit isolation inside the already-isolated test namespace. Packaged GTK/WebKit tests ran on Broadway with private application state, isolated network, and no provider credentials. All four views loaded with zero recorded JavaScript errors. Both scene galleries, manual-shot preservation, source-based expansion and actual model-selector visibility passed.

The packaged worker fixture uses the public scene service from the identified source to admit work, suppresses its worker, and starts the actual frozen executable to recover, stage, submit, inspect, join and persist. The model-installation probe, renderer HTTP service and positive GPU readings are fixtures; FFmpeg, image decoding, desktop process, SQLite, staged files and history receipts are real. Earlier test iterations caught an obsolete template assertion, an unintended legacy-bridge behavior change, and per-shot inspection evidence listing the ending picture on the first shot. The bridge compatibility path and reference evidence were corrected. A 162-frame fixture expectation was corrected after confirming the joiner's explicit one-frame trim.

## Physical evidence and remaining acceptance

Real RTX 4070 telemetry read 7,130 MiB free versus 5,120 MiB required for flux2_4b, 7,130 MiB free versus 5,632 MiB required for wan22_a14b, 7,130 MiB free versus 4,864 MiB required for wan22_5b.. Earlier checks refused cold admission at 734–2,544 MiB free. On the final read-only check, 7,130 MiB free passed the cold headroom thresholds. No inference was dispatched by this measurement. The routing failure was already conclusive in unit and packaged fixtures. The owner's running renderer retained its resources. No new physical FLUX or Wan inference was performed for this change. An 81-frame render and graph echo alone cannot establish identity, camera continuity, absence of people, or absence of an invented surface.

For separate visual product acceptance, when the workstation naturally has enough free VRAM and the owner authorizes that run, use the isolated candidate with disposable state and media. Run one matched A14B mugs clip with the saved start image and a recorded seed, one front/side character preparation followed by an explicitly approved two-shot video, and one neutral sleeve-removal sequence with a known final frame. Inspect the original, approved keyframe, frame immediately before and after each transition, and the full joined clip. Record the submitted graph, actual frame hashes, output geometry and human observations. If an unwanted subject or material persists, record its first timestamp and compare it with the preceding start/end references before changing the prompts or model.

## Implementation and reproduction

- `avatar_v2/scene_planner.py` and `avatar_v2/video_scene.py` implement shared planning, role-aware routing, receipt validation and approval.
- `desktop_studio.py`, `js_bridge.py`, `subject_references.py` and `ui/index.html` connect both editors, profile persistence, model labels and preflight estimates.
- `providers/comfyui.py`, `workflows_builder.py` and `render_queue.py` enforce reference digests at staging, endpoint capability, and actual frame provenance.
- Focused source tests live in `tests/test_video_workflow_review.py`, `tests/test_offline_builder.py` and `tests/test_simple_ui.py`. The separate-process HTTP and join fixture is `tests/packaged/video_scene.py`.

The synthetic requests, exact model filenames, canonical graph hashes, seeds, independent media measurements and package identity are preserved in [the workflow evidence](video_workflow_evidence.json). Private scratch receipts and build logs are under `/home/jd/avatar_video_checks`.

## Model choices after the owner review

Review build `cb2501a07a187a822f5dccf5be484ab55f52a040` uses Klein 9B Base for new photos and generated video starters. Both editors show only 9B for this role. The Script broker and intelligent planner also refuse a new explicit Klein 4B request. The old descriptors remain available for saved job interpretation. The setup script no longer requests the 4B diffusion weights or their encoder. The review used the existing model files without altering them. The application identifies the installed Klein 9B Base weights as non-commercial. [Model and routing receipt](video_image_model_retirement.json)

The recorded Wan graph loads the high- and low-noise A14B Q4_K_S experts with their four-step Lightning adapters. The other installed video checkpoint is 5B Turbo. Wan reports 27B total parameters for A14B with 14B active per step. This already places the tested video on the larger of the two installed models. [Wan 2.2 architecture](https://github.com/Wan-Video/Wan2.2)

The owner observed an unwanted material appearing after a removal instruction. A hypothesis worth testing is that accelerated sampling contributes to the artifact. A local comparison can use the installed experts in the four-step Lightning workflow and a validated standard-sampling workflow with the Lightning adapters omitted and the corresponding base schedule and guidance restored. Use the same disposable start frame, a neutral removal instruction, seed, dimensions and clip duration. Compare the corresponding frames for the intended removal, invented replacement objects and preservation of the surrounding scene. Record elapsed time and peak VRAM. No physical quality comparison ran during this routing investigation.

A higher-precision A14B experiment could use the Q5_K_M expert pair. It keeps the same parameter count and needs about 21.6 GB of additional weights. The model filesystem had about 31 GiB available, so the pair would leave less than the setup script’s default 15 GiB reserve. The transfer also exceeds the owner’s 1 GB stop threshold. A higher-parameter still-image candidate, FLUX.2 [dev] 32B, has a 64.4 GB upstream checkpoint. Neither candidate was installed or offered as a working model. [Wan high-noise weights](https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/tree/main/HighNoise) · [Wan low-noise weights](https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/tree/main/LowNoise) · [FLUX.2 dev weights](https://huggingface.co/black-forest-labs/FLUX.2-dev/tree/main)

The owner also reported that Runway credits disappeared from the lower-left panel. This remains a pre-deployment follow-up. No provider call was made to investigate it here.
