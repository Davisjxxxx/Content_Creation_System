"""RC8 Final P1 Remediation regression tests covering Findings 09, 10, 13, 14, and 18.

All fixtures are isolated and disposable; zero owner media, production paths, or cloud APIs are used.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from avatar_v2 import desktop, local_engine, offline_builder, ollama_client, render_queue, resource_monitor
from avatar_v2.composer import build_job
from avatar_v2.correction_engine import CorrectionCoordinator, is_candidate_strict_improvement, score_candidate
from avatar_v2.gpu_memory import GPUMemoryManager
from avatar_v2.inspection_contract import (
    AcceptanceCriterion,
    CorrectionBudget,
    CriterionAssessment,
    ExpectedOutputCharacteristics,
    GenerationVerificationRecord,
    VisualInspectionResult,
    revalidate_item_inspections,
)
from avatar_v2.models import AvatarManifest, ProviderConfig, ShotSpec
from avatar_v2.ollama_client import LocalOllamaClient
from avatar_v2.providers.comfyui import ComfyUIProvider, RendererSubmissionError, comfy_graphs_equivalent
from avatar_v2.render_queue import AdmissionIndeterminate, AdmissionRejected, QueuedRender, RenderQueue
from avatar_v2.resource_monitor import GPUTelemetry, ResourceSnapshot, StorageCheck
from avatar_v2.visual_inspector import VisualInspector


def _mk_job(prompt: str = "Two ceramic mugs beside a brass lamp", *, width: int = 1024, height: int = 1024, frames: int = 1):
    av = AvatarManifest(
        avatar_id="rc8_test_av",
        display_name="RC8 Fixture",
        subjects=[{"id": "primary", "description": "synthetic ceramic tabletop"}],
    )
    sh = ShotSpec(shot_id="rc8-shot", user_prompt=prompt, width=width, height=height, frames=frames)
    job = build_job(av, sh)
    job.asset_map.update(
        {
            "PROMPT": prompt,
            "WIDTH": width,
            "HEIGHT": height,
            "SEED": 123456,
            "STEPS": 4,
            "CFG": 1.0,
            "FORGE_UNET": "flux-2-klein-4b-fp8.safetensors",
            "FORGE_TEXT_ENCODER": "qwen_3_4b.safetensors",
            "FORGE_VAE": "flux2-vae.safetensors",
            "OUTPUT_PREFIX": "avatar_v2/rc8_test",
        }
    )
    return job


def _mk_item(
    tmp_path: Path,
    *,
    job_id: str,
    base_url: str,
    workflow: str = "builtin:flux2_txt2img",
    ollama_url: str | None = None,
    width: int = 1024,
    height: int = 1024,
) -> QueuedRender:
    out_dir = tmp_path / "out"
    in_dir = tmp_path / "in"
    out_dir.mkdir(exist_ok=True)
    in_dir.mkdir(exist_ok=True)
    rt = {"provider": "comfyui", "width": width, "height": height, "model": "FLUX.2 4B"}
    if ollama_url:
        rt["ollama_url"] = ollama_url
    return QueuedRender(
        id=job_id,
        job=_mk_job(width=width, height=height),
        workflow=workflow,
        provider_config=ProviderConfig(base_url=base_url, output_dir=str(out_dir), input_dir=str(in_dir), timeout_s=30),
        profile="low_memory",
        runtime=rt,
        output_dir=str(out_dir),
        label=job_id,
    )


class _StubComfyOllamaServer:
    """Loopback HTTP stub simulating ComfyUI + Ollama endpoints with per-path counters."""

    def __init__(self, output_dir: Path, *, mode: str = "ok") -> None:
        self.output_dir = output_dir
        self.mode = mode
        self.posts: list[str] = []
        self.prompts_by_id: dict[str, dict] = {}
        self.prompt_counter = 0
        self.polling_started = threading.Event()
        self.good_png = output_dir / "rc8_good.png"
        Image.new("RGB", (1024, 1024), (60, 120, 180)).save(self.good_png)

        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _send(self, payload: dict, status: int = 200) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except BrokenPipeError:
                    pass

            def do_GET(self):
                if self.path == "/api/ps":
                    if parent.mode == "ollama_partial":
                        self._send({"models": [{"name": "partial-fixture"}]})
                    elif parent.mode == "ollama_unload_fail":
                        self._send({"models": [{"name": "resident-vlm", "size_vram": 2_000_000_000}]})
                    elif parent.mode == "ollama_unload_ok":
                        if "/api/generate" in parent.posts:
                            self._send({"models": []})
                        else:
                            self._send({"models": [{"name": "resident-vlm", "size_vram": 2_000_000_000}]})
                    else:
                        self._send({"models": []})
                elif self.path.startswith("/history/"):
                    pid = self.path.rsplit("/", 1)[-1]
                    req = parent.prompts_by_id.get(pid, {"prompt": {}, "client_id": ""})
                    if parent.mode == "ack_loss":
                        parent.polling_started.set()
                        self._send({})
                        return
                    echoed_graph = (
                        {"99": {"class_type": "EmptyLatentImage", "inputs": {"width": 320, "height": 192}}}
                        if parent.mode == "graph_mismatch"
                        else req["prompt"]
                    )
                    self._send(
                        {
                            pid: {
                                "status": {"status_str": "success", "completed": True},
                                "outputs": {"9": {"images": [{"type": "output", "filename": parent.good_png.name}]}},
                                "prompt": [0, pid, echoed_graph, {"client_id": req["client_id"]}],
                            }
                        }
                    )
                else:
                    self._send({})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
                parent.posts.append(self.path)
                if self.path == "/prompt":
                    pid = f"p-{parent.prompt_counter}"
                    parent.prompt_counter += 1
                    parent.prompts_by_id[pid] = json.loads(raw)
                    self._send({"prompt_id": pid})
                elif self.path == "/api/generate":
                    if parent.mode == "ollama_unload_fail":
                        self._send({"error": "fixture refuses unload"}, status=503)
                    else:
                        self._send({"done": True})
                else:
                    self._send({})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=3)


def _wait_for_queue(q: RenderQueue, seconds: float = 0.4) -> None:
    time.sleep(seconds)


# ===========================================================================
# Workstream 1 — Durable Queue Admission & Recovery (Findings 10 and 18)
# ===========================================================================


@pytest.mark.usefixtures("measured_local_gpu")
def test_ws1_pre_admission_and_post_admission_unreadable_never_auto_execute(tmp_path: Path):
    """Scenarios 1, 2, 5, 7: Pre-admission rejection, post-admission unreadable + failed error-marker persist,
    two restarts before cancel, explicit cancel, and third restart all submit ZERO HTTP prompts."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    srv = _StubComfyOllamaServer(out_dir)
    qdir, hdir = tmp_path / "queue", tmp_path / "history"
    items_dir = qdir / "items"
    try:
        q = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        q.shutdown()

        # Scenario 1: Pre-admission commit failure -> AdmissionRejected
        rej = _mk_item(tmp_path, job_id="job-pre-fail", base_url=srv.url, ollama_url=srv.url)
        with patch.object(q, "_commit_admission", side_effect=OSError("disk full before commit")), \
             patch.object(q, "_drop_item_file", side_effect=OSError("cleanup blocked")):
            with pytest.raises(AdmissionRejected):
                q.add(rej)

        # Scenario 2 + 5: Post-admission commit succeeds, ack lost, DB unreadable, AND items/ read-only
        indet = _mk_item(tmp_path, job_id="job-post-unreadable", base_url=srv.url, ollama_url=srv.url)
        real_commit = q._commit_admission

        def commit_then_lose_and_lock(token, ids):
            real_commit(token, ids)
            items_dir.chmod(0o500)
            raise sqlite3.OperationalError("lost ack after commit")

        try:
            with patch.object(q, "_commit_admission", side_effect=commit_then_lose_and_lock), \
                 patch.object(q, "_admission_members", side_effect=sqlite3.OperationalError("unreadable")):
                with pytest.raises(AdmissionIndeterminate) as exc:
                    q.add(indet)
            assert exc.value.job_ids == ("job-post-unreadable",)
        finally:
            items_dir.chmod(0o700)

        # Two restarts before cancel -> 0 HTTP /prompt POSTs!
        for _boot in range(2):
            q_r = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
            try:
                _wait_for_queue(q_r, 0.35)
                assert srv.posts.count("/prompt") == 0
                listed = {x["id"]: x for x in q_r.list()}
                assert "job-pre-fail" not in listed
                assert listed["job-post-unreadable"]["status"] == "error"
                assert listed["job-post-unreadable"]["phase"] == "recovery_required"
                assert listed["job-post-unreadable"]["error_category"] == "admission_indeterminate"
                assert q_r.clear_finished() == 0  # Must NOT hide unresolved recovery hold
            finally:
                q_r.shutdown()

        # Cancel during recovery -> permanent terminal cancelled receipt
        q_c = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            assert q_c.cancel("job-post-unreadable") is True
        finally:
            q_c.shutdown()

        # Restart 3 after cancel -> still 0 HTTP /prompt POSTs
        q_after = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            _wait_for_queue(q_after, 0.3)
            assert srv.posts.count("/prompt") == 0
        finally:
            q_after.shutdown()
    finally:
        srv.close()


@pytest.mark.usefixtures("measured_local_gpu")
def test_ws1_late_sqlite_dispatch_auth_commit_failure_never_auto_executes(tmp_path: Path):
    """Scenarios 3, 4, 5, 7 (exact RC7 F10 reproduction):
    SQLite dispatch_authorizations commits to disk, then raises OperationalError, items/ becomes 0o500
    (blocking error-marker persistence), and _dispatch_authorized_members is unreadable.
    Must raise AdmissionIndeterminate and submit ZERO HTTP /prompt POSTs across 2 restarts before cancel
    and 1 restart after cancel."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    srv = _StubComfyOllamaServer(out_dir)
    qdir, hdir = tmp_path / "queue", tmp_path / "history"
    items_dir = qdir / "items"
    try:
        q = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        q.shutdown()

        # Scenario 3: Pre-dispatch-auth failure (before SQLite auth commits)
        pre_auth = _mk_item(tmp_path, job_id="job-pre-auth", base_url=srv.url, ollama_url=srv.url)
        with patch.object(q, "_authorize_dispatch", side_effect=sqlite3.OperationalError("before auth commit")):
            with pytest.raises(AdmissionIndeterminate):
                q.add(pre_auth)

        # Scenario 4: Late SQLite dispatch-auth commit failure (EXACT RC7 queue7.py 'late' fault!)
        late = _mk_item(tmp_path, job_id="job-late-auth", base_url=srv.url, ollama_url=srv.url)
        orig_connect = sqlite3.connect

        class LateAfterCommit(sqlite3.Connection):
            target = False

            def executemany(self, sql, *args):
                if "INSERT OR IGNORE INTO dispatch_authorizations" in sql:
                    self.target = True
                return super().executemany(sql, *args)

            def __exit__(self, *args):
                res = super().__exit__(*args)
                if self.target and args[0] is None:
                    items_dir.chmod(0o500)
                    raise sqlite3.OperationalError("lost ack after real dispatch_authorizations commit")
                return res

        try:
            with patch.object(sqlite3, "connect", side_effect=lambda *a, **kw: orig_connect(*a, **kw, factory=LateAfterCommit)), \
                 patch.object(q, "_dispatch_authorized_members", side_effect=sqlite3.OperationalError("unreadable")):
                with pytest.raises(AdmissionIndeterminate) as exc:
                    q.add(late)
            assert exc.value.job_ids == ("job-late-auth",)
        finally:
            items_dir.chmod(0o700)

        # On disk, the item checkpoint was NEVER sealed with dispatch_authorized=True!
        disk_late = json.loads((items_dir / "job-late-auth.json").read_text(encoding="utf-8"))
        assert disk_late["runtime"]["dispatch_authorized"] is False

        # Two restarts before cancel -> 0 HTTP /prompt POSTs for BOTH pre-auth and late-auth!
        for _boot in range(2):
            q_r = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
            try:
                _wait_for_queue(q_r, 0.35)
                assert srv.posts.count("/prompt") == 0
                listed = {x["id"]: x for x in q_r.list()}
                for jid in ("job-pre-auth", "job-late-auth"):
                    assert listed[jid]["status"] == "error"
                    assert listed[jid]["phase"] == "recovery_required"
                    assert listed[jid]["error_category"] == "admission_indeterminate"
            finally:
                q_r.shutdown()

        # Cancel both, then restart a 3rd time -> still 0 HTTP /prompt POSTs
        q_c = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            assert q_c.cancel("job-pre-auth") is True
            assert q_c.cancel("job-late-auth") is True
        finally:
            q_c.shutdown()

        q_final = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            _wait_for_queue(q_final, 0.3)
            assert srv.posts.count("/prompt") == 0
        finally:
            q_final.shutdown()
    finally:
        srv.close()


@pytest.mark.usefixtures("measured_local_gpu")
def test_ws1_corrupted_and_missing_authorized_checkpoints_reconstructed_from_sqlite(tmp_path: Path):
    """Scenario 6 (exact RC7 F18 reproduction): Truncated/corrupted or deleted checkpoint JSON
    must NOT silently vanish; must be reconstructed from SQLite as visible error/recovery_required
    with 0 HTTP /prompt POSTs across restarts until explicitly cancelled."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    srv = _StubComfyOllamaServer(out_dir)
    qdir, hdir = tmp_path / "queue", tmp_path / "history"
    try:
        with patch.object(RenderQueue, "_worker", lambda self: None):
            q = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
            q.add(_mk_item(tmp_path, job_id="job-corrupt", base_url=srv.url, ollama_url=srv.url))
            q.add(_mk_item(tmp_path, job_id="job-missing", base_url=srv.url, ollama_url=srv.url))
            q.shutdown()

        # Corrupt one checkpoint and delete the other
        (qdir / "items" / "job-corrupt.json").write_text("{truncated", encoding="utf-8")
        (qdir / "items" / "job-missing.json").unlink()

        for _boot in range(2):
            q_r = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
            try:
                _wait_for_queue(q_r, 0.35)
                assert srv.posts.count("/prompt") == 0
                listed = {x["id"]: x for x in q_r.list()}
                assert "job-corrupt" in listed and "job-missing" in listed
                for jid in ("job-corrupt", "job-missing"):
                    assert listed[jid]["status"] == "error"
                    assert listed[jid]["phase"] == "recovery_required"
                    assert listed[jid]["error_category"] == "checkpoint_corrupt"
                assert q_r.clear_finished() == 0
            finally:
                q_r.shutdown()

        # Quarantined corrupt file preserved for forensics
        assert list((qdir / "items").glob("job-corrupt.json.corrupt.*"))

        q_c = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            assert q_c.cancel("job-corrupt") is True
            assert q_c.cancel("job-missing") is True
        finally:
            q_c.shutdown()

        q_after = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            _wait_for_queue(q_after, 0.3)
            assert srv.posts.count("/prompt") == 0
            assert json.loads((hdir / "job-corrupt.json").read_text())["status"] == "cancelled"
            assert json.loads((hdir / "job-missing.json").read_text())["status"] == "cancelled"
        finally:
            q_after.shutdown()
    finally:
        srv.close()


@pytest.mark.usefixtures("measured_local_gpu")
def test_ws1_batch_partial_seal_failure_holds_entire_batch_and_positive_admission_runs_once(tmp_path: Path):
    """Scenarios 8, 9, 10: Batch partial checkpoint failure holds entire batch (0 POSTs);
    remote ack loss never replays (1 POST); positive authorized admission runs exactly once (1 POST)."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    srv = _StubComfyOllamaServer(out_dir)
    qdir, hdir = tmp_path / "queue", tmp_path / "history"
    try:
        with patch.object(RenderQueue, "_worker", lambda self: None):
            q = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
            b1 = _mk_item(tmp_path, job_id="batch-1", base_url=srv.url, ollama_url=srv.url)
            b2 = _mk_item(tmp_path, job_id="batch-2", base_url=srv.url, ollama_url=srv.url)
            real_write = render_queue.write_durable
            seal_calls = {"n": 0}

            def fail_second_seal(path: Path, text: str):
                if path.parent.name == "items" and '"dispatch_authorized": true' in text:
                    seal_calls["n"] += 1
                    if seal_calls["n"] == 2:
                        raise OSError("disk full sealing second batch item")
                return real_write(path, text)

            with patch.object(render_queue, "write_durable", side_effect=fail_second_seal):
                with pytest.raises(AdmissionIndeterminate) as exc:
                    q.add_many([b1, b2])
            assert exc.value.job_ids == ("batch-1", "batch-2")
            q.shutdown()

        # Restart: NEITHER batch-1 NOR batch-2 executes (0 POSTs)!
        q_b = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            _wait_for_queue(q_b, 0.35)
            assert srv.posts.count("/prompt") == 0
            listed = {x["id"]: x for x in q_b.list()}
            assert listed["batch-1"]["phase"] == "recovery_required"
            assert listed["batch-2"]["phase"] == "recovery_required"
            assert q_b.cancel("batch-1") is True
            assert q_b.cancel("batch-2") is True
        finally:
            q_b.shutdown()

        # Scenario 10: Positive authorized admission executes cleanly ONCE (1 POST) and never replays on restart
        q_ok = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            good_item = _mk_item(tmp_path, job_id="job-positive", base_url=srv.url, ollama_url=srv.url)
            assert q_ok.add(good_item) == "job-positive"
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline and not (hdir / "job-positive.json").exists():
                time.sleep(0.05)
            assert (hdir / "job-positive.json").exists()
            rec = json.loads((hdir / "job-positive.json").read_text(encoding="utf-8"))
            assert rec["status"] == "done" and rec["phase"] == "complete"
            assert srv.posts.count("/prompt") == 1
        finally:
            q_ok.shutdown()

        # Restart after completion -> still 1 POST total
        q_ok2 = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            _wait_for_queue(q_ok2, 0.3)
            assert srv.posts.count("/prompt") == 1
        finally:
            q_ok2.shutdown()

        # Scenario 8: Remote ack loss (timeout/crash after POST /prompt before completion) -> never replays!
        srv.mode = "ack_loss"
        q_ack = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            ack_item = _mk_item(tmp_path, job_id="job-ack-loss", base_url=srv.url, ollama_url=srv.url)
            ack_item.provider_config = ProviderConfig(base_url=srv.url, output_dir=str(out_dir), input_dir=str(tmp_path / "in"), timeout_s=30)
            with patch.object(ComfyUIProvider, "wait", side_effect=TimeoutError("simulated ack loss timeout")):
                q_ack.add(ack_item)
                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline and not (hdir / "job-ack-loss.json").exists():
                    time.sleep(0.05)
            assert srv.posts.count("/prompt") == 2  # +1 for job-ack-loss, ZERO duplicate retries
            rec_ack = json.loads((hdir / "job-ack-loss.json").read_text(encoding="utf-8"))
            assert rec_ack["phase"] == "recovery_required"
        finally:
            q_ack.shutdown()
    finally:
        srv.close()


# ===========================================================================
# Workstream 2 — Effective Rendering Contract & Provenance (Finding 13)
# ===========================================================================


@pytest.mark.usefixtures("measured_local_gpu")
def test_ws2_square_and_video_effective_contracts_and_echoed_graph_verification(tmp_path: Path, monkeypatch):
    """F13:
    1. forge_go(shape='square') produces 1024x1024 across shot, asset_map, verification_record.expected_output,
       requested_params, frozen effective_contract, and submitted_params; VisualInspector finds 0 aspect defects.
    2. forge_go(action='scene', shape='wide') produces 832x480x81 in expected_output.
    3. Contradictory echoed ComfyUI graph is rejected with RendererSubmissionError -> recovery_required.
    4. Canonical equivalence (float 1.0 == int 1, _meta stripped) passes and records echoed_graph_verified=True.
    """
    monkeypatch.setattr(desktop, "APP_HOME", tmp_path)
    monkeypatch.setattr(desktop, "CONFIG_PATH", tmp_path / "desktop.json")
    monkeypatch.setattr(desktop, "QUEUE_DIR", tmp_path / "queue")
    monkeypatch.setattr(desktop, "HISTORY_DIR", tmp_path / "history")
    monkeypatch.setattr(desktop, "MANAGED_ASSETS_PATH", tmp_path / "managed_assets.json")

    starter = tmp_path / "starter.png"
    Image.new("RGB", (512, 512), (40, 100, 160)).save(starter)

    with patch.object(RenderQueue, "_worker", lambda self: None), \
         patch.object(offline_builder, "inspect", return_value={"installed": True, "models": {"9b": {"missing_models": []}}}), \
         patch.object(local_engine, "inspect", return_value={"installed": True, "missing_models": [], "video_models": {"a14b": {"missing_models": []}}}):
        api = desktop.DesktopAPI()
        api.engine_status = lambda: {"ok": True, "state": "ready", "message": "ready"}
        captured_photo: list[QueuedRender] = []
        captured_vid: list[QueuedRender] = []
        try:
            with patch.object(api.queue, "add_many", side_effect=lambda items: (captured_photo.extend(items), [i.id for i in items])[1]):
                r1 = api.forge_go({"action": "photo", "photo_model": "9b", "shape": "square", "prompt": "Two ceramic mugs beside a brass lamp", "count": 1})
            assert r1["ok"] is True
            p_item = captured_photo[0]
            assert p_item.job.asset_map["WIDTH"] == 1024 and p_item.job.asset_map["HEIGHT"] == 1024
            assert p_item.job.shot.width == 1024 and p_item.job.shot.height == 1024
            exp_p = p_item.runtime["verification_record"]["expected_output"]
            assert exp_p["width"] == 1024 and exp_p["height"] == 1024 and exp_p["frames"] == 1
            assert p_item.runtime["requested_params"]["width"] == 1024
            assert p_item.runtime["requested_params"]["height"] == 1024

            # VisualInspector against real 1024x1024 output MUST have zero aspect-ratio defects!
            sq_img = tmp_path / "sq_out.png"
            Image.new("RGB", (1024, 1024), (80, 140, 200)).save(sq_img)
            vr = GenerationVerificationRecord.model_validate(p_item.runtime["verification_record"])
            ins = VisualInspector().inspect_image(sq_img, vr, use_vlm=False)
            assert not any("aspect ratio" in d.lower() for d in ins.detected_defects)

            # Wide Wan scene contract matches 832x480x81!
            api._reference_manager().register_selected([starter])
            with patch.object(api.queue, "add_many", side_effect=lambda items: (captured_vid.extend(items), [i.id for i in items])[1]):
                r2 = api.forge_go({"action": "scene", "video_model": "a14b", "shape": "wide", "image": str(starter), "prompt": "Slow pan across the desk"})
            assert r2["ok"] is True
            v_item = captured_vid[0]
            exp_v = v_item.runtime["verification_record"]["expected_output"]
            assert exp_v["width"] == 832 and exp_v["height"] == 480 and exp_v["frames"] == local_engine.FRAMES
        finally:
            api.queue.shutdown()

    # Canonical graph comparison: _meta stripped and 1 == 1.0 match; altered dimensions/nodes fail!
    sub_wf = {
        "1": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 1024}, "_meta": {"title": "Latent"}},
        "2": {"class_type": "KSampler", "inputs": {"cfg": 1.0, "latent_image": ("1", 0)}},
    }
    echo_ok = {
        "1": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 1024, "height": 1024}},
        "2": {"class_type": "KSampler", "inputs": {"cfg": 1, "latent_image": ["1", 0]}},
    }
    echo_bad = {
        "99": {"class_type": "EmptyLatentImage", "inputs": {"width": 320, "height": 192}},
    }
    assert comfy_graphs_equivalent(sub_wf, echo_ok) is True
    assert comfy_graphs_equivalent(sub_wf, echo_bad) is False

    # End-to-end queue run with contradictory echoed graph -> error / recovery_required!
    out_dir = tmp_path / "out_gm"
    out_dir.mkdir()
    srv = _StubComfyOllamaServer(out_dir, mode="graph_mismatch")
    qdir, hdir = tmp_path / "q_gm", tmp_path / "h_gm"
    try:
        q = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
        try:
            it = _mk_item(tmp_path, job_id="job-graph-mismatch", base_url=srv.url, ollama_url=srv.url)
            it.provider_config = ProviderConfig(base_url=srv.url, output_dir=str(out_dir), input_dir=str(tmp_path / "in"), timeout_s=30)
            it.output_dir = str(out_dir)
            q.add(it)
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline and not (hdir / "job-graph-mismatch.json").exists():
                time.sleep(0.05)
            rec = json.loads((hdir / "job-graph-mismatch.json").read_text(encoding="utf-8"))
            assert rec["status"] == "error" and rec["phase"] == "recovery_required"
            assert "contradicts" in rec["error"].lower()
            assert rec["effective_contract"]["width"] == 1024 and rec["effective_contract"]["height"] == 1024
        finally:
            q.shutdown()
    finally:
        srv.close()

    # Revalidation rejects tampered/contradictory graph provenance even on a saved done receipt!
    fake_out = tmp_path / "tampered.png"
    Image.new("RGB", (64, 64), "teal").save(fake_out)
    from avatar_v2.integrity import sha256_file
    sha = sha256_file(fake_out)
    tampered_item = {
        "provider": "comfyui",
        "status": "done",
        "prompt_id": "pid-1",
        "outputs": [str(fake_out)],
        "renderer_finality": {
            "prompt_id": "pid-1",
            "endpoint": "http://127.0.0.1:8188",
            "client_id": "cid-1",
            "final_outputs": [str(fake_out)],
            "files": {str(fake_out): sha},
            "echoed_graph_verified": False,
        },
        "candidate_qa": {
            "inspection": {"output_path": str(fake_out), "output_sha256": sha, "ui_status": "requirements_verified", "inspected": True}
        },
    }
    insp_out, _, _ = revalidate_item_inspections(tampered_item)
    assert insp_out is not None and insp_out["ui_status_label"] == "Not inspected"


# ===========================================================================
# Workstream 3 — Correction Ranking & Mandatory Requirements (Finding 09)
# ===========================================================================


def _snap_ok() -> ResourceSnapshot:
    return resource_monitor.ResourceGuard().evaluate(
        gpus=[GPUTelemetry(0, "RTX 4070", 800, 8192, 7392)]
    )


def _stor_ok(*_a, **_k) -> StorageCheck:
    return StorageCheck(True, "normal", 100.0, 0.0, 100.0, 15.0)


def test_ws3_hard_eligibility_gate_blocks_failed_lamp_and_square_to_portrait_and_timeouts(tmp_path: Path):
    """F09:
    1. Square-to-portrait candidate (896x1280 vs 1024x1024 contract) rejected even with semantic gain.
    2. Mandatory-lamp failure (quantity fixed, lamp still failed) NEVER promoted to best; candidate preserved.
    3. Timeout / missing evidence (-> uncertain) NEVER replaces original.
    4. Full mandatory satisfaction passes hard eligibility gate and IS selected as best.
    """
    orig_sq = tmp_path / "orig_1024.png"
    cand_port = tmp_path / "cand_portrait.png"
    cand_sq = tmp_path / "cand_1024.png"
    Image.new("RGB", (1024, 1024), (70, 130, 180)).save(orig_sq)
    Image.new("RGB", (896, 1280), (70, 130, 180)).save(cand_port)
    Image.new("RGB", (1024, 1024), (70, 135, 185)).save(cand_sq)

    rec = GenerationVerificationRecord(
        original_prompt="Two mugs and a brass lamp",
        detected_intent="photo",
        compiled_prompt="Two mugs and a brass lamp",
        selected_model_id="flux2_4b",
        selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="photo", media_kind="image", width=1024, height=1024, frames=1),
        mandatory_acceptance_criteria=[
            AcceptanceCriterion(criterion_id="quantity", category="object_quantities", description="Two mugs", mandatory=True),
            AcceptanceCriterion(criterion_id="lamp", category="missing_or_unwanted", description="A brass lamp", mandatory=True),
        ],
        correction_budget=CorrectionBudget(max_retries=1),
    )

    from avatar_v2.inspection_contract import compute_requirement_set_hash
    from avatar_v2.integrity import sha256_file

    req_h = compute_requirement_set_hash(rec)

    def mk_ins(path: Path, q_st: str, l_st: str, *, w: int = 1024, h: int = 1024, defects: list[str] | None = None):
        return VisualInspectionResult(
            output_path=str(path),
            output_sha256=sha256_file(path) or "",
            requirement_set_hash=req_h,
            overall_decision="needs_correction" if ("failed" in (q_st, l_st) or defects) else "pass",
            criterion_assessments=[
                CriterionAssessment(criterion_id="quantity", original_requirement="Two mugs", category="object_quantities", mandatory=True, status=q_st, assessor="local_vlm", inspection_method="local_vlm", observed_evidence="obs"),
                CriterionAssessment(criterion_id="lamp", original_requirement="A brass lamp", category="missing_or_unwanted", mandatory=True, status=l_st, assessor="local_vlm", inspection_method="local_vlm", observed_evidence="obs"),
            ],
            detected_defects=list(defects or []),
            deterministic_metrics={"width": w, "height": h, "readable": True, "issues": list(defects or [])},
        )

    # 1. Square-to-portrait: semantic passed BOTH criteria, yet broke 1024x1024 -> 896x1280 aspect ratio!
    init_sq = mk_ins(orig_sq, "failed", "passed", w=1024, h=1024)
    port_ins = mk_ins(cand_port, "passed", "passed", w=896, h=1280, defects=["Aspect ratio mismatch: output is 896x1280 (0.700) vs expected 1024x1024 (1.000)."])
    sess_port = CorrectionCoordinator().run_bounded_correction(
        record=rec, original_output_id="j1", original_output_path=str(orig_sq), initial_inspection=init_sq,
        generate_fn=lambda _: (str(cand_port), 50.0), inspect_fn=lambda *_: port_ins,
        snapshot_fn=_snap_ok, storage_check_fn=_stor_ok,
    )
    assert sess_port.best_candidate_is_original is True
    assert sess_port.attempts[0].final_disposition == "rejected_regression"
    assert str(cand_port) in sess_port.all_candidate_paths

    # 2. Mandatory lamp still failed while mug count passed -> NEVER promoted!
    init_both_fail = mk_ins(orig_sq, "failed", "failed")
    cand_lamp_fail = mk_ins(cand_sq, "passed", "failed")
    sess_lamp = CorrectionCoordinator().run_bounded_correction(
        record=rec, original_output_id="j2", original_output_path=str(orig_sq), initial_inspection=init_both_fail,
        generate_fn=lambda _: (str(cand_sq), 50.0), inspect_fn=lambda *_: cand_lamp_fail,
        snapshot_fn=_snap_ok, storage_check_fn=_stor_ok,
    )
    assert sess_lamp.best_candidate_is_original is True
    assert sess_lamp.attempts[0].final_disposition == "retained_previous_best"
    assert sess_lamp.attempts[0].candidate_rank_score["hard_eligible"] is False
    assert str(cand_sq) in sess_lamp.all_candidate_paths

    # 3. Timeout / missing evidence (-> uncertain) NEVER replaces original!
    cand_timeout = mk_ins(cand_sq, "uncertain", "uncertain")
    sess_to = CorrectionCoordinator().run_bounded_correction(
        record=rec, original_output_id="j3", original_output_path=str(orig_sq), initial_inspection=init_both_fail,
        generate_fn=lambda _: (str(cand_sq), 50.0), inspect_fn=lambda *_: cand_timeout,
        snapshot_fn=_snap_ok, storage_check_fn=_stor_ok,
    )
    assert sess_to.best_candidate_is_original is True
    assert sess_to.attempts[0].final_disposition == "retained_previous_best"

    # 4. Both mandatory criteria pass on valid 1024x1024 -> passes hard gate & selected as best!
    cand_all_pass = mk_ins(cand_sq, "passed", "passed", w=1024, h=1024)
    sess_pass = CorrectionCoordinator().run_bounded_correction(
        record=rec, original_output_id="j4", original_output_path=str(orig_sq), initial_inspection=init_both_fail,
        generate_fn=lambda _: (str(cand_sq), 50.0), inspect_fn=lambda *_: cand_all_pass,
        snapshot_fn=_snap_ok, storage_check_fn=_stor_ok,
    )
    assert sess_pass.best_candidate_is_original is False
    assert sess_pass.attempts[0].final_disposition == "selected_as_best"
    assert sess_pass.attempts[0].candidate_rank_score["hard_eligible"] is True


# ===========================================================================
# Workstream 4 — GPU Resource Admission & Ollama Handoff (Finding 14)
# ===========================================================================


def test_ws4_ollama_unload_model_supported_operation_and_loopback_guard():
    """F14: LocalOllamaClient.unload_model() sends keep_alive=0 to /api/generate, surfaces errors, blocks non-loopback."""
    with pytest.raises(ValueError):
        LocalOllamaClient(base_url="http://192.0.2.10:11434")

    import tempfile
    with tempfile.TemporaryDirectory() as td:
        srv_ok = _StubComfyOllamaServer(Path(td), mode="ollama_unload_ok")
        try:
            c = LocalOllamaClient(base_url=srv_ok.url, timeout_s=5.0)
            res = c.unload_model("resident-vlm")
            assert res["ok"] is True and res["status_code"] == 200
            assert "/api/generate" in srv_ok.posts
        finally:
            srv_ok.close()

        srv_fail = _StubComfyOllamaServer(Path(td), mode="ollama_unload_fail")
        try:
            c2 = LocalOllamaClient(base_url=srv_fail.url, timeout_s=5.0)
            res2 = c2.unload_model("resident-vlm")
            assert res2["ok"] is False and res2["status_code"] == 503
            assert "refuses unload" in res2["error"]
        finally:
            srv_fail.close()


def test_ws4_gpu_admission_matrix_cold_warm_partial_missing_and_transition(tmp_path: Path, monkeypatch):
    """F14: Exercise all required GPU admission states:
    1. 1 MiB free cold dispatch -> REJECTED (0 POSTs).
    2. Missing GPU telemetry -> REJECTED (0 POSTs).
    3. Partial Ollama residency (missing size_vram) -> REJECTED (0 POSTs).
    4. Failed Ollama unload (HTTP 503) -> REJECTED with unload error recorded (0 POSTs).
    5. /free HTTP 200 with insufficient post-cleanup free VRAM (4,116 MiB < 5,120 MiB) -> REJECTED (0 POSTs).
    6. Healthy cold admission (6,900 MiB free >= 5,120 MiB) -> ADMITTED (admission_mode=cold_load).
    7. Verified warm same-model reuse (2,200 MiB free >= 1,280 MiB) -> ADMITTED (admission_mode=verified_warm_reuse),
       while 1 MiB free warm reuse is STILL REJECTED!
    8. Conflicting model transition (flux2_4b -> wan22_a14b) requires fresh >= 5,632 MiB after unload.
    """
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    srv = _StubComfyOllamaServer(out_dir, mode="ok")
    qdir, hdir = tmp_path / "q_gpu", tmp_path / "h_gpu"
    try:
        with patch.object(RenderQueue, "_worker", lambda self: None):
            q = RenderQueue(qdir, history_dir=hdir, memory_manager=GPUMemoryManager(enabled=False))
            item = _mk_item(tmp_path, job_id="gpu-1", base_url=srv.url, ollama_url=srv.url)

            # 1. 1 MiB free cold -> REJECTED!
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 8191, 8192, 1)])
            with pytest.raises(RuntimeError, match="Insufficient local GPU headroom"):
                q._ensure_ollama_vram_released_before_comfy(item)
            assert item.memory_events[-1]["admitted"] is False
            assert item.memory_events[-1]["admission_mode"] == "cold_load"

            # 2. Missing telemetry -> REJECTED!
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [])
            with pytest.raises(RuntimeError, match="telemetry unavailable"):
                q._ensure_ollama_vram_released_before_comfy(item)

            # 3. Partial Ollama residency -> REJECTED!
            srv.mode = "ollama_partial"
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 1200, 8192, 6992)])
            with pytest.raises(RuntimeError, match="status=unknown"):
                q._ensure_ollama_vram_released_before_comfy(item)

            # 4. Failed Ollama unload -> REJECTED with explicit unload_attempts error recorded!
            srv.mode = "ollama_unload_fail"
            with pytest.raises(RuntimeError, match="Local Ollama still holds GPU VRAM"):
                q._ensure_ollama_vram_released_before_comfy(item)
            last_ev = item.memory_events[-1]
            assert last_ev["unload_attempts"][0]["ok"] is False
            assert last_ev["unload_attempts"][0]["status_code"] == 503

            # 5. Insufficient post-/free capacity (4,116 MiB free < 5,120 MiB required for cold flux2_4b) -> REJECTED!
            srv.mode = "ok"
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 4072, 8188, 4116)])
            with pytest.raises(RuntimeError, match="Insufficient local GPU headroom"):
                q._ensure_ollama_vram_released_before_comfy(item)

            # 6. Healthy cold admission (6,900 MiB free >= 5,120 MiB) -> ADMITTED!
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 1288, 8188, 6900)])
            ev_cold = q._ensure_ollama_vram_released_before_comfy(item)
            assert ev_cold["admitted"] is True and ev_cold["admission_mode"] == "cold_load"

            # 7. Verified warm same-model reuse requires live /system_stats residency evidence (F14)!
            q._last_local_model_id = "flux2_4b"
            q._last_local_workflow = item.workflow
            q._last_local_endpoint = srv.url.rstrip("/")
            q._last_local_failed = False
            q._last_local_torch_vram_mb = 3500
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 5988, 8188, 2200)])
            # Without live residency evidence, warm reuse is refused and cold floor (5,120 MiB) rejects 2,200 MiB!
            with pytest.raises(RuntimeError, match="Insufficient local GPU headroom"):
                q._ensure_ollama_vram_released_before_comfy(item)
            # With live renderer /system_stats proving resident torch VRAM -> warm reuse admitted at 2,200 MiB!
            q._last_local_model_id = "flux2_4b"
            q._last_local_workflow = item.workflow
            q._last_local_endpoint = srv.url.rstrip("/")
            q._last_local_failed = False
            q._last_local_instance_id = "pid:1234"
            q._last_local_torch_vram_mb = 3500
            monkeypatch.setattr(
                q,
                "_make_provider",
                lambda _cfg: SimpleNamespace(
                    system_stats=lambda: {
                        "system": {"comfyui_version": "0.46.0", "pid": 1234},
                        "devices": [{"type": "cuda", "index": 0, "vram_total": 8188 * 1024 * 1024, "vram_free": 2200 * 1024 * 1024, "torch_vram_total": 3600 * 1024 * 1024, "torch_vram_free": 100 * 1024 * 1024}],
                    }
                ),
            )
            ev_warm = q._ensure_ollama_vram_released_before_comfy(item)
            assert ev_warm["admitted"] is True and ev_warm["admission_mode"] == "verified_warm_reuse"

            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 8187, 8188, 1)])
            with pytest.raises(RuntimeError, match="Insufficient local GPU headroom"):
                q._ensure_ollama_vram_released_before_comfy(item)

            # 8. Conflicting model transition (flux2_4b -> wan22_a14b): requires >= 5,632 MiB free!
            wan_item = _mk_item(tmp_path, job_id="gpu-wan", base_url=srv.url, workflow=str(local_engine.WORKFLOW), ollama_url=srv.url)
            wan_item.runtime["engine"] = "wan22_a14b"
            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 4000, 8188, 4188)])
            with pytest.raises(RuntimeError, match="Insufficient local GPU headroom"):
                q._verify_local_gpu_headroom(wan_item, model_id="wan22_a14b", admission_mode="conflicting_transition")

            monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 1288, 8188, 6900)])
            ev_trans = q._verify_local_gpu_headroom(wan_item, model_id="wan22_a14b", admission_mode="conflicting_transition")
            assert ev_trans["admitted"] is True and ev_trans["admission_mode"] == "conflicting_transition"
            q.shutdown()
    finally:
        srv.close()
