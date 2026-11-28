"""RC6 gates at media acquisition, queue, persistence and real renderer boundaries."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
import pytest

from avatar_v2 import desktop, desktop_studio, ownership, render_queue
from avatar_v2.inspection_contract import (AcceptanceCriterion, CriterionAssessment,
    ExpectedOutputCharacteristics, GenerationVerificationRecord, VisualInspectionResult,
    compute_requirement_set_hash, present_job)
from avatar_v2.integrity import sha256_file
from avatar_v2.models import ProviderConfig
from avatar_v2.providers.comfyui import ComfyUIExecutionError, ComfyUIProvider, RendererSubmissionError
from avatar_v2.render_queue import AdmissionIndeterminate, AdmissionRejected, RenderQueue
from avatar_v2.safe_output import publish_managed_output
from test_render_queue_lifecycle import _item


@pytest.mark.parametrize("kind", ["identical", "symlink", "hardlink"])
def test_voiceover_substitution_cannot_acquire_destructive_ownership(tmp_path, monkeypatch, kind):
    """Run the actual FFmpeg and DesktopAPI path with a collision after publication."""
    registry = tmp_path / "registry.json"
    monkeypatch.setattr(desktop, "MANAGED_ASSETS_PATH", registry)
    video = tmp_path / "clip.mp4"
    video.write_bytes((Path(__file__).parent / "fixtures/rc5/clip.mp4").read_bytes())
    audio = tmp_path / "voice.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=1", str(audio)], check=True)
    external = tmp_path / "external.mp4"
    replaced_path = []

    def substitute(reg, asset, **kw):
        target = Path(asset)
        target.rename(tmp_path / "preserved-generated.mp4")
        external.write_bytes((tmp_path / "preserved-generated.mp4").read_bytes())
        if kind == "identical":
            external.rename(target)
        elif kind == "symlink":
            target.symlink_to(external)
        else:
            target.hardlink_to(external)
        replaced_path.append(target)
        return ownership.register_managed_asset(reg, asset, **kw)

    monkeypatch.setattr(desktop_studio, "register_managed_asset", substitute)
    item = SimpleNamespace(id="voice", outputs=[str(video)], output_hashes={},
                           runtime={"studio_voiceover": str(audio)})
    result = desktop.DesktopAPI._studio_mux_voiceover(SimpleNamespace(), item)
    [target] = replaced_path
    original = target.read_bytes()
    assert not result["ok"] and item.outputs == [str(video)]
    assert not ownership.verify_managed_asset_ownership(registry, target)[0]
    assert not ownership.delete_managed_asset_if_owned(registry, target)[0]
    assert target.read_bytes() == original


def test_registry_replacement_at_commit_and_registry_write_failure_preserve_files(tmp_path, monkeypatch):
    registry = tmp_path / "registry.json"
    output = tmp_path / "published.png"
    produced = b"fixture application bytes"
    external = b"fixture external original"
    write = ownership.write_json_atomic

    def admit(asset):
        ownership.register_managed_asset(registry, asset, origin="generated_output", job_id="rc6")

    def replace_at_commit(path, data):
        output.rename(tmp_path / "originally-published.png")
        output.write_bytes(external)
        write(path, data)

    with monkeypatch.context() as mp:
        mp.setattr(ownership, "write_json_atomic", replace_at_commit)
        with pytest.raises(OSError, match="identity changed"):
            publish_managed_output(output, lambda fd: os.write(fd, produced), admit)
    assert output.read_bytes() == external
    assert not ownership.delete_managed_asset_if_owned(registry, output)[0]
    unfinished = tmp_path / "unfinished.png"
    with patch.object(ownership, "write_json_atomic", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            publish_managed_output(unfinished, lambda fd: os.write(fd, produced), admit)
    assert unfinished.read_bytes() == produced
    assert not ownership.delete_managed_asset_if_owned(registry, unfinished)[0]
    with pytest.raises(OSError, match="exclusive publication"):
        ownership.register_managed_asset(registry, output, origin="generated_output", job_id="rc6")


def test_interruption_before_registry_admission_leaves_a_nondeletable_file(tmp_path):
    output = tmp_path / "orphan.png"
    command = """
import os
import sys
from pathlib import Path
from avatar_v2.safe_output import publish_managed_output
publish_managed_output(Path(sys.argv[1]), lambda fd: os.write(fd, b'owned scratch bytes'), lambda _: os._exit(31))
"""
    import sys
    assert subprocess.run([sys.executable, "-c", command, str(output)]).returncode == 31
    registry = tmp_path / "registry.json"
    assert output.read_bytes() == b"owned scratch bytes"
    assert not ownership.delete_managed_asset_if_owned(registry, output)[0]


def test_admission_resolves_durable_commit_after_response_fault(tmp_path):
    queue = RenderQueue(tmp_path / "queue")
    queue.shutdown()
    item = _item(tmp_path)
    commit = queue._commit_admission

    def lost_reply(token, ids):
        commit(token, ids)
        raise OSError("commit result lost")

    with patch.object(queue, "_commit_admission", side_effect=lost_reply), \
         patch.object(queue, "_drop_item_file", side_effect=OSError("rollback unavailable")) as drop:
        assert queue.add(item) == item.id
        drop.assert_not_called()
    assert queue._admission_members(item.runtime["admission_token"]) == {item.id}


def test_admission_rollback_and_indeterminate_are_distinct(tmp_path):
    queue = RenderQueue(tmp_path / "queue")
    queue.shutdown()
    rejected, uncertain = _item(tmp_path), _item(tmp_path)
    commit = queue._commit_admission
    commit("seed", ["seed"])

    def fail_in_transaction(token, ids):
        with sqlite3.connect(queue.work_dir / "admissions.sqlite3") as db:
            db.execute("INSERT INTO admissions VALUES (?, ?)", (ids[0], token))
            raise OSError("commit never ran")

    with patch.object(queue, "_commit_admission", side_effect=fail_in_transaction), \
         patch.object(queue, "_drop_item_file", side_effect=OSError("keep provisional")):
        with pytest.raises(AdmissionRejected):
            queue.add(rejected)
    assert queue._admission_members(rejected.runtime["admission_token"]) == set()

    def lost_commit_result(token, ids):
        commit(token, ids)
        raise OSError("commit result lost")

    with patch.object(queue, "_commit_admission", side_effect=lost_commit_result), \
         patch.object(queue, "_admission_members", side_effect=sqlite3.OperationalError("temporarily unreadable")):
        with pytest.raises(AdmissionIndeterminate) as fault:
            queue.add(uncertain)
    assert fault.value.job_ids == (uncertain.id,)
    assert queue._admission_members(uncertain.runtime["admission_token"]) == {uncertain.id}
    assert not any(item["id"] == rejected.id for item in queue.list())


def test_terminal_commit_and_retirement_failures_preserve_authority(tmp_path, monkeypatch):
    queue = RenderQueue(tmp_path / "queue")
    queue.shutdown()
    item = _item(tmp_path)
    queue.add(item)
    item.status, item.phase = "done", "complete"
    write = render_queue.write_durable
    receipt = queue.history_dir / f"{item.id}.json"

    def lost_sync(path, text):
        write(path, text)
        if path == receipt:
            raise OSError("directory sync unavailable after replacement")

    with patch.object(render_queue, "write_durable", side_effect=lost_sync), \
         patch.object(queue, "_drop_item_file", side_effect=PermissionError("item directory unwritable")):
        assert queue._finalize_terminal(item)
        committed = receipt.read_bytes()
        queue._persist_index()
    assert queue.list()[0]["status"] == "done"
    assert json.loads((queue.work_dir / "queue_state.json").read_bytes())[0]["status"] == "done"

    stale = replace(item, status="error", phase="recovery_required", state_revision=item.state_revision + 10)
    assert queue._finalize_terminal(stale)
    assert receipt.read_bytes() == committed and stale.status == "done"
    with patch.object(RenderQueue, "_execute") as execute:
        restored = RenderQueue(queue.work_dir)
        restored.shutdown()
        execute.assert_not_called()
    assert receipt.read_bytes() == committed


@pytest.mark.parametrize("family", [socket.AF_INET, socket.AF_INET6])
def test_transport_identity_reference_echo_and_final_output(family):
    acknowledgements = []
    state = {"type": "output", "bad_echo": False, "completed": True}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, contents):
            payload = json.dumps(contents).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_POST(self):
            content = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            acknowledgements.append(content)
            self.reply({"prompt_id": "fixture-prompt"})

        def do_GET(self):
            value = acknowledgements[-1]
            nonce = value["client_id"] if not state["bad_echo"] else "another-submission"
            self.reply({"fixture-prompt": {"status":{"completed":state["completed"],"status_str":"success"},
                        "prompt":[0,"fixture-prompt",value["prompt"],{"client_id":nonce}],
                        "outputs":{"1":{"images":[{"filename":"same.png","type":state["type"]}]}}}})

    class Server(ThreadingHTTPServer):
        address_family = family

    host, literal = ("127.0.0.1", "127.0.0.1") if family == socket.AF_INET else ("::1", "[::1]")
    try:
        service = Server((host, 0), Handler)
    except OSError:
        if family == socket.AF_INET6:
            pytest.skip("IPv6 loopback unavailable")
        raise
    thread = threading.Thread(target=service.serve_forever, daemon=True)
    thread.start()
    try:
        aliases = (literal, "localhost") if family == socket.AF_INET else (literal, "[0:0:0:0:0:0:0:1]")
        for alias in aliases:
            provider = ComfyUIProvider(ProviderConfig(base_url=f"http://{alias}:{service.server_port}"))
            provider.resolve_workflow = lambda *a, **kw: {"1": {}}
            assert provider.render("fixture", SimpleNamespace())["outputs"] == ["same.png"]
            assert provider.submission_endpoint == f"http://{literal}:{service.server_port}"
        state["type"] = "temp"
        with pytest.raises(ComfyUIExecutionError, match="without a final output"):
            provider.render("fixture", SimpleNamespace())
        state.update(type="output", completed=False)
        with pytest.raises(ComfyUIExecutionError, match="terminal success"):
            provider.render("fixture", SimpleNamespace())
        state.update(completed=True, bad_echo=True)
        with pytest.raises(RendererSubmissionError, match="association"):
            provider.render("fixture", SimpleNamespace())
        state["bad_echo"] = False
        with ThreadPoolExecutor(max_workers=2) as threads:
            results = list(threads.map(lambda _: provider.render("fixture", SimpleNamespace()), range(2)))
        assert all(result["outputs"] == ["same.png"] for result in results)
        assert len({value["client_id"] for value in acknowledgements}) == len(acknowledgements)
    finally:
        service.shutdown()
        service.server_close()
        thread.join()


def test_removed_and_unproven_outputs_cannot_inherit_the_verified_label(tmp_path):
    image, alternate = (tmp_path / name for name in ("inspected.png", "alternate.png"))
    for path in (image, alternate):
        Image.new("RGB", (32, 32), "teal").save(path)
    contract = GenerationVerificationRecord(
        verification_id="local", detected_intent="image_generate", original_prompt="Two cups",
        compiled_prompt="Two cups", selected_model_id="flux2_4b", selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="image_generate", media_kind="image", width=32, height=32),
        mandatory_acceptance_criteria=[AcceptanceCriterion(criterion_id="count", category="object_quantities",
                                                            description="Two cups")],
    )
    contract.inspection_result = VisualInspectionResult(
        output_path=str(image), output_sha256=sha256_file(image), requirement_set_hash=compute_requirement_set_hash(contract),
        criterion_assessments=[CriterionAssessment(criterion_id="count", category="object_quantities",
            status="passed", observed_evidence="synthetic positive control", assessor="human",
            inspection_method="human", verification_eligibility="requires_human_review")])
    observed = contract.inspection_result.model_dump()
    item = {"status":"done", "phase":"complete", "outputs":[str(image)], "verification_record":contract.public(),
            "candidate_qa":{"output_inspections":{str(image):{**observed,"is_best":True,"inspected":True}}}}
    assert present_job(item)["candidate_qa"]["inspection"]["ui_status_label"] == "Requirements verified"
    moved = present_job({**item, "outputs":[str(alternate)]})
    assert moved["candidate_qa"]["inspection"]["ui_status_label"] == "Not inspected"
    assert str(image) not in moved["candidate_qa"]["output_inspections"]
    legacy = present_job({**item, "provider":"comfyui", "prompt_id":"prior-rc"})
    assert legacy["candidate_qa"]["inspection"]["ui_status_label"] == "Not inspected"
    assert present_job({**item, "outputs":[]})["candidate_qa"]["inspection"] is None


def test_existing_uncertain_terminal_history_blocks_replay_without_overwrite(tmp_path):
    queue = RenderQueue(tmp_path / "queue")
    queue.shutdown()
    item = _item(tmp_path)
    queue.add(item)
    receipt = queue.history_dir / f"{item.id}.json"
    receipt.write_bytes(b"incomplete terminal receipt")
    with patch.object(RenderQueue, "_execute") as execute:
        restarted = RenderQueue(queue.work_dir)
        try:
            assert restarted.list()[0]["phase"] == "recovery_required"
        finally:
            restarted.shutdown()
        execute.assert_not_called()
    assert receipt.read_bytes() == b"incomplete terminal receipt"
