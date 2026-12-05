"""Tests for Clip-to-Scene Studio: local ffprobe/ffmpeg inspection, staging, planning, F10/R-1, and guards."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from avatar_v2 import clip_to_scene, desktop, local_engine, offline_builder as ob
from avatar_v2 import resource_monitor as rm
from avatar_v2.integrity import sha256_file
from avatar_v2.js_bridge import JS_API_METHODS, JsBridge

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="ffmpeg/ffprobe required for Clip-to-Scene video tests",
)


def _make_video(
    path: Path,
    *,
    duration_s: float = 2.0,
    size: str = "320x240",
    fps: int = 16,
    with_audio: bool = False,
) -> Path:
    suffix = path.suffix.lower()
    if suffix == ".webm":
        vcodec = ["-c:v", "libvpx", "-b:v", "200k"]
        acodec = ["-c:a", "libvorbis"]
    else:
        vcodec = ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        acodec = ["-c:a", "aac"]

    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={duration_s}",
    ]
    if with_audio:
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_s}"])
    cmd.extend(vcodec)
    if with_audio:
        cmd.extend(acodec)
    cmd.extend(["-shortest", str(path)])
    subprocess.run(cmd, check=True, timeout=60)
    return path


def _isolate_desktop(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    app_home = tmp_path / "avatar_home"
    app_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(desktop, "APP_HOME", app_home)
    monkeypatch.setattr(desktop, "CONFIG_PATH", app_home / "desktop.json")
    monkeypatch.setattr(desktop, "RUNS_DIR", app_home / "runs")
    monkeypatch.setattr(desktop, "IMPORTS_DIR", app_home / "imports")
    monkeypatch.setattr(desktop, "VOICEOVER_DIR", app_home / "voiceovers")
    monkeypatch.setattr(desktop, "HISTORY_DIR", app_home / "history")
    monkeypatch.setattr(desktop, "QUEUE_DIR", app_home / "queue")
    monkeypatch.setattr(desktop, "MANAGED_ASSETS_PATH", app_home / "managed_assets.json")
    return app_home


def _patch_healthy_resources(
    monkeypatch: pytest.MonkeyPatch,
    *,
    ram_mb: int = 24576,
    free_gb: float = 120.0,
    vram_free_mb: int = 7680,
    temp_c: int | None = 48,
) -> None:
    def fake_host(process_pid=None):
        return rm.HostMemoryStats(
            ram_total_mb=65536,
            ram_available_mb=ram_mb,
            ram_available_pct=round((ram_mb / 65536) * 100.0, 2),
            swap_total_mb=8192,
            swap_used_mb=0,
            swap_used_pct=0.0,
            psi_some_avg10=0.0,
            psi_full_avg10=0.0,
        )

    def fake_storage(path=None):
        tier = "emergency_stop" if free_gb < 15.0 else ("warning" if free_gb < 30.0 else "normal")
        return rm.StorageStatus(path=str(path or "/"), total_gb=500.0, free_gb=free_gb, tier=tier)

    def fake_gpu(**_kwargs):
        return [
            rm.GPUTelemetry(
                index=0,
                name="Test RTX 4070",
                used_mb=max(0, 8192 - vram_free_mb),
                total_mb=8192,
                free_mb=vram_free_mb,
                temp_c=temp_c,
                util_pct=5,
            )
        ]

    monkeypatch.setattr(rm, "query_host_memory", fake_host)
    monkeypatch.setattr(clip_to_scene, "query_host_memory", fake_host)
    monkeypatch.setattr(rm, "query_storage_status", fake_storage)
    monkeypatch.setattr(rm, "query_gpu_telemetry", fake_gpu)
    monkeypatch.setattr(clip_to_scene, "query_gpu_telemetry", fake_gpu)


def _patch_models_installed(monkeypatch: pytest.MonkeyPatch, api: desktop.DesktopAPI, *, wan_installed: bool = True, flux_installed: bool = True) -> None:
    monkeypatch.setattr(api, "engine_status", lambda: {"ok": True, "state": "ready", "message": "ready"})
    monkeypatch.setattr(
        local_engine,
        "inspect",
        lambda settings: {
            "installed": True,
            "missing_models": [] if wan_installed else ["Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"],
            "comfyui_dir": "/tmp/fake_comfy_clip_test",
            "workflow_present": True,
            "video_models": {
                "a14b": {
                    "id": "a14b",
                    "label": "Wan 2.2 A14B Q4 Lightning",
                    "minutes": 6,
                    "missing_models": [] if wan_installed else ["Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf"],
                    "installed": wan_installed,
                },
                "5b": {
                    "id": "5b",
                    "label": "Wan 2.2 5B Turbo",
                    "minutes": 5,
                    "missing_models": [] if wan_installed else ["Wan2_2-TI2V-5B-Turbo-Q5_K_M.gguf"],
                    "installed": wan_installed,
                },
            },
        },
    )
    monkeypatch.setattr(
        ob,
        "inspect",
        lambda settings: {
            "installed": True,
            "models": {
                "9b": {
                    "id": "9b",
                    "label": "FLUX.2 Klein 9B",
                    "missing_models": [] if flux_installed else ["flux-2-klein-base-9b-Q4_K_M.gguf"],
                    "installed": flux_installed,
                }
            },
        },
    )


def test_probe_and_stage_all_supported_containers_and_preserve_originals(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    for ext, with_audio in [(".mp4", True), (".mov", False), (".webm", False), (".mkv", True)]:
        clip = _make_video(tmp_path / f"sample{ext}", duration_s=2.0, size="320x180", with_audio=with_audio)
        before_bytes = clip.read_bytes()
        before_sha = sha256_file(clip)
        before_mtime = clip.stat().st_mtime_ns

        info = clip_to_scene.probe_video_clip(clip)
        assert info["ok"] is True
        assert info["width"] == 320 and info["height"] == 180
        assert 1.5 <= info["duration_s"] <= 2.5
        assert info["has_audio"] is with_audio
        assert info["recommended_shape"] == "wide"
        assert info["source_sha256"] == before_sha

        staged = clip_to_scene.stage_clip_keyframes(info, staging_root=staging)
        assert staged["thumbnail_data_url"].startswith("data:image/jpeg;base64,")
        kfs = staged["keyframes"]
        assert len(kfs) >= 2
        assert kfs[0]["role"] == "start" and kfs[-1]["role"] == "end"
        for kf in kfs:
            kp = Path(kf["path"])
            assert kp.is_file()
            assert sha256_file(kp) == kf["sha256"]
            assert kf["preview_data_url"].startswith("data:image/jpeg;base64,")

        manifest_path = Path(staged["manifest_path"])
        assert manifest_path.is_file()
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["source_sha256"] == before_sha
        assert len(manifest["keyframes"]) == len(kfs)

        # Original file must be byte-for-byte untouched
        assert clip.read_bytes() == before_bytes
        assert clip.stat().st_mtime_ns == before_mtime


def test_probe_rejects_over_60s_corrupt_empty_and_unsupported(tmp_path: Path) -> None:
    # > 60s video (fast 2 fps 64x64 encode takes <0.5s)
    long_clip = _make_video(tmp_path / "too_long.mp4", duration_s=62.0, size="64x64", fps=2)
    with pytest.raises(ValueError, match="maximum supported duration is 60 seconds"):
        clip_to_scene.probe_video_clip(long_clip)

    # Empty file
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        clip_to_scene.probe_video_clip(empty)

    # Unsupported suffix
    bad_ext = tmp_path / "clip.avi"
    bad_ext.write_bytes(b"not supported")
    with pytest.raises(ValueError, match="Unsupported video format"):
        clip_to_scene.probe_video_clip(bad_ext)

    # Corrupt MP4
    corrupt = tmp_path / "corrupt.mp4"
    corrupt.write_bytes(b"definitely not a valid mp4 stream" * 20)
    with pytest.raises(ValueError, match="failed validation"):
        clip_to_scene.probe_video_clip(corrupt)


def test_native_file_and_folder_picker_and_zero_gpu_preview(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _isolate_desktop(monkeypatch, tmp_path)
    _patch_healthy_resources(monkeypatch)
    folder = tmp_path / "user_videos"
    folder.mkdir()
    vid_a = _make_video(folder / "clip_a.mp4", duration_s=2.0, size="240x320", with_audio=True)
    vid_b = _make_video(folder / "clip_b.mkv", duration_s=1.5, size="320x180", with_audio=False)
    (folder / "notes.txt").write_text("ignore me", encoding="utf-8")

    api = desktop.DesktopAPI()
    api.queue.shutdown()
    try:
        bridge = JsBridge(api)
        assert "clip_to_scene" in JS_API_METHODS

        # Unauthorized path refused across page bridge (RC-03)
        denied = bridge.clip_to_scene({"operation": "inspect", "source_path": str(vid_a)})
        assert denied["ok"] is False
        assert "not selected" in denied["error"].lower()

        # Native file picker authorizes video, returns thumbnail, preview URL, metadata, keyframes & plan without GPU
        monkeypatch.setattr(api, "choose_files", lambda kind, multiple=False, directory="": [str(vid_a)] if kind == "video" else [])
        picked = bridge.clip_to_scene({"operation": "pick_file", "mode": "recreate"})
        assert picked["ok"] is True, picked
        assert picked["cancelled"] is False
        assert picked["clip"]["source_name"] == "clip_a.mp4"
        assert picked["clip"]["has_audio"] is True
        assert picked["clip"]["recommended_shape"] == "tall"
        assert picked["clip"]["thumbnail_data_url"].startswith("data:image/jpeg;base64,")
        assert picked["preview_url"].startswith("http://127.0.0.1:")
        assert picked["plan"]["mode"] == "recreate"
        assert picked["plan"]["segment_frames"] == 81
        assert picked["plan"]["segment_fps"] == 16

        # Native folder picker discovers MP4 & MKV, ignores notes.txt, and authorizes them for inspection
        monkeypatch.setattr(api, "choose_folder", lambda directory="": str(folder))
        folder_res = bridge.clip_to_scene({"operation": "pick_folder"})
        assert folder_res["ok"] is True
        names = [c["name"] for c in folder_res["clips"]]
        assert names == ["clip_a.mp4", "clip_b.mkv"]

        inspected_b = bridge.clip_to_scene({"operation": "inspect", "source_path": str(vid_b), "mode": "continue"})
        assert inspected_b["ok"] is True
        assert inspected_b["clip"]["source_name"] == "clip_b.mkv"
        assert inspected_b["plan"]["mode"] == "continue"

        # Output folder picker authorizes custom output folder
        out_dir = tmp_path / "custom_out"
        out_dir.mkdir()
        monkeypatch.setattr(api, "choose_folder", lambda directory="": str(out_dir))
        out_res = bridge.clip_to_scene({"operation": "pick_output_folder"})
        assert out_res["ok"] is True
        assert out_res["output_dir"] == str(out_dir.resolve())
    finally:
        api._close_media_server()


def test_all_three_modes_editable_shot_plans_and_honesty_notices(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _isolate_desktop(monkeypatch, tmp_path)
    _patch_healthy_resources(monkeypatch)
    vid = _make_video(tmp_path / "scene_ref.mp4", duration_s=4.0, size="320x180", with_audio=False)

    api = desktop.DesktopAPI()
    api.queue.shutdown()
    _patch_models_installed(monkeypatch, api)
    try:
        staged = clip_to_scene.stage_clip_keyframes(
            clip_to_scene.probe_video_clip(vid),
            staging_root=desktop.APP_HOME / "clip_staging",
        )

        # 1. Recreate (without changes -> direct start+end Wan conditioning; with changes -> FLUX multi-ref prep)
        plan_rec_direct = clip_to_scene.build_clip_shot_plan(api, staged, {"mode": "recreate", "shot_count": 2})
        assert plan_rec_direct["conditioning"]["use_flux_preparation"] is False
        assert plan_rec_direct["conditioning"]["start_keyframe"]["role"] == "start"
        assert plan_rec_direct["conditioning"]["end_keyframe"]["role"] == "end"
        assert len(plan_rec_direct["shots"]) == 2
        assert plan_rec_direct["planned_duration_s"] == pytest.approx(10.12, abs=0.05)
        assert "pixel-identical" in plan_rec_direct["honesty_note"].lower()

        plan_rec_changed = clip_to_scene.build_clip_shot_plan(
            api,
            staged,
            {"mode": "recreate", "changes": "warmer sunset lighting", "shots": ["Custom shot 1 prompt", "Custom shot 2 prompt"]},
        )
        assert plan_rec_changed["conditioning"]["use_flux_preparation"] is True
        assert len(plan_rec_changed["conditioning"]["flux_keyframes"]) >= 2
        assert [s["prompt"] for s in plan_rec_changed["shots"]] == ["Custom shot 1 prompt", "Custom shot 2 prompt"]
        assert plan_rec_changed["plan_sha256"] != plan_rec_direct["plan_sha256"]

        # 2. Continue -> anchors Shot 1 directly to end keyframe, no LAST_FRAME pin
        plan_cont = clip_to_scene.build_clip_shot_plan(api, staged, {"mode": "continue", "shot_count": 3})
        assert plan_cont["conditioning"]["use_flux_preparation"] is False
        assert plan_cont["conditioning"]["start_keyframe"]["role"] == "end"
        assert plan_cont["conditioning"]["end_keyframe"] is None
        assert len(plan_cont["shots"]) == 3
        assert all(s["frames"] == 81 and s["fps"] == 16 for s in plan_cont["shots"])

        # 3. Before -> FLUX starter + final shot LAST_FRAME anchored to reference start keyframe
        plan_before = clip_to_scene.build_clip_shot_plan(api, staged, {"mode": "before", "shot_count": 2})
        assert plan_before["conditioning"]["use_flux_preparation"] is True
        assert plan_before["conditioning"]["end_keyframe"]["role"] == "start"
        assert plan_before["conditioning"]["flux_keyframes"][0]["role"] == "start"
        assert len(plan_before["shots"]) == 2
    finally:
        api._close_media_server()


def test_explicit_approval_f10_two_phase_and_no_paid_cloud(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _isolate_desktop(monkeypatch, tmp_path)
    _patch_healthy_resources(monkeypatch)
    vid = _make_video(tmp_path / "approve_ref.mp4", duration_s=2.0, size="320x180")
    out_dir = tmp_path / "clip_outputs"
    out_dir.mkdir()

    api = desktop.DesktopAPI()
    api.queue.shutdown()
    _patch_models_installed(monkeypatch, api)
    try:
        bridge = JsBridge(api)
        monkeypatch.setattr(api, "choose_files", lambda kind, multiple=False, directory="": [str(vid)])
        monkeypatch.setattr(api, "choose_folder", lambda directory="": str(out_dir))
        picked = bridge.clip_to_scene({"operation": "pick_file", "mode": "continue", "shot_count": 2})
        assert picked["ok"] is True
        out_pick = bridge.clip_to_scene({"operation": "pick_output_folder"})
        assert out_pick["ok"] is True

        planned = bridge.clip_to_scene({
            "operation": "plan",
            "source_path": str(vid),
            "mode": "continue",
            "shot_count": 2,
            "output_dir": str(out_dir),
        })
        plan = planned["plan"]
        assert plan["readiness"]["can_dispatch_now"] is True

        # 1. Missing F10 submission ID refused at JsBridge boundary
        no_sid = bridge.clip_to_scene({
            "operation": "submit",
            "source_path": str(vid),
            "mode": "continue",
            "shot_count": 2,
            "output_dir": str(out_dir),
            "approved": True,
            "approved_plan_sha256": plan["plan_sha256"],
        })
        assert no_sid["ok"] is False
        assert no_sid["code"] == "submission_id_required"

        # 2. Unapproved submission refused (0 items queued)
        sid_unapp = "c1000000000000000000000000000001"
        unapp = bridge.clip_to_scene(
            {"operation": "submit", "source_path": str(vid), "mode": "continue", "shot_count": 2, "approved": False},
            {"__submission__": sid_unapp},
        )
        assert unapp["ok"] is False
        assert "approve" in unapp["error"].lower()
        assert api.queue.list() == []

        # 3. Stale plan hash (after edit) refused
        sid_stale = "c2000000000000000000000000000002"
        stale = bridge.clip_to_scene(
            {
                "operation": "submit",
                "source_path": str(vid),
                "mode": "continue",
                "shot_count": 2,
                "output_dir": str(out_dir),
                "approved": True,
                "approved_plan_sha256": "0" * 64,
            },
            {"__submission__": sid_stale},
        )
        assert stale["ok"] is False
        assert "changed since review" in stale["error"].lower()

        # 4. Paid cloud provider request refused
        sid_cloud = "c3000000000000000000000000000003"
        cloud = bridge.clip_to_scene(
            {
                "operation": "submit",
                "source_path": str(vid),
                "mode": "continue",
                "shot_count": 2,
                "provider": "runway",
                "approved": True,
                "approved_plan_sha256": plan["plan_sha256"],
            },
            {"__submission__": sid_cloud},
        )
        assert cloud["ok"] is False
        assert "paid cloud" in cloud["error"].lower()

        # 5. Valid approved submission enters F10/R-1 two-phase awaiting_receipt -> confirm_submission
        sid_ok = "c4000000000000000000000000000004"
        sub = bridge.clip_to_scene(
            {
                "operation": "submit",
                "source_path": str(vid),
                "mode": "continue",
                "shot_count": 2,
                "shots": [s["prompt"] for s in plan["shots"]],
                "video_model": plan["video_model"],
                "photo_model": plan["photo_model"],
                "shape": plan["shape"],
                "use_flux_preparation": plan["use_flux_preparation"],
                "output_dir": str(out_dir),
                "approved": True,
                "approved_plan_sha256": plan["plan_sha256"],
            },
            {"__submission__": sid_ok},
        )
        assert sub["ok"] is True, sub
        assert sub["total_credits"] == 0
        assert sub["local_only"] is True
        assert sub["shots"] == 2
        assert sub["submission"]["state"] == "awaiting_receipt"
        receipt = sub["submission"]["receipt"]
        assert receipt

        # Verify SQLite has NO activation row before confirm_submission!
        db_path = desktop.QUEUE_DIR / "admissions.sqlite3"
        with sqlite3.connect(str(db_path)) as conn:
            assert conn.execute("SELECT * FROM dispatch_activations").fetchall() == []

        # Confirm receipt -> activates batch cleanly
        confirmed = bridge.confirm_submission(sid_ok, receipt)
        assert confirmed["ok"] is True
        assert confirmed["state"] == "accepted"
        assert confirmed["activation_recorded"] is True
        with sqlite3.connect(str(db_path)) as conn:
            assert len(conn.execute("SELECT * FROM dispatch_activations").fetchall()) == 1

        # Verify durable clip_provenance, 81f/16fps contract, and custom output_dir on queued items
        with api.queue._lock:
            queued_items = list(api.queue._items)
        assert len(queued_items) == 2
        assert queued_items[0].chain_from_previous is False
        assert queued_items[1].chain_from_previous is True
        for item in queued_items:
            assert item.provider_config.provider == "comfyui"
            assert int(item.job.asset_map["WAN_LENGTH"]) == 81
            assert int(item.runtime["requested_params"]["frames"]) == 81
            assert item.job.shot.fps == 16
            assert item.archive_dir == str(out_dir.resolve())
            cp = item.runtime.get("clip_provenance")
            assert cp is not None
            assert cp["source_sha256"] == picked["clip"]["source_sha256"]
            assert cp["mode"] == "continue"
            assert cp["plan_sha256"] == plan["plan_sha256"]
    finally:
        api._close_media_server()


@pytest.mark.parametrize(
    "case_name,kwargs,expected_fragment",
    [
        ("missing_models", {"wan_installed": False}, "missing required local model"),
        ("insufficient_ram", {"ram_mb": 4096}, "insufficient available ram"),
        ("insufficient_storage", {"free_gb": 8.0}, "protected reserve"),
        ("unsafe_gpu_temp", {"temp_c": 86}, "emergency thermal"),
        ("missing_gpu_temp", {"temp_c": None}, "temperature telemetry is unavailable"),
    ],
)
def test_truthful_refusal_on_models_ram_storage_and_thermal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    case_name: str,
    kwargs: dict[str, Any],
    expected_fragment: str,
) -> None:
    _isolate_desktop(monkeypatch, tmp_path)
    wan_ok = kwargs.pop("wan_installed", True)
    _patch_healthy_resources(monkeypatch, **kwargs)
    vid = _make_video(tmp_path / f"guard_{case_name}.mp4", duration_s=2.0, size="320x180")

    api = desktop.DesktopAPI()
    api.queue.shutdown()
    _patch_models_installed(monkeypatch, api, wan_installed=wan_ok)
    try:
        bridge = JsBridge(api)
        monkeypatch.setattr(api, "choose_files", lambda kind, multiple=False, directory="": [str(vid)])
        picked = bridge.clip_to_scene({"operation": "pick_file", "mode": "continue"})
        assert picked["ok"] is True
        plan = picked["plan"]
        assert plan["readiness"]["can_dispatch_now"] is False

        sid = "c5000000000000000000000000000005"
        res = bridge.clip_to_scene(
            {
                "operation": "submit",
                "source_path": str(vid),
                "mode": "continue",
                "shots": [s["prompt"] for s in plan["shots"]],
                "video_model": plan["video_model"],
                "photo_model": plan["photo_model"],
                "shape": plan["shape"],
                "use_flux_preparation": plan["use_flux_preparation"],
                "approved": True,
                "approved_plan_sha256": plan["plan_sha256"],
            },
            {"__submission__": sid},
        )
        assert res["ok"] is False
        assert expected_fragment in res["error"].lower(), res
        assert api.queue.list() == []
    finally:
        api._close_media_server()


def test_dispatch_time_thermal_and_vram_refusal_produce_zero_renderer_posts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Even if preflight passed at 48°C, temperature rising to 86°C or VRAM dropping before dispatch yields 0 POSTs."""
    _isolate_desktop(monkeypatch, tmp_path)
    state = {"temp_c": 48, "vram_free_mb": 7680}

    def dyn_gpu(**_kwargs):
        return [
            rm.GPUTelemetry(
                index=0,
                name="Test RTX 4070",
                used_mb=8192 - state["vram_free_mb"],
                total_mb=8192,
                free_mb=state["vram_free_mb"],
                temp_c=state["temp_c"],
                util_pct=5,
            )
        ]

    _patch_healthy_resources(monkeypatch)
    monkeypatch.setattr(rm, "query_gpu_telemetry", dyn_gpu)
    monkeypatch.setattr(clip_to_scene, "query_gpu_telemetry", dyn_gpu)

    posts: list[str] = []

    class FakeComfy(BaseHTTPRequestHandler):
        def _reply(self, data: dict):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(data).encode("utf-8"))

        def do_GET(self):
            if self.path == "/api/ps":
                self._reply({"models": []})
            else:
                self._reply({"system": {"os": "posix"}, "devices": []})

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            if n:
                self.rfile.read(n)
            if self.path == "/prompt":
                posts.append(self.path)
            self._reply({"prompt_id": "should-never-happen"})

        def log_message(self, *_args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeComfy)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"

    try:
        desktop._write_json(desktop.CONFIG_PATH, {
            "comfyui_url": url,
            "comfyui_output": str(tmp_path),
            "vision_classifier_url": url,
        })
        vid = _make_video(tmp_path / "dispatch_guard.mp4", duration_s=1.5, size="320x180")
        api = desktop.DesktopAPI()
        api.queue.shutdown()
        _patch_models_installed(monkeypatch, api)
        bridge = JsBridge(api)
        monkeypatch.setattr(api, "choose_files", lambda kind, multiple=False, directory="": [str(vid)])
        picked = bridge.clip_to_scene({"operation": "pick_file", "mode": "continue"})
        plan = picked["plan"]

        # Submit while cool (48°C) and confirm
        sid = "c6000000000000000000000000000006"
        sub = bridge.clip_to_scene(
            {
                "operation": "submit",
                "source_path": str(vid),
                "mode": "continue",
                "shots": [s["prompt"] for s in plan["shots"]],
                "video_model": plan["video_model"],
                "photo_model": plan["photo_model"],
                "shape": plan["shape"],
                "use_flux_preparation": plan["use_flux_preparation"],
                "approved": True,
                "approved_plan_sha256": plan["plan_sha256"],
            },
            {"__submission__": sid},
        )
        assert sub["ok"] is True
        conf = bridge.confirm_submission(sid, sub["submission"]["receipt"])
        assert conf["ok"] is True

        with api.queue._lock:
            item = api.queue._items[0]

        # Temperature spikes to 86°C before dispatch -> RenderQueue._execute refuses with 0 POSTs!
        state["temp_c"] = 86
        with pytest.raises(RuntimeError, match="thermal"):
            api.queue._execute(item)
        assert posts == []

        # Cool back to 48°C, reset planner guard, drop VRAM below cold floor -> refuses with 0 POSTs!
        api.queue.resource_planner = clip_to_scene.ResourcePlanner()
        state["temp_c"] = 48
        state["vram_free_mb"] = 1500
        with pytest.raises(RuntimeError, match="(VRAM|headroom|memory|free)"):
            api.queue._execute(item)
        assert posts == []
    finally:
        api._close_media_server()
        srv.shutdown()


def test_before_mode_two_stage_flux_to_wan_binds_start_keyframe_as_last_frame(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _isolate_desktop(monkeypatch, tmp_path)
    _patch_healthy_resources(monkeypatch)
    vid = _make_video(tmp_path / "before_ref.mp4", duration_s=2.0, size="320x180")

    api = desktop.DesktopAPI()
    api.queue.shutdown()
    _patch_models_installed(monkeypatch, api)
    try:
        bridge = JsBridge(api)
        monkeypatch.setattr(api, "choose_files", lambda kind, multiple=False, directory="": [str(vid)])
        picked = bridge.clip_to_scene({"operation": "pick_file", "mode": "before", "shot_count": 2})
        assert picked["ok"] is True
        plan = picked["plan"]
        assert plan["use_flux_preparation"] is True
        start_kf = picked["clip"]["keyframes"][0]
        assert plan["conditioning"]["end_keyframe"]["sha256"] == start_kf["sha256"]

        sid = "c7000000000000000000000000000007"
        sub = bridge.clip_to_scene(
            {
                "operation": "submit",
                "source_path": str(vid),
                "mode": "before",
                "shot_count": 2,
                "shots": [s["prompt"] for s in plan["shots"]],
                "video_model": plan["video_model"],
                "photo_model": plan["photo_model"],
                "shape": plan["shape"],
                "use_flux_preparation": True,
                "approved": True,
                "approved_plan_sha256": plan["plan_sha256"],
            },
            {"__submission__": sid},
        )
        assert sub["ok"] is True, sub
        assert sub["photo_first"] is True
        conf = bridge.confirm_submission(sid, sub["submission"]["receipt"])
        assert conf["ok"] is True

        with api.queue._lock:
            starter_item = api.queue._items[0]
        assert starter_item.workflow == "builtin:flux2_txt2img"
        fs = starter_item.runtime.get("forge_scene") or {}
        assert fs["end_image_sha256"] == start_kf["sha256"]
        assert Path(fs["staged_end_image"]).is_file()
        assert fs["clip_provenance"]["mode"] == "before"
        assert starter_item.runtime["clip_provenance"]["source_sha256"] == picked["clip"]["source_sha256"]
    finally:
        api._close_media_server()


def test_clip_to_scene_ui_entry_and_controls_present() -> None:
    html = (Path(__file__).parents[1] / "avatar_v2" / "ui" / "index.html").read_text(encoding="utf-8")
    assert 'data-view="clip"' in html and "Clip-to-Scene" in html
    assert 'id="view-clip"' in html
    for mode in ("recreate", "continue", "before"):
        assert f'data-clip-mode="{mode}"' in html
    for elem in (
        'id="clipPickFileBtn"',
        'id="clipPickFolderBtn"',
        'id="clipVideoPreview"',
        'id="clipThumbImg"',
        'id="clipKeyframes"',
        'id="clipShotsEditor"',
        'id="clipApproveCheck"',
        'id="clipSubmitBtn"',
        'id="clipAttention"',
    ):
        assert elem in html
    assert "submitWork((p,m)=>window.pywebview.api.clip_to_scene(p,m)" in html
