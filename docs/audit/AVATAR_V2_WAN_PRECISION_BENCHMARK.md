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
