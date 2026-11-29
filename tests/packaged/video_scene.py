"""Offline worker acceptance fixture. Run in a network namespace with /rc and a disposable /home/test."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, "/src")
from avatar_v2 import desktop, local_engine, offline_builder

home = Path.home()
assert home == Path("/home/test") and Path("/rc/AvatarV2").is_file()
assert os.stat("/proc/self/ns/net").st_ino != int(os.environ["HOST_NET_INODE"])
output, inputs = home / "outputs", home / "inputs"
output.mkdir()
inputs.mkdir()
sent = {}
boots = []
for name, color in (
    ("front", "red"),
    ("side", "blue"),
    ("end", "green"),
    ("prepared", "orange"),
):
    Image.new("RGB", (832, 480), color).save(output / f"{name}.png")
for n, color in enumerate(("yellow", "blue"), 2):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s=832x480:r=16",
            "-frames:v",
            "81",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            str(output / f"shot{n}.mp4"),
        ],
        check=True,
    )


class Renderer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, val):
        body = json.dumps(val).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/history/"):
            key = self.path.split("/")[-1]
            packet = sent[key]
            media = (
                {"images": [{"type": "output", "filename": "prepared.png"}]}
                if key == "1"
                else {"videos": [{"type": "output", "filename": f"shot{key}.mp4"}]}
            )
            self.reply(
                {
                    key: {
                        "prompt": [
                            int(key),
                            key,
                            packet["prompt"],
                            {"client_id": packet["client_id"]},
                        ],
                        "outputs": {"17": media},
                        "status": {"status_str": "success", "completed": True},
                    }
                }
            )
        elif self.path == "/api/ps":
            self.reply({"models": []})
        else:
            self.reply({})

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/prompt":
            key = str(len(sent) + 1)
            sent[key] = json.loads(data)
            self.reply({"prompt_id": key})
        else:
            self.reply({})


for port in (8188, 11434):
    server = ThreadingHTTPServer(("127.0.0.1", port), Renderer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
desktop._write_json(
    desktop.CONFIG_PATH,
    {
        "comfyui_url": "http://127.0.0.1:8188",
        "comfyui_input": str(inputs),
        "comfyui_output": str(output),
        "local_vlm_inspection": False,
        "local_auto_correct": False,
    },
)
env = dict(
    os.environ,
    GDK_BACKEND="broadway",
    BROADWAY_DISPLAY=":23",
    GSETTINGS_BACKEND="memory",
    LIBGL_ALWAYS_SOFTWARE="1",
)
display = subprocess.Popen(["broadwayd", ":23"], env=env, stdout=subprocess.DEVNULL)


def submit(opts):
    with patch.object(threading.Thread, "start", lambda _: None):
        api = desktop.DesktopAPI()
    with (
        patch.object(api, "engine_status", return_value={"state": "ready"}),
        patch.object(
            offline_builder,
            "inspect",
            return_value={"models": {"9b": {"missing_models": []}}},
        ),
        patch.object(
            local_engine,
            "inspect",
            return_value={
                "installed": True,
                "video_models": {"a14b": {"missing_models": []}},
            },
        ),
    ):
        try:
            return api.video_scene(opts)
        finally:
            api.queue.shutdown()


def boot_until(ids):
    with (home / f"launch-{len(boots)}.log").open("w") as log:
        app = subprocess.Popen(
            ["/rc/AvatarV2"], env=env, cwd="/tmp", stdout=log, stderr=log
        )
        try:
            boots.append(os.readlink(f"/proc/{app.pid}/exe"))
            paths = [desktop.HISTORY_DIR / f"{qid}.json" for qid in ids]
            for _ in range(800):
                if all(p.is_file() for p in paths):
                    break
                if app.poll() is not None:
                    break
                time.sleep(0.1)
            records = [json.loads(p.read_text()) for p in paths]
            for r in records:
                assert r["status"] == "done", (
                    r["error"],
                    r["phase"],
                    r.get("memory_events"),
                )
            return records
        finally:
            if app.poll() is None:
                app.terminate()
            app.wait(timeout=10)


try:
    instruction = (
        "Slow camera push toward three red mugs. No people, hands or new objects."
    )
    opts = dict(
        operation="submit",
        editor="make",
        action="scene",
        shape="wide",
        shots=[instruction, "Hold the framing."],
        image=str(output / "front.png"),
        end_image=str(output / "end.png"),
        subject_references={
            "references": [
                dict(role="right_side", locked=True, path=str(output / "side.png"))
            ]
        },
    )
    removal_case = os.environ.get("VIDEO_FIXTURE") == "removal"
    if removal_case:
        from avatar_v2.scene_planner import plan_shots

        instruction = "Remove the paper sleeve from a glass jar. Reveal clear glass. Keep the jar stationary. No labels, tape, bands or new objects."
        opts["shots"] = plan_shots([instruction])["shots"]
        assert len(opts["shots"]) == 2
    # Cancel before dispatch, close the admitting process, then let the actual worker restore.
    cancelled = submit({**opts, "subject_references": None, "shots": [instruction]})
    assert cancelled["ok"], cancelled
    with patch.object(threading.Thread, "start", lambda _: None):
        control = desktop.DesktopAPI()
    cancel = control.cancel_queue_item(cancelled["queue_id"])
    control.queue.shutdown()
    assert cancel["ok"], cancel
    begin = submit(opts)
    assert begin.get("prepared_only") and begin["ok"], begin
    (ready,) = boot_until([begin["queue_id"]])
    assert len(sent) == 1
    assert (
        json.loads(
            (desktop.HISTORY_DIR / (cancelled["queue_id"] + ".json")).read_text()
        )["status"]
        == "cancelled"
    )
    opts.update(keyframe_id=begin["queue_id"])
    review = submit({**opts, "operation": "review"})
    assert review["ok"], review
    assert not submit(opts)["ok"] and len(sent) == 1
    result = submit({**opts, "approved_sha256": review["sha256"]})
    assert result["ok"], result
    records = boot_until([j["queue_id"] for j in result["queued"]])
    assert len(sent) == 3 and len({r["prompt_id"] for r in records}) == 2
    for key, r in zip(("2", "3"), records):
        graph = sent[key]["prompt"]
        assert graph["8"]["inputs"]["text"] == opts["shots"][int(key) - 2]
        negative = graph["9"]["inputs"]["text"]
        if removal_case:
            assert "labels, tape, bands, new objects" in negative
            if key == "3":
                assert "Remove the paper sleeve" not in graph["8"]["inputs"]["text"]
                assert "clear glass" in graph["8"]["inputs"]["text"]
        else:
            assert "people, hands, new objects" in negative
        loads = [n for n in graph.values() if n["class_type"] == "LoadImage"]
        assert len(loads) == (1 if key == "2" else 2)
        assert r["renderer_finality"]["echoed_graph_verified"]
        checks = r["verification_record"]["reference_requirements"]
        assert any(c["role"] == "end_keyframe" for c in checks) == (key == "3")
        assert r["scene_provenance"]["graph_inputs"]["INIT_IMAGE"] == next(
            c["asset_fingerprint"] for c in checks if c["role"] == "start_frame"
        )
    chain = records[1]["submitted_params"]["staged_references"]["INIT_IMAGE"]
    assert hashlib.sha256(Path(chain).read_bytes()).hexdigest() != review["sha256"]
    joined = next(
        p for p in records[-1]["outputs"] if Path(p).name.startswith("scene_")
    )
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,nb_frames",
            "-of",
            "json",
            joined,
        ]
    )
    media = json.loads(probe)["streams"][0]
    assert (media["width"], media["height"], int(media["nb_frames"])) == (
        832,
        480,
        161,
    ), media
    print(
        json.dumps(
            dict(
                executables=boots,
                graph_sha=[
                    r["effective_contract"]["resolved_graph_sha256"]
                    for r in [ready, *records]
                ],
                keyframe_hash=review["sha256"],
                post_count=len(sent),
                joined=media,
            ),
            indent=2,
        )
    )
    (home / "http-graphs.json").write_text(json.dumps(sent, indent=2))
finally:
    display.terminate()
    display.wait(timeout=5)
