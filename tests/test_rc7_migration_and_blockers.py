"""RC7 migration, heart icon preservation, and RC6 P1 release-blocker regressions."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import pytest

from avatar_v2 import desktop, render_queue
from avatar_v2.inspection_contract import (
    AcceptanceCriterion,
    CriterionAssessment,
    ExpectedOutputCharacteristics,
    GenerationVerificationRecord,
    VisualInspectionResult,
    compute_requirement_set_hash,
    present_job,
)
from avatar_v2.integrity import sha256_file
from avatar_v2.render_queue import AdmissionIndeterminate, RenderQueue
from test_render_queue_lifecycle import _item


EXPECTED_HEART_ICON_SHA256 = {
    16: "ed9f1b2ccc330ed88e8ca34026f0283be0f3a28edd76f9a6112db2b834cc112f",
    24: "d0b5c6ff6dcb9152d137a679306856e74e57f142d8215f8823ed66b019d39b9b",
    32: "25a10ce5437369e78f577dc6a57fe6bb17561a32b976ba4b32a869288a82c1d5",
    48: "e05a514103a7f24d8800bf0a82e8cedd0f9c4a38f41603c022e7102de08c5eb8",
    64: "6cdcef7ac64957bbe415e262fd4ef3852e1b204a872038318e8d5cc7b9840315",
    128: "b92c58ed5e1c52600f8d369e646e85d3516eef4e2f602a6f21774125836acee6",
    256: "51ea42f8291dd1cf90c063064509374374430abcf780c87ca348a2bee4981a7a",
    512: "fc51c0ce4162599afc1def5d033e010cabb25152677e261a9736a4977aef95b5",
}


def test_original_heart_icons_preserved_and_resolved():
    paths = desktop._resolve_app_icon_paths()
    assert len(paths) == 8
    by_size = {}
    for p in paths:
        size = int(p.stem.rsplit("_", 1)[-1])
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
        by_size[size] = digest
        with Image.open(p) as im:
            assert im.size == (size, size)
    assert by_size == EXPECTED_HEART_ICON_SHA256
    chosen = desktop._configure_desktop_icon()
    assert chosen is not None and Path(chosen).name == "avatar_v2_512.png"


def test_indeterminate_admission_does_not_auto_execute_on_restart_and_is_cancellable(tmp_path):
    finished_callbacks: list[str] = []
    qdir = tmp_path / "queue"
    queue = RenderQueue(qdir, on_job_finished=lambda it: finished_callbacks.append(it.id))
    queue.shutdown()
    item = _item(tmp_path)
    real_commit = queue._commit_admission

    def commit_then_io(token, ids):
        real_commit(token, ids)
        raise OSError("lost ack after SQLite commit")

    with patch.object(queue, "_commit_admission", side_effect=commit_then_io), \
         patch.object(queue, "_admission_members", side_effect=sqlite3.OperationalError("unreadable db")):
        with pytest.raises(AdmissionIndeterminate) as exc_info:
            queue.add(item)
    assert exc_info.value.job_ids == (item.id,)

    # clear_finished must NOT hide unresolved indeterminate jobs
    assert queue.clear_finished() == 0
    assert any(x["id"] == item.id and x["error_category"] == "admission_indeterminate" for x in queue.list())

    # Restart WITHOUT cancel must NOT blindly auto-execute the unacknowledged job
    with patch.object(RenderQueue, "_execute") as execute:
        reopened = RenderQueue(qdir, on_job_finished=lambda it: finished_callbacks.append(it.id))
        try:
            time.sleep(0.2)
            execute.assert_not_called()
            entries = [x for x in reopened.list() if x["id"] == item.id]
            assert len(entries) == 1
            assert entries[0]["status"] == "error"
            assert entries[0]["phase"] == "recovery_required"
            assert entries[0]["error_category"] == "admission_indeterminate"
            # User explicitly cancels during recovery -> commits terminal cancelled history & releases pins
            assert reopened.cancel(item.id) is True
        finally:
            reopened.shutdown()

    assert item.id in finished_callbacks
    hist = json.loads((qdir / "history" / f"{item.id}.json").read_text(encoding="utf-8"))
    assert hist["status"] == "cancelled" and hist["phase"] == "cancelled"
    assert not (qdir / "items" / f"{item.id}.json").exists()

    # Subsequent restart after cancellation also submits zero prompts
    with patch.object(RenderQueue, "_execute") as execute:
        reopened2 = RenderQueue(qdir)
        try:
            time.sleep(0.15)
            execute.assert_not_called()
        finally:
            reopened2.shutdown()


def test_indeterminate_admission_when_persisting_indeterminate_also_fails_never_auto_executes(tmp_path):
    """Exact 6-step RC7 final admission safety scenario:
    1. SQLite commit succeeds, then admission ack is lost.
    2. _admission_members() is temporarily unreadable.
    3. Persisting admission_indeterminate also fails (items_dir unwritable).
    4. Original provisional queued checkpoint is preserved on disk.
    5. Restart with SQLite readable again.
    6. Job MUST NOT execute automatically without verified dispatch authorization,
       and explicit cancellation permanently prevents future execution.
    """
    qdir = tmp_path / "queue"
    items_dir = qdir / "items"
    queue = RenderQueue(qdir)
    queue.shutdown()
    item = _item(tmp_path)
    real_commit = queue._commit_admission

    def commit_lost_ack_and_block_indeterminate_persist(token, ids):
        real_commit(token, ids)
        items_dir.chmod(0o500)
        raise OSError("lost ack after SQLite commit")

    try:
        with patch.object(queue, "_commit_admission", side_effect=commit_lost_ack_and_block_indeterminate_persist), \
             patch.object(queue, "_admission_members", side_effect=sqlite3.OperationalError("unreadable")):
            with pytest.raises(AdmissionIndeterminate) as exc_info:
                queue.add(item)
        assert exc_info.value.job_ids == (item.id,)
    finally:
        items_dir.chmod(0o700)

    # Original provisional checkpoint survived with status=queued and dispatch_authorized=False
    saved = json.loads((items_dir / f"{item.id}.json").read_text(encoding="utf-8"))
    assert saved["status"] == "queued"
    assert saved["runtime"]["dispatch_authorized"] is False
    assert queue._admission_members(item.runtime["admission_token"]) == {item.id}
    assert queue._dispatch_authorized_members(item.runtime["admission_token"]) == set()

    # Restart with SQLite readable again: MUST NOT execute automatically
    with patch.object(RenderQueue, "_execute") as execute:
        reopened = RenderQueue(qdir)
        try:
            time.sleep(0.25)
            execute.assert_not_called()
            entries = [x for x in reopened.list() if x["id"] == item.id]
            assert len(entries) == 1
            assert entries[0]["status"] == "error"
            assert entries[0]["phase"] == "recovery_required"
            assert entries[0]["error_category"] == "admission_indeterminate"
            # Explicit cancellation permanently blocks future execution
            assert reopened.cancel(item.id) is True
        finally:
            reopened.shutdown()

    hist = json.loads((qdir / "history" / f"{item.id}.json").read_text(encoding="utf-8"))
    assert hist["status"] == "cancelled" and hist["phase"] == "cancelled"
    with patch.object(RenderQueue, "_execute") as execute:
        reopened2 = RenderQueue(qdir)
        try:
            time.sleep(0.2)
            execute.assert_not_called()
        finally:
            reopened2.shutdown()


def test_direct_desktop_api_callers_handle_admission_indeterminate(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "APP_HOME", tmp_path)
    monkeypatch.setattr(desktop, "CONFIG_PATH", tmp_path / "desktop.json")
    monkeypatch.setattr(desktop, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(desktop, "HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(desktop, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(desktop, "MANAGED_ASSETS_PATH", tmp_path / "managed_assets.json")
    api = desktop.DesktopAPI()
    api.queue.shutdown()

    dummy_item = _item(tmp_path)
    with patch.object(api, "engine_status", return_value={"state": "ready", "message": "ready"}), \
         patch.object(api, "_studio_local_move", return_value=dummy_item), \
         patch.object(api.queue, "add_many", side_effect=AdmissionIndeterminate([dummy_item.id])):
        res = api.studio_go({"action": "move", "engine": "local"})
    assert res["ok"] is False and res["code"] == "admission_indeterminate" and res["recovery_required"] is True
    assert res["job_ids"] == [dummy_item.id]

    fake_build = {
        "build": {
            "settings": {},
            "estimate": {"credits": 5},
            "model": type("M", (), {"label": "gen4"})(),
            "runtime": {},
            "warnings": [],
        },
        "key": "",
        "label": "",
    }
    with patch.object(api, "_runway_builds", return_value=[fake_build]), \
         patch.object(api, "_runway_gate", return_value=None), \
         patch.object(api, "_runway_limit_error", return_value=None), \
         patch.object(api, "_budget_status", return_value={}), \
         patch.object(api, "_unresolved_summary", return_value={}), \
         patch.object(api, "_runway_queue_item", return_value=dummy_item), \
         patch.object(api.queue, "add_many", side_effect=AdmissionIndeterminate(["rw-indet"])):
        rw_res = api.queue_runway({})
    assert rw_res["ok"] is False and rw_res["code"] == "admission_indeterminate" and rw_res["recovery_required"] is True
    assert rw_res["job_ids"] == ["rw-indet"]


@pytest.mark.parametrize("prompt_id_val", [None, "", "legacy-id"])
def test_local_comfyui_without_renderer_finality_never_displays_verified(tmp_path, prompt_id_val):
    image = tmp_path / "good.png"
    Image.new("RGB", (32, 32), "teal").save(image)
    digest = sha256_file(image)
    contract = GenerationVerificationRecord(
        verification_id="local",
        detected_intent="image_generate",
        original_prompt="Two cups",
        compiled_prompt="Two cups",
        selected_model_id="flux2_4b",
        selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="image_generate", media_kind="image", width=32, height=32),
        mandatory_acceptance_criteria=[
            AcceptanceCriterion(criterion_id="count", category="object_quantities", description="Two cups")
        ],
    )
    contract.inspection_result = VisualInspectionResult(
        output_path=str(image),
        output_sha256=digest,
        requirement_set_hash=compute_requirement_set_hash(contract),
        criterion_assessments=[
            CriterionAssessment(
                criterion_id="count",
                category="object_quantities",
                status="passed",
                observed_evidence="human checked",
                assessor="human",
                inspection_method="human",
                verification_eligibility="requires_human_review",
            )
        ],
    )
    observed = contract.inspection_result.model_dump()
    doc = {
        "id": "job-1",
        "status": "done",
        "phase": "complete",
        "provider": "comfyui",
        "prompt_id": prompt_id_val,
        "outputs": [str(image)],
        "verification_record": contract.public(),
        "candidate_qa": {
            "inspection": {"ui_status_label": "Requirements verified"},
            "output_inspections": {str(image): {**observed, "is_best": True, "inspected": True}},
        },
    }
    presented = present_job(doc)
    assert presented["candidate_qa"]["inspection"]["ui_status_label"] == "Not inspected"
    assert presented["verification_record"]["inspection_result"]["ui_status_label"] == "Not inspected"

    # Positive control with matching prompt_id, renderer_finality, AND verified graph proof stays verified (F13)
    if prompt_id_val:
        with_finality_no_graph = {
            **doc,
            "renderer_finality": {
                "prompt_id": prompt_id_val,
                "endpoint": "http://127.0.0.1:8188",
                "client_id": "cid-1",
                "final_outputs": [str(image)],
                "files": {str(image): digest},
            },
        }
        assert present_job(with_finality_no_graph)["candidate_qa"]["inspection"]["ui_status_label"] == "Not inspected"
        with_finality = {
            **doc,
            "renderer_finality": {
                "prompt_id": prompt_id_val,
                "endpoint": "http://127.0.0.1:8188",
                "client_id": "cid-1",
                "final_outputs": [str(image)],
                "files": {str(image): digest},
                "echoed_graph_verified": True,
                "submitted_graph_sha256": "a" * 64,
                "echoed_graph_sha256": "a" * 64,
            },
        }
        ok_presented = present_job(with_finality)
        assert ok_presented["candidate_qa"]["inspection"]["ui_status_label"] == "Requirements verified"


def test_post_replace_fsync_with_tuple_and_legacy_unwritable_history_restart(tmp_path):
    qdir = tmp_path / "q"
    hdir = tmp_path / "h"
    hdir.mkdir()
    queue = RenderQueue(qdir, history_dir=hdir)
    queue.shutdown()

    item = _item(tmp_path)
    item.status, item.phase = "done", "complete"
    item.memory_events.append({"reason": "probe", "coords": (1, 2)})
    real_wd = render_queue.write_durable

    def fail_sync(path: Path, text: str):
        real_wd(path, text)
        if path.parent == hdir:
            raise OSError("dir fsync EIO")

    with patch.object(render_queue, "write_durable", side_effect=fail_sync):
        assert queue._finalize_terminal(item) is True
    assert item.status == "done" and item.phase == "complete"

    # Legacy no-token item when history_dir is unwritable must not crash RenderQueue.__init__
    q2dir = tmp_path / "q2"
    h2dir = tmp_path / "h2"
    h2dir.mkdir()
    q2_seed = RenderQueue(q2dir, history_dir=h2dir)
    legacy = _item(tmp_path)
    legacy.runtime.pop("admission_token", None)
    (q2dir / "items").mkdir(parents=True, exist_ok=True)
    (q2dir / "items" / f"{legacy.id}.json").write_text(json.dumps(q2_seed._item_to_dict(legacy)), encoding="utf-8")
    q2_seed.shutdown()

    h2dir.chmod(0o500)
    try:
        q2_reopened = RenderQueue(q2dir, history_dir=h2dir)
        try:
            assert any(x["id"] == legacy.id and x["phase"] == "recovery_required" for x in q2_reopened.list())
        finally:
            q2_reopened.shutdown()
    finally:
        h2dir.chmod(0o700)
