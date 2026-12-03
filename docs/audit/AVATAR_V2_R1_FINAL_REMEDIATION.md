# Avatar V2 — R-1 Final Remediation Packaging and Release-Candidate Verification

Disposition: **READY_FOR_INDEPENDENT_RECHECK**

Date: 2026-12-03 · Target platform: Linux desktop (RTX 4070 Laptop GPU, 8,188 MiB)

This report completes the interrupted Avatar V2 R-1 packaging assignment against the verified, immutable source commit `f600cb80ff7206a8f89d19dd0a29cae6d3334693`. It does **not** claim independent release clearance, merge, or production deployment.

---

## 1. Recovery of Interrupted Packaging State

The prior packaging attempt left an uncommitted local draft of this file reporting `PACKAGING_BLOCKED` solely because required gates had not yet been executed (not because of a proven implementation defect):

- Verified source `f600cb80ff7206a8f89d19dd0a29cae6d3334693` on `fix/r1-activation-fence-20261201`.
- Prior source test run reached 100% and exited 0 under `-q`, but quiet output omitted exact pass/skip totals.
- Prior focused run (`tests/test_r1_receipt_and_lost_response.py`) reported **15 passed in 11.44s**.
- No candidate binary had been built from `f600cb80`, and no exact-binary fault tests, live GTK/WebKit UI checks, physical GPU runs, or preservation hash checks had been executed.
- The prior draft was preserved and incorporated here; `.serena/` remains untouched and untracked.

All missing gates have now been executed against a freshly built, immutable Linux candidate binary.

---

## 2. Frozen Candidate Identity and Source-to-Package Correspondence

Built cleanly from an isolated `git archive` export of `f600cb80ff7206a8f89d19dd0a29cae6d3334693` using `/home/jd/avatar_project/.venv314/bin/pyinstaller` (`Python 3.14.4`) with `scripts/avatar_v2.spec`, isolated `--workpath /tmp/avatar-r1-f600cb8-build/work`, and distinct `--distpath /home/jd/avatar_r1_final_candidate/dist`. After creation, permissions were locked read-only (`chmod -R a-w`), and the executable hash was re-verified before every exact-binary test run and after all testing completed.

| Field | Value |
| --- | --- |
| Repository | `Davisjxxxx/Content_Creation_System` |
| Frozen source commit | `f600cb80ff7206a8f89d19dd0a29cae6d3334693` (`fix/r1-activation-fence-20261201`) |
| Packaging review branch | `packaging/r1-final-remediation-review-20261203` (docs and evidence only on top of `f600cb80`) |
| Candidate bundle path | `/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8` (349 MB, `chmod -R a-w`) |
| Candidate executable path | `/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8/AvatarV2` (11,835,384 bytes) |
| Executable SHA-256 (pre- and post-test) | `f2d1b7a2e427e2c4092efdc0a4c2a8416c3970d6f9129fd4a9ac4e1190a680f9` |
| Complete bundle SHA-256 | `7f4a04e9de001061c3634b6a8efdeb3afefcefb96af8fee5b9453e55d59017d7` (42,720 entries) |
| Storage reserve preserved | Root `/` had 25 GB free pre-build and **24 GB free** post-test (> 15 GB protected reserve); `/tmp` 26 GB free |

### Source-to-package verification (`scripts/verify_rc5_bundle.py`)

Command:

```sh
/home/jd/avatar_project/.venv314/bin/python /home/jd/avatar_r1_remediation/scripts/verify_rc5_bundle.py \
  /home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8 f600cb80ff7206a8f89d19dd0a29cae6d3334693
```

Result: **EXIT 0**

- Application code objects verified against Git `f600cb80`: **63 / 63 exact bytecode matches** (`0` mismatches, `0` required modules missing).
- Bundled data, workflow, and icon assets verified against Git `f600cb80`: **15 / 15 exact SHA-256 matches** (`0` mismatches):
  - `avatar_v2/ui/index.html`: `8a7f341a11c789aa4bea9a76d32628df212c431eae0ccaa8c2bc44fb50c8a298`
  - `avatar_v2/data/prompt_libraries.json`: `f5d07ab5a7364ff7e8c5771752f74135b36fb9203db6d993733d0b64c0dc3caa`
  - `avatar_v2/sdk_client.py`: `da8336fecea387b358d53e39b619052c779df82b7de0d56ca12790b66d8f2427`
  - `workflows/animatediff_sd15_api.json`: `3bcfa5560c10ead491c79b9350e38c3bf168f139cbbb900ce5d3048e02412d4d`
  - `workflows/animatediff_sdxl_api.json`: `3bcfa5560c10ead491c79b9350e38c3bf168f139cbbb900ce5d3048e02412d4d`
  - `workflows/wan22_i2v_14b_gguf_api.json`: `062c81a58b52fdb9402522262d9f08aa7d9e5e41cafee772280ed90f530207a0`
  - `workflows/wan22_i2v_5b_turbo_gguf_api.json`: `7f1cd4d5b8dd192e37ce9e62233ee30a4792b97a1e8ee021dc211fe4de00c1d4`
  - Original heart icons (8/8 sizes): 16px `ed9f1b2c…`, 24px `d0b5c6ff…`, 32px `25a10ce5…`, 48px `e05a5141…`, 64px `6cdcef7a…`, 128px `b92c58ed…`, 256px `51ea42f8…`, 512px `fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5`.

---

## 3. Full Source Test Suite and Receipt-Security Assessment

### 3.1 Full source test suite

Executed once with full JUnit XML + stdout log + exit-code preservation using `/home/jd/avatar_project/.venv314/bin/python` (`Python 3.14.4`) and isolated `HOME` / `XDG_*` under `/tmp/avatar-r1-fullsuite`, with no concurrent GPU renderers (GPU free VRAM: 5,810 MiB pre-run → 5,850 MiB post-run):

```sh
HOME=/tmp/avatar-r1-fullsuite/home \
XDG_CACHE_HOME=/tmp/avatar-r1-fullsuite/cache \
XDG_CONFIG_HOME=/tmp/avatar-r1-fullsuite/config \
XDG_DATA_HOME=/tmp/avatar-r1-fullsuite/data \
PYTHONPATH=/home/jd/avatar_r1_remediation \
/home/jd/avatar_project/.venv314/bin/python -m pytest -o addopts='' -ra --tb=short tests
```

- **Result:** **622 passed, 0 failed, 0 skipped, 0 errors, 1 warning in 87.78s** (`EXIT_CODE=0`).
- Warning: `PyGIDeprecationWarning: GLib.unix_signal_add_full is deprecated` in `tests/test_rc7_migration_and_blockers.py::test_original_heart_icons_preserved_and_resolved` (pre-existing PyGI deprecation).
- Prior focused receipt/lost-response verification (`tests/test_r1_receipt_and_lost_response.py`): **15 passed in 11.44s** (also included in the 622 full-suite total).

### 3.2 Receipt-security boundary assessment

Inspected `avatar_v2/render_queue.py` (`_receipt_batch_digest`, `_receipt_mac`, `_build_receipt`, `_parse_receipt`, `_receipt_hash`, `submission_status`, `confirm_submission`, `_activate_submission_batches`) and verified adversarially on the frozen executable (`receipt-adversarial`):

- **Unkeyed digest limitation (explicitly noted):** The `mac` segment in `r1.<submission_id>.<batch_digest>.<nonce>.<mac>` is `SHA-256("r1-confirm-v1|" + submission_id + "|" + batch_digest + "|" + nonce)`. It is an **unkeyed SHA-256 integrity digest**, **not** a keyed HMAC. Calling the field `mac` must not be interpreted as providing secret-key cryptographic authenticity or preventing receipt construction by a party that already knows `(submission_id, batch_digest, nonce)`.
- **Actual security properties verified:**
  1. **Unpredictable 128-bit nonce:** On `add_many` inside `client_submission`, the backend generates `nonce = secrets.token_hex(16)` held in RAM (`self._awaiting_receipt[token]["nonce"]`) and never written in plaintext to SQLite.
  2. **Exact constant-time comparison before confirmation:** While `awaiting_receipt`, `confirm_submission` enforces `secrets.compare_digest(receipt_sid, sid)`, `secrets.compare_digest(receipt_digest, expected_digest)` (recomputed authoritatively from `(sid, tokens, job_ids)`), and `secrets.compare_digest(receipt, expected_receipt)`. A forged receipt with a recomputed unkeyed SHA-256 `mac` over a guessed nonce or modified `batch_digest` fails with `receipt_mismatch` / `wrong_batch` and never leaks the real receipt (verified in exact-binary scenario `receipt-adversarial`).
  3. **Durable receipt-hash binding after confirmation and across restarts:** `submission_confirmations` persists `receipt_hash = SHA-256(receipt)` (one-way hash committing to the 128-bit nonce), `batch_digest`, `tokens_json`, `job_ids_json`, and `state='confirmed'` atomically with `dispatch_activations`. Repeated `confirm_submission` validates `state == 'confirmed'`, exact `batch_digest`, exact `SHA-256(receipt) == receipt_hash`, `client_submissions` ownership, `admission_records` membership, and `_durable_token_state == 'accepted'`.
  4. **Local trust boundary:** `confirm_submission`, `submission_status`, and `reconcile_submissions` are exposed only on the in-process pywebview `JsBridge` to the local desktop window (no network HTTP listener). Any local process with write access to `~/.avatar_v2/queue/admissions.sqlite3` can already mutate SQLite directly (same local-user trust boundary as N-2); a read-only observer of SQLite sees only `receipt_hash`, not the raw `nonce` or `receipt`.
- **Conclusion:** **No practical authorization bypass or replay exploit exists** within the local desktop trust boundary. The unkeyed-digest naming limitation is documented for independent review without modifying frozen commit `f600cb80`.

---

## 4. Exact-Executable Dispatch Fault Verification

All 17 dispatch controls were executed against the **unmodified frozen candidate executable** (`/rc/AvatarV2`, SHA-256 `f2d1b7a2…`, verified before every run and via `os.readlink(f"/proc/{app.pid}/exe") == "/rc/AvatarV2"` on every boot) inside `bwrap --unshare-all` with `broadwayd` and loopback renderers.

### 4.1 Fault shim verification

- `docs/audit/rc9_recheck/dirsync_eio.c` matched `/home/jd/rc9-recheck.77zed0/shim/dirsync_eio.c` identically (`diff -u` empty).
- Freshly compiled `dirsync_eio.so` passed `docs/audit/rc9_recheck/selftest.py` on bundled SQLite `3.46.1` (`journal_mode=delete`, `commit` raised `OperationalError: disk I/O error (SQLITE_IOERR_DIR_FSYNC)`, `shim_fired=1`, `journal_left_behind=false`, `row_after_reopen=[["t1", 2]]`).
- `dirsync_eio.so` was preloaded **only** into the fault-injection controller process, **never** into `/rc/AvatarV2`.

### 4.2 Unmodified RC9 `af.py` exact-binary scenarios (7 controls)

| Scenario | Receipt | Caller result | Persisted auth / shim | `/prompt` POSTs per boot (`/rc/AvatarV2` ×3) | Restart & cancel state | Final SQLite state / grants |
| --- | --- | --- | --- | --- | --- | --- |
| `r1-2fault` | `run.9N05Izq4` | `indeterminate:['r1-2fault-a', 'r1-2fault-b']` | `shim_fired=1`, Step-3 seal committed, `dispatch_activations=0` | **`[0, 0, 0]`** (was `[2, 2, 2]` on RC9) | Held (`admission_indeterminate`), cancel `True, True` | `terminal_cancelled` ×2 / grants `[]` |
| `r1-2fault-cancel` | `run.ZEGk8P2S` | `indeterminate:['r1-2fault-cancel-a', 'r1-2fault-cancel-b']` | `shim_fired=1`, Step-3 seal committed, cancelled inline | `[0, 0, 0]` | Already cancelled across all 3 boots | `terminal_cancelled` ×2 / grants `[]` |
| `r1-eio-only` | `run.kkDqYcE5` | `['r1-eio-only-a', 'r1-eio-only-b']` (accepted) | `shim_fired=1`, readback succeeded, activated | `[2, 2, 2]` | Executed exact 1× each, 0 replays | `terminal_completed` ×2 / grants `[]` |
| `r1-emfile-preseal` | `run.1p7ZdYTy` | `indeterminate:['r1-emfile-preseal-a', 'r1-emfile-preseal-b']` | `shim_fired=0`, `sealed_batches=[]`, `activations=0` | `[0, 0, 0]` | Held (`admission_indeterminate`), cancel `True, True` | `terminal_cancelled` ×2 / grants `[]` |
| `step3-lostack` | `run.qmGugp1Y` | `indeterminate:['step3-lostack-a', 'step3-lostack-b']` | Step-3 seal committed, readback failed, `activations=0` | `[0, 0, 0]` | Held (`admission_indeterminate`), cancel `True, True` | `terminal_cancelled` ×2 / grants `[]` |
| `step3-lostack-ro` | `run.Mn2dniWN` | `indeterminate:['step3-lostack-ro-a', 'step3-lostack-ro-b']` | 4-fault (seal committed + lock + readback fail + RO `items/`), `activations=0` | **`[0, 0, 0]`** (was `[2, 2, 2]` on RC9) | Held (`admission_indeterminate`), cancel `True, True` | `terminal_cancelled` ×2 / grants `[]` |
| `healthy2` | `run.4vXteiVc` | `['healthy2-a', 'healthy2-b']` (accepted) | Authorized + sealed + activated | `[2, 2, 2]` | Executed exact 1× each, 0 replays | `terminal_completed` ×2 / grants `[]` |

### 4.3 Extended exact-binary R-1 two-phase, receipt, crash, partial-failure, and Runway controls (10 controls)

| Control | Receipt | Caller result | Persisted authorization | `/rc/AvatarV2` HTTP POSTs per boot | Restart & verification outcome | Final SQLite state / grants |
| --- | --- | --- | --- | --- | --- | --- |
| `activation-fail` | `run.qFrCRPvB` | `confirm_submission`: `ok: True, activation_recorded: False` | `dispatch_activations=[]`, `submission_confirmations=[]` | Comfy `[0, 0]` | Restored as held (`actfail-a`), old receipt rejected (`ok: False`), cancelled cleanly | `terminal_cancelled` / grants `[]` |
| `receipt-valid-repeat` | `run.kj74L4Po` | `confirm_1: ok: True, activation_recorded: True`; `confirm_2: idempotent: True` | 1 activation + 1 `confirmed` confirmation row | Comfy `[2, 2, 2]` | Ran 1× each; post-restart `confirm_3` returned `ok: True, idempotent: True`, 0 extra POSTs | `terminal_completed` ×2 / grants `[]` |
| `receipt-adversarial` | `run.VTAoZhcT` | Malformed (`"bad"`, `""`, `None`), forged-nonce SHA-256, wrong-batch, cross-submission, orphaned, stale, revoked, and post-confirm bad/cross ALL returned `ok: False` (0 receipt leaks) | Unconfirmed/orphaned/revoked batches had 0 active authorizations; only `adv-d` confirmed | Unconfirmed `[0, 0]`; Final `[1, 1]` | Only validly confirmed `adv-d` ran; `adv-a`/`adv-b`/`adv-c` ran 0× and retired | `adv-d` `terminal_completed`, `adv-a/b/c` `terminal_cancelled` / grants `[]` |
| `lost-confirm-response` | `run.qFtQtC9J` | Case A (reply dropped after commit): retry returned `ok: True, idempotent: True`; Case B (submit reply lost, never confirmed): unconfirmed | Case A activated; Case B unactivated | Comfy `[1, 1]` | Case A ran 1× (0 duplicates); Case B held in `studio_state()["held"]` and cancelled | `lostconf-a` `terminal_completed`, `lostsub-b` `terminal_cancelled` |
| `crash-before-confirm` | `run.6cb7oFkJ` | `os._exit(44)` after `add_many`, before confirmation | 0 activations, 0 confirmations | Comfy `[0, 0, 0]` | Held across 3 restarts; old receipt rejected (`ok: False`); cancelled cleanly | `terminal_cancelled` / grants `[]` |
| `crash-after-confirm` | `run.AfUQNRHD` | `os._exit(45)` right after `confirm_submission` (`activation_recorded: True`) | 1 activation + 1 `confirmed` row | Comfy `[1, 1, 1]` | Executed 1×; repeated valid receipt idempotent after restart; `"bad"` rejected | `terminal_completed` / grants `[]` |
| `held-cancel` | `run.UPS7QkjH` | Unconfirmed batch held on boot 1; `cancel_queue_item` returned `ok: True` | Grants, seals, activations all empty | Pre `[0]`; Post `[0, 0]` | Visible in `studio_state()["held"]`, removed after cancel, 0 POSTs across 2 more boots | `terminal_cancelled` / grants `[]` |
| `duplicate-retry` | `run.Y6VXq1TM` | Retrying same `submission_id` in-session and post-restart yielded prior status (`awaiting_receipt` / `accepted`) without creating a second batch | Single batch token, 1 activation, 1 confirmation | Comfy `[1, 1, 1]` | Executed exact 1× across 3 boots | `terminal_completed` / grants `[]` |
| `multibatch-partial` | `run.hrB2AxHF` | Batch 1 `awaiting_receipt`, Batch 2 R-1 two-fault `indeterminate` (`shim_fired=1`); confirm activated ONLY Batch 1 | 1 activation (`mpart-ok`), 0 for `mpart-held` | Comfy `[1, 1, 1]` | `mpart-ok` completed 1×; `mpart-held` stayed held across 3 boots (0 POSTs) and cancelled cleanly; Batch 1 receipt stayed idempotent | `mpart-ok` `terminal_completed`, `mpart-held` `terminal_cancelled` |
| `runway-loopback` | `run.Yt3d95rI` | Paid-provider Runway loopback HTTPS proxy inside `bwrap --unshare-all` (**0 real Runway network calls**): unconfirmed + R-1 two-fault (`shim_fired=1`) held; confirmed + duplicate `studio_go` retry (`replayed: True`) + repeated confirm (`idempotent: True`) | Held Runway jobs had 0 activations; confirmed job had 1 activation | Held boots: Runway `[0, 0]`; Confirmed boots: Runway **`[1, 1]`** (`/v1/text_to_image`, `gen4_image`, `rw-bin-1`) | Both held jobs appeared in `studio_state()["held"]` with `provider="runway"` and cancelled cleanly; confirmed job executed exact 1 loopback POST with 0 duplicates | 1 `terminal_completed` (`rw-bin-1`), 2 `terminal_cancelled` / grants `[]` |

**Invariant check:** Across all 17 exact-binary scenarios, **0** jobs reported as indeterminate or unconfirmed ever executed automatically (`0` unauthorized HTTP POSTs).

---

## 5. Packaged GTK/WebKit UI Acceptance (`AVATAR_V2_UITEST=1`)

Executed directly on the unmodified frozen candidate `/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8/AvatarV2` (`proc_exe == /rc/AvatarV2` verified on every launch):

1. **Isolated `full-and-restart` (`run.qVRJZF66`, 2 sequential launches of `/rc/AvatarV2` on the same home):**
   - Pre-seeded 2 held jobs: `ui-held-1` ("Held photo one", unconfirmed two-phase submission) and `ui-held-2` ("Held photo two", R-1 two-fault `dirsync_eio` + `EMFILE` indeterminate hold, `shim_fired=1`).
   - **Launch 1:** `js_errors: []`, `fatal: None`.
     - Views: `make: true`, `forge: true`, `library: true`, `settings: true`.
     - Make recipes: all 7 shown (`look`, `photos`, `voice`, `talk`, `act`, `move`, `scene`), 7 tiles.
     - Free builder & modes: `forge_prompt: true`, `forge_models: true`, `active_image_models: true` (`9b` only), `forge_manual_kept: true`, `supplied_starter_hides_flux: true`, `automatic_starter_shows_flux: true`, `photo_hides_wan: true`, `guided_opens: true`, `script_panel_shown: true`, `automatic_restored: true`.
     - Character Profiles & multi-reference selectors: `character_profiles_ok: true`, `subject_refs_roles: true` (>= 8 roles), `forge_gallery: true`, `make_gallery: true`, `browse_local_present: true`.
     - Existing video workflow: `make_expansion: true`, `scene_estimate: true`, `scene_shots_editor: 1`, `scene_add_shot: 2`.
     - My stuff & Settings: `library_ok: true`, `avatars_ok: true`, `settings_limits: true`, viewer keyboard navigation (`Enter`/`Escape`/next) all `true`, black-on-white `<select>` styling `true`.
     - Original heart branding: `_configure_desktop_icon()` resolved `/rc/_internal/assets/icons/avatar_v2_512.png`, SHA-256 `fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5`.
     - Persistent Needs attention & held-job cancellation: BOTH `ui-held-1` and `ui-held-2` rendered in Make (`make_visible: true`, `make_visible_in_recipe: true`) and Free builder (`forge_visible: true`) with exact labels, IDs, status text (`Held — will not run automatically`), reasons, and Cancel controls; `held_in_active_jobs: []`, `held_label_in_active_rows: []`. Clicking Cancel on `ui-held-1` produced `note: "Cancelled ui-held-1. It will not run."`, `note_class: "note ok"`, `still_listed: false`, `after: ["ui-held-2"]`, `forge_after: ["ui-held-2"]`.
   - **Launch 2 (restart on same home):** `js_errors: []`, `fatal: None`. `ui-held-1` remained retired; `ui-held-2` persisted across restart in both Make and Free builder and cancelled cleanly (`note_class: "note ok"`, `after: []`, `forge_after: []`).
2. **Isolated `cancel-failure` (`run.MdVUFrmO`):**
   - Pre-seeded `ui-failcancel-1` ("Protected held item") with read-only `admissions.sqlite3` / `queue/` / `history/`.
   - Clicking Cancel produced `note_class: "note err"`, truthful error message (`"Could not cancel ui-failcancel-1: Could not cancel it. It may already be running or finished, or its cancellation could not be saved; it stays where it is..."`), `still_listed: true`, and kept `ui-failcancel-1` listed in both Make and Free builder (`js_errors: []`).
3. **Host-level isolated `AVATAR_V2_UITEST=1` (`host_uitest_report.json`):**
   - Confirmed outside `bwrap` (where nested user namespaces are allowed): `script_sandbox_available: true`, `character_profiles_ok: true`, all 4 views `true`, `js_errors: []`, `fatal: None`.
4. **Truthful confirmation & activation messages:** Verified both in `avatar_v2/ui/index.html` (bundled byte-identical `8a7f341a…`) and in `tests/test_r1_receipt_and_lost_response.py` (real Node.js execution against `index.html` confirming `confirmation_unverified` on lost reply and truthful warning on `activation_recorded === false`).

---

## 6. Physical GPU Evidence (RTX 4070 Laptop GPU, 8,188 MiB)

Pre-run live `nvidia-smi` confirmed 5,878–6,738 MiB free VRAM with no competing GPU renders. Unowned desktop processes (Chrome, gnome-calendar, system Ollama) were **never** terminated. All physical runs executed inside isolated `bwrap` GPU namespaces (`isolate-gpu`) using an app-owned private ComfyUI runtime with private `input`/`output`/`temp`/`user` directories, read-only model weights, private Ollama on read-only `/models`, and the **unmodified frozen `/rc/AvatarV2` executable** (`proc_exe == /rc/AvatarV2`).

### 6.1 Fresh physical runs on the new frozen candidate (`f2d1b7a2…`)

| Run / Receipt | Purpose | Admission (mode, free/req MiB) | Outcome & media contract | Graph provenance | Peak VRAM / temp / shutdown |
| --- | --- | --- | --- | --- | --- |
| `S2_warm_control` (`gpu.6cz5oMgN`) | FLUX.2 Klein 9B still + **real warm reuse** | Job A (`28dbad45a3`): `cold_load` (5,868 / 5,632)<br>Job B (`bce86b1772`): **`verified_warm_reuse`** (2,118 / 1,280) | Both `done` (205.0s, 177.9s); both 1024×1024 PNG (1,003,567 B and 1,029,833 B) | `echoed_graph_verified: True` on both (exact SHA-256 match) | Peak 7,430 MiB (min free 351 MiB), 88 °C |
| `S1_serialized_eviction` (`gpu.6cz5oMgN`) | **Completed `/free` eviction → cold admission** | Job A (`9877b4f7c3`): `cold_load` (6,535 / 5,632)<br>Real `POST /free` (HTTP 200): `torch_active_mb` **4,346 → 227 MiB**, `eviction_confirmed_before_release: True`, `job_a_receipt_existed: True`<br>Job B (`33bce2d78d`): **`cold_load`** (6,729 / 5,632) | Both `done` (191.6s, 191.5s); both 1024×1024 PNG (1,142,118 B and 1,206,196 B) | `echoed_graph_verified: True` on both (exact SHA-256 match) | Peak 7,535 MiB (min free 247 MiB), 89 °C |
| `S3_guided_default_vlm` (`gpu.6cz5oMgN`) | **Qwen3-VL 8B Guided inspection** + VRAM release | `083837911b`: `cold_load` (6,813 / 5,632) | `done` (265.3s); 1024×1024 PNG (1,336,768 B); inspector **`qwen3-vl:8b-instruct`** (`sequential_gpu_vlm`), label `Review recommended`; `post-vlm-ollama-unload` **`released: True`** (0 active VRAM models, 6,658 MiB free) | `echoed_graph_verified: True` (exact SHA-256 match) | Peak 7,726 MiB, 88 °C; after `comfyui_stop()`: `final_comfy_alive: False`, **6,901 MiB free** (881 MiB used) |
| `R3_wan_a14b` (`gpu.eleWZeUU`) | **Wan 2.2 A14B Q4 Lightning 81-frame video** | `7525937636`: `cold_load` `wan22_a14b` (6,651 / 5,632); pre/post cleanup events `pre-render:low_memory` and `post-render:done · release for sequential VLM QA` | `done` (279.55s); `Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf` (4 steps, cfg 1.0); **832×480, 81 frames, 16 fps, 5.0625s**, `ffmpeg -xerror` full decode `rc=0` (stderr empty); starter PNG SHA-256 unchanged (`523e3695…`) | `echoed_graph_verified: True` (`ca845c4b…` exact match) | Peak 7,459 MiB (min free 323 MiB), 88 °C; after `comfyui_stop()`: `final_comfy_alive: False`, **6,734 MiB free** (1,047 MiB used) |

### 6.2 GPU Memory Manager controls (`AGENTS.md` / `docs/GPU_MEMORY_MANAGER.md`)

Verified on the frozen candidate PYZ (`avatar_v2/gpu_memory.py` and `avatar_v2/render_queue.py`):

- `nvidia-smi` telemetry verified live across all physical runs.
- `GPUMemoryManager` defaults verified: `enabled=True` (`AVATAR_V2_GPU_AUTOCLEAN`), `threshold=0.85` (`AVATAR_V2_GPU_THRESHOLD`), `check_interval_s=5.0` (`AVATAR_V2_GPU_CHECK_INTERVAL`).
- `MEMORY_SENSITIVE_PROFILES`: `['int8_12gb', 'low_memory', 'low_memory_quality']` force clean-memory preflight (`pre-render:low_memory` observed in physical Wan run `gpu.eleWZeUU`).
- Pre/post render cleanup via ComfyUI `POST /free` verified physically; `tools/gpu_cleaner_legacy.py` not imported; zero unrelated processes terminated.

### 6.3 Reused evidence and remaining unverified boundaries

- **Reused historical evidence (unchanged code boundaries):** Only 5 files changed between RC9 (`3fb372a`) and `f600cb80` (`desktop.py`, `desktop_studio.py`, `js_bridge.py`, `render_queue.py`, `ui/index.html`). Unchanged boundaries (`gpu_memory.py`, `workflow_router.py`, `media_validation.py`, `visual_inspector.py`, `correction_engine.py`, `voiceover.py`, `providers/comfyui.py`, `providers/runway.py`, all workflow JSONs) retain valid historical physical/unit evidence from `docs/audit/final_candidate_physical_gpu_evidence.json` and `docs/audit/AVATAR_V2_RC9_INDEPENDENT_RECHECK.md` (labeled as reused evidence).
- **Remaining unverified boundaries (explicitly declared):**
  1. **Platform:** Linux desktop candidate only; no Windows `.exe` was built or tested on Windows hardware.
  2. **Real paid Runway API calls:** Verified via loopback HTTPS proxy inside `bwrap --unshare-all` (0 real Runway credit spend).
  3. **Physical narrated Wan render & physical H3 multi-profile sweep:** Narrated 81-frame video contract is verified on the exact binary with stand-in renderer (RC9 reused) and unit tests; physical Wan video above exercised the default un-narrated A14B Q4 Lightning path. H3 profile-sweep logic is verified in the 622-test suite (`test_gpu_memory.py`, `test_sprint1_gpu_foundation.py`, `test_v2.py`) and pre/post cleanup traces in `gpu.eleWZeUU`, not via a multi-profile Windows/Linux sweep matrix on this build.
  4. **Independent review:** This report is packaging/remediation-side verification and requires separate independent verification before any merge or promotion.

---

## 7. Preservation Verification

All protected files, prior candidates, rollback archives, owner settings/registry, launchers, model weights, heart icons, and architecture boundaries remain untouched vs. the 2026-11-30 baseline:

| Protected asset | Verified SHA-256 | Status |
| --- | --- | --- |
| `/home/jd/.avatar_v2/desktop.json` | `5dd11ff5d7dffc72a8542c9a67461aaf20501016c7cad1e13c4b256af7fbf043` | Unchanged (mtime `2026-11-24 12:15:13`) |
| `/home/jd/.avatar_v2/managed_assets.json` | `6d996af61b735a7fd51b4dfcef067db33de5eeb471b86e93986383093e5057b3` | Unchanged (52 records untouched; A-09 cleanup **not** run) |
| `/home/jd/.local/share/applications/avatar-v2.desktop` | `c12a013fa99a377a43981638b9a80a42ead9711ca8325ca60fe1105c55093bbe` | Unchanged |
| `/home/jd/Desktop/avatar-v2.desktop` | `c12a013fa99a377a43981638b9a80a42ead9711ca8325ca60fe1105c55093bbe` | Unchanged |
| `/home/jd/.local/share/applications/avatar-v2-ffplay.desktop` | `76e415df9d5aed747de07e2b4af863b30042a8a86f2f6d45b1ee74941b1d5e08` | Unchanged |
| `/home/jd/avatar_project/scripts/launch_avatar_v2.sh` | `d2a5077d3b24b9b74ede3fd4f3cf775a86d3d68bfbdb47abf338ce59a6025924` | Unchanged |
| `/home/jd/avatar_project/dist/AvatarV2/AvatarV2` (Production) | `8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893` | Unchanged (full tree `c2d2da88e9324ea5…`, 42,705 entries) |
| `/home/jd/avatar_rc5/dist/AvatarV2.rc5/AvatarV2` | `d9f22e7e171f3fb91dd2dec5113de0c9d7fb2a7b19623d8c1d4a19f189f9c420` | Unchanged |
| `/home/jd/avatar_rc6/dist/AvatarV2.rc6/AvatarV2` | `ce3fe4e40d7e1ba4f2c4c44489d2ed5b4ad577c984fd9a38d09ba37717102de6` | Unchanged |
| `/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2` | `99b1f6d0212b37ad91e09405e9e4949c736dd33a6fbcd688903771af399703c9` | Unchanged |
| `/home/jd/avatar_rc8/dist/AvatarV2.rc8/AvatarV2` | `dadf517661ebd846b8b73338c3aaadb69349c9fe4c05e7c119d11649f42ef8d4` | Unchanged (full tree `ac60e8ba4d8e299d…`, 42,720 entries) |
| `/home/jd/avatar_rc9_candidate/dist/AvatarV2.rc9/AvatarV2` | `23a71e0e6e0b659ace66deb850780f04923c33a4419132be248a29e346fd1336` | Unchanged (full tree `6aed209cf75d1d2b…`, 42,720 entries) |
| `/home/jd/avatar_final_rc/dist/AvatarV2.final/AvatarV2` | `14d8d24613e2953a902ac5997c27db3cd2bc574a5c93ecbfbd190d294dda340f` | Unchanged (full tree `48fc836bbc8462ac…`, 42,720 entries) |
| Legacy rollback archive (`avatar_v2_prod_legacy_20261128`) | `SHA256SUMS.txt`: **22 OK, 0 failed** | Unchanged |
| Installed heart icons (128 / 256 / 512 px) | `b92c58ed…` / `51ea42f8…` / `fc51c0ce…` | Unchanged |
| Model weights (`/home/jd/AvatarForge/comfyui/models/diffusion_models/`) | Original Nov 22–24 GGUF weights intact | Unchanged |
| `.serena/` | Preserved untracked in `/home/jd/avatar_r1_remediation` | Preserved |

- **Architecture preservation:** Diff `3fb372a..f600cb80` touches only `desktop.py`, `desktop_studio.py`, `js_bridge.py`, `render_queue.py`, and `ui/index.html`. Original FLUX multi-reference (`ReferenceLatent`), Wan first/last-frame (`WanFirstLastFrameToVideo`), multi-shot, masked editing, Character Profiles, and specialist architectures are preserved. Clip-to-Scene Studio is **not** implemented in this release.

---

## 8. Remaining Owner Decisions

1. **Independent recheck & promotion:** Authorize an independent reviewer to re-verify candidate `/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8` before any merge or production promotion.
2. **A-09 managed-assets registry cleanup:** Approve or decline running `docs/audit/a09_owner_registry_cleanup_plan.sh` on the 52 test records in `/home/jd/.avatar_v2/managed_assets.json` (not executed).
3. **Receipt digest naming/keying (non-blocking follow-up):** Decide whether a future release should upgrade the unkeyed SHA-256 `mac` segment to a keyed HMAC or rename it for clarity (no exploit within local trust boundary; see §3.2).
4. **Carried P2/P3 items from RC9 independent recheck:**
   - **N-2 (P3):** Bind restored checkpoints to admitted `admission_records.payload_json` on restore.
   - **N-3 (P3 / owner):** Policy for narration audio longer than the 81-frame video clip (silent trim vs. warn vs. refuse).
   - **N-4 (P3):** Widen prohibition extraction to include `"must not <verb>"`.
   - **Carried P2:** F17 script temp path, F19 pin reconciliation, F21 packaged A1111, reference-import retry.

---

## 9. Independent-Review Instructions

All commands use `/home/jd/avatar_project/.venv314/bin/python` and leave production untouched:

```sh
# 1. Verify immutable candidate identity & 100% source correspondence against frozen commit f600cb80
/home/jd/avatar_project/.venv314/bin/python /home/jd/avatar_r1_remediation/scripts/verify_rc5_bundle.py \
  /home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8 f600cb80ff7206a8f89d19dd0a29cae6d3334693

# 2. Re-run full source suite in disposable HOME/XDG
HOME=/tmp/review-home XDG_CACHE_HOME=/tmp/review-xdg/cache XDG_CONFIG_HOME=/tmp/review-xdg/config \
  XDG_DATA_HOME=/tmp/review-xdg/data PYTHONPATH=/home/jd/avatar_r1_remediation \
  /home/jd/avatar_project/.venv314/bin/python -m pytest -o addopts='' -ra tests

# 3. Launch candidate in isolated HOME for interactive or AVATAR_V2_UITEST=1 inspection
HOME=/tmp/review-ui-home AVATAR_V2_CANDIDATE_DIR=/home/jd/avatar_r1_final_candidate/dist/AvatarV2.r1_f600cb8 \
  AVATAR_V2_UITEST=1 /home/jd/avatar_r1_remediation/scripts/launch_avatar_v2.sh

# 4. Inspect structured machine-readable evidence summary committed on this review branch
cat docs/audit/r1_packaging_evidence_summary.json
```

---

## 10. Rollback Procedure

No production binary, launcher, setting, or asset was modified or promoted. Production remains at `/home/jd/avatar_project/dist/AvatarV2/AvatarV2` (`8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893`).

- **Immediate fallback launch of existing production:**

```sh
AVATAR_V2_ROLLBACK_LEGACY=1 /home/jd/avatar_project/scripts/launch_avatar_v2.sh
```

- **Full offline archive verification / restore (if ever needed after a future approved promotion):**
  The legacy archive at `/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128` passes `sha256sum -c SHA256SUMS.txt` (**22 OK, 0 failed**) and can restore production without touching owner media or settings.
- **Candidate removal:** To discard this unpromoted candidate, run `chmod -R u+w /home/jd/avatar_r1_final_candidate && rm -rf /home/jd/avatar_r1_final_candidate`.

---

**Final disposition:** `READY_FOR_INDEPENDENT_RECHECK`
