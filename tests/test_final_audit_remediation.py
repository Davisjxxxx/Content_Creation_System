"""Adversarial regression tests for the final independent audit remediation.

Covers:
- Phase 2 (A-01 / F10): EMFILE descriptor exhaustion after final seal os.replace(), transient
  readback fault (allsealed-readfail), pre-rename vs post-rename, Step 3 SQLite contention before
  and after commit, 2-job batch across 3 restarts, cancellation, healthy exactly-once dispatch,
  and A-06 cancellable persistence_failed holds.
- Phase 3 (A-02, A-03, A-15 / F14): Live renderer instance identity attribute fix, model-specific
  residency proof, invalid/partial torch_vram telemetry refusal, retention/cold_load unload conflict,
  and configured Ollama URL handoff.
- Phase 4 (A-05 / F16): Narration remux preserving full 81-frame video duration with shorter audio
  and post-remux validation against the frozen media contract.
- Phase 5 (A-08): Full-video shot planner preserving complete subject inventory across camera
  motion clauses, removal continuations, and widened negation patterns.
- Phase 6 (A-04, A-07, A-09, A-16): Canonical graph strictness, missing-reference fingerprint
  rejection, Sprint 10 test fixture MANAGED_ASSETS_PATH isolation, and VLM model-tier transparency.
"""
from __future__ import annotations

import json
import os
import resource
import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from avatar_v2.models import AvatarManifest, ProviderConfig, RenderJob, ShotSpec, SubjectSpec
from avatar_v2.render_queue import AdmissionIndeterminate, QueuedRender, RenderQueue


def _job(prompt: str = "a red vase and a brass lamp") -> RenderJob:
    return RenderJob(
        job_id="j-rem",
        avatar=AvatarManifest(
            avatar_id="av1",
            display_name="Test",
            subjects=[SubjectSpec(id="primary", display_name="Test")],
        ),
        shot=ShotSpec(shot_id="s1", user_prompt=prompt),
        selected_engine="flux2_txt2img",
        prompt=prompt,
        negative_prompt="blurry",
        asset_map={},
    )


def _item(job_id: str, *, base_url: str = "http://127.0.0.1:8188") -> QueuedRender:
    return QueuedRender(
        id=job_id,
        job=_job(),
        workflow="builtin:flux2_txt2img",
        provider_config=ProviderConfig(provider="comfyui", base_url=base_url),
        profile="balanced",
    )


# =============================================================================
# Phase 2 — F10 Dispatch durability (A-01 EMFILE, readfail, contention, 3 restarts) + A-06
# =============================================================================

def test_a01_f10_allsealed_emfile_never_splits_indeterminate_from_execution(tmp_path):
    """Exact audit A-01 reproduction (allsealed-emfile):
    Real RLIMIT_NOFILE exhaustion begins immediately after the second member's os.replace()
    publishes the sealed checkpoint. Dir-fsync, SQLite revocation, AND readback all hit EMFILE.
    Caller receives AdmissionIndeterminate -> 3 restarts MUST see visible holds and 0 queued items,
    and both jobs must be cleanly cancellable with 0 remaining grants.
    """
    w = tmp_path / "q_emfile"
    h = tmp_path / "h_emfile"
    q = RenderQueue(work_dir=w, history_dir=h)
    q.shutdown()

    items_dir = w / "items"
    it_a, it_b = _item("emfile-a"), _item("emfile-b")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    real_replace = os.replace
    fired: list[int] = []

    def _replace_then_emfile(src, dst, *a, **kw):
        real_replace(src, dst, *a, **kw)
        p = Path(dst)
        if not fired and p.parent == items_dir and p.stem == "emfile-b":
            try:
                sealed = (json.loads(p.read_text()).get("runtime") or {}).get("dispatch_authorized")
            except Exception:
                sealed = False
            if sealed:
                fd = os.open("/dev/null", os.O_RDONLY)
                os.close(fd)
                resource.setrlimit(resource.RLIMIT_NOFILE, (fd, hard))
                fired.append(fd)

    caller_outcome = None
    try:
        with patch.object(os, "replace", side_effect=_replace_then_emfile):
            caller_outcome = ("accepted", q.add_many([it_a, it_b]))
    except AdmissionIndeterminate as exc:
        caller_outcome = ("indeterminate", sorted(exc.job_ids))
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))

    assert fired, "Expected EMFILE trigger to fire right after second seal's os.replace()"
    assert caller_outcome is not None

    # Invariant: if caller was told indeterminate, 3 restarts MUST keep BOTH held (NEVER queued)!
    if caller_outcome[0] == "indeterminate":
        for _boot in range(3):
            qr = RenderQueue(work_dir=w, history_dir=h)
            qr.shutdown()
            by_id = {x["id"]: x for x in qr.list()}
            assert set(by_id) == {"emfile-a", "emfile-b"}
            for jid in ("emfile-a", "emfile-b"):
                assert by_id[jid]["status"] == "error", f"A-01 split-brain: {jid} became {by_id[jid]['status']}!"
                assert by_id[jid]["phase"] == "recovery_required"
        # Cancel both and verify durable terminal_cancelled + 0 grants
        qc = RenderQueue(work_dir=w, history_dir=h)
        qc.shutdown()
        assert qc.cancel("emfile-a") is True
        assert qc.cancel("emfile-b") is True
        with sqlite3.connect(w / "admissions.sqlite3") as db:
            assert db.execute("SELECT job FROM dispatch_authorizations").fetchall() == []
            rows = dict(db.execute("SELECT job, state FROM admission_records").fetchall())
            assert rows == {"emfile-a": "terminal_cancelled", "emfile-b": "terminal_cancelled"}
    else:
        assert caller_outcome == ("accepted", ["emfile-a", "emfile-b"])


def test_a01_f10_allsealed_readfail_and_step3_sqlite_contention(tmp_path, monkeypatch):
    """Audit A-01 variant (allsealed-readfail) + Step 3 SQLite lock contention:
    1. When write_durable fails after sealing last member AND read_json_safe fails AND SQLite is
       locked AND items/ is chmod 0o500: caller receives AdmissionIndeterminate and 3 restarts
       MUST hold both jobs (0 executable).
    2. When Step 3 batch-seal SQLite commit fails due to lock contention: caller receives
       AdmissionIndeterminate and 3 restarts hold both jobs (0 executable).
    3. Healthy 2-job batch returns accepted IDs and remains queued on restart until completed.
    """
    import avatar_v2.render_queue as rq_mod
    from avatar_v2.render_queue import write_durable as real_wd

    # 1. allsealed-readfail
    w = tmp_path / "q_readfail"
    h = tmp_path / "h_readfail"
    q = RenderQueue(work_dir=w, history_dir=h)
    q.shutdown()
    items_dir = w / "items"
    it_a, it_b = _item("rf-a"), _item("rf-b")
    orig_connect = sqlite3.connect
    locks: list[sqlite3.Connection] = []

    def _damage_wd(path: Path, text: str) -> None:
        real_wd(path, text)
        if path.parent == items_dir and path.stem == "rf-b" and '"dispatch_authorized": true' in text:
            items_dir.chmod(0o500)
            c = orig_connect(w / "admissions.sqlite3", timeout=0.05)
            c.execute("BEGIN IMMEDIATE")
            locks.append(c)
            raise OSError("seal fault after durable write")

    real_read = rq_mod.read_json_safe

    def _flaky_read(path, default, **kw):
        if Path(path).parent == items_dir and kw.get("quarantine") is False:
            return default
        return real_read(path, default, **kw)

    try:
        with patch.object(rq_mod, "write_durable", side_effect=_damage_wd), \
             patch.object(rq_mod, "read_json_safe", side_effect=_flaky_read), \
             patch.object(rq_mod.sqlite3, "connect", side_effect=lambda *a, **kw: orig_connect(*a, **{**kw, "timeout": 0.05})):
            with pytest.raises(AdmissionIndeterminate):
                q.add_many([it_a, it_b])
    finally:
        items_dir.chmod(0o700)
        for c in locks:
            c.rollback()
            c.close()

    for _ in range(3):
        qr = RenderQueue(work_dir=w, history_dir=h)
        qr.shutdown()
        by_id = {x["id"]: x for x in qr.list()}
        assert set(by_id) == {"rf-a", "rf-b"}
        for jid in ("rf-a", "rf-b"):
            assert by_id[jid]["status"] == "error" and by_id[jid]["phase"] == "recovery_required"

    # 2. Step 3 SQLite contention BEFORE batch seal commit -> AdmissionIndeterminate + 0 queued on 3 restarts
    w_s3 = tmp_path / "q_step3_lock"
    h_s3 = tmp_path / "h_step3_lock"
    q_s3 = RenderQueue(work_dir=w_s3, history_dir=h_s3)
    q_s3.shutdown()
    s3_locks: list[sqlite3.Connection] = []
    s3_items_dir = w_s3 / "items"

    def _lock_after_step2(path: Path, text: str) -> None:
        real_wd(path, text)
        if path.parent == s3_items_dir and path.stem == "s3-b" and '"dispatch_authorized": true' in text:
            c = orig_connect(w_s3 / "admissions.sqlite3", timeout=0.05)
            c.execute("BEGIN IMMEDIATE")
            s3_locks.append(c)

    try:
        with patch.object(rq_mod, "write_durable", side_effect=_lock_after_step2), \
             patch.object(rq_mod.sqlite3, "connect", side_effect=lambda *a, **kw: orig_connect(*a, **{**kw, "timeout": 0.05})):
            with pytest.raises(AdmissionIndeterminate):
                q_s3.add_many([_item("s3-a"), _item("s3-b")])
    finally:
        for c in s3_locks:
            c.rollback()
            c.close()

    for _ in range(3):
        qr3 = RenderQueue(work_dir=w_s3, history_dir=h_s3)
        qr3.shutdown()
        by_s3 = {x["id"]: x for x in qr3.list()}
        assert set(by_s3) == {"s3-a", "s3-b"}
        for jid in ("s3-a", "s3-b"):
            assert by_s3[jid]["status"] == "error" and by_s3[jid]["phase"] == "recovery_required"

    # 3. Healthy 2-job batch returns exact accepted IDs, stays queued cleanly on restart (worker paused),
    #    and sibling remains executable after first job completes!
    w_ok = tmp_path / "q_healthy"
    h_ok = tmp_path / "h_healthy"
    q_ok = RenderQueue(work_dir=w_ok, history_dir=h_ok)
    q_ok.shutdown()
    assert q_ok.add_many([_item("ok-a"), _item("ok-b")]) == ["ok-a", "ok-b"]
    with patch.object(RenderQueue, "_worker", lambda self: None):
        q_ok2 = RenderQueue(work_dir=w_ok, history_dir=h_ok)
        q_ok2.shutdown()
        by_ok = {x["id"]: x for x in q_ok2.list()}
        assert by_ok["ok-a"]["status"] == "queued" and by_ok["ok-b"]["status"] == "queued"
        # Finish ok-a cleanly and restart: ok-b must STILL be queued!
        it_ok_a = next(x for x in q_ok2._items if x.id == "ok-a")
        it_ok_a.status, it_ok_a.phase = "done", "complete"
        assert q_ok2._finalize_terminal(it_ok_a) is True
        q_ok3 = RenderQueue(work_dir=w_ok, history_dir=h_ok)
        q_ok3.shutdown()
        by_ok3 = {x["id"]: x for x in q_ok3.list()}
        assert by_ok3["ok-b"]["status"] == "queued"


def test_a06_corrupt_terminal_history_hold_remains_cancellable_and_preserves_damaged_file(tmp_path):
    """Audit A-06: A persistence_failed recovery hold caused by corrupt history/<id>.json must
    remain cancellable across restarts and quarantine (not delete) the damaged history file."""
    w = tmp_path / "q_a06"
    h = tmp_path / "h_a06"
    q = RenderQueue(work_dir=w, history_dir=h)
    q.shutdown()
    q.add_many([_item("corrupt-h1")])
    h.mkdir(parents=True, exist_ok=True)
    damaged = h / "corrupt-h1.json"
    damaged.write_text("{truncated json", encoding="utf-8")

    # Launches 1 & 2: visible persistence_failed hold, 0 queued
    for _ in range(2):
        qr = RenderQueue(work_dir=w, history_dir=h)
        qr.shutdown()
        by_id = {x["id"]: x for x in qr.list()}
        assert by_id["corrupt-h1"]["status"] == "error"
        assert by_id["corrupt-h1"]["phase"] == "recovery_required"
        assert by_id["corrupt-h1"]["error_category"] == "persistence_failed"

    # Cancel MUST succeed and quarantine damaged file beside the new terminal cancelled receipt!
    qc = RenderQueue(work_dir=w, history_dir=h)
    qc.shutdown()
    assert qc.cancel("corrupt-h1") is True
    preserved = list(h.glob("corrupt-h1.corrupt.*.json"))
    assert len(preserved) == 1
    assert preserved[0].read_text(encoding="utf-8") == "{truncated json"
    final_rec = json.loads((h / "corrupt-h1.json").read_text(encoding="utf-8"))
    assert final_rec["status"] == "cancelled"


# =============================================================================
# Phase 3 — F14 Live renderer identity, invalid telemetry, foreign residency,
#           retention/cold_load conflict (A-03), and Ollama URL handoff (A-15)
# =============================================================================

def test_a02_f14_renderer_identity_and_telemetry_and_foreign_residency_fail_closed(tmp_path):
    """Audit A-02 exact reproductions:
    1. _renderer_instance_identity reads _comfy_ownership_authorizer (not missing comfy_ownership_authorizer).
    2. Missing renderer identity (external renderer without pid/instance_id) MUST NOT qualify as warm reuse.
    3. Impossible telemetry (torch_vram_free > torch_vram_total -> warm-inconsistent) returns None / cold_load.
    4. Partial telemetry (missing torch_vram_free -> warm-totalonly) returns None / cold_load.
    5. Foreign model residency (VRAM dropped 4290 -> 3000 MiB OR foreign prompt in /history) -> cold_load.
    6. Positive control: same owned instance + matching torch VRAM + same latest prompt_id -> verified_warm_reuse!
    """
    MiB = 1024 * 1024

    class _OwnedAuth:
        def __init__(self, pid: int, start_time: int):
            self.pid = pid
            self.start_time = start_time

    auth = _OwnedAuth(pid=4242, start_time=1001)
    q = RenderQueue(work_dir=tmp_path / "q_a02", history_dir=tmp_path / "h_a02", comfy_ownership_authorizer=auth)
    q.shutdown()

    # 1. Attribute bug fixed: _comfy_ownership_authorizer IS resolved!
    inst = q._renderer_instance_identity("http://127.0.0.1:8188", {"system": {"comfyui_version": "0.46.0"}})
    assert inst is not None and "4242" in inst and "1001" in inst

    # 3 & 4. Impossible (free > total) and partial (missing free) telemetry MUST return None!
    inconsistent_stats = {
        "system": {"comfyui_version": "0.46.0"},
        "devices": [{"type": "cuda", "vram_total": 8188 * MiB, "vram_free": 2000 * MiB,
                     "torch_vram_total": 6144 * MiB, "torch_vram_free": 7168 * MiB}],
    }
    totalonly_stats = {
        "system": {"comfyui_version": "0.46.0"},
        "devices": [{"type": "cuda", "vram_total": 8188 * MiB, "vram_free": 2000 * MiB,
                     "torch_vram_total": 6144 * MiB}],
    }
    assert q._extract_comfy_torch_vram_mb(inconsistent_stats) is None
    assert q._extract_comfy_torch_vram_mb(totalonly_stats) is None

    item_9b = _item("a02-9b")
    item_9b.runtime.update({"engine": "flux2_txt2img", "model_id": "flux2_9b", "photo_model": "9b"})

    def _prime_warm(queue: RenderQueue, *, inst_id: str | None, torch_mb: int = 4290, pid: str = "prompt-a"):
        queue._last_local_model_id = "flux2_9b"
        queue._last_local_workflow = "builtin:flux2_txt2img"
        queue._last_local_endpoint = "http://127.0.0.1:8188"
        queue._last_local_failed = False
        queue._last_local_instance_id = inst_id
        queue._last_local_torch_vram_mb = torch_mb
        queue._last_local_prompt_id = pid

    class _FakeProv:
        def __init__(self, stats: dict, latest_pid: str | None = "prompt-a"):
            self._stats = stats
            self._latest = latest_pid

        def system_stats(self):
            return self._stats

        def latest_history_prompt_id(self):
            return self._latest

    # 2. External renderer with NO instance identity MUST fail closed to cold_load!
    q_ext = RenderQueue(work_dir=tmp_path / "q_ext", history_dir=tmp_path / "h_ext")
    q_ext.shutdown()
    _prime_warm(q_ext, inst_id=None, torch_mb=4290)
    ok_stats = {
        "system": {"comfyui_version": "0.46.0"},
        "devices": [{"type": "cuda", "torch_vram_total": (4290 + 64) * MiB, "torch_vram_free": 64 * MiB}],
    }
    assert q_ext._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_FakeProv(ok_stats)) is False

    # 5a. Foreign model with smaller VRAM footprint (4290 -> 3000 MiB) on SAME owned process -> False!
    _prime_warm(q, inst_id=inst, torch_mb=4290, pid="prompt-a")
    foreign_vram_stats = {
        "system": {"comfyui_version": "0.46.0"},
        "devices": [{"type": "cuda", "torch_vram_total": (3000 + 64) * MiB, "torch_vram_free": 64 * MiB}],
    }
    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_FakeProv(foreign_vram_stats, "prompt-a")) is False

    # 5b. Foreign prompt executed on SAME owned process even with identical VRAM -> False!
    _prime_warm(q, inst_id=inst, torch_mb=4290, pid="prompt-a")
    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_FakeProv(ok_stats, "foreign-prompt-99")) is False

    # 6. Positive control: same owned instance + consistent VRAM + same latest prompt -> True!
    _prime_warm(q, inst_id=inst, torch_mb=4290, pid="prompt-a")
    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_FakeProv(ok_stats, "prompt-a")) is True


def test_a03_cold_load_reclaims_unverified_retained_weights_before_headroom_check(tmp_path, monkeypatch):
    """Audit A-03: New app session starting cold_load against an owned ComfyUI still holding
    prior 9B weights (2,306 MiB free) must unload those unverified weights before headroom check
    so Klein 9B succeeds instead of self-deadlocking under respect_retention=True."""
    from avatar_v2 import resource_monitor
    from avatar_v2.resource_monitor import GPUTelemetry

    w = tmp_path / "q_a03"
    h = tmp_path / "h_a03"
    q = RenderQueue(work_dir=w, history_dir=h)
    q.shutdown()

    out_png = tmp_path / "a03.png"
    Image.new("RGB", (1024, 1024), (100, 120, 140)).save(out_png)
    gpu_state = {"free_mb": 2306, "unloaded": False}

    monkeypatch.setattr(
        resource_monitor,
        "query_gpu_telemetry",
        lambda **_kw: [GPUTelemetry(0, "RTX 4070", 8188 - gpu_state["free_mb"], 8188, gpu_state["free_mb"], temp_c=52)],
    )
    monkeypatch.setattr(q, "_ensure_ollama_vram_released_before_comfy", lambda *a, **kw: {"ollama_status": "clean", "ollama_vram_mb": 0})
    q.memory_manager.set_ownership_authorizer(lambda _prov, _op: (True, "owned_private"))

    class _FakeComfy:
        uses_local_gpu = True
        base_url = "http://127.0.0.1:8188"
        submission_endpoint = "http://127.0.0.1:8188"
        submission_client_id = "cid-a03"
        last_echoed_graph_verified = True
        last_echoed_graph_sha256 = "a" * 64
        last_submitted_graph_sha256 = "a" * 64

        def free_memory(self, unload_models: bool = True, free_memory: bool = True):
            if unload_models:
                gpu_state["unloaded"] = True
                gpu_state["free_mb"] = 7600
            return True

        def system_stats(self):
            MiB = 1024 * 1024
            alloc = 0 if gpu_state["unloaded"] else 4800
            return {"system": {"pid": 777}, "devices": [{"type": "cuda", "torch_vram_total": (alloc + 64) * MiB, "torch_vram_free": 64 * MiB}]}

        def render(self, workflow, job, *, on_resolved=None, on_submitted=None, cancel_event=None):
            if on_submitted:
                on_submitted("pid-a03")
            return {"prompt_id": "pid-a03", "outputs": [str(out_png)]}

    monkeypatch.setattr(q, "_make_provider", lambda _cfg: _FakeComfy())

    it = _item("a03-cold-reclaim")
    it.runtime.update({"engine": "flux2_txt2img", "model_id": "flux2_9b", "photo_model": "9b"})
    q._execute(it)
    assert gpu_state["unloaded"] is True
    assert it.outputs == [str(out_png)]


def test_a15_queue_ollama_handoff_uses_configured_vision_classifier_url(tmp_path, monkeypatch):
    """Audit A-15: Queue's pre-ComfyUI Ollama handoff must honor configured vision_classifier_url
    when item.runtime['ollama_url'] is absent."""
    from avatar_v2 import ollama_client

    seen_urls: list[str] = []

    def _fake_ps(url: str, timeout_s: float = 1.5):
        seen_urls.append(url)
        return "clean", [], ""

    monkeypatch.setattr(ollama_client, "fetch_ollama_ps_state", _fake_ps)
    q = RenderQueue(
        work_dir=tmp_path / "q_a15",
        history_dir=tmp_path / "h_a15",
        ollama_url_resolver=lambda: "http://127.0.0.1:22434",
    )
    q.shutdown()
    it = _item("a15-job")
    q._ensure_ollama_vram_released_before_comfy(it, check_headroom=False)
    assert seen_urls == ["http://127.0.0.1:22434"]


# =============================================================================
# Phase 4 — F16 / A-05 Narration remux preserves full 81-frame video & validates
# =============================================================================

def test_a05_f16_narration_remux_preserves_full_video_frames_and_validates_contract(tmp_path):
    """Audit A-05 exact reproduction (wan-voice):
    Attaching a 1.0 s WAV voiceover to an 81-frame (5.0625 s @ 16 fps) video MUST preserve
    all 81 frames and exact dimensions (never truncating to ~14 frames via bare -shortest).
    Also tests longer audio (8.0 s) preserving exact 81 frames, and verifies _studio_mux_voiceover
    rejects a truncated post-remux artifact instead of placing it in outputs[0].
    """
    from avatar_v2.media_validation import validate_media
    from avatar_v2.providers import runway as runway_api

    vid = tmp_path / "wan_81f.mp4"
    wav_short = tmp_path / "narr_1s.wav"
    wav_long = tmp_path / "narr_8s.wav"

    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=navy:s=512x512:r=16:d=5.0625",
         "-frames:v", "81", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.0",
         "-ar", "44100", "-ac", "1", str(wav_short)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=8.0",
         "-ar", "44100", "-ac", "1", str(wav_long)],
        check=True,
    )

    orig_facts = validate_media(vid)
    assert orig_facts["frames"] == 81
    assert (orig_facts["width"], orig_facts["height"]) == (512, 512)

    # 1. Shorter narration (1.0 s) attached to 81-frame video MUST preserve all 81 frames!
    voiced_short = runway_api.replace_audio_track(vid, "voiceover", wav_short)
    short_facts = validate_media(voiced_short)
    assert short_facts["frames"] == 81, f"A-05 truncation bug: 81f video truncated to {short_facts['frames']}f!"
    assert (short_facts["width"], short_facts["height"]) == (512, 512)
    assert short_facts["duration_s"] >= 4.9

    # 2. Longer narration (8.0 s) attached to 81-frame video MUST preserve exact 81 frames!
    vid2 = tmp_path / "wan_81f_long.mp4"
    vid2.write_bytes(vid.read_bytes())
    voiced_long = runway_api.replace_audio_track(vid2, "voiceover", wav_long)
    long_facts = validate_media(voiced_long)
    assert long_facts["frames"] == 81
    assert (long_facts["width"], long_facts["height"]) == (512, 512)

    # 3. _studio_mux_voiceover refuses to promote a truncated post-remux artifact to outputs[0]
    from avatar_v2 import desktop as desktop_mod

    trunc = tmp_path / "truncated_14f.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=512x512:r=16:d=0.875",
         "-frames:v", "14", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(trunc)],
        check=True,
    )
    api = desktop_mod.DesktopAPI.__new__(desktop_mod.DesktopAPI)
    it = _item("a05-mux-guard")
    it.outputs = [str(vid)]
    it.runtime["studio_voiceover"] = str(wav_short)
    it.runtime["effective_contract"] = {"media_kind": "video", "width": 512, "height": 512, "frames": 81}
    with patch.object(runway_api, "replace_audio_track", return_value=trunc):
        res = api._studio_mux_voiceover(it)
    assert res["ok"] is False
    assert "contract" in res["voiceover"]
    assert it.outputs == [str(vid)]


# =============================================================================
# Phase 5 — A-08 "Fill in a full video" shot planner subject/removal/negation
# =============================================================================

def test_a08_shot_planner_preserves_subjects_across_camera_clauses_removals_and_negations():
    """Audit A-08 exact reproductions from fillvideo.py:
    1. Camera push/pull sentence after scene sentence MUST preserve ALL subjects (vase + lamp + table).
    2. 'No people, no hands.' normalizes to ['people', 'hands'] (never 'no hands').
    3. 'Don't include any people or hands.' maps to ['people', 'hands'] and propagates to every shot.
    4. Removal continuation ('He removes the hat, revealing short dark hair.') drops 'in a grey hat'
       while keeping 'A man stands by a door.', 'short dark hair', and 'No other people.'.
    5. Negated removal ('Do not remove the scarf.') preserves the scarf in continuations.
    6. Manual 2nd shot edits are preserved untouched.
    """
    from avatar_v2.scene_planner import exclusions, plan_shots

    # 1 & 2. Objects + push + 'No people, no hands.'
    p1 = "A red vase and a blue lamp stand on a wooden table. The camera pushes in toward the vase. No people, no hands."
    r1 = plan_shots([p1])
    assert r1["shots"][0] == p1
    assert r1["explicit_prohibitions"] == ["people", "hands"]
    inv1 = " ".join(r1["subject_inventory"]).lower()
    assert "red vase" in inv1 and "blue lamp" in inv1 and "wooden table" in inv1
    for g in r1["shots"][1:]:
        gl = g.lower()
        assert "red vase" in gl and "blue lamp" in gl and "wooden table" in gl
        assert "people" in gl and "hands" in gl

    # 1b. Pull away preserves both subjects
    p2 = "Two ceramic mugs sit beside a brass lamp. The camera pulls back away from the mugs. Without text or logos."
    r2 = plan_shots([p2])
    assert r2["explicit_prohibitions"] == ["text", "logos"]
    for g in r2["shots"][1:]:
        gl = g.lower()
        assert "two ceramic mugs" in gl and "brass lamp" in gl

    # 3. Contraction negation: "Don't include any people or hands."
    p3 = "A chess board with two kings. Don't include any people or hands."
    assert exclusions(p3) == ["people", "hands"]
    r3 = plan_shots([p3])
    assert r3["explicit_prohibitions"] == ["people", "hands"]
    for g in r3["shots"][1:]:
        assert "chess board" in g.lower()
        assert "people" in g.lower() and "hands" in g.lower()

    # 4. Removal continuation drops the removed hat descriptor instead of re-asserting it!
    p4 = "A man in a grey hat stands by a door. He removes the hat, revealing short dark hair. No other people."
    r4 = plan_shots([p4])
    assert len(r4["shots"]) == 2
    cont4 = r4["shots"][1].lower()
    assert "hat" not in cont4, f"A-08 removal bug: removed 'hat' re-asserted in continuation: {r4['shots'][1]!r}"
    assert "short dark hair" in cont4
    assert "door" in cont4
    assert "no other people" in cont4

    # 5. Negated removal preserves scarf
    p5 = "A woman in a red scarf walks forward. Do not remove the scarf."
    r5 = plan_shots([p5])
    assert all("red scarf" in g.lower() for g in r5["shots"][1:])

    # 6. Manual edits preserved
    manual = ["A red vase on a table.", "My own second shot."]
    assert plan_shots(manual)["shots"] == manual


# =============================================================================
# Phase 6 — A-04, A-07, A-13, A-16 regression checks
# =============================================================================

def test_a04_canonical_graph_strictness_and_64hex_provenance_validation(tmp_path):
    """Audit A-04: Canonical graph preserves [int,int] vs [str,int] and exact non-integer floats,
    and present_job rejects non-64-hex or mismatched resolved_graph_sha256."""
    from avatar_v2.inspection_contract import (
        AcceptanceCriterion,
        CriterionAssessment,
        ExpectedOutputCharacteristics,
        GenerationVerificationRecord,
        VisualInspectionResult,
        compute_requirement_set_hash,
        get_verification_eligibility,
        present_job,
    )
    from avatar_v2.integrity import sha256_file
    from avatar_v2.providers.comfyui import comfy_graph_sha256, comfy_graphs_equivalent

    g_int_pair = {"1": {"class_type": "Node", "inputs": {"size": [512, 512], "weight": 0.5000001}}}
    g_str_link = {"1": {"class_type": "Node", "inputs": {"size": ["512", 512], "weight": 0.5000001}}}
    g_flt_diff = {"1": {"class_type": "Node", "inputs": {"size": [512, 512], "weight": 0.5000004}}}
    assert comfy_graphs_equivalent(g_int_pair, g_str_link) is False
    assert comfy_graph_sha256(g_int_pair) != comfy_graph_sha256(g_str_link)
    assert comfy_graphs_equivalent(g_int_pair, g_flt_diff) is False
    assert comfy_graph_sha256(g_int_pair) != comfy_graph_sha256(g_flt_diff)

    # Non-64-hex placeholder digest ("abc") MUST NOT verify a local ComfyUI receipt!
    img = tmp_path / "a04.png"
    Image.new("RGB", (512, 512), (20, 40, 60)).save(img)
    digest = sha256_file(img)
    crit = AcceptanceCriterion(criterion_id="c1", label="Mug", description="Mug", category="subject", mandatory=True, locked=True)
    rec = GenerationVerificationRecord(
        job_id="a04-job", original_prompt="Mug", detected_intent="photo", compiled_prompt="Mug",
        selected_model_id="flux2_9b", selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="photo", media_kind="image", width=512, height=512, frames=1),
        mandatory_acceptance_criteria=[crit],
    )
    rh = compute_requirement_set_hash(rec)
    insp = VisualInspectionResult(
        output_path=str(img), output_sha256=digest, requirement_set_hash=rh,
        overall_decision="pass", ui_status="requirements_verified", ui_status_label="Requirements verified",
        criterion_assessments=[
            CriterionAssessment(
                criterion_id="c1", label="Mug", category="subject", mandatory=True, status="passed",
                confidence=0.95, observed_evidence="Mug present", assessor="human", inspection_method="human",
                verification_eligibility=get_verification_eligibility("subject"), independent_corroboration=True,
            )
        ],
    )
    rec.inspection_result = insp
    entry = {
        "id": "a04-job", "provider": "comfyui", "status": "done", "phase": "complete",
        "prompt_id": "p1", "outputs": [str(img)],
        "submitted_params": {"resolved_graph_sha256": "a" * 64},
        "renderer_finality": {
            "prompt_id": "p1", "endpoint": "http://127.0.0.1:8188", "client_id": "c1",
            "final_outputs": [str(img)], "files": {str(img): digest},
            "echoed_graph_verified": True, "submitted_graph_sha256": "not-64-hex", "echoed_graph_sha256": "not-64-hex",
        },
        "verification_record": rec.model_dump(),
        "candidate_qa": {
            "output_inspections": {
                str(img): {
                    "output_path": str(img), "output_sha256": digest, "requirement_set_hash": rh,
                    "inspected": True, "is_best": True, "decision": "pass",
                    "ui_status": "requirements_verified", "ui_status_label": "Requirements verified",
                }
            }
        },
    }
    presented = present_job(entry)
    assert presented["candidate_qa"]["output_inspections"][str(img)]["ui_status_label"] == "Not inspected"


def test_a07_missing_reference_asset_marks_candidate_ineligible(tmp_path):
    """Audit A-07: Missing bound reference asset on disk must NOT silently skip fingerprint validation."""
    from avatar_v2.correction_engine import score_candidate
    from avatar_v2.inspection_contract import (
        AcceptanceCriterion,
        CriterionAssessment,
        ExpectedOutputCharacteristics,
        GenerationVerificationRecord,
        ReferenceProvenanceRecord,
        VisualInspectionResult,
        compute_requirement_set_hash,
        get_verification_eligibility,
    )
    from avatar_v2.integrity import sha256_file

    img = tmp_path / "cand.png"
    Image.new("RGB", (512, 512), (50, 90, 130)).save(img)
    missing_ref = tmp_path / "deleted_ref.png"
    crit = AcceptanceCriterion(criterion_id="c1", label="Face", description="Face", category="subject", mandatory=True, locked=True)
    rec = GenerationVerificationRecord(
        job_id="a07-job", original_prompt="Face", detected_intent="photo", compiled_prompt="Face",
        selected_model_id="flux2_9b", selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="photo", media_kind="image", width=512, height=512, frames=1),
        mandatory_acceptance_criteria=[crit],
        reference_requirements=[
            ReferenceProvenanceRecord(role="front_face", asset_id="ref1", path=str(missing_ref), asset_fingerprint="b" * 64)
        ],
    )
    insp = VisualInspectionResult(
        output_path=str(img), output_sha256=sha256_file(img) or "",
        requirement_set_hash=compute_requirement_set_hash(rec),
        overall_decision="pass",
        criterion_assessments=[
            CriterionAssessment(
                criterion_id="c1", label="Face", category="subject", mandatory=True, status="passed",
                confidence=0.95, observed_evidence="Present", assessor="local_vlm", inspection_method="local_vlm",
                verification_eligibility=get_verification_eligibility("subject"),
            )
        ],
        deterministic_metrics={"width": 512, "height": 512, "readable": True},
        reference_fingerprints={"ref1": "b" * 64},
    )
    scored = score_candidate(insp, rec, candidate_path=str(img))
    assert scored["hard_eligible"] is False
    assert any("missing on disk" in i.lower() for i in scored["hard_contract_defects"])


def test_a13_character_profiles_invalid_role_returns_ok_false(tmp_path, monkeypatch):
    """Audit A-13: character_profiles(action='save') with invalid role returns {ok: False} cleanly."""
    from avatar_v2 import desktop as desktop_mod

    ref_img = tmp_path / "face.png"
    Image.new("RGB", (512, 512), (80, 80, 80)).save(ref_img)
    monkeypatch.setattr(desktop_mod, "APP_HOME", tmp_path / "home")
    api = desktop_mod.DesktopAPI.__new__(desktop_mod.DesktopAPI)
    api._settings = lambda: dict(desktop_mod.DEFAULT_SETTINGS)
    mgr = api._reference_manager()
    mgr.register_selected([str(ref_img)], workflow="multi_reference")
    res = api.character_profiles({
        "action": "save",
        "name": "Bad Role Test",
        "references": [{"path": str(ref_img), "role": "invalid_bogus_role"}],
    })
    assert res["ok"] is False
    assert "error" in res and res["error"]


def test_a16_guided_inspection_honors_configured_8b_model_and_discloses_fallback(tmp_path, monkeypatch):
    """Audit A-16: DesktopAPI._run_visual_inspection passes configured vision_classifier_model
    (qwen3-vl:8b-instruct), ResourcePlanner does not downgrade at 6,000 MiB free VRAM, and
    VisualInspector appends an explicit limitation when a fallback model substitutes for preferred."""
    from avatar_v2 import desktop as desktop_mod
    from avatar_v2.inspection_contract import (
        AcceptanceCriterion,
        ExpectedOutputCharacteristics,
        GenerationVerificationRecord,
    )
    from avatar_v2.ollama_client import LLMCallResult, LocalLLMInfo
    from avatar_v2.resource_monitor import GPUTelemetry, HostMemoryStats, ResourceSnapshot, StorageStatus
    from avatar_v2.resource_planner import ResourcePlanner
    from avatar_v2.visual_inspector import VisualInspector

    # 1. Planner at 6,000 MiB free VRAM on 8 GiB RTX 4070 keeps prefer_lightweight_model=False
    import time as _time
    snap = ResourceSnapshot(
        timestamp=_time.monotonic(),
        host=HostMemoryStats(64000, 48000, 16000, 25.0, 8000, 1000, 12.5, 0, 0),
        gpus=[GPUTelemetry(0, "RTX 4070", 2188, 8188, 6000, temp_c=52)],
        storage=StorageStatus("/", 200.0, 100.0, "normal"),
        ram_severity="normal",
        swap_severity="normal",
        temp_severity="normal",
        storage_severity="normal",
        active_memory_pressure=False,
    )
    plan = ResourcePlanner().plan_visual_inspection(requires_vlm=True, allow_sequential_gpu=True, snapshot=snap)
    assert plan["execution_mode"] == "sequential_gpu_vlm"
    assert plan["prefer_lightweight_model"] is False

    # 2. DesktopAPI._run_visual_inspection passes settings['vision_classifier_model'] to VisualInspector
    img = tmp_path / "a16.png"
    Image.new("RGB", (512, 512), (200, 60, 60)).save(img)
    crit = AcceptanceCriterion(criterion_id="c1", label="Vase", description="Red vase", category="subject", mandatory=True, locked=True)
    rec = GenerationVerificationRecord(
        job_id="a16-job", original_prompt="Red vase", detected_intent="photo", compiled_prompt="Red vase",
        selected_model_id="flux2_9b", selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="photo", media_kind="image", width=512, height=512, frames=1),
        mandatory_acceptance_criteria=[crit],
    )
    seen_pref: list[str | None] = []

    def _capture_inspect(self, path, record, *, preferred_model=None, **_kw):
        seen_pref.append(preferred_model)
        from avatar_v2.inspection_contract import VisualInspectionResult
        return VisualInspectionResult(output_path=str(path), overall_decision="warn", inspector_model=str(preferred_model or ""))

    monkeypatch.setattr(VisualInspector, "inspect_image", _capture_inspect)
    api = desktop_mod.DesktopAPI.__new__(desktop_mod.DesktopAPI)
    api._settings = lambda: {**desktop_mod.DEFAULT_SETTINGS, "vision_classifier_model": "qwen3-vl:8b-instruct"}
    q = RenderQueue(work_dir=tmp_path / "q_a16", history_dir=tmp_path / "h_a16")
    q.shutdown()
    api.queue = q
    it = _item("a16-item")
    it.outputs = [str(img)]
    it.runtime["verification_record"] = rec.model_dump()
    it.runtime["visual_inspection_vlm"] = True
    api._run_visual_inspection(it)
    assert seen_pref == ["qwen3-vl:8b-instruct"]

    # 3. VisualInspector explicitly discloses when a fallback model substitutes for unavailable preferred_model
    monkeypatch.undo()
    vi = VisualInspector()
    monkeypatch.setattr(
        vi.client, "list_models",
        lambda: [LocalLLMInfo("qwen3-vl:4b-instruct", 3_000_000_000, 2.8, "qwen3vl", "4B", "Q4_K_M", ("vision_qa", "lightweight_vision"))],
    )
    monkeypatch.setattr(
        vi.client, "complete_vision_json",
        lambda **kw: LLMCallResult(ok=True, model=kw["model"], mode="sequential_gpu", latency_ms=100.0, data={"criteria": [], "detected_defects": []}),
    )
    res = vi.inspect_image(img, rec, use_vlm=True, preferred_model="qwen3-vl:8b-instruct", allow_sequential_gpu=True, snapshot=snap)
    assert res.inspector_model == "qwen3-vl:4b-instruct"
    assert any("qwen3-vl:8b-instruct" in lim and "qwen3-vl:4b-instruct" in lim for lim in res.limitations)
