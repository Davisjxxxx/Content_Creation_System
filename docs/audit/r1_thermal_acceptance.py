"""Check a packaged Linux Avatar worker's thermal admission, without a GPU or network.

Run with the build Python from the reviewed source checkout:
  python docs/audit/r1_thermal_acceptance.py /path/to/AvatarV2.bundle
Requires Bubblewrap, Broadway, and the existing desktop dependencies.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def isolated_case(mode):
    # Use the reviewed source to create a disposable, authorized queued job.
    # Only the frozen executable runs the worker. The fixture stops at the POST boundary.
    from avatar_v2 import desktop

    posts = []

    class Renderer(BaseHTTPRequestHandler):
        def reply(self, data):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            if self.path == "/api/ps":
                self.reply({"models": []})
            else:
                self.reply({"system": {"os": "posix"}, "devices": []})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if self.path == "/prompt":
                posts.append(self.path)
            self.reply({"prompt_id": "audit-1"})

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Renderer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    output = Path.home() / "output"
    output.mkdir()
    desktop._write_json(desktop.CONFIG_PATH, {
        "comfyui_url": url, "comfyui_output": str(output), "vision_classifier_url": url,
    })
    api = desktop.DesktopAPI()
    api.queue.shutdown()
    reply = api.queue_render({
        "shot": {"engine_preference": "custom", "width": 512, "height": 512, "duration_s": 1, "fps": 8},
        "workflow": "/rc/_internal/workflows/animatediff_sd15_api.json",
        "advanced": {"CHECKPOINT": "test.safetensors", "MOTION_MODEL": "motion.ckpt",
                     "BETA_SCHEDULE": "autoselect", "SAMPLER_NAME": "euler", "SCHEDULER": "normal"},
        "output_dir": str(output),
    })
    assert reply["ok"], reply
    history = desktop.HISTORY_DIR / (reply["queue_id"] + ".json")
    env = dict(os.environ, GDK_BACKEND="broadway", BROADWAY_DISPLAY=":26",
               GSETTINGS_BACKEND="memory", LIBGL_ALWAYS_SOFTWARE="1",
               WEBKIT_DISABLE_COMPOSITING_MODE="1")
    env.pop("PYTHONPATH", None)
    with subprocess.Popen(["broadwayd", ":26"], env=env) as display:
        try:
            time.sleep(0.5)
            with subprocess.Popen(["/rc/AvatarV2"], env=env) as worker:
                try:
                    deadline = time.monotonic() + 30
                    while time.monotonic() < deadline:
                        assert worker.poll() is None, worker.returncode
                        if posts or history.exists():
                            break
                        time.sleep(0.1)
                    assert os.readlink(f"/proc/{worker.pid}/exe") == "/rc/AvatarV2"
                    item = json.loads(history.read_bytes()) if history.exists() else {}
                    print(json.dumps({"temperature_C": int(mode), "posts": len(posts),
                                      "worker_error": item.get("error")}), flush=True)
                    if mode == "48":
                        assert len(posts) == 1, "healthy control did not reach renderer"
                    else:
                        assert not posts, "emergency-temperature job reached renderer"
                        assert "therm" in str(item.get("error")).lower(), "thermal refusal missing"
                finally:
                    worker.terminate()
        finally:
            display.terminate()
            server.shutdown()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    bundle = args.bundle.resolve(strict=True)
    assert (bundle / "AvatarV2").is_file()
    # Bind just the code resources used by the API and a private test home.
    root = Path.cwd()
    assert (root / "avatar_v2/desktop.py").is_file()
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "nvidia-smi"
        fixture.write_text(
            '#!/bin/sh\ncase "$1" in\n'
            '  *temperature.gpu*) echo "0, Test GPU, 512, 8192, 7680, $TEST_TEMP, 0";;\n'
            '  --query-gpu=index,name,memory.used,memory.total) echo "0, Test GPU, 512, 8192";;\n'
            '  --query-gpu=memory.used,memory.free) echo "512, 7680";;\n'
            '  --query-compute-apps=*) exit 0;;\n'
            '  *) exit 1;;\nesac\n')
        fixture.chmod(0o755)
        for mode in ("48", "86"):
            cmd = [shutil.which("bwrap"), "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
                   "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc",
                   "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
                   "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
                   "--ro-bind", "/sys", "/sys", "--tmpfs", "/run", "--tmpfs", "/tmp",
                   "--tmpfs", "/home/test", "--tmpfs", "/runtime",
                   "--ro-bind", str(bundle), "/rc", "--ro-bind", sys.prefix, "/venv",
                   "--ro-bind", str(root / "avatar_v2"), "/src/avatar_v2",
                   "--ro-bind", str(fixture), "/bin-fixture/nvidia-smi",
                   "--ro-bind", str(Path(__file__).resolve()), "/audit.py",
                   "--chdir", "/tmp", "--setenv", "HOME", "/home/test", "--setenv", "LANG", "C.UTF-8",
                   "--setenv", "XDG_RUNTIME_DIR", "/runtime", "--setenv", "TEST_TEMP", mode,
                   "--setenv", "PATH", "/bin-fixture:/venv/bin:/usr/bin:/bin",
                   "--setenv", "PYTHONPATH", "/src", "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
                   "/venv/bin/python", "/audit.py"]
            subprocess.run(cmd, check=True)


if __name__ == "__main__":
    if Path(__file__) == Path("/audit.py") and Path.home() == Path("/home/test"):
        isolated_case(os.environ["TEST_TEMP"])
    else:
        main()
