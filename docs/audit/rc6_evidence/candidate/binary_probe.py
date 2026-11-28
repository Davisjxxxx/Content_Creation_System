"""Independent exact-binary worker probes. All inputs and endpoints are disposable."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from unittest.mock import patch

if not os.environ.get("RC6_SOURCE"):
    import archive_loader
from PIL import Image
from avatar_v2 import desktop, local_engine, offline_builder
from avatar_v2.models import ProviderConfig
from avatar_v2.render_queue import AdmissionIndeterminate, AdmissionRejected

scenario = sys.argv[1]
home = Path.home()
assert home == Path("/home/test")
output = home / "renderer-output"
output.mkdir()
inputs = home / "renderer-input"
inputs.mkdir()
items_dir = desktop.QUEUE_DIR / "items"
good = output / "good.png"
Image.new("RGB", (512, 512), "teal").save(good)
alternate = output / "another.png"
Image.new("RGB", (512, 512), "orange").save(alternate)
clip = output / "clip.mp4"
shutil.copyfile("/src/tests/fixtures/rc5/clip.mp4", clip)
audio = home / "audio.wav"
subprocess.run(["/usr/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=1", str(audio)], check=True)
bad_audio = home / "broken.wav"
bad_audio.write_bytes(b"not audio")
original = output / "clip_voiceover.mp4"
subprocess.run(["/usr/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "color=red:size=48x32:duration=1", "-c:v", "libx264", str(original)], check=True)
original_before = original.read_bytes()
(output / "short.png").write_bytes(b"x")
(output / "truncated.png").write_bytes(good.read_bytes()[:40])
(output / "empty.png").touch()
Image.new("RGB", (64, 48)).save(output / "wrong.png", format="JPEG")

profiles = {
    "voice": [("00-voice", clip.name)],
    "producer-fail": [("00-voice-fail", clip.name)],
    "validation-fail": [("00-invalid-voice", clip.name)],
    "registry-fail": [("00-registry", clip.name)],
    "scene": [("00-scene", clip.name)],
    "media": [("00-valid", good.name), ("01-one-byte", "short.png"), ("02-truncated", "truncated.png"),
              ("03-wrong", "wrong.png"), ("04-empty", "empty.png"), ("05-preview", good.name)],
    "duplicates": [("00-original", good.name), ("01-duplicate", good.name)],
    "aliases": [("00-original", good.name), ("01-alias", good.name)],
    "aliases-split": [("00-original", good.name), ("01-alias", good.name)],
    "admission": [("00-postcommit", good.name)],
    "rejected": [("01-positive", good.name), ("00-rejected", good.name)],
    "indeterminate": [("00-indeterminate", good.name)],
    "wrong-echo": [("00-echo", good.name)],
    "terminal-write": [("00-terminal-write", good.name)],
    "terminal": [("00-terminal", good.name)],
    "ack-loss": [("00-ack-loss", good.name)],
    "ack-write-fail": [("00-ack-write", good.name)],
    "wan": [("00-wan", clip.name)],
    "pre-submit-fail": [("00-pre-submit", good.name)],
    "ollama-partial": [("00-ollama", good.name)],
    "gpu-empty": [("00-gpu", good.name)],
    "gpu-broken": [("00-gpu", good.name)],
    "unload-fail": [("00-unload", good.name)],
}
jobs = profiles[scenario]
posts = []
requests_by_id = {}
histories = []
started_polling = threading.Event()
history_fault_once = []

class Renderer(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def do_GET(self):
        if self.path == "/api/ps":
            models = {
                "ollama-partial": [{"name": "partial-fixture"}],
                "unload-fail": [{"name": "resident-fixture", "size_vram": 512}],
            }.get(scenario, [])
            self.send_json({"models": models})
        elif self.path.startswith("/history/"):
            histories.append(self.path)
            index = int(self.path.rsplit("/",1)[-1])
            name, filename = jobs[index]
            if scenario == "terminal":
                items_dir.chmod(0o500)
            if scenario == "terminal-write" and not history_fault_once:
                desktop.HISTORY_DIR.chmod(0o500)
                history_fault_once.append(True)
            if scenario == "ack-loss":
                started_polling.set()
                self.send_json({})
                return
            kind = "videos" if Path(filename).suffix == ".mp4" else "images"
            self.send_json({str(index): {"status": {"status_str": "success", "completed": True}, "outputs": {
                "node": {kind: [{"type": "temp" if "preview" in name else "output", "filename": filename}]}
            }, "prompt": [index, str(index), requests_by_id[index]["prompt"], {
                "client_id": "different-submission" if scenario == "wrong-echo" else requests_by_id[index]["client_id"]}]}})
        else:
            self.send_json({})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        posts.append(self.path)
        if self.path == "/prompt":
            count = posts.count("/prompt")
            if scenario == "ack-write-fail":
                items_dir.chmod(0o500)
            if scenario == "pre-submit-fail":
                raise AssertionError("no prompt expected")
            index = 0 if scenario in {"duplicates", "aliases", "aliases-split"} else count-1
            requests_by_id.setdefault(index, json.loads(raw))
            self.send_json({"prompt_id": str(index)})
        elif self.path == "/api/generate":
            self.send_json({"error": "fixture refuses to release model"}, 503)
        else:
            self.send_json({})

server = ThreadingHTTPServer(("127.0.0.1", 0), Renderer)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
url = f"http://127.0.0.1:{server.server_port}"
desktop._write_json(desktop.CONFIG_PATH, {"comfyui_url": url, "comfyui_output": str(output)})
api = desktop.DesktopAPI()
api.queue.shutdown()
new_items = []
with patch.object(offline_builder, "inspect", return_value={"models": {"4b": {"missing_models": []}}}):
    for name, filename in jobs:
        item = api._forge_photo_item(prompt=f"Synthetic two cups {name}", shape="portrait", photo_model="4b", label=name)
        if scenario == "wan":
            api._reference_manager().register_selected([good,alternate])
            with patch.object(local_engine, "inspect", return_value={"installed":True,
                              "video_models":{"a14b":{"missing_models":[]}}}):
                item = api._local_wan_item(image=str(good), text="Move gently", shape="tall",
                                           label=name, action="scene")
        item.id = name
        endpoint = f"http://localhost:{server.server_port}" if name.endswith("-alias") else url
        item.provider_config = ProviderConfig(base_url=endpoint, output_dir=str(output), input_dir=str(inputs), timeout_s=30)
        item.output_dir, item.archive_dir = str(output), None
        item.runtime.update(ollama_url=url)
        if filename.endswith(".mp4") and scenario != "wan":
            item.workflow = "/src/workflows/wan22_i2v_14b_gguf_api.json" if os.environ.get("RC6_SOURCE") else "/rc/_internal/workflows/wan22_i2v_14b_gguf_api.json"
            item.job.asset_map.update({"INIT_IMAGE": str(good), "LAST_FRAME": str(alternate)})
            item.runtime.update(engine="wan22_a14b", studio_action="move", studio_voiceover=str(bad_audio if scenario == "producer-fail" else audio),
                                candidate_qa=True)
            if scenario == "scene":
                item.runtime.update(scene_shots=[item.id])
        if scenario == "wan":
            item.workflow = "/src/workflows/wan22_i2v_14b_gguf_api.json" if os.environ.get("RC6_SOURCE") else "/rc/_internal/workflows/wan22_i2v_14b_gguf_api.json"
            item.job.asset_map["LAST_FRAME"] = str(alternate)
            item.runtime.update(width=720, height=1280, frames=80, scene_shots=[item.id], candidate_qa=True)
            item.archive_dir = str(home / "archive")
            occupied_archive = home / "archive" / item.id / clip.name
            occupied_archive.parent.mkdir(parents=True)
            shutil.copyfile(original, occupied_archive)
        new_items.append(item)

observed = {}
if scenario == "admission":
    real_commit = api.queue._commit_admission
    def commit_with_lost_result(token, ids):
        real_commit(token, ids)
        raise OSError("fixture I/O error after real SQLite commit")
    with patch.object(api.queue, "_commit_admission", side_effect=commit_with_lost_result), \
         patch.object(api.queue, "_drop_item_file", side_effect=OSError("fixture I/O error removing provisional record")):
        observed["admission_returned"] = api.queue.add(new_items[0])
        assert observed["admission_returned"] == jobs[0][0]
    with sqlite3.connect(desktop.QUEUE_DIR / "admissions.sqlite3") as db:
        observed["committed_rows"] = db.execute("SELECT job FROM admissions").fetchall()
    observed["provisional_retained"] = (items_dir / f"{jobs[0][0]}.json").exists()
elif scenario == "rejected":
    api.queue.add(new_items[0])
    with patch.object(api.queue, "_commit_admission", side_effect=OSError("before commit")), \
         patch.object(api.queue, "_drop_item_file", side_effect=OSError("cleanup unavailable")):
        try:
            api.queue.add(new_items[1])
        except AdmissionRejected:
            observed["definitive_rejection"] = new_items[1].id
        else:
            raise AssertionError("Expected definitive rejection")
elif scenario == "indeterminate":
    real_commit = api.queue._commit_admission
    def lose_commit_response(token, ids):
        real_commit(token, ids)
        raise OSError("commit outcome could not be reported")
    with patch.object(api.queue, "_commit_admission", side_effect=lose_commit_response), \
         patch.object(api.queue, "_admission_members", side_effect=sqlite3.OperationalError("lookup unavailable")):
        try:
            api.queue.add(new_items[0])
        except AdmissionIndeterminate as exc:
            observed["indeterminate_ids"] = list(exc.job_ids)
        else:
            raise AssertionError("Expected explicit indeterminate outcome")
else:
    api.queue.add_many(new_items[:1] if scenario == "aliases-split" else new_items)
    try:
        api.queue.add(new_items[0])
    except ValueError:
        observed["duplicate_job_id_rejected"] = True
    else:
        raise AssertionError("duplicate job ID admitted")

if scenario == "validation-fail":
    (home / "ffmpeg-mode").write_text("invalid")
if scenario.startswith("gpu-"):
    (home / "device-mode").write_text(scenario.removeprefix("gpu-"))
if scenario == "registry-fail":
    desktop.MANAGED_ASSETS_PATH.parent.mkdir(parents=True, exist_ok=True)
    desktop.MANAGED_ASSETS_PATH.mkdir()
if scenario == "scene":
    shutil.copyfile(original, output / f"scene_{jobs[0][0]}.mp4")
    protected_scene = output / f"scene_{jobs[0][0]}.mp4"
    scene_before = protected_scene.read_bytes()
if scenario == "pre-submit-fail":
    items_dir.chmod(0o500)

env = dict(os.environ, GDK_BACKEND="broadway", BROADWAY_DISPLAY=":22", GSETTINGS_BACKEND="memory",
           LIBGL_ALWAYS_SOFTWARE="1", AVATAR_V2_RC5="1", AVATAR_V2_CANDIDATE_DIR="/rc")
display = subprocess.Popen(["broadwayd", ":22"], env=env, stdout=subprocess.DEVNULL)
launch_results = []
try:
    for boot in range(2 if scenario in {"admission", "rejected", "indeterminate", "terminal", "terminal-write",
                                         "ack-loss", "ack-write-fail", "voice", "aliases", "aliases-split"} else 1):
        with (home / f"boot-{boot}.log").open("w") as log:
            command = [sys.executable, "/src/scripts/desktop_entry.py"] if os.environ.get("RC6_SOURCE") else [
                "/src/scripts/launch_avatar_v2.sh"]
            app = subprocess.Popen(command, env=env, cwd="/tmp", stdout=log, stderr=log)
            watch_first = scenario == "rejected" or (scenario == "aliases-split" and boot == 0)
            watch_id = jobs[0][0] if watch_first else jobs[-1][0]
            last_history = desktop.HISTORY_DIR / f"{watch_id}.json"
            try:
                deadline = time.monotonic() + 27
                while time.monotonic() < deadline and app.poll() is None:
                    if scenario == "ack-loss" and boot == 0:
                        if started_polling.is_set():
                            break
                    elif scenario == "terminal-write" and boot == 0:
                        index_path = desktop.QUEUE_DIR / "queue_state.json"
                        if index_path.is_file() and any(x["status"] == "error" for x in json.loads(index_path.read_text())):
                            break
                    elif last_history.exists():
                        break
                    time.sleep(0.05)
                assert app.poll() is None, (home / f"boot-{boot}.log").read_text()
                time.sleep(1.2)
                observed_boot = {"proc_exe": os.readlink(f"/proc/{app.pid}/exe"), "posts": list(posts),
                                 "polls": list(histories),
                                 "history": {}, "queue_state": {}}
                for name, _ in jobs:
                    receipt = desktop.HISTORY_DIR / f"{name}.json"
                    if receipt.exists():
                        saved = json.loads(receipt.read_text())
                        observed_boot["history"][name] = {k:saved.get(k) for k in (
                            "status","phase","prompt_id","error","error_category","candidate_qa","outputs",
                            "observed_media","submitted_params","requested_params","memory_events")}
                        observed_boot["history"][name]["receipt_sha256"] = hashlib.sha256(receipt.read_bytes()).hexdigest()
                summary = desktop.QUEUE_DIR / "queue_state.json"
                observed_boot["queue_state"] = {
                    i["id"]: [i["status"], i["phase"], i["error_category"], i["error"]]
                    for i in json.loads(summary.read_text())
                }
                observed_boot["checkpoint_retained"] = (items_dir / f"{jobs[0][0]}.json").exists()
                launch_results.append(observed_boot)
            finally:
                if scenario == "ack-loss" and boot == 0:
                    app.kill()
                else:
                    app.terminate()
                app.wait(timeout=8)
                items_dir.chmod(0o700)
                desktop.HISTORY_DIR.chmod(0o700)
        if scenario == "aliases-split" and boot == 0:
            # The second job is admitted by a separate controller only after the first desktop exits.
            resumed = desktop.DesktopAPI()
            resumed.queue.shutdown()
            resumed.queue.add(new_items[1])
finally:
    display.terminate()
    display.wait(timeout=5)
    server.shutdown()
    server.server_close()
    thread.join()

observed.update(boots=launch_results, original_preserved=original.read_bytes() == original_before,
                original_sha256=hashlib.sha256(original_before).hexdigest(),
                private_dir_leftovers=sorted(str(x) for x in output.glob(".avatar-output-*")))
if scenario == "wan":
    observed["archive_destination_preserved"] = occupied_archive.read_bytes() == original_before
if scenario == "scene":
    observed["scene_destination_preserved"] = protected_scene.read_bytes() == scene_before
ff_log = home / "ffmpeg.jsonl"
if ff_log.exists():
    observed["ffmpeg"] = [json.loads(line) for line in ff_log.read_text().splitlines()]
(home / "observation.json").write_text(json.dumps(observed, indent=2))
print(json.dumps(observed, indent=2), flush=True)

initial, final = launch_results[0], launch_results[-1]
states = {key: [row["status"], row["phase"]] for key,row in initial["history"].items()}
assert observed["original_preserved"]
if scenario == "media":
    assert states[jobs[0][0]] == ["done", "complete"]
    assert all(states[name] == ["error", "failed"] for name,_ in jobs[1:])
elif scenario in {"aliases", "duplicates"}:
    assert list(states.values()) == [["done", "complete"], ["error", "recovery_required"]]
    assert initial["polls"] == ["/history/0"] and final["posts"] == ["/prompt", "/prompt"]
elif scenario == "aliases-split":
    assert states == {jobs[0][0]: ["done", "complete"]}
    assert final["history"][jobs[1][0]]["phase"] == "recovery_required"
    assert final["polls"] == ["/history/0"] and final["posts"] == ["/prompt", "/prompt"]
elif scenario in {"admission", "rejected", "indeterminate"}:
    assert states == {jobs[0][0]: ["done", "complete"]}
    assert final["posts"] == ["/prompt"]
elif scenario == "terminal":
    assert initial["checkpoint_retained"] and not final["checkpoint_retained"]
    assert initial["queue_state"][jobs[0][0]][:2] == ["done", "complete"]
    assert initial["history"][jobs[0][0]]["receipt_sha256"] == final["history"][jobs[0][0]]["receipt_sha256"]
elif scenario == "terminal-write":
    assert initial["queue_state"][jobs[0][0]][:2] == ["error", "recovery_required"]
    assert final["history"][jobs[0][0]]["phase"] == "recovery_required"
    assert final["posts"] == ["/prompt"]
elif scenario in {"ack-loss", "ack-write-fail", "wrong-echo"}:
    assert final["history"][jobs[0][0]]["phase"] == "recovery_required"
    assert final["posts"] == ["/prompt"]
elif scenario == "voice":
    assert states[jobs[0][0]] == ["done", "complete"] and final["posts"] == ["/prompt"]
    assert initial["history"][jobs[0][0]]["candidate_qa"]["voiceover"] == "added"
    assert initial["history"][jobs[0][0]]["observed_media"][0]["frames"] == 8
    assert observed["ffmpeg"][0]["exclusively_created_regular_file"]
    assert observed["ffmpeg"][0]["initial_size"] == 0
elif scenario in {"registry-fail", "producer-fail", "validation-fail"}:
    assert states[jobs[0][0]] == ["error", "failed"] and final["posts"] == ["/prompt"]
    assert initial["history"][jobs[0][0]]["outputs"] == [str(clip)]
    assert observed["ffmpeg"][0]["exclusively_created_regular_file"]
elif scenario == "wan":
    receipt = initial["history"][jobs[0][0]]
    assert states[jobs[0][0]] == ["done", "complete"] and observed["archive_destination_preserved"]
    assert [receipt["submitted_params"][k] for k in ("width", "height", "frames")] == [480, 832, 81]
    assert [receipt["observed_media"][0][k] for k in ("width", "height", "frames")] == [160, 96, 8]
