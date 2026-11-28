"""Run the candidate's built-in UI self-test and preserve the observed result."""
import json
import os
from pathlib import Path
import subprocess
import time

home = Path.home()
assert home == Path("/home/test")
receipt = Path(os.environ["AVATAR_V2_HOME"]) / "ui_test_report.json"
env = dict(os.environ, GDK_BACKEND="broadway", BROADWAY_DISPLAY=":23", GSETTINGS_BACKEND="memory",
           LIBGL_ALWAYS_SOFTWARE="1", AVATAR_V2_UITEST="1", AVATAR_V2_CANDIDATE_DIR="/rc")
display = subprocess.Popen(["broadwayd", ":23"], env=env, stdout=subprocess.DEVNULL)
try:
    with (home / "ui.log").open("w") as log:
        app = subprocess.Popen(["/src/scripts/launch_avatar_v2.sh"], env=env, cwd="/tmp", stdout=log, stderr=log)
        try:
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline and app.poll() is None and not receipt.exists():
                time.sleep(0.1)
            assert app.poll() is None and receipt.is_file(), (home / "ui.log").read_text()
            report = json.loads(receipt.read_text())[-1]
            report["proc_exe"] = os.readlink(f"/proc/{app.pid}/exe")
            print(json.dumps(report, indent=2))
            assert report["proc_exe"] == "/rc/AvatarV2"
            assert not report.get("fatal") and not report["js_errors"]
            assert len(report["views"]) == 4 and all(report["views"].values())
            assert len(report["recipes"]) == 7 and all(recipe["shown"] for recipe in report["recipes"].values())
            assert all(report["checks"][k] for k in ("viewer_opens", "viewer_next", "viewer_escape",
                                                     "missing_video_refused", "missing_image_refused",
                                                     "state_ok", "library_ok", "settings_limits"))
        finally:
            app.terminate()
            app.wait(timeout=8)
finally:
    display.terminate()
    display.wait(timeout=5)
