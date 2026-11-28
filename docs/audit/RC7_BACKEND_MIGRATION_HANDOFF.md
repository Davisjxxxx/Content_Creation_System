# Avatar V2 — Backend Migration, Heart Icon Preservation & RC7 Handoff

**Status:** Prepared in isolation · Pending independent release clearance and explicit owner authorization before promotion or production launcher switch.

## 1. New Backend Target

| Item | Verified Value |
|---|---|
| Repository / branch | `Davisjxxxx/Content_Creation_System` · `rc7-backend-migration` |
| Baseline | RC6 build source `e6f0995403c800ba20dbcf05737f664d3b457bb1` (`rc6-focused-remediation`) |
| RC7 build source commit | `4db4e6e9aaa338cc108e30b1d35cc48a0a46d6d2` |
| Isolated worktree | `/home/jd/avatar_rc7` |
| Packaged executable | `/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2` |
| Executable SHA-256 | `99b1f6d0212b37ad91e09405e9e4949c736dd33a6fbcd688903771af399703c9` |
| Full bundle SHA-256 | `72f8caa3eb59c74b58d2fc13dd5371e7ccf26b3e76bff7a7d5a97579a30b73ed` (42,720 entries) |
| Source correspondence | 61 application code objects + 15 bundled assets (UI HTML, prompt libraries, SDK, 4 workflows, 8 heart icons) matched Git blobs with 0 mismatches |

## 2. Original Heart Icon Verification

All 8 original heart icon PNGs from `assets/icons/` were preserved byte-for-byte without regeneration, bundled into the PyInstaller package (`scripts/avatar_v2.spec`), installed across all 8 hicolor sizes by `scripts/install_linux_desktop.sh`, and bound to the GTK window/taskbar via `avatar_v2/desktop.py` (`GLib.set_prgname("avatar-v2")`, `GLib.set_application_name("Avatar V2")`, `Gtk.Window.set_default_icon_list(...)`, and `webview.start(..., icon=...)`):

| Size | File | SHA-256 |
|---|---|---|
| 16×16 | `assets/icons/avatar_v2_16.png` | `ed9f1b2ccc330ed88e8ca34026f0283be0f3a28edd76f9a6112db2b834cc112f` |
| 24×24 | `assets/icons/avatar_v2_24.png` | `d0b5c6ff6dcb9152d137a679306856e74e57f142d8215f8823ed66b019d39b9b` |
| 32×32 | `assets/icons/avatar_v2_32.png` | `25a10ce5437369e78f577dc6a57fe6bb17561a32b976ba4b32a869288a82c1d5` |
| 48×48 | `assets/icons/avatar_v2_48.png` | `e05a514103a7f24d8800bf0a82e8cedd0f9c4a38f41603c022e7102de08c5eb8` |
| 64×64 | `assets/icons/avatar_v2_64.png` | `6cdcef7ac64957bbe415e262fd4ef3852e1b204a872038318e8d5cc7b9840315` |
| 128×128 | `assets/icons/avatar_v2_128.png` | `b92c58ed5e1c52600f8d369e646e85d3516eef4e2f602a6f21774125836acee6` |
| 256×256 | `assets/icons/avatar_v2_256.png` | `51ea42f8291dd1cf90c063064509374374430abcf780c87ca348a2bee4981a7a` |
| 512×512 | `assets/icons/avatar_v2_512.png` | `fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5` |

## 3. RC6 P1 Release Blockers Resolved

1. **Indeterminate SQLite admissions & positive dispatch authorization (`avatar_v2/render_queue.py`, `desktop.py`, `desktop_studio.py`, `desktop_presenter.py`):**
   - Provisional `items/<id>.json` files are written pre-commit with `runtime.dispatch_authorized = False`.
   - Only after durable SQLite admission is confirmed for the entire batch does `_authorize_dispatch` update each item checkpoint (`dispatch_authorized = True`) and then atomically commit `(job, token)` rows to SQLite `dispatch_authorizations`.
   - `_show_indeterminate_admission` durably marks `admission_indeterminate` (best-effort), `clear_finished()` retains unresolved indeterminate items, and `cancel()` permits explicit cancellation during recovery (writing terminal `cancelled` history, retiring `items/<id>.json`, and releasing pins).
   - `_restore()` refuses to auto-execute any queued item lacking BOTH `runtime.dispatch_authorized == True` AND a matching SQLite `dispatch_authorizations` row — even if persisting `admission_indeterminate` failed and left the original provisional `queued` checkpoint on disk.
   - Direct `DesktopAPI.studio_go`, `queue_runway`, and `lesson_render` catch `AdmissionIndeterminate` and return structured `recovery_required: true` responses.
2. **Local ComfyUI finality gate bypass (`avatar_v2/inspection_contract.py`):**
   - `revalidate_item_inspections` now enforces `prompt_id` and `renderer_finality` unconditionally whenever `item.get("provider") == "comfyui"`, preventing local records with missing/null `prompt_id` from displaying `Requirements verified`.
3. **Adjacent terminal-state hardening (`avatar_v2/render_queue.py`):**
   - Post-replace directory `fsync` verification compares against `json.loads(json.dumps(snapshot))`.
   - Legacy no-token restore routes through `_finalize_terminal(legacy)` so an unwritable `history_dir` does not crash startup.

## 4. Legacy Production Backend Archive

| Item | Value |
|---|---|
| Archive location | `/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128` |
| Archive integrity SHA-256 (`SHA256SUMS.txt`) | `38fdcfa7e7d7c8dc36a3b56caea9b1f31b45737b7561d4abd4f8cfacf32d8a8f` (22 files, all `OK`) |
| Preserved live prod executable (untouched) | `/home/jd/avatar_project/dist/AvatarV2/AvatarV2` · SHA-256 `8e71ad4d409f38c69f813ada968ccca1bf17832e7325b4eb5303e130002d4893` |
| Prod bundle SHA-256 | `c2d2da88e9324ea552cbec539e901ce3219050ff115c37341c193e26d6c876fc` (42,705 entries) |
| Compressed restorable binary archive | `binary_archive/AvatarV2_prod_20261124.tar.gz` (121.8 MB; zero model weights duplicated) |
| Config backup (non-secret) | `config_backup/desktop.json` · SHA-256 `5dd11ff5d7dffc72a8542c9a67461aaf20501016c7cad1e13c4b256af7fbf043` |
| Model references | Inventory of `/home/jd/AvatarForge/comfyui/models` recorded in `ARCHIVE_MANIFEST.json` (zero weights moved/copied) |
| Rollback documentation | `/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128/ROLLBACK.md` |

## 5. Launcher Status & Isolation

- **Active production desktop shortcuts (untouched):**
  - `/home/jd/.local/share/applications/avatar-v2.desktop` (`c12a013f...`)
  - `/home/jd/Desktop/avatar-v2.desktop` (`c12a013f...`)
  - `/home/jd/avatar_project/scripts/launch_avatar_v2.sh`
- **Prepared migration launcher & installer (in `/home/jd/avatar_rc7`):**
  - `/home/jd/avatar_rc7/scripts/launch_avatar_v2.sh` (supports `AVATAR_V2_RC7=1`, `AVATAR_V2_RC6=1`, `AVATAR_V2_CANDIDATE_DIR=...`, and explicit rollback `AVATAR_V2_ROLLBACK_LEGACY=1`; defaults to production `dist/AvatarV2/AvatarV2`)
  - `/home/jd/avatar_rc7/scripts/avatar-v2.desktop.in` (`Icon=avatar-v2`, `StartupWMClass=avatar-v2`)
  - `/home/jd/avatar_rc7/scripts/install_linux_desktop.sh` (installs all 8 heart icon sizes 16–512 px; supports `--icons-only`)

## 6. Acceptance Verification

- **Full source test suite:** `524 passed, 0 failed` (`pytest` in `/home/jd/avatar_rc7`, including the 6-step admission safety regression in `tests/test_rc7_migration_and_blockers.py`).
- **Packaged RC7 executable (`/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2`):**
  - **6-step indeterminate + failed indeterminate-persist scenario:** Reproduced on prior RC7 `42b0d41` (auto-executed `POST /prompt` on restart). On rebuilt RC7 `4db4e6e`, SQLite committed `ind-6step`, `_admission_members()` raised `OperationalError`, `items_dir` was locked (`0o500`) so persisting `admission_indeterminate` failed, preserving the original provisional `queued` checkpoint (`dispatch_authorized: false`). Restarting `/rc/AvatarV2` with SQLite readable issued **`0` POSTs** and restored `error / recovery_required (admission_indeterminate)`; explicit `cancel()` returned `True`, committed `cancelled/cancelled` to history, and Boot 2 issued **`0` POSTs**.
  - **Admission positive & negative controls:** Replayed `binary_probe admission` (post-commit readable DB executes once across two boots) and `binary_probe rejected` (pre-commit failure submits `0` prompts) cleanly against `/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2`.
  - **Heart icons:** All 8 heart icon pixbufs (`16×16` through `512×512`) loaded in GTK default icon list with `prgname=avatar-v2`, `app_name=Avatar V2`, and `avatar_v2_512.png` SHA-256 verified.
  - **Blocker 2 (ComfyUI finality):** Local ComfyUI record with `prompt_id=None` and no `renderer_finality` displayed `Not inspected` across `present_job`, History API, Studio API, and `verification_record`.
  - **Packaged WebKit UI smoke:** All 4 views (`make`, `forge`, `library`, `settings`), all 7 recipes, `browse_local_present: true`, `settings_limits: true`, `automatic_restored: true`, `subject_refs_roles: true`, `character_profiles_ok: true`, `script_panel_shown: true`, and `0` JS errors.
- **Preservation:** Production binary (`8e71ad4d...`), RC1–RC6 candidates, `/home/jd/.avatar_v2/desktop.json` (`5dd11ff5...`), desktop shortcuts (`c12a013f...`), and `/home/jd/AvatarForge` models all preserved intact.

## 7. Remaining Release Gate & Rollback

- **Remaining blockers before production activation:** Independent release recheck of `4db4e6e9aaa338cc108e30b1d35cc48a0a46d6d2` / `/home/jd/avatar_rc7/dist/AvatarV2.rc7/AvatarV2` and explicit owner authorization.
- **Rollback:** Production has not been modified. After any future promotion, restore from `/home/jd/avatar_project_archives/avatar_v2_prod_legacy_20261128/ROLLBACK.md` or run with `AVATAR_V2_ROLLBACK_LEGACY=1`.
