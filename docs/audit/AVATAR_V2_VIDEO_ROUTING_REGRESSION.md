# Avatar V2 video scene routing regression

**RC8 has a reproducible automatic-continuation defect and a separate model-selector clarity defect.** A supplied starter went straight to Wan. Without a starter, the queue successfully rendered a FLUX still, applied a video-output requirement to that intermediate job, and failed it before it could enqueue Wan. The scene action never changed to photo in either reproduction.

| Candidate | Source | Executable SHA-256 |
|---|---|---|
| Original RC8 | `20fee2210f50d9f137e2e4204f57181795bc8894` | `dadf517661ebd846b8b73338c3aaadb69349c9fe4c05e7c119d11649f42ef8d4` |
| Review build | `4dd2b8e4e10c766f6c68f5ac7847e0f7e7ad6ce5` on `review/video-workflow-corrections` | 373178082f53f2e3df815991cec78626c4bda0687fe21ec916847d702233e314 |

The private diagnostic harness dynamically wrapped the real shipped HTML options and bridge calls, backend item builders and queue admission. A private HTTP server recorded the renderer's actual `/prompt` JSON. A GTK/WebKit process drove the packaged HTML with its packaged Python bridge and a native-picker fixture. The unmodified frozen executable recovered the admitted job in a separate process and performed actual dispatch, validation, continuation and history persistence. Model installation markers and healthy telemetry were fixtures. The server returned decodable CPU-generated media in each submitted graph's dimensions. No model inference was necessary to distinguish a routing error from a presentation error.

Instrumentation began at 17:25:01 UTC on 29 November 2026. First reproduction attempt began at 17:25:32 UTC. Both first-run fixtures had produced their root-cause evidence by 17:26 UTC. Subsequent runs added a full UI page reload and geometry-matched fixture media. Diagnostic wrappers injected by the test host are absent from the review branch and packaged app. The sanitized hop captures and exact graph bodies are in [the routing receipt](video_routing_evidence.json).

## Original RC8 trace

| Captured hop | A · starting picture supplied | B · no starting picture |
|---|---|---|
| Selected control / `forgeAction` | `scene` | `scene` |
| `forgeOptions()` | `action=scene, photo_model=9b, video_model=a14b, image=/home/test/outputs/front.png, vram_mode=balanced` | `action=scene, photo_model=9b, video_model=a14b, image="", vram_mode=balanced` |
| JSON received by `forge_price` and `forge_go` | Same action and both independent model IDs. Quote: 6 minutes. | Same action and both independent model IDs. Quote: 12 minutes. |
| Backend dispatch and admitted row | `_local_wan_item`, action `forge_scene`, engine `wan22_i2v_14b_gguf`, `wan22_i2v_14b_gguf_api.json`. Queue ID `4d6c57fef2`. | `_forge_photo_item`, action `forge_scene`, engine `flux2_txt2img`, `builtin:flux2_txt2img`. Queue ID `8c6187d2ca`. |
| Continuation state | No starter continuation. The chosen image fingerprint reached Wan. | Durable `runtime.forge_scene` contained the original shot, `video_model=a14b`, and `vram_mode=balanced`. |
| Renderer graph / model loaders | One Wan POST. `Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf` and `Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf`; `WanImageToVideo` consumed the selected starter. | One FLUX POST. `flux-2-klein-base-9b-Q4_K_M.gguf`, `Qwen3-8B-Q4_K_M.gguf`, `flux2-vae.safetensors`. Zero Wan POSTs. |
| Queue, QA and final media | Done/complete; `_candidate_qa` joined the clip and a decodable scene video was available. | Error/failed; “ComfyUI video job completed without producing a readable final video file.” No continuation result, no Wan child, no final video. |
| After submit / Forge refresh / full page reload | `scene / scene / scene`. Full reload cleared the unsaved starter and reset the starter model to `4b`. | `scene / scene / scene`. Full reload reset the unsaved starter-model choice to `4b`. |

The display-name hypothesis was tested directly. Baseline `forgeOptions()` reads both selectors for a scene, assigns them to separate JSON fields, and emits `video_model`. In `desktop_studio.py`, both pricing and submission resolve a missing or unrecognized legacy video ID to `a14b`. Neither resolves it from `photo_model`. The actual render names come from `offline_builder.PHOTO_MODELS`, `local_engine.VIDEO_MODELS`, `local_engine.MODELS` and their workflow placeholders. The new scene service rejects unsupported IDs.

## Correction and retest

1. **Output type.** In `RenderQueue._execute`, the video requirement now exempts only the known `builtin:flux2_txt2img` starter carrying a scene continuation. Its image decode and final-media checks still apply. Wan children remain subject to video validation. The shared action label alone was insufficient to distinguish the two job types.
2. **Automatic continuation.** With no selected pictures, both editors request an automatic FLUX starter and Wan continuation through the existing `_candidate_qa → _forge_continue_scene` path. The new path checks the starter's image fingerprint and echoed graph before admitting Wan. Multi-view preparation still requires explicit keyframe approval. A supplied primary with no extra views still bypasses FLUX.
3. **Presentation.** The selectors are labeled “Starter image model” and “Video generation model.” The supplied-primary route hides the starter selector. The photo action hides the video selector. Pipeline text and estimates describe the active stages. Free builder scene results filter out intermediate stills.

| Review-build observation | A · supplied | B · automatic starter |
|---|---|---|
| Admission | `c695e84d78` · Wan | `3999ec0eb4` · FLUX starter |
| Native worker | One Wan POST, no FLUX POST | First FLUX POST completed; QA returned `scene=queued`, child `184d0438db`. A second POST submitted Wan. |
| User-visible result | One joined video, 480 × 832, 81 frames | One joined video, 480 × 832, 81 frames |
| Starter selector in the active video editor | Hidden; Wan selector visible | Visible as “Starter image model”; Wan selector visible |
| Confirmed Wan input hash | `57dc71f658667bf4765f70bda18638d06a90fbc3b9dbfa50914edad4a4c333d7` | `46c85dfc44a21fe9d063d6802f549487ac20e760aea658f52104b8256cd2b292` (matches completed FLUX output) |

The child request and graph receipt retain the prompt, Wan identifiers and generated starter fingerprint. The GUI selected `scene` before and after submission, refresh and page reload. The completed starter has its own labeled receipt and enqueues a distinct Wan job. Only the joined video is offered as the scene result. A fresh whole-page reload resets unsaved form choices; no persisted job was rerouted by that reset.

## Verification limits

542 passed, 5 skipped, 1 warning in 95.71s. Two source regressions select Klein 9B and Wan A14B, then exercise each starter route. The original source test constructed a starter and manually invoked its continuation, bypassing the failing queue validation. The separate-process binary test exposed that difference. The first new A assertion expected a registry ID in the runtime engine field; the captured registry-to-engine mapping corrected the assertion. The B expectation for uninterrupted automatic continuation failed before the fix.

Unit and exact-binary evidence isolated the cause. No physical inference was run for this routing investigation. The permitted two-second 480p physical exception was unnecessary. No model download, paid call, shortcut change, merge or promotion occurred. This correction leaves the six independent RC8 P1 release blockers open. Semantic clothing-edit and still-life fidelity remain separate physical acceptance questions.

The routing and automatic continuation fix is commit `77512c223c2a450df5bfffa8d880eac464539400`. The visibility fix is `6782a63798805fc25406bc04addbcdf8105d1cb7`. Commit `4dd2b8e4e10c766f6c68f5ac7847e0f7e7ad6ce5` adjusts the self-test to use layout width. Broadway returned a negative bounding-rectangle width for a visible control; the separate GTK driver used offsetWidth and directly confirmed the display state. An intermediate packaged test showed that the grid display rule overrode the HTML hidden attribute. The final desktop test measures rendered width.

## Recheck after retiring Klein 4B

Review source `cb2501a07a187a822f5dccf5be484ab55f52a040` changes the fresh-page photo default to 9B. In both native routing fixtures, the scene action, Klein 9B and Wan A14B selections survived submission, refresh and page reload. The supplied-frame case submitted one Wan graph. The prompt-only case submitted one Klein 9B graph and then one Wan graph. The bytes of the image loaded by Wan matched the supplied or generated starter in each case. Both fixture videos decoded. The packaged UI offered only 9B in both editors' image selectors and hid the starter selector for a supplied image. [Recheck receipt and bundle hashes](video_image_model_retirement.json)

The model change concerns new jobs on the review branch. The independent RC8 release hold and the visual acceptance questions remain open.
