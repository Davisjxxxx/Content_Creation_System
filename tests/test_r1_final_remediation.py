"""R-1 final remediation: activation fence, two-phase page acknowledgement, and the held-jobs view.

Invariant (F10): nothing reported to the owner as held, indeterminate, rejected or unknown may become
automatically executable without authoritative reconciliation or an explicit owner action.

Two layers close R-1:
* Activation fence (render_queue). Restart dispatch also requires a ``dispatch_activations`` row. It
  is written only after the caller result is fixed as accepted, so no storage-fault combination on an
  indeterminate path can create it.
* Two-phase page acknowledgement (js_bridge + render_queue). A batch submitted from the app window is
  activated only when the window confirms it received the accepted result, echoing a one-time receipt.
  A reply lost to a reload or crash leaves the batch held and visible, never running unseen. A
  submission identity makes retries idempotent.

Faults: the lost acknowledgement is modelled at the SQLite boundary (a real commit, then the error
SQLite reports for SQLITE_IOERR_DIR_FSYNC). Descriptor exhaustion is real kernel EMFILE. The packaged
executable reproductions use the real LD_PRELOAD shim (docs/audit/AVATAR_V2_R1_FINAL_REMEDIATION.md).
"""
from __future__ import annotations

import json
import os
import resource
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

from avatar_v2 import desktop, local_engine, offline_builder
from avatar_v2.js_bridge import JsBridge
from avatar_v2.models import AvatarManifest, ProviderConfig, RenderJob, ShotSpec, SubjectSpec
from avatar_v2.render_queue import (
    NOT_ACTIVATED_ON_RESTORE,
    RECOVERY_HOLD_CATEGORIES,
    AdmissionIndeterminate,
    QueuedRender,
    RenderQueue,
)

IDS = ("r1-a", "r1-b")


def _item(job_id: str, prompt: str = "a red vase and a brass lamp") -> QueuedRender:
    job = RenderJob(
        job_id=f"j-{job_id}",
        avatar=AvatarManifest(avatar_id="av1", display_name="Test", subjects=[SubjectSpec(id="primary", display_name="Test")]),
        shot=ShotSpec(shot_id="s1", user_prompt=prompt),
        selected_engine="flux2_txt2img",
        prompt=prompt,
        negative_prompt="blurry",
        asset_map={},
    )
    return QueuedRender(id=job_id, job=job, workflow="builtin:flux2_txt2img", label=f"Label {job_id}",
                        provider_config=ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:9"),
                        profile="balanced")


def _queue(work: Path, history: Path) -> RenderQueue:
    """A queue without its worker thread: list() and _next() show exactly what it decided."""
    with patch.object(RenderQueue, "_worker", lambda self: None):
        return RenderQueue(work_dir=work, history_dir=history)


def _restart(work: Path, history: Path) -> dict[str, dict]:
    q = _queue(work, history)
    try:
        return {entry["id"]: entry for entry in q.list()}
    finally:
        q.shutdown()


def _dispatchable(by_id: dict[str, dict], ids=IDS) -> list[str]:
    return [job_id for job_id in ids if by_id.get(job_id, {}).get("status") in {"queued", "running"}]


def _sql(work: Path, query: str, *args):
    with sqlite3.connect(work / "admissions.sqlite3") as db:
        return db.execute(query, args).fetchall()


def _sid() -> str:
    return uuid.uuid4().hex


@contextmanager
def _faults(*, lost_ack_on: str, exhaust_descriptors: bool):
    """The first commit of a transaction containing ``lost_ack_on`` becomes durable, then reports an error.

    With ``exhaust_descriptors`` every later open fails with real kernel EMFILE (and any descriptor a
    failed connection releases is immediately taken again, as a competing thread would).
    """
    real_connect = sqlite3.connect
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    hog: list[int] = []
    state = {"fired": False, "exhausted": False}

    class LostAck(sqlite3.Connection):
        def execute(self, sql, *args):
            if lost_ack_on in sql:
                self._r1_target = True
            return super().execute(sql, *args)

        def commit(self):
            super().commit()
            if getattr(self, "_r1_target", False) and not state["fired"]:
                state["fired"] = True
                if exhaust_descriptors:
                    fd = os.open(os.devnull, os.O_RDONLY)
                    os.close(fd)
                    resource.setrlimit(resource.RLIMIT_NOFILE, (fd, hard))
                    state["exhausted"] = True
                raise sqlite3.OperationalError("disk I/O error")  # SQLITE_IOERR_DIR_FSYNC after the journal unlink

        def __exit__(self, exc_type, exc, tb):  # ``with connection:`` commits through the same path
            if exc_type is None:
                self.commit()
                return False
            return super().__exit__(exc_type, exc, tb)

        def close(self):
            super().close()
            if state["exhausted"]:
                while True:
                    try:
                        hog.append(os.open(os.devnull, os.O_RDONLY))
                    except OSError:
                        break

    def connect(*args, **kwargs):
        kwargs.setdefault("factory", LostAck)
        return real_connect(*args, **kwargs)

    try:
        with patch.object(sqlite3, "connect", side_effect=connect):
            yield state
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        for fd in hog:
            os.close(fd)


def _admit(q: RenderQueue, items, submission_id: str | None = None):
    try:
        if submission_id:
            with q.client_submission(submission_id) as prior:
                assert prior is None
                return ("accepted", q.add_many(items))
        return ("accepted", q.add_many(items))
    except AdmissionIndeterminate as exc:
        return ("indeterminate", sorted(exc.job_ids))


# ---------------------------------------------------------------- boundary 1: seal commit lost ack


def test_b1_seal_lost_ack_with_readable_seal_is_accepted_but_page_batch_waits_for_receipt(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=False) as fault:
        outcome = _admit(q, [_item(i) for i in IDS], submission_id=sid)
    assert fault["fired"] and outcome == ("accepted", list(IDS))
    assert _sql(work, "SELECT member_count FROM dispatch_sealed_batches") == [(2,)]
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    assert q._next() is None, "an accepted page batch must not start before the window confirms receipt"
    status = q.submission_status(sid)
    assert status["state"] == "awaiting_receipt" and status["job_ids"] == list(IDS) and status["receipt"]
    q.shutdown()
    by_id = _restart(work, history)  # the app closed before the window confirmed: held, never dispatched
    assert not _dispatchable(by_id)
    assert {by_id[i]["error_category"] for i in IDS} == {"admission_indeterminate"}
    assert all(by_id[i]["error"] == NOT_ACTIVATED_ON_RESTORE for i in IDS)


def test_b1_seal_lost_ack_with_readable_seal_internal_producer_activates_and_runs(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=False):
        assert _admit(q, [_item(i) for i in IDS]) == ("accepted", list(IDS))
    assert len(_sql(work, "SELECT token FROM dispatch_activations")) == 1
    assert q._next() is not None
    q.shutdown()
    assert _dispatchable(_restart(work, history)) == list(IDS)


# ---------------------------------------------------------------- boundary 2: EMFILE defeats every fallback


@pytest.mark.parametrize("page", [False, True], ids=["producer", "page"])
def test_b2_lost_ack_plus_emfile_is_indeterminate_and_never_dispatchable(tmp_path, page):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid() if page else None
    with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=True) as fault:
        outcome = _admit(q, [_item(i) for i in IDS], submission_id=sid)
    assert fault["exhausted"] and outcome == ("indeterminate", list(IDS))
    assert _sql(work, "SELECT member_count FROM dispatch_sealed_batches") == [(2,)], "the seal really is durable"
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    if page:
        assert q.submission_status(sid)["state"] == "held"
        confirmed = q.confirm_submission(sid, "0" * 32)
        assert confirmed["state"] == "held" and "activation_recorded" not in confirmed
        assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    q.shutdown()
    for _launch in range(3):
        by_id = _restart(work, history)
        assert not _dispatchable(by_id), by_id
        assert all(by_id[i]["phase"] == "recovery_required" and by_id[i]["error_category"] in RECOVERY_HOLD_CATEGORIES
                   for i in IDS)
    owner = _queue(work, history)
    try:
        assert all(h["durable_hold"] for h in owner.held())
        assert [owner.cancel(i) for i in IDS] == [True, True]
    finally:
        owner.shutdown()
    assert {s for (s,) in _sql(work, "SELECT state FROM admission_records")} == {"terminal_cancelled"}


# ---------------------------------------------------------------- boundaries 3 and 5: crash before activation


def _fork(child):
    pid = os.fork()
    if pid == 0:
        try:
            child()
        finally:
            os._exit(99)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def test_b3_producer_crash_between_acceptance_and_activation_holds_on_restart(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)

    def child():
        with patch.object(RenderQueue, "_activate_batch", lambda self, token, source: os._exit(41)):
            q.add_many([_item(i) for i in IDS])

    assert _fork(child) == 41
    assert _sql(work, "SELECT member_count FROM dispatch_sealed_batches") == [(2,)]
    q.shutdown()
    by_id = _restart(work, history)
    assert not _dispatchable(by_id) and all(by_id[i]["error"] == NOT_ACTIVATED_ON_RESTORE for i in IDS)


def test_b5_crash_after_reply_before_window_receives_it_holds_on_restart(tmp_path):
    """Activation needs the window's receipt, so a crash before it arrives can never leave an executable batch."""
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()

    def child():
        with q.client_submission(sid):
            q.add_many([_item(i) for i in IDS])
        os._exit(42)  # the bridge returned "accepted"; the process dies before the window can confirm

    assert _fork(child) == 42
    assert _sql(work, "SELECT COUNT(*) FROM client_submissions") == [(1,)]
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    q.shutdown()
    for _launch in range(2):
        assert not _dispatchable(_restart(work, history))
    later = _queue(work, history)  # a confirmation from before the crash cannot activate anything now
    try:
        assert later.confirm_submission(sid, "f" * 32)["state"] == "held"
        assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    finally:
        later.shutdown()


# ---------------------------------------------------------------- boundary 4: activation commit lost ack


@pytest.mark.parametrize("exhaust", [False, True], ids=["readback-ok", "readback-emfile"])
def test_b4_activation_commit_lost_ack_stays_consistent_with_accepted(tmp_path, exhaust):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item(i) for i in IDS])
    receipt = q.submission_status(sid)["receipt"]
    with _faults(lost_ack_on="INTO dispatch_activations", exhaust_descriptors=exhaust) as fault:
        confirmed = q.confirm_submission(sid, receipt)
    assert fault["fired"]
    assert confirmed["state"] == "accepted" and confirmed["job_ids"] == list(IDS)
    assert confirmed["activation_recorded"] is (not exhaust)  # unknown, never claimed when it cannot be read back
    assert len(_sql(work, "SELECT token FROM dispatch_activations")) == 1  # the row really is durable
    assert q._next() is not None  # the window saw "accepted": it runs now
    q.shutdown()
    assert _dispatchable(_restart(work, history)) == list(IDS)  # and after a restart, as accepted work


# ---------------------------------------------------------------- boundary 6: receipt, but activation fails


def test_b6_window_received_accepted_but_activation_cannot_complete(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item(i) for i in IDS])
    receipt = q.submission_status(sid)["receipt"]
    with patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("unable to open database file")):
        confirmed = q.confirm_submission(sid, receipt)
    assert confirmed["state"] == "accepted" and confirmed["activation_recorded"] is False
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    assert q._next() is not None, "accepted and confirmed: it runs in this session"
    q.shutdown()
    by_id = _restart(work, history)  # closed before it ran: it waits for the owner, visible and cancellable
    assert not _dispatchable(by_id)
    owner = _queue(work, history)
    try:
        held = owner.held()
        assert {h["id"] for h in held} == set(IDS) and all(h["durable_hold"] for h in held)
        assert all(owner.cancel(i) for i in IDS)
        assert owner.held() == []
    finally:
        owner.shutdown()


# ---------------------------------------------------------------- boundary 7: disconnect, reconnect, retry


def test_b7_retry_with_same_identity_never_queues_twice(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid) as prior:
        assert prior is None
        with q.client_submission(sid) as concurrent:  # a duplicate request while the first is still running
            assert concurrent == {"submission_id": sid, "state": "in_progress"}
        q.add_many([_item(i) for i in IDS])
    with q.client_submission(sid) as replay:
        assert replay["state"] == "awaiting_receipt" and replay["job_ids"] == list(IDS)
    assert _sql(work, "SELECT COUNT(*) FROM admissions") == [(2,)]
    q.confirm_submission(sid, q.submission_status(sid)["receipt"])
    with q.client_submission(sid) as replay:
        assert replay["state"] == "accepted"
    q.shutdown()
    again = _queue(work, history)  # after a restart the identity is still known from SQLite
    try:
        with again.client_submission(sid) as replay:
            assert replay is not None and replay["job_ids"] == list(IDS)
        assert _sql(work, "SELECT COUNT(*) FROM admissions") == [(2,)]
    finally:
        again.shutdown()


def test_b7_reload_reconciles_claimed_and_holds_orphaned_and_fences_unknown(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    claimed, orphan, unknown = _sid(), _sid(), _sid()
    with q.client_submission(claimed):
        q.add_many([_item("claimed-a")])
    with q.client_submission(orphan):
        q.add_many([_item("orphan-a"), _item("orphan-b")])
    result = q.reconcile_submissions([claimed, unknown])
    assert result["submissions"][claimed]["state"] == "awaiting_receipt"
    assert result["submissions"][unknown]["state"] == "abandoned"
    assert sorted(result["held_unclaimed"]) == ["orphan-a", "orphan-b"]
    late = q.confirm_submission(orphan, "0" * 32)  # nothing that was shown as held can be activated later
    assert late["state"] == "held" and "activation_recorded" not in late
    receipt = result["submissions"][claimed]["receipt"]
    assert q.confirm_submission(claimed, "bad")["ok"] is False
    assert q.confirm_submission(claimed, receipt)["state"] == "accepted"
    assert q._next().id == "claimed-a"
    with q.client_submission(unknown) as fenced:  # the request that never arrived is refused if it arrives now
        assert fenced["state"] == "abandoned"
    assert "unknown" not in json.dumps(_sql(work, "SELECT submission_id FROM client_submissions"))
    held = {h["id"]: h for h in q.held()}
    assert set(held) == {"orphan-a", "orphan-b"}
    assert all(h["category"] == "receipt_unconfirmed" and h["durable_hold"] for h in held.values())
    q.shutdown()
    by_id = _restart(work, history)
    assert _dispatchable(by_id, ("claimed-a",)) == ["claimed-a"]
    assert not _dispatchable(by_id, ("orphan-a", "orphan-b"))


# ---------------------------------------------------------------- boundary 8: healthy batch


def test_b8_healthy_page_batch_runs_once_and_nothing_on_relaunch(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item(i) for i in IDS])
    confirmed = q.confirm_submission(sid, q.submission_status(sid)["receipt"])
    assert confirmed == {**confirmed, "ok": True, "state": "accepted", "activation_recorded": True}
    assert _sql(work, "SELECT source FROM dispatch_activations") == [("client_receipt",)]
    first = q._next()
    assert first is not None and first.id == "r1-a"
    q.shutdown()
    by_id = _restart(work, history)
    assert _dispatchable(by_id) == list(IDS)


# ---------------------------------------------------------------- boundary 9: restarts never resubmit


def test_b9_repeated_restarts_never_resubmit_after_remote_acknowledgement(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    q.add_many([_item("remote-a")])
    item = q._items[0]
    item.status, item.phase, item.prompt_id = "running", "submitted", "prompt-1"
    q._persist_item_durable(item)  # the renderer accepted it; then the app died
    q.shutdown()
    for launch in range(3):
        by_id = _restart(work, history)
        assert not _dispatchable(by_id, ("remote-a",)), (launch, by_id)
        if launch == 0:
            assert by_id["remote-a"]["status"] == "error" and by_id["remote-a"]["phase"] == "recovery_required"
        receipt = json.loads((history / "remote-a.json").read_text())
        assert (receipt["status"], receipt["phase"], receipt["prompt_id"]) == ("error", "recovery_required", "prompt-1")


# ---------------------------------------------------------------- held-jobs view (N-1)


def test_held_view_marks_a_hold_durable_only_when_restart_would_hold_it(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    q.add_many([_item("x")])  # accepted and activated: a restart would dispatch the queued checkpoint
    item = q._items[0]
    item.status, item.phase, item.error_category = "error", "recovery_required", "persistence_failed"
    item.error = item.error_message = "Terminal history commit unavailable"
    item.runtime["recovery_hold"] = True  # in memory only: its checkpoint marker write "failed"
    assert q._hold_survives_restart(item) is False
    with patch("avatar_v2.render_queue.write_durable", side_effect=OSError(28, "No space left on device")):
        assert q.held()[0]["durable_hold"] is False  # never claimed while untrue
    view = q.held()[0]  # storage recovered: the hold marker is written again (a hold write, not a retry)
    assert view["durable_hold"] is True and q._hold_survives_restart(item) is True
    assert view["label"] == "Label x" and "Terminal history" in view["reason"]
    q.shutdown()
    assert not _dispatchable(_restart(work, history), ("x",))


def test_held_view_covers_mixed_categories_and_excludes_active_jobs(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    q.add_many([_item("corrupt")])
    q.add_many([_item("history")])
    q.add_many([_item("normal")])
    with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=True):
        _admit(q, [_item("r1-x"), _item("r1-y")])
    q.shutdown()
    (work / "items" / "corrupt.json").write_text("{not json")
    history.mkdir(exist_ok=True)
    (history / "history.json").write_text('{"id": "history", "status": "do')
    restored = _queue(work, history)
    try:
        held = {h["id"]: h for h in restored.held()}
        assert {k: v["category"] for k, v in held.items()} == {
            "corrupt": "checkpoint_corrupt", "history": "persistence_failed",
            "r1-x": "admission_indeterminate", "r1-y": "admission_indeterminate"}
        assert all(h["durable_hold"] for h in held.values())
        assert [e["id"] for e in restored.list() if e["status"] in {"queued", "running"}] == ["normal"]
        assert restored.cancel("history") and restored.cancel("r1-x")
        assert set(h["id"] for h in restored.held()) == {"corrupt", "r1-y"}
    finally:
        restored.shutdown()
    again = _queue(work, history)
    try:
        assert set(h["id"] for h in again.held()) == {"corrupt", "r1-y"}
    finally:
        again.shutdown()


# ---------------------------------------------------------------- the page bridge


def _isolated_api(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    for name, value in {"APP_HOME": home, "CONFIG_PATH": home / "desktop.json", "RUNS_DIR": home / "runs",
                        "QUEUE_DIR": home / "queue", "HISTORY_DIR": home / "history",
                        "LIBRARY_DIR": home / "library", "MANAGED_ASSETS_PATH": home / "managed_assets.json",
                        "CLOUD_LEDGER_PATH": home / "cloud_ledger.jsonl"}.items():
        monkeypatch.setattr(desktop, name, value)
    monkeypatch.setattr(offline_builder, "inspect",
                        lambda settings=None: {"installed": True, "models": {"9b": {"missing_models": []}}})
    monkeypatch.setattr(local_engine, "inspect", lambda settings=None: {
        "installed": True, "missing_models": [], "video_models": {"a14b": {"missing_models": []}}})
    with patch.object(RenderQueue, "_worker", lambda self: None):
        api = desktop.DesktopAPI()
    monkeypatch.setattr(api, "engine_status", lambda: {"ok": True, "state": "ready", "message": "ready"})
    return api


def test_bridge_refuses_a_page_submission_without_identity(monkeypatch, tmp_path):
    api = _isolated_api(monkeypatch, tmp_path)
    try:
        refused = JsBridge(api).forge_go({"action": "photo", "prompt": "Two cups on a table", "photo_model": "9b"})
        assert refused["ok"] is False and refused["code"] == "submission_id_required"
        assert api.queue.list() == []
    finally:
        api.queue.shutdown()


def test_bridge_two_phase_submission_end_to_end(monkeypatch, tmp_path):
    api = _isolated_api(monkeypatch, tmp_path)
    bridge = JsBridge(api)
    sid = _sid()
    try:
        reply = bridge.forge_go({"action": "photo", "prompt": "Two cups on a table", "photo_model": "9b"},
                                {"__submission__": sid})
        assert reply["ok"] is True, reply
        submission = reply["submission"]
        assert submission["state"] == "awaiting_receipt" and submission["job_ids"] == [reply["queue_id"]]
        assert api.queue._next() is None
        assert [j["awaiting_confirmation"] for j in api.studio_state()["jobs"]] == [True]
        replay = bridge.forge_go({"action": "photo", "prompt": "Two cups on a table", "photo_model": "9b"},
                                 {"__submission__": sid})
        assert replay["replayed"] is True and len(api.queue.list()) == 1
        assert bridge.confirm_submission(sid, submission["receipt"])["state"] == "accepted"
        assert api.queue._next().id == reply["queue_id"]
        assert bridge.submission_status(sid)["state"] == "accepted"
        assert api.studio_state()["held"] == []
    finally:
        api.queue.shutdown()


def test_cancel_before_confirmation_is_final_and_never_activated(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item("c-a")])
    receipt = q.submission_status(sid)["receipt"]
    assert q.cancel("c-a") is True
    assert q.submission_status(sid)["state"] == "cancelled"
    assert q.confirm_submission(sid, receipt)["state"] == "cancelled"
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    q.shutdown()
    assert not _dispatchable(_restart(work, history), ("c-a",))


def test_submission_state_after_restart_comes_from_sqlite(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    confirmed, unconfirmed = _sid(), _sid()
    with q.client_submission(confirmed):
        q.add_many([_item("ok-a")])
    q.confirm_submission(confirmed, q.submission_status(confirmed)["receipt"])
    with q.client_submission(unconfirmed):
        q.add_many([_item("wait-a")])
    q.shutdown()
    later = _queue(work, history)
    try:
        assert later.submission_status(confirmed)["state"] == "accepted"
        assert later.submission_status(unconfirmed)["state"] == "held"
        assert later.submission_status(_sid(), finalize=True)["state"] == "abandoned"
    finally:
        later.shutdown()


def test_every_page_request_that_queues_work_goes_through_the_receipt_wrapper():
    html = (Path(__file__).resolve().parents[1] / "avatar_v2" / "ui" / "index.html").read_text(encoding="utf-8")
    import re

    for name in ("studio_go", "forge_go"):
        calls = re.findall(rf".{{0,40}}pywebview\.api\.{name}\(", html)
        assert calls and all("submitWork((p,m)=>window." in c for c in calls), calls
    scene_calls = re.findall(r".{0,60}pywebview\.api\.video_scene\([^)]*\)", html)
    submit_paths = [c for c in scene_calls if "operation:'submit'" in c or "(req)" in c or "(p,m)" in c]
    assert any("submitWork((p,m)=>window.pywebview.api.video_scene(p,m)" in c for c in submit_paths)
    assert "operation==='submit'?await submitWork(" in html
    assert "pywebview.api.confirm_submission(" in html and "pywebview.api.reconcile_submissions(" in html


def test_one_request_that_queues_several_batches_is_confirmed_once(tmp_path):
    """A long talking-video script becomes one Runway batch per part inside one page request."""
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item("part-1")])
        q.add_many([_item("part-2")])
    status = q.submission_status(sid)
    assert status["state"] == "awaiting_receipt" and status["job_ids"] == ["part-1", "part-2"]
    confirmed = q.confirm_submission(sid, status["receipt"])
    assert confirmed["state"] == "accepted" and confirmed["activation_recorded"] is True
    assert len(_sql(work, "SELECT token FROM dispatch_activations")) == 2
    assert q._next().id == "part-1"
    q.shutdown()
    assert _dispatchable(_restart(work, history), ("part-1", "part-2")) == ["part-1", "part-2"]
