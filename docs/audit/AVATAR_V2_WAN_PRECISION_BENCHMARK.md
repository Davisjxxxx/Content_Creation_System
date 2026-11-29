# Wan A14B precision benchmark · 29 November 2026

**Keep Q4 Lightning as the working default. Hold Q5 as an experiment.** The RTX 4070 physically attempted both Q4 configurations. Active swap paging triggered Avatar’s emergency threshold during both runs, before either delivered a video. Q5 download authorization was granted for the exact pair, but the model volume failed its protected-space check. There are zero completed clips, zero side-by-side video pairs and no visual winner.

The isolated experiment extends review source `6ff1aa856f4126a717b1cb23fee363cccf148c5c` on `review/video-workflow-corrections`. The application’s Q4 workflow is byte-identical to the RC8 build source. The six independent RC8 P1 findings remain open. [Benchmark graph builder](../../scripts/wan_precision_graph.py) · [Inputs, submitted graphs, hardware samples, renderer histories and validation results](wan_precision_benchmark_evidence.zip)

## Tested configurations

| Configuration | Expert weights and sampling | Independent result |
|---|---|---|
| A · baseline | Installed Q4_K_S high/low. High/low Lightning rank-64 adapters, Euler/simple, shift 5, CFG 1, four steps split 2 + 2 | All four scene graphs passed native prompt validation. One physical tabletop run interrupted. |
| B · standard sampling | Same Q4 base experts wired directly to the shift nodes. Both Lightning adapters removed. Euler/simple, shift 8, CFG 3.5, 20 steps split 10 + 10 | All four graphs passed native prompt validation. One physical tabletop run interrupted. |
| C · higher precision | Only the two expert filenames change from A to Q5_K_M. Same adapters, sampler, seed and all other graph fields | All four graphs reached native validation. The two model-loader nodes rejected the absent weights in each case. Zero submissions. |

I compared B’s actual expert connections, shift and both sampler settings to ComfyUI’s published A14B image-to-video JSON. Its final step bound of 10000 means continue through the end of the 20-step schedule. The downloaded reference JSON hashed to `99a5594d9eb5102e5eb535e74133241592dea5fd47229c5135d8a6e893a1b408`. The installed Q4 files matched the publisher’s base-model conversions, and the separate adapters matched both Lightning publisher hashes. A versus B tests the full accelerated sampling configuration. CFG 1 gives the negative prompt no separate guidance in A and C. B uses the same negative text at CFG 3.5. A versus C would isolate weight precision. [ComfyUI standard graph](https://comfyanonymous.github.io/ComfyUI_examples/wan22/image_to_video_wan22_14B.json) · [QuantStack model card](https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF) · [Lightning adapters](https://huggingface.co/lightx2v/Wan2.2-Lightning)

The two graph regression tests and eighteen existing offline-builder tests passed in an isolated namespace (20 passed in 2.95 seconds). The separate native validator ran ComfyUI’s installed node and file checks on every resolved graph without queuing a render.

## Physical measurements

Each job read fresh GPU, host and Ollama telemetry before dispatch. Both Q4 jobs passed the 5,632 MiB cold-start headroom gate. A private ComfyUI process ran in its own network namespace with read-only model access and disposable input, output, user and cache directories. The benchmark sampled the whole device and host about every two seconds. Reported peaks are sampled lower bounds and include concurrent desktop use. Elapsed time ends at the guard trip. It is unsuitable for estimating completed generation time.

| Tabletop trial | Starting free VRAM | Seconds to interruption | Peak GPU memory used | Minimum available system RAM | Maximum used swap | Guard evidence |
|---|---:|---:|---:|---:|---:|---|
| A · Q4 Lightning | 6,906 MiB | 34.54 | 7,695 MiB | 39,553 MiB | 8,175 / 8,191 MiB | 99.8% swap, 1,139 pages/s. ComfyUI logged 8,475.46 MB offloaded during expert loading. |
| B · Q4 standard | 6,830 MiB | 2.08 | 3,703 MiB | 42,682 MiB | 8,191 / 8,191 MiB | 100% swap, 3,097 pages/s. Interrupted before sustained sampling. |
| C · Q5 Lightning | — | — | — | — | — | Download withheld at the disk-reserve gate. |

The host reported 63,911 MiB RAM and 8,188 MiB device memory. At initial preflight it had 48,728 MiB RAM available and static swap occupancy of 96.2%, with no active memory pressure. Avatar admitted the workload in that state. Its ResourceGuard subsequently observed emergency **active** paging. Both interrupted histories contain an empty output map and `completed=false`. The private queue was empty at shutdown. The different interruption times do not establish that one configuration is faster or requires less memory. A separate Klein 9B attempt to generate a photographic tabletop starter had already hit the same paging gate after 12.38 seconds.

## Four controlled scenes

For every scene the three resolved graph files use the same 832 × 480 canvas, 81 requested frames, 16 fps, seed 87031, starting-image bytes and positive and negative prompts. Each uses exactly one starting image. The ZIP contains all twelve resolved graphs and all three PNGs. The CPU-drawn tabletop makes object counts explicit. Its illustration style limits conclusions about photographic realism. The adult source was a local synthetic benchmark image generated from text describing an adult in her mid-30s, with zero image-loader nodes in its embedded graph. Copies of the full portrait and a face crop were prepared locally.

| Scene | Locked content and intended motion | Physical execution |
|---|---|---|
| Stationary tabletop | Three red mugs, one brass lamp on their right, fixed camera, no people or new objects | A and B interrupted. No decoded frames. |
| Controlled adult motion | Same adult and olive blazer, one blink and slight head turn, still hands | Configurations validated as above. Held after the resource stops. |
| Slow camera movement | Slow push toward the same tabletop, keep all four objects and their relative positions | Configurations validated as above. Held after the resource stops. |
| Adult close-up | Preserve face, gently part and close lips, bring one relaxed five-fingered hand into view | Configurations validated as above. Held after the resource stops. |

Photorealism, facial and hand anatomy, object continuity, unwanted subjects, reference and prompt adherence, frame stability and motion smoothness are **unmeasured**. None of the trials produced the required 81 frames. The saved inputs and prior successful Q4 clips cannot serve as paired outputs.

## Download and loader evidence

The owner approved a one-time increase from 1 GB to **21,584,110,592 bytes** for the named Q5 pair. At the pinned preflight the model volume had **32,999,235,584 bytes** free. The 15 GiB reserve is 16,106,127,360 bytes. Installing the pair would leave 11,415,124,992 bytes and miss the reserve by **4,691,002,368 bytes (4.37 GiB)** before benchmark outputs. No Q5 body was downloaded. Published hashes below are expected content hashes. Local verification of Q5 file bytes and actual Q5 offloading still require the files.

| Q5 file | Bytes | Expected SHA-256 |
|---|---:|---|
| Wan2.2-I2V-A14B-HighNoise-Q5_K_M.gguf | 10,792,055,296 | `163e9e5ae7ff83a4598d55242c767384be8909749dc07240d388a24838e8bac6` |
| Wan2.2-I2V-A14B-LowNoise-Q5_K_M.gguf | 10,792,055,296 | `c5affcba15576959fa6d63c18261275b6407c3edd5ad3d8ab1c420e96f9d05d0` |

QuantStack, the original Wan model and the adapter repository list Apache-2.0. The converter identifies the original Wan I2V-A14B model and ComfyUI-GGUF loader. The installed loader implements Q5_K dequantization and recognized both Q4 experts through its live model inventory. This establishes format support only. The installed ComfyUI revision was `4c2b826d74a1827f5cc4a706608fc4653ed12972` and the loader revision was `6ea2651e7df66d7585f6ffee804b20e92fb38b8a`. [Pinned Q5 files](https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/tree/6c6717459277b9cd1f72579d78a0fd62a79e57dc) · [Original Wan model](https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B)

## Resuming the comparison

1. Use a model destination with at least **37,690,237,952 bytes free** for the pair plus reserve, with additional room for outputs. Retain the existing Q4 pair. The one-time pair authorization is recorded above.
2. Repeat the live ResourcePlanner, Ollama and GPU checks when the host can sustain loading without emergency paging. First finish one A/B tabletop pair, then the three other scenes. Use the archived PNGs and graphs. Add C only after both downloaded files match their pinned hashes.
3. Accept each clip only after terminal renderer success, matching submitted graph and starter digest, and full decoding to exactly 81 frames at the requested dimensions. Keep memory samples and elapsed time per run. Present same-scene outputs in randomized order without model labels. Compare face, fingers and mouth in the close-up, count the tabletop objects across frames, and check geometry during the push-in. Repeat a promising result with a second matched seed before proposing an optional tier to the owner.

The experiment only adds an offline graph builder and comparison evidence. Production, RC8, existing weights, rollback files and the heart launcher were preserved. Q5 plus standard sampling remains untested.

## Q4 baseline recovery investigation

**WAN_MEMORY_REGRESSION_BLOCKED.** One clean-start physical replay of RC8’s successful graph reached high-noise expert loading. The benchmark controller sent a prompt-specific interrupt when host paging crossed Avatar’s emergency threshold. No denoising step completed and no video was published. The available evidence establishes why the controller stopped the run. It does not identify which process generated the paging, establish an allocator failure, or show that the model needs more RAM or VRAM. [Recovery receipt, hashes and phase samples](wan_q4_baseline_recovery.json)

### Successful versus failed runs

| Evidence | Successful independent RC8 job | Failed Q4 benchmark A | Clean-start Q4 replay |
|---|---|---|---|
| Route and input | Packaged desktop, job `caf1b167ff`, square FLUX vase still, seed 698578128 | Private renderer HTTP, illustrated tabletop, seed 87031 | Private renderer HTTP, original vase bytes, prompt, negative text and seed |
| Model and graph | A14B high/low Q4_K_S, matching Lightning adapters at strength 1, four Euler/simple steps, split 2 + 2, CFG 1, shift 5, 832 × 480 × 81 at 16 fps | Same model, sampling and media configuration. Prompt, negative text, starter, seed and output prefix differed. | Submitted canonical graph hash exactly matches the successful job |
| Software | ComfyUI 0.46.0, PyTorch 2.14.1+cu130, GGUF plus the bundled websocket image-save node | Same ComfyUI and Torch versions. Only GGUF whitelisted as a custom node. | RC8 custom-node set and recorded renderer argv |
| Memory profile | Avatar `low_memory`, default Wan CLIP device, standard VAE, DynamicVRAM, CPU offload, two async streams, PyTorch attention, `cudaMallocAsync`, RAM-cache arguments `6 24` | Same allocator, attention, streams and DynamicVRAM. Omitted `--cache-ram`, leaving ComfyUI’s defaults of about 6.24 / 62.41 GiB. | Restored `--cache-ram 6 24`. Private app home, renderer temp and output on disk as in RC8. |
| Prior residency | Same private engine had served still-image jobs. An owned cleanup preceded Wan, and its admission record says cold start. | Same private engine previously interrupted a Klein 9B fixture and received an unload request. Pre-dispatch Ollama inventory empty. Exact remaining CPU cache unmeasured. | New PID and network namespace, no previous jobs, empty queue, empty Ollama inventory, zero Torch-reserved VRAM before submission |
| Disk and output | 35.34 GiB free in admission record. Fully decoded 81 frames. | 30.73 GiB free. Zero output files. | 30.67 GiB free. Expected temporary/output allowance 168 MiB with a 15 GiB reserve. Empty renderer output map. |
| Timing and GPU | Application 350.27 s, renderer 334.92 s, 6,596 MiB free before dispatch, sampled peak 6,694 MiB used | Guard at 34.54 s. 6,906 MiB free before dispatch, sampled peak 7,695 MiB used | Guard at 16.63 s. 6,775 MiB free before dispatch, sampled peak 7,552 MiB used. Renderer acknowledged interruption and ended at 31.25 s. |

The successful joined and underlying videos have distinct hashes. I re-read the underlying clip, verified SHA-256 `3c2f5a105d6754977f89e124d98c4d7a87cf8abc5839a69001fb2a4b6829c64e`, counted all 81 frames and decoded it with FFmpeg. Its embedded prompt includes a renderer-added image-change fingerprint and represents 16 fps as a float. Removing that cache annotation and restoring the submitted integer FPS reproduced receipt hash `e0c04337e03af69b06ebde2ec2263faac6df8db914e43d8dc91456c11c6de579`. That exact hash also appeared in the replay’s renderer history. The staged start image matched `2c45c25d156ea3edac30ab67b8aff662a2a6eefe8aae5c67207974fc019236ef`.

I rehashed all six installed files: the two experts, both Lightning adapters, the scaled FP8 UMT5-XXL encoder and Wan 2.1 VAE. All six matched the immutable RC8 installer’s published sizes and SHA-256 values. The old receipt identifies the graph filenames. Historical per-file measurements are incomplete. RC8 and replay used identical renderer launch arguments. Raw RC8 host RAM, swap rates, pressure counters and Torch-reserved memory at each phase were unavailable, so their historical peaks are unknown.

### Physical replay timeline

Host memory is Linux `MemAvailable`. Device use is whole-GPU use reported by NVIDIA. Torch-reserved memory and renderer RSS are separate measurements. Samples cover admission through the interrupt request. The original RC8 GPU trace had 67 samples, so differences between reported peaks are approximate.

| Phase | Device and process observations | Host observations |
|---|---|---|
| Before renderer launch | 6,919 MiB device memory free. Listed GPU clients were Chrome (231 MiB), File Roller (13 MiB) and Text Editor (46 MiB). | 49,191 MiB RAM available. An earlier idle interval included an unrelated paging burst. The controller waited for a quiet window. |
| Renderer ready, before loading | 6,775 MiB GPU free, 1,006 MiB used, zero Torch reservation. Renderer RSS 1,044 MiB. | 48,392 MiB RAM available, 2.66 MiB swap free. Static high swap was allowed. The last preflight sample measured 6.34 pages/s. |
| Encoder and input-frame VAE | Sampled GPU-use peak 7,552 MiB, 229 MiB free at that sample. Maximum sampled Torch reservation through the guard was 3,712 MiB. | Minimum available RAM 45,585 MiB (18,327 MiB total minus available). |
| High-noise expert initialization | At the guard: 1,410 MiB GPU used, 6,371 MiB free, 65°C. Renderer RSS 4,033 MiB, renderer VmSwap 0. Its log subsequently recorded 8,475.46 MB offloaded and interruption at step 0/2. | 46,880 MiB RAM available, zero swap free. From the first dispatch sample: 640 pages out, 6 in (2.50 MiB out at 4 KiB/page). Rolling rate 74.07 pages/s. Memory PSI some/full 10-second averages both 0.00 at the stop, with about 4.3 ms accumulated stall time during the observed window. |
| Denoising, low-noise expert and final decode | Unreached. No generation duration, decoded frame count, or completion-phase peak exists for this replay. | No cgroup OOM or OOM-kill counter increase. |

Avatar’s existing monitor classifies swap above 90% plus at least 64 swap pages/s as an emergency. Its activity measure combines swap-ins and swap-outs and also checks PSI. The replay crossed the **paging-rate** threshold. The earlier benchmark A crossed it at 1,139 pages/s with 8,175 MiB swap used. The private harness requested both stops. Neither renderer logged CUDA OOM, Linux OOM kill or a VAE output-decode failure. Since pressures were measured host-wide, temporal overlap with expert loading is insufficient to attribute paging to that expert.

### Diagnosis and release impact

- **Concurrent models and stale state.** The replay reproduced the stop with a fresh renderer and empty Ollama inventory. A previous model or incomplete unload therefore was not necessary. Background processes already held swap before the replay, including approximately 930 MiB for ClamAV. The inventory establishes occupancy only. No unrelated process was stopped.
- **CPU offload, GPU allocation and decode.** Expert offload occurred on the successful and interrupted paths. The historical RC8 log also recorded 8,475.46 MB offloaded for each expert. The replay still had about 46 GiB available RAM when interrupted, and final decoding had not begun. Historical per-process peaks and current uninterrupted completion requirements remain unknown.
- **Capacity and policy.** The effective cgroup hierarchy reported unlimited memory, high-water and swap limits at the levels exposing those controls. The host had a single approximately 8 GiB swap file. Disk reserve passed. No cache clear, swap resize, memory-policy edit, model replacement or download was performed.
- **Application regression.** The tested source was `e0d498fa59b590e165fb8809d51a46c7034392e7`. The Wan graph, desktop launcher, local engine, GPU manager, resource monitor and planner had no source delta from the RC8 build. The failed benchmark omitted the launcher’s cache arguments. The verified correction was confined to the test harness. Restoring them did not restore completion. No application-code fix is justified by this result.
- **Tests and next gate.** The offline-builder, Wan graph and GPU-foundation suites passed all 26 tests, including bounded cache arguments, static versus active swap and protected storage. One physical Q4 submission was made during recovery. Repeatability, standard sampling and Q5 are held. After competing workload or paging conditions change, repeat this same graph with a clean process and keep the guard active. Require two independently decoded 81-frame clips before further quality comparisons. The six RC8 P1 findings remain open.
