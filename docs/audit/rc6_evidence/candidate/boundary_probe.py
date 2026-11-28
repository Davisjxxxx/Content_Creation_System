"""Archived public-service checks and inert, deterministic fault injection."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import re
import subprocess
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from unittest.mock import patch

if not os.environ.get("RC6_SOURCE"):
    import archive_loader
from PIL import Image
from avatar_v2 import desktop, gpu_memory, ownership, render_queue
from avatar_v2.inspection_contract import (AcceptanceCriterion, CriterionAssessment,
    ExpectedOutputCharacteristics, GenerationVerificationRecord, ReferenceProvenanceRecord,
    VisualInspectionResult, compute_requirement_set_hash)
from avatar_v2.integrity import sha256_file
from avatar_v2.models import ProviderConfig
from avatar_v2.ollama_client import choose_llm_execution_schedule
from avatar_v2.providers.comfyui import ComfyUIProvider, RendererOwnershipError
from avatar_v2.reference_import import import_images, list_imports
from avatar_v2.reference_picker import LocalReferenceManager
from avatar_v2.resource_monitor import ResourceGuard
from avatar_v2.safe_output import publish_output
from avatar_v2.script_runner import ScriptRunManager

home = Path.home()
assert home == Path("/home/test")
observed = {}
posts = []
redirect_port = None

class Renderer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass
    def do_GET(self):
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        posts.append([self.server.server_port, self.path])
        redir = redirect_port if self.server is server else None
        self.send_response(307 if redir else 200)
        if redir:
            self.send_header("Location", f"http://127.0.0.1:{redir}/redirected")
        self.end_headers()

server = ThreadingHTTPServer(("127.0.0.1", 0), Renderer)
other = ThreadingHTTPServer(("127.0.0.1", 0), Renderer)
for service in (server, other):
    threading.Thread(target=service.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{server.server_port}"
cfg = ProviderConfig(base_url=url)
desktop._write_json(desktop.CONFIG_PATH, {"comfyui_url": url})
api = desktop.DesktopAPI()
queue = render_queue.RenderQueue(home / "standalone-queue")
def denied(fn):
    try:
        fn()
    except RendererOwnershipError as exc:
        return str(exc)
    return "allowed"
result = {}
for key, provider in (("direct", ComfyUIProvider(cfg)), ("standalone", queue._make_provider(cfg)),
                      ("desktop", api._build_comfy_provider(cfg))):
    result[key] = {"free": denied(provider.free_memory),
                   "interrupt": denied(lambda: provider.interrupt(allow_global=True))}
    for reason in ("pre-render:int8_12gb", "post-render-failure", "pre-retry"):
        event = queue.memory_manager.maybe_cleanup(provider, reason=reason, force=True, wait_s=0)
        assert not event["cleanup_performed"] and not posts
result["shared_stop"] = api.comfyui_stop(wait_s=0)
result["shared_free"] = api.gpu_free()
api.shutdown_engine()
assert not posts
record = ownership.ProcessOwnershipRecord.capture_for_pid(os.getpid(), port=server.server_port)
ownership.save_ownership_record(desktop.COMFY_OWNER_PATH, replace(record, start_ticks=record.start_ticks-1))
provider = api._build_comfy_provider(cfg)
result["stale_record"] = denied(provider.free_memory)
ownership.save_ownership_record(desktop.COMFY_OWNER_PATH, record)
result["wrong_port"] = denied(api._build_comfy_provider(cfg.model_copy(
    update={"base_url": f"http://127.0.0.1:{other.server_port}"})).free_memory)
result["wrong_address_family"] = denied(api._build_comfy_provider(cfg.model_copy(
    update={"base_url": f"http://[::1]:{server.server_port}"})).free_memory)
with patch.object(desktop, "owns_connected_peer", return_value=False) as peer:
    result["changed_peer"] = denied(provider.free_memory)
    result["peer_checks"] = peer.call_count
assert not posts
redirect_port = other.server_port
result["redirect"] = denied(provider.free_memory)
assert posts == [[server.server_port, "/free"]]
redirect_port = None
result["owned_free"] = denied(provider.free_memory)
result["owned_global_interrupt"] = denied(lambda: provider.interrupt(allow_global=True))
assert [path for _, path in posts] == ["/free", "/free", "/interrupt"]
event = queue.memory_manager
with patch.object(gpu_memory, "query_gpu_memory", return_value=[]):
    r = event.maybe_cleanup(provider, reason="ack without samples", force=True, wait_s=0)
    result["cleanup_no_measurement"] = {k:r[k] for k in ("cleanup_performed","effective","telemetry_status","vram_released_verified")}
with patch.object(provider, "free_memory", side_effect=OSError("fixture cleanup failure")):
    r = event.maybe_cleanup(provider, reason="failed cleanup", force=True, wait_s=0)
    result["cleanup_error"] = {k:r[k] for k in ("cleanup_performed","error","vram_released_verified")}
old_snapshot = ResourceGuard().evaluate()
if old_snapshot.gpus:
    result["stale_gpu_mode"] = choose_llm_execution_schedule(
        allow_sequential_gpu=True, snapshot=replace(old_snapshot, timestamp=old_snapshot.timestamp - 60)).mode
result["transport_posts"] = posts
# This record names this controller PID solely for connected-peer evidence. Remove it before teardown.
desktop.COMFY_OWNER_PATH.unlink()
queue.shutdown()
server.shutdown()
other.shutdown()
server.server_close()
other.server_close()
observed["renderer"] = result

work = home / "files"
work.mkdir()
original = work / "original.png"
Image.new("RGB", (512, 512), "green").save(original)
data = original.read_bytes()
digest = sha256_file(original)
name = work / "occupied.png"
name.symlink_to(original)
after_symlink = ownership.copy_file_exclusive(original, work, name.name)
name.unlink()
name.hardlink_to(original)
after_hardlink = ownership.copy_file_exclusive(original, work, name.name)
race_name = work / "late.png"
barrier = threading.Barrier(6)
def producer(index):
    def write(staged):
        assert staged.parent.stat().st_mode & 0o777 == 0o700
        staged.write_text(str(index))
        barrier.wait(timeout=3)
        if index == 0:
            race_name.write_bytes(data)
        barrier.wait(timeout=3)
    return publish_output(race_name, write)
with ThreadPoolExecutor(max_workers=6) as threads:
    siblings = list(threads.map(producer, range(6)))
assert len(set(siblings)) == 6 and race_name.read_bytes() == data and original.read_bytes() == data
store = work / "imports"
(store / "photo").mkdir(parents=True)
collision = store / "photo" / f"{digest[:16]}.png.json"
collision.write_text("external provenance note")
imported = import_images([str(original)], store_dir=store, source="photo", attested=True)
retry = import_images([str(original)], store_dir=store, source="photo", attested=True)
assert collision.read_text() == "external provenance note"
manager = LocalReferenceManager(staging_dir=work / "staging")
manager.register_selected([original])
stage = manager.stage_for_job(original)
staging_cfg = cfg.model_copy(update={"input_dir": str(work)})
dest = work / "avatar_v2_synthetic_last_frame_original.png"
dest.symlink_to(original)
actual = ComfyUIProvider(staging_cfg)._copy_to_input(original, "synthetic", "LAST_FRAME")
assert actual != dest.name and dest.is_symlink()
observed["filesystem"] = {
    "archive_link_siblings": [after_symlink.name, after_hardlink.name],
    "archive_link_bytes_equal": all(p.read_bytes()==data for p in (after_symlink, after_hardlink)),
    "late_collision_intact": race_name.read_bytes() == data,
    "concurrent_new_outputs": len(set(siblings)), "original_intact": original.read_bytes() == data,
    "provenance_unchanged": collision.read_text(), "first_import_rejected": imported["rejected"],
    "retry_claims_import": bool(retry["imported"]), "listed_after_retry": len(list_imports(store)),
    "staged_correct_bytes": sha256_file(stage["staged_path"]) == digest,
    "renderer_local_input_link_preserved": dest.is_symlink(),
}
candidate = work / "candidate.png"
Image.new("RGB", (32, 32), "red").save(candidate)
alt = work / "alternate.png"
Image.new("RGB", (32, 32), "blue").save(alt)
reference = work / "reference.png"
reference.write_bytes(original.read_bytes())
ref_digest = sha256_file(reference)
vr = GenerationVerificationRecord(
    verification_id="verification", detected_intent="image_generate", original_prompt="two cups",
    compiled_prompt="two cups", selected_model_id="flux2_4b", selected_workflow="builtin:flux2_txt2img",
    expected_output=ExpectedOutputCharacteristics(task="image_generate", media_kind="image", width=32, height=32),
    mandatory_acceptance_criteria=[AcceptanceCriterion(criterion_id="count", category="object_quantities", description="two cups")],
    reference_requirements=[ReferenceProvenanceRecord(asset_id="ref", role="look", path=str(reference),
                                                      asset_fingerprint=ref_digest)])
vr.inspection_result = VisualInspectionResult(
    output_path=str(candidate), output_sha256=sha256_file(candidate), requirement_set_hash=compute_requirement_set_hash(vr),
    reference_fingerprints={"ref": ref_digest}, criterion_assessments=[CriterionAssessment(
        criterion_id="count", category="object_quantities", mandatory=True, status="passed", assessor="human",
        inspection_method="human", verification_eligibility="requires_human_review", observed_evidence="synthetic positive control")])
entry = dict(output_path=str(candidate), output_sha256=vr.inspection_result.output_sha256,
             requirement_set_hash=vr.inspection_result.requirement_set_hash, is_best=True, inspected=True)
def public_verdict(*, outputs, saved_entry=None, record=None):
    saved = dict(id="inspection", status="done", phase="complete", label="fixture",
                 studio_action="forge_photo", provider="comfyui", outputs=[str(p) for p in outputs],
                 verification_record=(record or vr).public(),
                 candidate_qa={"ok":True, "inspection":{"ui_status_label":"Requirements verified"},
                               "output_inspections":{str(candidate): saved_entry if saved_entry is not None else entry}})
    (desktop.HISTORY_DIR / "inspection.json").write_text(json.dumps(saved))
    public = api.history()["items"][0]["candidate_qa"]
    studio = api._studio_results(limit=10)[0]
    ui_path = Path("/src/avatar_v2/ui/index.html" if os.environ.get("RC6_SOURCE")
                   else "/rc/_internal/avatar_v2/ui/index.html")
    function = re.search(r"function _resolveOutputInspection\(r,path\)\{.*?^}", ui_path.read_text(),
                         re.MULTILINE | re.DOTALL).group(0)
    viewer = subprocess.check_output(["node", "-e", function + "\nconsole.log(_resolveOutputInspection(" +
                                      json.dumps(studio) + "," + json.dumps(str(outputs[0])) + ").statusLbl)"],
                                     text=True).strip()
    return dict(history=public["inspection"]["ui_status_label"], studio=studio["inspection"]["ui_status_label"],
                viewer=viewer,
                per_output={Path(path).name:r["ui_status_label"] for path,r in studio["output_inspections"].items()})
labels = {}
labels["healthy"] = public_verdict(outputs=[candidate,alt])
labels["historical_best_removed"] = public_verdict(outputs=[alt])
labels["missing_requirement"] = public_verdict(outputs=[candidate], saved_entry={k:v for k,v in entry.items() if k!="requirement_set_hash"})
reference.write_bytes(alt.read_bytes())
labels["changed_reference"] = public_verdict(outputs=[candidate])
reference.write_bytes(original.read_bytes())
candidate.write_bytes(alt.read_bytes())
labels["changed_candidate"] = public_verdict(outputs=[candidate])
assert labels["historical_best_removed"] == {
    "history": "Not inspected", "studio": "Not inspected", "viewer": "Not inspected", "per_output": {"alternate.png": "Not inspected"}
}
assert labels["healthy"]["history"] == "Requirements verified"
observed["inspection"] = labels

stubs = {"300": "300 (root) S 1 300", "301": "301 (child) S 300 300"}
def partial_read(path, *args, **kwargs):
    pid = path.parent.name
    if path.name == "stat":
        return stubs[pid]
    if pid == "301":
        raise PermissionError("fixture RSS unavailable")
    return "VmRSS:\t24 kB\n"
with patch("avatar_v2.script_runner.os.listdir", return_value=["300","301"]), patch.object(Path, "read_text", partial_read):
    ok, pids, rss, detail = ScriptRunManager._collect_descendant_tree_stats(300, 300)
observed["partial_rss"] = {"valid":ok,"members":sorted(pids),"admissible_rss_kb":rss,"error":detail}
print(json.dumps(observed, indent=2))
