"""Adversarial receipt-validation, lost-response safety, paid-provider loopback, and UI tests for R-1."""
from __future__ import annotations

from contextlib import contextmanager
import http.server
import json
import os
import resource
import shutil
import socketserver
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from avatar_v2 import desktop, local_engine, offline_builder
from avatar_v2.providers import runway as runway_api
from avatar_v2.js_bridge import JsBridge
from avatar_v2.models import AvatarManifest, ProviderConfig, RenderJob, ShotSpec, SubjectSpec
from avatar_v2.render_queue import (
    NOT_ACTIVATED_ON_RESTORE,
    RECOVERY_HOLD_CATEGORIES,
    AdmissionIndeterminate,
    PostReplaceSyncError,
    QueuedRender,
    RenderQueue,
)
import sys
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r1_final_remediation import (
    IDS,
    _admit,
    _dispatchable,
    _faults,
    _fork,
    _isolated_api,
    _item,
    _queue,
    _restart,
    _sid,
    _sql,
)


# ---------------------------------------------------------------- helpers


def _flip_hex(ch: str) -> str:
    return "0" if ch != "0" else "1"


@contextmanager
def _faults_any(*, lost_ack_on: str, exhaust_descriptors: bool):
    """Like _faults, but matches both execute() and executemany() SQL statements."""
    real_connect = sqlite3.connect
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    hog: list[int] = []
    state = {"fired": False, "exhausted": False}

    class LostAckAny(sqlite3.Connection):
        def execute(self, sql, *args):
            if lost_ack_on in sql:
                self._r1_target = True
            return super().execute(sql, *args)

        def executemany(self, sql, *args):
            if lost_ack_on in sql:
                self._r1_target = True
            return super().executemany(sql, *args)

        def commit(self):
            super().commit()
            if getattr(self, "_r1_target", False) and not state["fired"]:
                state["fired"] = True
                if exhaust_descriptors:
                    fd = os.open(os.devnull, os.O_RDONLY)
                    os.close(fd)
                    resource.setrlimit(resource.RLIMIT_NOFILE, (fd, hard))
                    state["exhausted"] = True
                raise sqlite3.OperationalError("disk I/O error")

        def __exit__(self, exc_type, exc, tb):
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
        kwargs.setdefault("factory", LostAckAny)
        return real_connect(*args, **kwargs)

    try:
        with patch.object(sqlite3, "connect", side_effect=connect):
            yield state
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        for fd in hog:
            os.close(fd)


def _start_loopback_http(handler_cls):
    class ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    server = ReusableTCPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


# ---------------------------------------------------------------- Section 4: durable receipt validation


def test_receipt_first_valid_confirm_and_idempotent_repeat_in_session_and_after_restart(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item(i) for i in IDS])
    status = q.submission_status(sid)
    receipt = status["receipt"]
    assert receipt.startswith(f"r1.{sid}.")

    first = q.confirm_submission(sid, receipt)
    assert first["ok"] is True
    assert first["state"] == "accepted"
    assert first["job_ids"] == list(IDS)
    assert first["activation_recorded"] is True

    # Repeated identical valid confirmation in the same session is idempotent.
    second = q.confirm_submission(sid, receipt)
    assert second["ok"] is True
    assert second["state"] == "accepted"
    assert second["job_ids"] == list(IDS)
    assert second.get("idempotent") is True
    assert second["activation_recorded"] is True
    q.shutdown()

    # Repeated identical valid confirmation AFTER restart remains idempotent from SQLite.
    restarted = _queue(work, history)
    try:
        third = restarted.confirm_submission(sid, receipt)
        assert third["ok"] is True
        assert third["state"] == "accepted"
        assert third["job_ids"] == list(IDS)
        assert third.get("idempotent") is True
        assert third["activation_recorded"] is True
        assert _sql(work, "SELECT COUNT(*) FROM admissions") == [(2,)]
        assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(1,)]
        assert _sql(work, "SELECT state FROM submission_confirmations WHERE submission_id=?", sid) == [("confirmed",)]
    finally:
        restarted.shutdown()


def test_receipt_malformed_after_acceptance_fails_before_and_after_restart(tmp_path):
    """Exact reproduction of the blocked checkpoint bug + adversarial malformed variants."""
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item("receipt-test")])
    receipt = q.submission_status(sid)["receipt"]

    valid = q.confirm_submission(sid, receipt)
    assert valid["ok"] is True and valid["state"] == "accepted"

    malformed_inputs = [
        "bad",
        "",
        None,
        12345,
        {"receipt": receipt},
        [receipt],
        "0" * 32,
        f"r1.{sid}",
        f" {receipt}",
        f"{receipt} ",
        receipt.upper(),
        f"{receipt}.extra",
    ]
    for bad in malformed_inputs:
        res = q.confirm_submission(sid, bad)
        assert res["ok"] is False, (bad, res)
        assert res["state"] != "accepted", (bad, res)
        assert "activation_recorded" not in res, (bad, res)
        assert "receipt" not in res, (bad, res)
    # Submission itself remains accepted and valid repeat still succeeds.
    assert q.submission_status(sid)["state"] == "accepted"
    assert q.confirm_submission(sid, receipt)["ok"] is True
    q.shutdown()

    restarted = _queue(work, history)
    try:
        for bad in malformed_inputs:
            res = restarted.confirm_submission(sid, bad)
            assert res["ok"] is False, (bad, res)
            assert res["state"] != "accepted", (bad, res)
            assert "activation_recorded" not in res, (bad, res)
            assert "receipt" not in res, (bad, res)
        assert restarted.confirm_submission(sid, receipt)["ok"] is True
    finally:
        restarted.shutdown()


def test_receipt_modified_fields_fail_before_and_after_acceptance(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item("mod-a"), _item("mod-b")])
    receipt = q.submission_status(sid)["receipt"]
    ver, r_sid, digest, nonce, mac = receipt.split(".")

    forged_digest = _flip_hex(digest[0]) + digest[1:]
    forged_mac = RenderQueue._receipt_mac(r_sid, forged_digest, nonce)
    tampered_variants = [
        f"r2.{r_sid}.{digest}.{nonce}.{mac}",
        f"{ver}.{_flip_hex(r_sid[0]) + r_sid[1:]}.{digest}.{nonce}.{mac}",
        f"{ver}.{r_sid}.{forged_digest}.{nonce}.{mac}",
        f"{ver}.{r_sid}.{digest}.{_flip_hex(nonce[0]) + nonce[1:]}.{mac}",
        f"{ver}.{r_sid}.{digest}.{nonce}.{_flip_hex(mac[0]) + mac[1:]}",
        # Valid cryptographic MAC over a modified batch digest (wrong-batch forgery):
        f"{ver}.{r_sid}.{forged_digest}.{nonce}.{forged_mac}",
        # Valid cryptographic MAC over a forged nonce:
        f"{ver}.{r_sid}.{digest}.{_flip_hex(nonce[0]) + nonce[1:]}.{RenderQueue._receipt_mac(r_sid, digest, _flip_hex(nonce[0]) + nonce[1:])}",
    ]

    # While awaiting_receipt: every tampered receipt fails, never activates, never leaks the real receipt.
    for variant in tampered_variants:
        res = q.confirm_submission(sid, variant)
        assert res["ok"] is False, (variant, res)
        assert res["state"] == "awaiting_receipt", (variant, res)
        assert "receipt" not in res, (variant, res)
        assert "activation_recorded" not in res, (variant, res)
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]

    # Valid confirmation now succeeds.
    assert q.confirm_submission(sid, receipt)["ok"] is True

    # After acceptance (in-session and after restart): every tampered variant still fails.
    for variant in tampered_variants:
        res = q.confirm_submission(sid, variant)
        assert res["ok"] is False and res["state"] == "invalid_receipt", (variant, res)
    q.shutdown()

    restarted = _queue(work, history)
    try:
        for variant in tampered_variants:
            res = restarted.confirm_submission(sid, variant)
            assert res["ok"] is False and res["state"] == "invalid_receipt", (variant, res)
        assert restarted.confirm_submission(sid, receipt)["ok"] is True
    finally:
        restarted.shutdown()


def test_receipt_wrong_batch_and_cross_submission_fail(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid1, sid2 = _sid(), _sid()
    with q.client_submission(sid1):
        q.add_many([_item("b1-a")])
    with q.client_submission(sid2):
        q.add_many([_item("b2-a")])
    r1 = q.submission_status(sid1)["receipt"]
    r2 = q.submission_status(sid2)["receipt"]

    # Cross-submission receipt fails before acceptance.
    cross = q.confirm_submission(sid1, r2)
    assert cross["ok"] is False and cross["code"] == "wrong_submission"
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]

    # Confirm sid1 validly; sid2's receipt still cannot confirm sid1 (nor after restart).
    assert q.confirm_submission(sid1, r1)["ok"] is True
    cross_after = q.confirm_submission(sid1, r2)
    assert cross_after["ok"] is False and cross_after["code"] == "wrong_submission"
    assert cross_after["state"] == "invalid_receipt"

    # Multi-batch change inside sid2 invalidates earlier receipt bound only to batch 1.
    q._submission_ctx.submission_id = sid2
    try:
        q.add_many([_item("b2-b")])
    finally:
        q._submission_ctx.submission_id = None
    stale_batch_res = q.confirm_submission(sid2, r2)
    assert stale_batch_res["ok"] is False and stale_batch_res["code"] == "wrong_batch"
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(1,)]

    r2_updated = q.submission_status(sid2)["receipt"]
    assert r2_updated != r2
    assert q.confirm_submission(sid2, r2_updated)["ok"] is True
    assert q.confirm_submission(sid2, r2)["ok"] is False
    q.shutdown()

    restarted = _queue(work, history)
    try:
        assert restarted.confirm_submission(sid1, r2)["ok"] is False
        assert restarted.confirm_submission(sid2, r2)["ok"] is False
        assert restarted.confirm_submission(sid2, r2_updated)["ok"] is True
    finally:
        restarted.shutdown()


def test_receipt_stale_and_revoked_confirmations_fail(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)

    # 1. Unconfirmed before restart -> held on restart; old receipt fails.
    sid_unconf = _sid()
    with q.client_submission(sid_unconf):
        q.add_many([_item("u-1")])
    r_unconf = q.submission_status(sid_unconf)["receipt"]

    # 2. Orphaned by reconcile_submissions -> held; old receipt fails.
    sid_orphan = _sid()
    with q.client_submission(sid_orphan):
        q.add_many([_item("o-1")])
    r_orphan = q.submission_status(sid_orphan)["receipt"]
    q.reconcile_submissions([sid_unconf])
    orphan_res = q.confirm_submission(sid_orphan, r_orphan)
    assert orphan_res["ok"] is False and orphan_res["state"] == "held"

    # 3. Confirmed, then cancelled -> replaying valid receipt fails.
    sid_cancel = _sid()
    with q.client_submission(sid_cancel):
        q.add_many([_item("c-1")])
    r_cancel = q.submission_status(sid_cancel)["receipt"]
    assert q.confirm_submission(sid_cancel, r_cancel)["ok"] is True
    assert q.cancel("c-1") is True
    cancel_res = q.confirm_submission(sid_cancel, r_cancel)
    assert cancel_res["ok"] is False and cancel_res["state"] == "cancelled"

    # 4. Confirmed, then revoked via recovery hold -> replaying valid receipt fails.
    sid_revoked = _sid()
    with q.client_submission(sid_revoked):
        q.add_many([_item("rev-1")])
    r_revoked = q.submission_status(sid_revoked)["receipt"]
    assert q.confirm_submission(sid_revoked, r_revoked)["ok"] is True
    rev_item = next(it for it in q._items if it.id == "rev-1")
    tok_rev = rev_item.runtime["admission_token"]
    q._hold_item_for_recovery(rev_item, error_category="admission_indeterminate", message="revoked", token=tok_rev)
    assert _sql(work, "SELECT state FROM submission_confirmations WHERE submission_id=?", sid_revoked) == [("revoked",)]
    rev_res = q.confirm_submission(sid_revoked, r_revoked)
    assert rev_res["ok"] is False and rev_res["state"] == "held"

    # 5. Confirmed, then dispatch_activations row removed externally -> fails after restart.
    sid_stripped = _sid()
    with q.client_submission(sid_stripped):
        q.add_many([_item("strip-1")])
    r_stripped = q.submission_status(sid_stripped)["receipt"]
    assert q.confirm_submission(sid_stripped, r_stripped)["ok"] is True
    strip_tok = next(it for it in q._items if it.id == "strip-1").runtime["admission_token"]
    q.shutdown()

    with sqlite3.connect(work / "admissions.sqlite3") as db:
        db.execute("DELETE FROM dispatch_activations WHERE token=?", (strip_tok,))
        db.commit()

    restarted = _queue(work, history)
    try:
        for sid, rec, expected_state in [
            (sid_unconf, r_unconf, "held"),
            (sid_orphan, r_orphan, "held"),
            (sid_cancel, r_cancel, "cancelled"),
            (sid_revoked, r_revoked, "held"),
            (sid_stripped, r_stripped, "held"),
        ]:
            res = restarted.confirm_submission(sid, rec)
            assert res["ok"] is False, (sid, res)
            assert res["state"] == expected_state, (sid, res)
            assert "activation_recorded" not in res, (sid, res)
    finally:
        restarted.shutdown()


def test_receipt_unreadable_sqlite_after_restart_fails_closed(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item("db-fail-1")])
    receipt = q.submission_status(sid)["receipt"]
    assert q.confirm_submission(sid, receipt)["ok"] is True
    q.shutdown()

    restarted = _queue(work, history)
    try:
        with patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("unable to open database file")):
            res = restarted.confirm_submission(sid, receipt)
        assert res["ok"] is False
        assert res["state"] == "indeterminate"
    finally:
        restarted.shutdown()


# ---------------------------------------------------------------- Section 5: lost-response & fault-injection matrix


@pytest.mark.parametrize("exhaust", [False, True], ids=["readback-ok", "readback-emfile"])
def test_lost_ack_on_admission_commit_and_step1_auth(tmp_path, exhaust):
    for target_sql in ("INTO admissions", "INTO dispatch_authorizations"):
        sub = tmp_path / target_sql.replace(" ", "_")
        work, history = sub / "q", sub / "h"
        q = _queue(work, history)
        sid = _sid()
        with _faults_any(lost_ack_on=target_sql, exhaust_descriptors=exhaust) as fault:
            outcome = _admit(q, [_item(i) for i in IDS], submission_id=sid)
        assert fault["fired"]
        if exhaust:
            assert outcome == ("indeterminate", list(IDS))
            assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
            q.shutdown()
            for _ in range(2):
                by_id = _restart(work, history)
                assert not _dispatchable(by_id)
                assert all(by_id[i]["phase"] == "recovery_required" for i in IDS)
        else:
            assert outcome == ("accepted", list(IDS))
            assert q.submission_status(sid)["state"] == "awaiting_receipt"
            q.shutdown()
            # Still unconfirmed -> restart holds.
            assert not _dispatchable(_restart(work, history))


def test_step2_checkpoint_seal_post_replace_sync_error_holds_on_restart(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    real_write = __import__("avatar_v2.render_queue", fromlist=["write_durable"]).write_durable
    calls = {"n": 0}

    def fail_on_seal(path, text):
        # Provisional writes succeed; Step-2 seal (dispatch_authorized=True) fails with PostReplaceSyncError.
        if '"dispatch_authorized": true' in text:
            calls["n"] += 1
            raise PostReplaceSyncError(24, "Too many open files", str(path.parent))
        return real_write(path, text)

    with patch("avatar_v2.render_queue.write_durable", side_effect=fail_on_seal):
        outcome = _admit(q, [_item(i) for i in IDS], submission_id=sid)
    assert calls["n"] >= 1
    assert outcome == ("indeterminate", list(IDS))
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_sealed_batches") == [(0,)]
    assert _sql(work, "SELECT COUNT(*) FROM dispatch_activations") == [(0,)]
    q.shutdown()
    for _ in range(2):
        by_id = _restart(work, history)
        assert not _dispatchable(by_id)


def test_crash_after_confirmation_dispatches_and_keeps_receipt_idempotent(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    receipt_file = tmp_path / "receipt.txt"

    def child():
        with q.client_submission(sid):
            q.add_many([_item(i) for i in IDS])
        receipt = q.submission_status(sid)["receipt"]
        receipt_file.write_text(receipt, encoding="utf-8")
        res = q.confirm_submission(sid, receipt)
        assert res["ok"] is True and res["activation_recorded"] is True
        os._exit(43)  # hard crash right after confirmation committed

    assert _fork(child) == 43
    receipt = receipt_file.read_text(encoding="utf-8")
    q.shutdown()

    restarted = _queue(work, history)
    try:
        by_id = {e["id"]: e for e in restarted.list()}
        assert _dispatchable(by_id) == list(IDS)
        again = restarted.confirm_submission(sid, receipt)
        assert again["ok"] is True and again["state"] == "accepted" and again.get("idempotent") is True
        assert restarted.confirm_submission(sid, "bad")["ok"] is False
    finally:
        restarted.shutdown()


def test_disconnect_and_restart_before_vs_after_reconciliation(tmp_path):
    # Case 1: Frontend disconnects before receiving ack, app restarts BEFORE reconciliation -> held.
    w1, h1 = tmp_path / "c1_q", tmp_path / "c1_h"
    q1 = _queue(w1, h1)
    sid1 = _sid()
    with q1.client_submission(sid1):
        q1.add_many([_item("disc-1")])
    old_receipt = q1.submission_status(sid1)["receipt"]
    q1.shutdown()
    r1 = _queue(w1, h1)
    try:
        assert not _dispatchable({e["id"]: e for e in r1.list()}, ("disc-1",))
        rec = r1.reconcile_submissions([sid1])
        assert rec["submissions"][sid1]["state"] == "held"
        assert r1.confirm_submission(sid1, old_receipt)["ok"] is False
    finally:
        r1.shutdown()

    # Case 2: Frontend disconnects before receiving ack, reconciles BEFORE restart, confirms validly -> dispatchable after restart.
    w2, h2 = tmp_path / "c2_q", tmp_path / "c2_h"
    q2 = _queue(w2, h2)
    sid2 = _sid()
    with q2.client_submission(sid2):
        q2.add_many([_item("disc-2")])
    rec2 = q2.reconcile_submissions([sid2])
    assert rec2["submissions"][sid2]["state"] == "awaiting_receipt"
    receipt2 = rec2["submissions"][sid2]["receipt"]
    assert q2.confirm_submission(sid2, receipt2)["ok"] is True
    q2.shutdown()
    r2 = _queue(w2, h2)
    try:
        assert _dispatchable({e["id"]: e for e in r2.list()}, ("disc-2",)) == ["disc-2"]
        # Frontend disconnect AFTER acknowledgement: reconcile reports accepted and valid confirm is idempotent.
        rec2_after = r2.reconcile_submissions([sid2])
        assert rec2_after["submissions"][sid2]["state"] == "accepted"
        assert r2.confirm_submission(sid2, receipt2)["ok"] is True
    finally:
        r2.shutdown()

    # Case 3: Frontend disconnects, reconciles without claiming (orphan) -> held; restart AFTER reconciliation stays held.
    w3, h3 = tmp_path / "c3_q", tmp_path / "c3_h"
    q3 = _queue(w3, h3)
    sid3 = _sid()
    with q3.client_submission(sid3):
        q3.add_many([_item("disc-3")])
    rec3 = q3.reconcile_submissions([])
    assert rec3["held_unclaimed"] == ["disc-3"]
    q3.shutdown()
    assert not _dispatchable(_restart(w3, h3), ("disc-3",))


def test_multi_job_partial_failure_isolates_confirmed_from_held(tmp_path):
    work, history = tmp_path / "q", tmp_path / "h"
    q = _queue(work, history)
    sid = _sid()
    with q.client_submission(sid):
        q.add_many([_item("part-ok")])
        with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=True):
            with pytest.raises(AdmissionIndeterminate):
                q.add_many([_item("part-held")])

    status = q.submission_status(sid)
    assert status["state"] == "awaiting_receipt"
    assert status["job_ids"] == ["part-ok"]
    assert status["held_ids"] == ["part-held"]
    receipt = status["receipt"]

    confirmed = q.confirm_submission(sid, receipt)
    assert confirmed["ok"] is True and confirmed["state"] == "accepted"
    assert confirmed["job_ids"] == ["part-ok"] and confirmed["held_ids"] == ["part-held"]
    assert len(_sql(work, "SELECT token FROM dispatch_activations")) == 1
    assert q._next().id == "part-ok"
    q.shutdown()

    for _ in range(3):
        restarted = _queue(work, history)
        try:
            by_id = {e["id"]: e for e in restarted.list()}
            assert _dispatchable(by_id, ("part-ok", "part-held")) == ["part-ok"]
            assert by_id["part-held"]["phase"] == "recovery_required"
            assert [h["id"] for h in restarted.held()] == ["part-held"]
            # Replaying the valid receipt after restart stays idempotent for part-ok and NEVER activates part-held.
            rep = restarted.confirm_submission(sid, receipt)
            assert rep["ok"] is True and rep["job_ids"] == ["part-ok"] and rep["held_ids"] == ["part-held"]
            assert len(_sql(work, "SELECT token FROM dispatch_activations")) == 1
        finally:
            restarted.shutdown()


def test_paid_runway_loopback_two_phase_indeterminate_and_lost_confirm_no_duplicate(monkeypatch, tmp_path):
    """Paid-provider admission via loopback fixture (ZERO real Runway network calls)."""
    posts: list[tuple[str, dict]] = []
    task_seq = {"n": 0}

    class LoopbackRunwayHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            posts.append((self.path, body))
            task_seq["n"] += 1
            tid = f"rw-loopback-{task_seq['n']}"
            payload = json.dumps({"id": tid, "status": "PENDING"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path.startswith("/v1/tasks/"):
                tid = self.path.rsplit("/", 1)[-1]
                payload = json.dumps({
                    "id": tid,
                    "status": "SUCCEEDED",
                    "output": [f"http://127.0.0.1:{port}/media/{tid}.png"],
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif self.path.startswith("/media/"):
                # Minimal 1x1 PNG bytes
                png = (
                    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
                    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
                )
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png)))
                self.end_headers()
                self.wfile.write(png)
            else:
                self.send_response(404)
                self.end_headers()

    server, port = _start_loopback_http(LoopbackRunwayHandler)
    base_url = f"http://127.0.0.1:{port}"
    monkeypatch.setattr(runway_api, "RUNWAY_API_BASE", base_url)
    monkeypatch.setattr(runway_api, "ALLOWED_BASE_URLS", frozenset({base_url}))
    monkeypatch.setattr(runway_api, "get_secret", lambda name: ("rw_test_loopback_only", "test"))
    monkeypatch.setattr(desktop, "secret_status", lambda name: {"configured": True, "source": "test"})

    def _loopback_download(self, url: str, destination_dir: Path, stem: str) -> Path:
        assert url.startswith(f"http://127.0.0.1:{port}/media/"), url
        destination_dir.mkdir(parents=True, exist_ok=True)
        out = destination_dir / f"{stem}.png"
        resp = self._media_client.get(url)
        resp.raise_for_status()
        out.write_bytes(resp.content)
        return out

    monkeypatch.setattr(runway_api.RunwayClient, "download", _loopback_download)

    try:
        api = _isolated_api(monkeypatch, tmp_path)
        api.save_settings({"offline_mode": False, "runway_poll_interval_s": 0.05})
        bridge = JsBridge(api)
        payload = {"action": "presenter", "count": 1, "look": "natural", "extra": "studio portrait"}

        # 1. Unconfirmed Runway submission via JsBridge makes 0 HTTP POSTs and holds on restart.
        sid_unconf = _sid()
        r_unconf = bridge.studio_go(payload, {"__submission__": sid_unconf})
        assert r_unconf["ok"] is True, r_unconf
        assert r_unconf["submission"]["state"] == "awaiting_receipt"
        assert api.queue._next() is None
        assert len(posts) == 0

        # 2. Indeterminate Runway admission (Step-3 lost ack + EMFILE) makes 0 POSTs and is held & cancellable.
        sid_indet = _sid()
        with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=True):
            r_indet = bridge.studio_go(payload, {"__submission__": sid_indet})
        assert r_indet["ok"] is False
        assert r_indet["submission"]["state"] == "held"
        assert len(posts) == 0
        held_ids = set(r_indet["submission"]["held_ids"])
        assert held_ids and any(h["id"] in held_ids and h["provider"] == "runway" for h in api.studio_state()["held"])
        api.queue.shutdown()

        # Restart with real worker running -> NEITHER unconfirmed NOR indeterminate Runway batch posts!
        restarted = RenderQueue(work_dir=desktop.QUEUE_DIR, history_dir=desktop.HISTORY_DIR)
        try:
            time.sleep(0.35)
            assert len(posts) == 0, f"Held/unconfirmed Runway jobs must never execute: {posts}"
            all_held = {h["id"] for h in restarted.held()}
            assert r_unconf["queue_id"] in all_held and held_ids.issubset(all_held)
            for jid in list(all_held):
                assert restarted.cancel(jid) is True
            assert restarted.held() == []
        finally:
            restarted.shutdown()

        # 3. Confirmed Runway submission executes EXACTLY ONCE; lost confirmation reply + retries cause 0 duplicates.
        api2 = desktop.DesktopAPI()
        bridge2 = JsBridge(api2)
        try:
            sid_ok = _sid()
            r_ok = bridge2.studio_go(payload, {"__submission__": sid_ok})
            assert r_ok["ok"] is True and r_ok["submission"]["state"] == "awaiting_receipt"
            receipt = r_ok["submission"]["receipt"]
            assert len(posts) == 0

            # Confirm validly (simulate frontend lost this response and retried both studio_go and confirm_submission).
            c1 = bridge2.confirm_submission(sid_ok, receipt)
            assert c1["ok"] is True and c1["state"] == "accepted"

            # Wait for the real worker thread to complete against the loopback Runway server.
            deadline = time.time() + 10.0
            while time.time() < deadline:
                done_items = [it for it in api2.queue.list() if it["id"] == r_ok["queue_id"] and it["status"] == "done"]
                if done_items:
                    break
                time.sleep(0.05)
            assert len(posts) == 1, f"Expected exactly 1 loopback Runway POST, got {len(posts)}"

            # Duplicate studio_go retry with same submission ID + repeated valid confirm + malformed confirm.
            replay = bridge2.studio_go(payload, {"__submission__": sid_ok})
            assert replay["replayed"] is True
            c2 = bridge2.confirm_submission(sid_ok, receipt)
            assert c2["ok"] is True and c2.get("idempotent") is True
            c_bad = bridge2.confirm_submission(sid_ok, "bad")
            assert c_bad["ok"] is False
            time.sleep(0.2)
            assert len(posts) == 1
        finally:
            api2.queue.shutdown()

        # After restart: repeated valid confirm is STILL idempotent and triggers 0 additional Runway POSTs.
        after = RenderQueue(work_dir=desktop.QUEUE_DIR, history_dir=desktop.HISTORY_DIR)
        try:
            time.sleep(0.25)
            assert len(posts) == 1
            c3 = after.confirm_submission(sid_ok, receipt)
            assert c3["ok"] is True and c3.get("idempotent") is True
            assert after.confirm_submission(sid_ok, "bad")["ok"] is False
            assert len(posts) == 1
        finally:
            after.shutdown()
    finally:
        server.shutdown()
        server.server_close()


# ---------------------------------------------------------------- Section 7: Recovery-held jobs UI & JS protocol


def test_ui_js_lost_confirmation_truthfulness_and_mixed_recovery_held_views(tmp_path):
    """Execute the real JavaScript from avatar_v2/ui/index.html in Node.js against a simulated DOM + bridge."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    html_path = Path(__file__).resolve().parents[1] / "avatar_v2" / "ui" / "index.html"
    html = html_path.read_text(encoding="utf-8")
    script_start = html.index("<script>") + len("<script>")
    script_end = html.index("</script>", script_start)
    js_source = html[script_start:script_end]

    harness = r"""
const fs = require('fs');
const vm = require('vm');

const jsPath = process.argv[2];
const code = fs.readFileSync(jsPath, 'utf8');

class FakeEl {
  constructor(id) {
    this.id = id || '';
    this.style = { display: '' };
    this.className = '';
    this.textContent = '';
    this.dataset = {};
    this.disabled = false;
    this.hidden = false;
    this.value = '';
    this._innerHTML = '';
    this.children = [];
    this.classList = {
      _set: new Set(),
      add(c) { this._set.add(c); },
      remove(c) { this._set.delete(c); },
      toggle(c, v) { if (v === undefined) { if (this._set.has(c)) this._set.delete(c); else this._set.add(c); } else if (v) this._set.add(c); else this._set.delete(c); },
      contains(c) { return this._set.has(c); },
    };
  }
  set innerHTML(v) {
    this._innerHTML = String(v);
    // Extract cancel buttons so tests can invoke onclick handlers.
    this._cancelBtns = [];
    const re = /data-cancel-held="([^"]+)"/g;
    let m;
    while ((m = re.exec(this._innerHTML)) !== null) {
      const btn = new FakeEl();
      btn.dataset.cancelHeld = m[1];
      this._cancelBtns.push(btn);
    }
  }
  get innerHTML() { return this._innerHTML; }
  addEventListener() {}
  appendChild(c) { this.children.push(c); }
  replaceChildren(...c) { this.children = c; }
  querySelectorAll(sel) {
    if (sel === '[data-cancel-held]') return this._cancelBtns || [];
    return [];
  }
  querySelector() { return null; }
}

const elements = new Map();
function getEl(id) {
  if (!elements.has(id)) elements.set(id, new FakeEl(id));
  return elements.get(id);
}

const storageMap = new Map();
const sessionStorage = {
  getItem: k => (storageMap.has(k) ? storageMap.get(k) : null),
  setItem: (k, v) => storageMap.set(k, String(v)),
  removeItem: k => storageMap.delete(k),
};

const apiCalls = [];
let mockState = {
  ok: true,
  jobs: [
    { id: 'job-queued', label: 'Queued Still', status: 'queued', action: 'forge_photo', awaiting_confirmation: false },
    { id: 'job-running', label: 'Running Clip', status: 'running', action: 'forge_scene', progress: 0.4 },
    { id: 'job-make-run', label: 'Make Presenter', status: 'running', action: 'presenter', progress: 0.5 },
  ],
  held: [
    { id: 'held-durable', label: 'Held Indeterminate', category: 'admission_indeterminate', reason: 'Not started: app closed.', action: 'forge_photo', provider: 'comfyui', durable_hold: true },
    { id: 'held-soft', label: 'Held Soft Marker', category: 'persistence_failed', reason: 'Terminal history commit unavailable.', action: 'presenter', provider: 'runway', durable_hold: false },
  ],
  results: [
    { id: 'job-done', label: 'Completed Photo', status: 'done', action: 'forge_photo', outputs: [] },
    { id: 'job-failed', label: 'Failed Photo', status: 'error', action: 'forge_photo', outputs: [] },
  ],
  spend: { today: 0, month: 0, unresolved: 0 },
  key: { configured: false },
  master: null,
  voice: 'Maya',
  looks: [],
  pending_master: [],
  angles: [],
  photos: [],
  pending_photos: [],
  voices: ['Maya'],
  narrations: [],
  talker: null,
  talker_voices: ['clara'],
  default_talker_voice: 'clara',
};

let confirmImpl = async (sid, receipt) => ({ ok: true, submission_id: sid, state: 'accepted', job_ids: ['j1'], held_ids: [], activation_recorded: true });
let cancelImpl = async (id) => ({ ok: true });

const pywebviewApi = {
  studio_state: async () => JSON.parse(JSON.stringify(mockState)),
  confirm_submission: async (sid, receipt) => { apiCalls.push(['confirm', sid, receipt]); return confirmImpl(sid, receipt); },
  submission_status: async (sid) => ({ ok: true, submission_id: sid, state: 'awaiting_receipt', job_ids: ['j1'], held_ids: [], receipt: `r1.${sid}.aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc` }),
  reconcile_submissions: async (claimed) => ({ ok: true, submissions: {}, held_unclaimed: [] }),
  cancel_queue_item: async (id) => { apiCalls.push(['cancel', id]); return cancelImpl(id); },
  studio_library: async () => ({ ok: true, items: [] }),
  studio_price: async () => ({ ok: true, local: true, minutes: 1 }),
  forge_price: async () => ({ ok: true, minutes: 1 }),
  video_scene: async () => ({ ok: true }),
};

const sandbox = {
  console,
  setTimeout: (fn, _ms) => { const id = 1; fn(); return id; },
  clearTimeout: () => {},
  setInterval: () => 1,
  clearInterval: () => {},
  Date,
  Math,
  JSON,
  Set,
  Map,
  Array,
  Object,
  String,
  Number,
  Boolean,
  Promise,
  RegExp,
  Uint8Array,
  Error,
  document: {
    getElementById: getEl,
    querySelector: () => null,
    querySelectorAll: (sel) => {
      if (sel.startsWith('[data-cancel-held=')) {
        const m = sel.match(/"([^"]+)"/);
        const target = m ? m[1] : '';
        return [...(getEl('makeHeld')._cancelBtns || []), ...(getEl('forgeHeld')._cancelBtns || [])].filter(b => b.dataset.cancelHeld === target);
      }
      return [];
    },
    createElement: (tag) => new FakeEl(tag),
    addEventListener: () => {},
  },
  window: null,
};
sandbox.window = {
  sessionStorage,
  crypto: { getRandomValues: arr => { for (let i = 0; i < arr.length; i++) arr[i] = (i * 17 + 3) & 255; return arr; } },
  pywebview: { api: pywebviewApi },
  addEventListener: () => {},
  CSS: { escape: s => s },
};
sandbox.CSS = sandbox.window.CSS;
// Run with immediate zero-delay pause so retry loops complete synchronously in the test.
const patchedCode = code.replace('const pause=ms=>new Promise(r=>setTimeout(r,ms));', 'const pause=()=>Promise.resolve();');
vm.runInNewContext(patchedCode, sandbox);

(async () => {
  // 1. Test lost confirmation response truthfulness.
  confirmImpl = async () => { throw new Error('IPC disconnected'); };
  const lostReply = await sandbox.submitWork(
    async (_p, meta) => ({
      ok: true,
      queue_id: 'j1',
      submission: { submission_id: meta.__submission__, state: 'awaiting_receipt', job_ids: ['j1'], held_ids: [], receipt: 'r1.valid' },
    }),
    {},
    'Test photo'
  );
  if (lostReply.submission.state !== 'confirmation_unverified') throw new Error('Expected confirmation_unverified: ' + JSON.stringify(lostReply));
  if (sandbox.submissionQueued(lostReply) !== 0) throw new Error('Lost confirmation must NOT report queued=1');
  const lostText = sandbox.submissionHeldText(lostReply);
  if (!/Confirmation reply was lost/i.test(lostText)) throw new Error('Expected truthful lost-confirmation text: ' + lostText);
  // Pending submission must remain in sessionStorage for retryConfirms().
  const pendingBefore = sandbox.pendingLoad();
  if (!Object.keys(pendingBefore).includes(lostReply.submission.submission_id)) throw new Error('Expected pending entry kept for retry');

  // When backend recovers, retryConfirms() settles and clears pending storage.
  confirmImpl = async (sid) => ({ ok: true, submission_id: sid, state: 'accepted', job_ids: ['j1'], held_ids: [], idempotent: true, activation_recorded: true });
  await sandbox.retryConfirms();
  if (Object.keys(sandbox.pendingLoad()).length !== 0) throw new Error('Expected pending cleared after valid retryConfirms');

  // 2. Test accepted-in-session with activation_recorded: false warns truthfully.
  confirmImpl = async (sid) => ({ ok: true, submission_id: sid, state: 'accepted', job_ids: ['j2'], held_ids: [], activation_recorded: false });
  const unverifiedAct = await sandbox.submitWork(
    async (_p, meta) => ({
      ok: true,
      queue_id: 'j2',
      submission: { submission_id: meta.__submission__, state: 'awaiting_receipt', job_ids: ['j2'], held_ids: [], receipt: 'r1.valid2' },
    }),
    {},
    'Test photo 2'
  );
  if (sandbox.submissionQueued(unverifiedAct) !== 1) throw new Error('Expected accepted job count 1');
  const actWarn = sandbox.submissionHeldText(unverifiedAct);
  if (!/durable restart activation could not be verified/i.test(actWarn)) throw new Error('Missing truthful activation warning: ' + actWarn);

  // 3. Test mixed states & Needs attention in BOTH Make and Free builder.
  getEl('view-forge').classList.add('active');
  await sandbox.stLoad();
  for (const [secId, listId] of [['makeAttention', 'makeHeld'], ['forgeAttention', 'forgeHeld']]) {
    if (getEl(secId).style.display !== 'block') throw new Error(`${secId} should be visible`);
    const html = getEl(listId).innerHTML;
    if (!html.includes('data-held-id="held-durable"') || !html.includes('Held Indeterminate') || !html.includes('ID held-durable')) {
      throw new Error(`${listId} missing durable held job details: ${html}`);
    }
    if (!html.includes('Held — will not run automatically')) throw new Error(`${listId} missing durable hold text`);
    if (!html.includes('data-held-id="held-soft"') || !html.includes('Held for now — it could start again after the app restarts')) {
      throw new Error(`${listId} missing non-durable hold warning`);
    }
    if (!html.includes('data-cancel-held="held-durable"') || !html.includes('data-cancel-held="held-soft"')) {
      throw new Error(`${listId} missing Cancel controls`);
    }
  }
  // Held jobs must NEVER appear in active rendering lists (Make or Free builder).
  for (const activeId of ['homeJobs', 'forgeJobs']) {
    const activeHtml = getEl(activeId).innerHTML;
    if (activeHtml.includes('held-durable') || activeHtml.includes('held-soft') || activeHtml.includes('Held Indeterminate')) {
      throw new Error(`Held job leaked into active list ${activeId}: ${activeHtml}`);
    }
  }
  if (!getEl('homeJobs').innerHTML.includes('Queued Still') || !getEl('homeJobs').innerHTML.includes('Running Clip')) {
    throw new Error('Active jobs missing from Make homeJobs');
  }
  if (!getEl('forgeJobs').innerHTML.includes('Queued Still') || !getEl('forgeJobs').innerHTML.includes('Running Clip')) {
    throw new Error('Active jobs missing from Free builder forgeJobs');
  }

  // 4. Failed cancellation must NOT report success and must preserve the held item.
  cancelImpl = async () => ({ ok: false, error: 'Disk full while saving cancellation.' });
  await sandbox.heldCancel('held-durable');
  for (const noteId of ['makeHeldNote', 'forgeHeldNote']) {
    if (!getEl(noteId).className.includes('err') || !getEl(noteId).textContent.includes('Could not cancel held-durable')) {
      throw new Error(`Failed cancel should show error in ${noteId}: ${getEl(noteId).className} / ${getEl(noteId).textContent}`);
    }
    if (/^Cancelled\b/i.test(getEl(noteId).textContent)) {
      throw new Error(`Failed cancel falsely reported success: ${getEl(noteId).textContent}`);
    }
  }
  if (!getEl('makeHeld').innerHTML.includes('held-durable')) throw new Error('Failed cancel removed held job');

  // 5. Successful cancellation updates both Make and Free builder and confirms truthfully.
  cancelImpl = async (id) => {
    mockState.held = mockState.held.filter(h => h.id !== id);
    return { ok: true };
  };
  await sandbox.heldCancel('held-durable');
  for (const noteId of ['makeHeldNote', 'forgeHeldNote']) {
    if (!getEl(noteId).className.includes('ok') || !getEl(noteId).textContent.includes('Cancelled held-durable. It will not run.')) {
      throw new Error(`Successful cancel confirmation missing in ${noteId}: ${getEl(noteId).textContent}`);
    }
  }
  for (const listId of ['makeHeld', 'forgeHeld']) {
    if (getEl(listId).innerHTML.includes('held-durable')) throw new Error(`Cancelled item still in ${listId}`);
    if (!getEl(listId).innerHTML.includes('held-soft')) throw new Error(`Remaining held item missing from ${listId}`);
  }
  console.log('UI_JS_CHECKS_PASSED');
})().catch(err => { console.error(err); process.exit(1); });
"""
    js_file = tmp_path / "ui_script.js"
    harness_file = tmp_path / "ui_harness.js"
    js_file.write_text(js_source, encoding="utf-8")
    harness_file.write_text(harness, encoding="utf-8")

    # First verify plain JavaScript syntax via node --check.
    syntax = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True, check=False)
    assert syntax.returncode == 0, syntax.stderr

    run = subprocess.run([node, str(harness_file), str(js_file)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f"STDOUT:\n{run.stdout}\nSTDERR:\n{run.stderr}"
    assert "UI_JS_CHECKS_PASSED" in run.stdout


def test_recovery_held_ui_end_to_end_mixed_states_cancel_and_restart(monkeypatch, tmp_path):
    """End-to-end backend studio_state() + real index.html JS across mixed states, cancel, and restart."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    api = _isolated_api(monkeypatch, tmp_path)
    try:
        # 1. Completed job (done)
        done_item = _item("job-done-1")
        done_item.label = "Finished Still"
        done_item.runtime["studio_action"] = "forge_photo"
        api.queue.add_many([done_item])
        live_done = next(it for it in api.queue._items if it.id == "job-done-1")
        live_done.status, live_done.phase = "done", "complete"
        assert api.queue._finalize_terminal(live_done) is True

        # 2. Failed job (error/failed)
        fail_item = _item("job-fail-1")
        fail_item.label = "Failed Still"
        fail_item.runtime["studio_action"] = "forge_photo"
        api.queue.add_many([fail_item])
        live_fail = next(it for it in api.queue._items if it.id == "job-fail-1")
        live_fail.status, live_fail.phase, live_fail.error = "error", "failed", "Render error"
        assert api.queue._finalize_terminal(live_fail) is True

        # 3. Queued job (confirmed/activated)
        q_item = _item("job-queued-1")
        q_item.label = "Queued Build"
        q_item.runtime["studio_action"] = "forge_photo"
        api.queue.add_many([q_item])

        # 4. Running job
        r_item = _item("job-running-1")
        r_item.label = "Active Render"
        r_item.runtime["studio_action"] = "forge_scene"
        api.queue.add_many([r_item])
        live_run = next(it for it in api.queue._items if it.id == "job-running-1")
        live_run.status, live_run.phase = "running", "rendering"

        # 5. Two held jobs from Step-3 lost ack + EMFILE (admission_indeterminate)
        h1, h2 = _item("held-1"), _item("held-2")
        h1.label, h2.label = "Held Portrait One", "Held Scene Two"
        h1.runtime["studio_action"], h2.runtime["studio_action"] = "presenter", "forge_scene"
        with _faults(lost_ack_on="INTO dispatch_sealed_batches", exhaust_descriptors=True):
            assert _admit(api.queue, [h1, h2]) == ("indeterminate", ["held-1", "held-2"])

        state_before = api.studio_state()
        held_before = {h["id"]: h for h in state_before["held"]}
        active_before = {j["id"]: j for j in state_before["jobs"]}
        assert set(held_before) == {"held-1", "held-2"}
        assert all(h["durable_hold"] is True for h in held_before.values())
        assert held_before["held-1"]["label"] == "Held Portrait One"
        assert held_before["held-2"]["label"] == "Held Scene Two"
        assert "held-1" not in active_before and "held-2" not in active_before
        assert {"job-queued-1", "job-running-1"}.issubset(set(active_before))

        # Cancel held-1 through the real DesktopAPI.cancel_queue_item
        cancel_ok = api.cancel_queue_item("held-1")
        assert cancel_ok["ok"] is True
        state_after_cancel = api.studio_state()
        assert [h["id"] for h in state_after_cancel["held"]] == ["held-2"]
    finally:
        api.queue.shutdown()

    # Restart a fresh DesktopAPI against the same isolated home directory
    with patch.object(RenderQueue, "_worker", lambda self: None):
        api_restarted = desktop.DesktopAPI()
    try:
        state_after_restart = api_restarted.studio_state()
        held_restart = {h["id"]: h for h in state_after_restart["held"]}
        active_restart = {j["id"]: j for j in state_after_restart["jobs"]}
        assert set(held_restart) == {"held-2"}
        assert held_restart["held-2"]["durable_hold"] is True
        assert held_restart["held-2"]["label"] == "Held Scene Two"
        assert "held-1" not in held_restart and "held-1" not in active_restart
        assert "held-2" not in active_restart
        assert "job-queued-1" in active_restart
    finally:
        api_restarted.queue.shutdown()

    # Render state_before, state_after_cancel, and state_after_restart through real index.html JS!
    html = (Path(__file__).resolve().parents[1] / "avatar_v2" / "ui" / "index.html").read_text(encoding="utf-8")
    s0 = html.index("<script>") + len("<script>")
    s1 = html.index("</script>", s0)
    js_file = tmp_path / "ui_real.js"
    js_file.write_text(html[s0:s1], encoding="utf-8")
    snapshots_file = tmp_path / "snapshots.json"
    snapshots_file.write_text(
        json.dumps({"before": state_before, "after_cancel": state_after_cancel, "after_restart": state_after_restart}),
        encoding="utf-8",
    )
    runner = tmp_path / "verify_snapshots.js"
    runner.write_text(
        r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[2], 'utf8');
const snaps = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));

function renderSnapshot(snap) {
  class El {
    constructor(id) { this.id = id || ''; this.style = { display: '' }; this.className = ''; this.textContent = ''; this.dataset = {}; this.innerHTML = ''; this.value = ''; this.children = []; this.classList = { _s: new Set(['active']), add(c){this._s.add(c)}, remove(c){this._s.delete(c)}, toggle(c,v){if(v)this._s.add(c);else this._s.delete(c)}, contains(c){return this._s.has(c)} }; }
    addEventListener(){} appendChild(c){this.children.push(c)} replaceChildren(...c){this.children=c} querySelectorAll(){return []} querySelector(){return null}
  }
  const els = new Map();
  const getEl = id => { if (!els.has(id)) els.set(id, new El(id)); return els.get(id); };
  const sb = {
    console, setTimeout: fn => { fn(); return 1; }, clearTimeout(){}, setInterval(){return 1}, clearInterval(){},
    Date, Math, JSON, Set, Map, Array, Object, String, Number, Boolean, Promise, RegExp, Uint8Array, Error,
    document: { getElementById: getEl, querySelector: () => null, querySelectorAll: () => [], createElement: () => new El(), addEventListener(){} },
    window: { sessionStorage: { getItem: () => null, setItem(){}, removeItem(){} }, crypto: { getRandomValues: a => a }, pywebview: { api: { studio_state: async () => snap, studio_library: async () => ({ok:true,items:[]}) } }, addEventListener(){}, CSS: { escape: s => s } },
  };
  sb.CSS = sb.window.CSS;
  vm.runInNewContext(code, sb);
  return sb.stLoad().then(() => ({
    makeAttn: getEl('makeAttention').style.display,
    forgeAttn: getEl('forgeAttention').style.display,
    makeHeld: getEl('makeHeld').innerHTML,
    forgeHeld: getEl('forgeHeld').innerHTML,
    homeJobs: getEl('homeJobs').innerHTML,
    forgeJobs: getEl('forgeJobs').innerHTML,
  }));
}

(async () => {
  const b = await renderSnapshot(snaps.before);
  for (const k of ['makeHeld', 'forgeHeld']) {
    if (!b[k].includes('Held Portrait One') || !b[k].includes('ID held-1')) throw new Error('before missing held-1 in ' + k);
    if (!b[k].includes('Held Scene Two') || !b[k].includes('ID held-2')) throw new Error('before missing held-2 in ' + k);
    if (!b[k].includes('Held — will not run automatically')) throw new Error('before missing durable text in ' + k);
  }
  if (b.homeJobs.includes('held-1') || b.homeJobs.includes('held-2') || b.forgeJobs.includes('held-1') || b.forgeJobs.includes('held-2')) {
    throw new Error('held leaked into active jobs before restart');
  }
  const ac = await renderSnapshot(snaps.after_cancel);
  for (const k of ['makeHeld', 'forgeHeld']) {
    if (ac[k].includes('held-1')) throw new Error('held-1 still present after cancel in ' + k);
    if (!ac[k].includes('held-2')) throw new Error('held-2 missing after cancel in ' + k);
  }
  const ar = await renderSnapshot(snaps.after_restart);
  if (ar.makeAttn !== 'block' || ar.forgeAttn !== 'block') throw new Error('Needs attention hidden after restart');
  for (const k of ['makeHeld', 'forgeHeld']) {
    if (ar[k].includes('held-1')) throw new Error('cancelled held-1 resurrected after restart in ' + k);
    if (!ar[k].includes('Held Scene Two') || !ar[k].includes('ID held-2') || !ar[k].includes('data-cancel-held="held-2"')) {
      throw new Error('held-2 not properly rendered after restart in ' + k + ': ' + ar[k]);
    }
  }
  if (ar.homeJobs.includes('held-2') || ar.forgeJobs.includes('held-2')) throw new Error('held-2 leaked into active jobs after restart');
  console.log('E2E_UI_RESTART_PASSED');
})().catch(err => { console.error(err); process.exit(1); });
""",
        encoding="utf-8",
    )
    res = subprocess.run([node, str(runner), str(js_file), str(snapshots_file)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "E2E_UI_RESTART_PASSED" in res.stdout

