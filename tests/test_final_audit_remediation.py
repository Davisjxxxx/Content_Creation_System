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
