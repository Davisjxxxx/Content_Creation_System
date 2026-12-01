"""RC9 independent recheck: acceptance test for residual R-1 (F10 dispatch invariant).

Invariant (F10): if the caller is told the admission outcome is indeterminate, a restart must never
make that batch dispatchable without an explicit owner action.

R-1 on rc9 (`3fb372a`): the Step-3 `dispatch_sealed_batches` commit becomes durable, then the commit
reports an error (a lost acknowledgement: with the default rollback journal and
`PRAGMA synchronous=EXTRA`, SQLite returns SQLITE_IOERR_DIR_FSYNC after the journal is unlinked).
If descriptor exhaustion begins at that moment, the readback, both revocation attempts and both
hold-marker writes fail. The caller receives AdmissionIndeterminate, but the durable state is fully
executable, and the next start dispatches both jobs.

`test_rc9_r1_indeterminate_batch_is_never_dispatchable_after_restart` FAILS on rc9 and must pass
after the correction (a durable activation fence: restart auto-dispatch requires an activation row
written only after the caller result is fixed as accepted; see
docs/audit/AVATAR_V2_RC9_INDEPENDENT_RECHECK.md, section 3.5).
`test_rc9_r1_control_lost_ack_with_readable_seal_is_accepted_and_dispatchable` passes on rc9 and
must keep passing after the correction.

The lost acknowledgement is modelled at the SQLite boundary (real commit, then the error SQLite
reports). Descriptor exhaustion is real kernel EMFILE. The packaged-executable reproduction of the
same case, with the SQLite error produced by SQLite itself, is `r1-2fault` in the recheck evidence.
"""
from __future__ import annotations

import os
import resource
import sqlite3
from pathlib import Path
from unittest.mock import patch

import avatar_v2
from avatar_v2.models import AvatarManifest, ProviderConfig, RenderJob, ShotSpec, SubjectSpec
from avatar_v2.render_queue import RECOVERY_HOLD_CATEGORIES, AdmissionIndeterminate, QueuedRender, RenderQueue

IDS = ("r1-a", "r1-b")


def _item(job_id: str) -> QueuedRender:
    prompt = "a red vase and a brass lamp"
    job = RenderJob(
        job_id="j-r1",
        avatar=AvatarManifest(avatar_id="av1", display_name="Test", subjects=[SubjectSpec(id="primary", display_name="Test")]),
        shot=ShotSpec(shot_id="s1", user_prompt=prompt),
        selected_engine="flux2_txt2img",
        prompt=prompt,
        negative_prompt="blurry",
        asset_map={},
    )
    return QueuedRender(
        id=job_id,
        job=job,
        workflow="builtin:flux2_txt2img",
        provider_config=ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:9"),
        profile="balanced",
    )


def _admit_with_lost_seal_ack(work: Path, history: Path, *, exhaust_descriptors: bool):
    """Admit two jobs; the Step-3 seal commit is durable and then reports 'disk I/O error'."""
    q = RenderQueue(work_dir=work, history_dir=history)
    q.shutdown()
    real_connect = sqlite3.connect
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    hog: list[int] = []
    state = {"lost_ack": False, "exhausted": False}

    class LostSealAck(sqlite3.Connection):
        def execute(self, sql, *args):
            if "INTO dispatch_sealed_batches" in sql:
                self._r1_seal = True
            return super().execute(sql, *args)

        def commit(self):
            super().commit()  # the seal is durable from here on
            if getattr(self, "_r1_seal", False) and not state["lost_ack"]:
                state["lost_ack"] = True
                if exhaust_descriptors:  # real kernel EMFILE for every later open
                    fd = os.open(os.devnull, os.O_RDONLY)
                    os.close(fd)
                    resource.setrlimit(resource.RLIMIT_NOFILE, (fd, hard))
                    state["exhausted"] = True
                raise sqlite3.OperationalError("disk I/O error")  # SQLITE_IOERR_DIR_FSYNC after journal unlink

        def close(self):
            super().close()
            if state["exhausted"]:  # a competing thread takes any descriptor this close releases
                while True:
                    try:
                        hog.append(os.open(os.devnull, os.O_RDONLY))
                    except OSError:
                        break

    def connect(*args, **kwargs):
        kwargs.setdefault("factory", LostSealAck)
        return real_connect(*args, **kwargs)

    try:
        with patch.object(sqlite3, "connect", side_effect=connect):
            outcome = ("accepted", q.add_many([_item(i) for i in IDS]))
    except AdmissionIndeterminate as exc:
        outcome = ("indeterminate", sorted(exc.job_ids))
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
        for fd in hog:
            os.close(fd)
    assert state["lost_ack"], "fault did not fire: the Step-3 seal commit was not reached"
    with real_connect(work / "admissions.sqlite3") as db:
        sealed = db.execute("SELECT member_count FROM dispatch_sealed_batches").fetchall()
    assert sealed == [(2,)], "precondition: the seal must really be durable (a committed transaction, ack lost)"
    return outcome


def _restore_decision(work: Path, history: Path) -> dict[str, dict]:
    """Start the queue on healthy storage without its worker: list() shows exactly what restore decided."""
    with patch.object(RenderQueue, "_worker", lambda self: None):
        restarted = RenderQueue(work_dir=work, history_dir=history)
    try:
        return {entry["id"]: entry for entry in restarted.list()}
    finally:
        restarted.shutdown()


def test_source_under_test_is_this_tree():
    assert Path(avatar_v2.__file__).resolve().parent == Path(__file__).resolve().parents[1] / "avatar_v2"


def test_rc9_r1_indeterminate_batch_is_never_dispatchable_after_restart(tmp_path):
    work, history = tmp_path / "queue", tmp_path / "history"
    outcome = _admit_with_lost_seal_ack(work, history, exhaust_descriptors=True)
    assert outcome == ("indeterminate", list(IDS)), outcome

    for _launch in range(2):
        by_id = _restore_decision(work, history)
        restored = {job_id: (by_id[job_id]["status"], by_id[job_id]["phase"], by_id[job_id].get("error_category"))
                    for job_id in IDS}
        dispatchable = [job_id for job_id, (status, _phase, _cat) in restored.items() if status in {"queued", "running"}]
        assert not dispatchable, (
            f"R-1: the caller was told {outcome[0]}, yet restart restored {dispatchable} as dispatchable: {restored}"
        )
        for job_id, (status, phase, category) in restored.items():
            assert (status, phase) == ("error", "recovery_required"), restored
            assert category in RECOVERY_HOLD_CATEGORIES, restored

    with patch.object(RenderQueue, "_worker", lambda self: None):
        owner = RenderQueue(work_dir=work, history_dir=history)
    try:
        assert {job_id: owner.cancel(job_id) for job_id in IDS} == {job_id: True for job_id in IDS}
    finally:
        owner.shutdown()


def test_rc9_r1_control_lost_ack_with_readable_seal_is_accepted_and_dispatchable(tmp_path):
    work, history = tmp_path / "queue", tmp_path / "history"
    outcome = _admit_with_lost_seal_ack(work, history, exhaust_descriptors=False)
    assert outcome == ("accepted", list(IDS)), outcome
    by_id = _restore_decision(work, history)
    assert {job_id: by_id[job_id]["status"] for job_id in IDS} == {job_id: "queued" for job_id in IDS}
