# Avatar V2 — RC8 Video Scene Routing Regression

**Disposition:** SOURCE ROUTING REVIEWED; TARGETED UI/PREFLIGHT FIXES COMMITTED; PACKAGED AND PHYSICAL ACCEPTANCE NOT YET EXECUTED.

## Baseline and boundaries

- Repository: `Davisjxxxx/Content_Creation_System`
- Implementation baseline: RC8 source `20fee2210f50d9f137e2e4204f57181795bc8894`
- Review branch: `fix/rc8-video-routing-clarity-20261129` (created from RC8 handoff `56517cff22e807a6942d547cdf8fd222510e8f52`)
- Existing packaged RC8 and production: **untouched**. No new executable has been built here.
- Original independent RC8 finding register: six P1 issues **remain open**. This work does not clear release.
- This investigation could read source via the connected repository, but could not access the owner's `/home/jd/avatar_rc8` checkout, ComfyUI instance, installed models, or packaged binary for execution.

## Route tracing: source observations

1. `avatar_v2/ui/index.html`: `stChipSet('forgeAction', ...)` maintains `st.opts.forgeAction`. `forgeOptions()` submits `action`, `photo_model`, `video_model`, `image`, `shots` and explicit QA flags. `forgeGo()` calls `window.pywebview.api.forge_go(o)`.
2. `avatar_v2/desktop_studio.py`: `forge_price()` and `forge_go()` interpret exactly `action == "scene"` as scene; all other values become photo. Price reports `photo_first` for scene without a start image.
3. Supplied starter (`image` nonempty): `forge_go()` invokes `_studio_scene_items(..., video_model=...)`, which calls `_local_wan_item()`. The expected item is a `forge_scene` job with Wan 2.2 and `INIT_IMAGE` binding. No FLUX starter stage should be enqueued.
4. Missing starter (`image` empty): `forge_go()` initially enqueues a FLUX still marked `runtime.forge_scene` and `candidate_qa=True`. In `desktop.py`, `_candidate_qa()` dispatches to `_forge_continue_scene()`, which builds and admits Wan video shots. Thus seeing a Klein photo first is expected in this route.
5. `avatar_v2/render_queue.py` wires `candidate_qa_runner` and executes `_run_candidate_qa()` after rendering. The continuation path exists. Successful live progression, durable recovery, and media completeness are **not** established by inspection alone.
6. UI chip actions visibly keep `st.opts` state; no explicit UI reset to photo was found in the inspected functions. Whether the owner's running binary reverts requires a direct reproduction with its UI/state logs.

## Reproduced source defect / inconsistency

**Unnecessary photo-model preflight:** RC8 `forge_price()` always checked `ob.inspect(...)[photo_model]` for installation, even when a supplied image meant the generation route would be directly Wan. Consequently a direct Wan scene could be rejected before submission solely because the unused FLUX model was absent. The corresponding `forge_go()` supplied-image route did not impose that same photo check.

**User-facing ambiguity:** Both Photo model and Video model were visible for all actions. The source did not distinguish the FLUX starter role from the Wan video model clearly. This can make a scene request appear to use Klein 9B for video.

## Changes on isolated review branch

- `avatar_v2/ui/index.html`
  - In Video scene mode, label FLUX as **Starter image model** if no start image is selected; hide that unused selector when a starter exists.
  - Label Wan as **Video generation model** and show it only for scene jobs.
  - Display explicit route text:
    - Supplied image: `selected start image → Wan 2.2 video`.
    - No image: `FLUX.2 starter image → Wan 2.2 video`.
    - Photo: FLUX-only still.
  - Update route hints when the action, source image, or Character Profile changes.
- `avatar_v2/desktop_studio.py`
  - Make `forge_price()` require an installed FLUX model only if a still will actually be rendered (photo action or scene without a starter).
  - Avoid showing a FLUX 9B usage warning when supplied-starter Wan will not execute FLUX.
- `tests/test_simple_ui.py`
  - Added assertions for distinct model controls, route hints and action/model payload fields.
- `tests/test_studio.py`
  - Added regression tests for supplied starter price preflight, direct Wan scene admission, and simulated FLUX starter-to-Wan continuation.

## Executed verification vs pending tests

**Executed:** Complete UI inline script compiled successfully as JavaScript. Three function-level simulated UI cases passed for `forgeOptions()` and route visibility: scene with starter (`action=scene`, `video_model=a14b`), scene without starter (same action/model with FLUX starter note), and photo (Wan hidden).

**Not executed:** Python/pytest regression suite, packaged GTK UI tests, physical 8GB GPU render, or live queue-continuation and media-validation tests. The added Python tests are **unverified until run on the workstation**. No passing result is claimed for the physical cases.

## Mandatory CLI verification in isolated environment

1. Create a disposable app home; do not use the owner's live `~/.avatar_v2` or shared ComfyUI.
2. Run `.venv314/bin/python -m pytest -q tests/test_studio.py tests/test_simple_ui.py` and the full regression suite. Fix any new test failure before proceeding.
3. Build a separate test package with the existing PyInstaller spec. Do not overwrite `dist/AvatarV2` or `dist/AvatarV2.rc8`.
4. Exercise UI selecting `Video scene`, returning to the screen, and submitting a single shot. Capture `forgeOptions()`, `forge_price()`, `forge_go()`, queue action/model, item workflow, and renderer prompt.
5. Case A, with supplied image: queue must contain only Wan scene jobs; starter hash must match; decodable 81-frame video must be produced.
6. Case B, without image: exactly one FLUX starter job followed by Wan scene continuation; verify the original shot text, user-selected video model, and absence of premature terminal scene success.
7. Verify when the Wan model is unavailable that the app returns an actionable failure and never silently falls back to a still.
8. Verify when FLUX is unavailable but a valid starter is provided that Wan can still be quoted and routed, subject to its own dependencies.
9. Preserve the six independent RC8 P1 findings as open; no release approval or promotion from this branch.

## Conclusion

**Confirmed:** The action-routing implementation contains both requested scene paths and a misleading UI plus an overly strict direct-Wan price preflight. The latter two have targeted source changes.

**Unverified:** A physical fault preventing FLUX-to-Wan continuation, any UI action reset in the installed executable, correct artifact frame counts, and overall release safety. Obtain workstation/packaged evidence before calling the reported runtime problem closed.

**Owner follow-up:** Run the isolated workstation tests and return job IDs, `action`, `workflow`, `video_model`, output media metadata, and any errors.