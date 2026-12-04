"""Thermal Admission P1 acceptance tests (remediation for Gemini R-1 audit blocker).

Verifies fresh emergency-thermal admission (TEMP_EMERGENCY_C = 84°C) immediately
before local GPU renderer submission for EVERY local GPU workflow — registered or
unrecognized — using controlled telemetry and loopback HTTP renderers only.
No physical GPU heating and no paid-provider calls.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from avatar_v2 import resource_monitor
from avatar_v2.gpu_memory import GPUMemoryManager
from avatar_v2.models import AvatarManifest, ProviderConfig, RenderJob, ShotSpec, SubjectSpec
from avatar_v2.providers import runway as runway_api
from avatar_v2.render_queue import QueuedRender, RenderQueue
from avatar_v2.resource_monitor import (
    GPUTelemetry,
    HostMemoryStats,
    ResourceGuard,
    ResourceSnapshot,
    StorageCheck,
    StorageStatus,
    TEMP_EMERGENCY_C,
    measured_gpu_temperature,
    parse_nvidia_smi_telemetry,
)
from avatar_v2.resource_planner import ResourcePlanner, WorkloadRequest

REPO_ROOT = Path(__file__).resolve().parents[1]
ANIMATEDIFF_SD15 = str(REPO_ROOT / "workflows" / "animatediff_sd15_api.json")
ANIMATEDIFF_SDXL = str(REPO_ROOT / "workflows" / "animatediff_sdxl_api.json")
WAN_14B_WORKFLOW = str(REPO_ROOT / "workflows" / "wan22_i2v_14b_gguf_api.json")


class _LoopbackComfyServer:
    """Minimal loopback ComfyUI + Ollama HTTP double that counts real /prompt POSTs."""

    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.prompt_posts: list[dict[str, Any]] = []
        self.free_posts: int = 0
        self.health_fail_once: bool = False
        self._prompt_seq = 0
        outer = self

        # Create valid output fixtures on disk so ComfyUIProvider can complete when admitted.
        self.png_name = "thermal_ok.png"
        Image.new("RGB", (64, 64), (80, 120, 160)).save(self.output_dir / self.png_name)

        class Handler(BaseHTTPRequestHandler):
            def _json(self, code: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path == "/api/ps":
                    self._json(200, {"models": []})
                elif self.path == "/system_stats":
                    self._json(
                        200,
                        {
                            "system": {"os": "posix", "comfyui_version": "0.46.0", "pid": 4242},
                            "devices": [
                                {
                                    "type": "cuda",
                                    "index": 0,
                                    "vram_total": 8192 * 1024 * 1024,
                                    "vram_free": 7680 * 1024 * 1024,
                                    "torch_vram_total": 0,
                                    "torch_vram_free": 0,
                                }
                            ],
                        },
                    )
                elif self.path.startswith("/history/"):
                    pid = self.path.split("/history/", 1)[1]
                    prompt_graph = {}
                    for entry in outer.prompt_posts:
                        if entry["prompt_id"] == pid:
                            prompt_graph = entry["prompt"]
                            break
                    self._json(
                        200,
                        {
                            pid: {
                                "prompt": [0, pid, prompt_graph, {}, []],
                                "outputs": {
                                    "9": {
                                        "images": [
                                            {"filename": outer.png_name, "subfolder": "", "type": "output"}
                                        ]
                                    }
                                },
                                "status": {"completed": True, "status_str": "success"},
                            }
                        },
                    )
                else:
                    self._json(200, {})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    payload = {}
                if self.path == "/free":
                    outer.free_posts += 1
                    self._json(200, {"ok": True})
                elif self.path == "/prompt":
                    outer._prompt_seq += 1
                    pid = f"therm-pid-{outer._prompt_seq}"
                    outer.prompt_posts.append({"prompt_id": pid, "prompt": payload.get("prompt", {})})
                    self._json(200, {"prompt_id": pid})
                else:
                    self._json(200, {"ok": True})

            def log_message(self, *_args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


class _LoopbackRunwayServer:
    """Minimal loopback Runway HTTP double to verify cloud isolation without paid calls."""

    def __init__(self, tmp_path: Path) -> None:
        self.task_posts = 0
        self.png_bytes = self._make_png_bytes(tmp_path)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length:
                    self.rfile.read(length)
                outer.task_posts += 1
                raw = json.dumps({"id": f"rw-therm-{outer.task_posts}"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path.startswith("/v1/tasks/"):
                    raw = json.dumps(
                        {
                            "id": self.path.rsplit("/", 1)[-1],
                            "status": "SUCCEEDED",
                            "output": [f"{outer.url}/asset/still.png"],
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                elif self.path == "/asset/still.png":
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(outer.png_bytes)))
                    self.end_headers()
                    self.wfile.write(outer.png_bytes)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *_args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @staticmethod
    def _make_png_bytes(tmp_path: Path) -> bytes:
        path = tmp_path / "rw_fixture.png"
        Image.new("RGB", (64, 64), (30, 90, 150)).save(path)
        return path.read_bytes()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


def _healthy_host() -> HostMemoryStats:
    return HostMemoryStats(
        ram_total_mb=32768,
        ram_available_mb=24576,
        ram_available_pct=75.0,
        swap_total_mb=8192,
        swap_used_mb=0,
        swap_used_pct=0.0,
        pswpin=0,
        pswpout=0,
        psi_some_avg10=0.0,
        psi_full_avg10=0.0,
    )


def _gpu(temp_c: int | None, free_mb: int = 7680, total_mb: int = 8192) -> GPUTelemetry:
    return GPUTelemetry(
        index=0,
        name="RTX 4070 Test",
        used_mb=total_mb - free_mb,
        total_mb=total_mb,
        free_mb=free_mb,
        temp_c=temp_c,
        util_pct=10,
    )


def _patch_healthy_host_and_storage(monkeypatch: pytest.MonkeyPatch, temp_fn: Any) -> None:
    monkeypatch.setattr(resource_monitor, "query_host_memory", lambda **_kw: _healthy_host())
    monkeypatch.setattr(
        resource_monitor,
        "query_storage_status",
        lambda *_a, **_kw: StorageStatus("/tmp", 200.0, 120.0, "normal"),
    )
    monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda **_kw: temp_fn())


def _make_custom_workflow(tmp_path: Path, name: str = "custom_local_api.json") -> str:
    wf = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{CHECKPOINT}}"}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "{{OUTPUT_PREFIX}}"}},
    }
    p = tmp_path / name
    p.write_text(json.dumps(wf), encoding="utf-8")
    return str(p)


def _make_job(
    job_id: str,
    prompt: str,
    *,
    engine_preference: str = "custom",
    selected_engine: str = "custom",
    width: int = 512,
    height: int = 512,
    duration_s: float = 1.0,
    fps: int = 8,
    asset_map: dict[str, Any] | None = None,
) -> RenderJob:
    avatar = AvatarManifest(
        avatar_id="av-therm",
        display_name="Thermal Test Avatar",
        subjects=[SubjectSpec(id="s1", kind="synthetic")],
    )
    shot = ShotSpec(
        shot_id=f"shot-{job_id}",
        user_prompt=prompt,
        engine_preference=engine_preference,  # type: ignore[arg-type]
        width=width,
        height=height,
        duration_s=duration_s,
        fps=fps,
    )
    return RenderJob(
        job_id=job_id,
        avatar=avatar,
        shot=shot,
        selected_engine=selected_engine,
        prompt=prompt,
        negative_prompt="",
        asset_map=dict(asset_map or {}),
    )


def _build_local_item(
    kind: str,
    server: _LoopbackComfyServer,
    tmp_path: Path,
    *,
    job_id: str = "therm-job",
) -> QueuedRender:
    out_dir = str(server.output_dir)
    cfg = ProviderConfig(provider="comfyui", base_url=server.url, output_dir=out_dir, timeout_s=30, poll_interval_s=0.5)
    if kind == "flux2_9b":
        job = _make_job(
            job_id,
            "studio portrait of an adult in daylight",
            engine_preference="custom",
            selected_engine="flux2_txt2img",
            asset_map={
                "FORGE_UNET": "flux-2-klein-base-9b-Q4_K_M.gguf",
                "FORGE_TEXT_ENCODER": "Qwen3-8B-Q4_K_M.gguf",
                "FORGE_VAE": "flux2-vae.safetensors",
                "WIDTH": 512,
                "HEIGHT": 512,
                "STEPS": 4,
                "CFG": 3.5,
                "SEED": 42,
                "OUTPUT_PREFIX": "avatar_v2/therm_flux",
            },
        )
        return QueuedRender(
            id=job_id,
            job=job,
            workflow="builtin:flux2_txt2img",
            provider_config=cfg,
            profile="low_memory",
            output_dir=out_dir,
            runtime={"engine": "flux2_txt2img", "model": "9b", "ollama_url": server.url},
        )
    if kind == "wan22_a14b":
        init_img = tmp_path / "wan_init.png"
        Image.new("RGB", (64, 64), (100, 100, 100)).save(init_img)
        job = _make_job(
            job_id,
            "gentle breeze through trees",
            engine_preference="wan22",
            selected_engine="wan22",
            width=480,
            height=832,
            duration_s=5.0,
            fps=16,
            asset_map={
                "INIT_IMAGE": str(init_img),
                "WAN_HIGH_UNET": "Wan2.2-I2V-A14B-HighNoise-Q4_K_S.gguf",
                "WAN_LOW_UNET": "Wan2.2-I2V-A14B-LowNoise-Q4_K_S.gguf",
                "WAN_TEXT_ENCODER": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
                "WAN_VAE": "wan_2.1_vae.safetensors",
                "WAN_LORA_HIGH": "wan2.2_i2v_lightning_4step_high.safetensors",
                "WAN_LORA_LOW": "wan2.2_i2v_lightning_4step_low.safetensors",
                "WAN_CLIP_DEVICE": "cpu",
                "WAN_SEED": 42,
                "WAN_PREFIX": "avatar_v2/therm_wan",
                "WIDTH": 480,
                "HEIGHT": 832,
                "FRAMES": 81,
                "FPS": 16,
                "STEPS": 4,
                "CFG": 1.0,
            },
        )
        return QueuedRender(
            id=job_id,
            job=job,
            workflow=WAN_14B_WORKFLOW,
            provider_config=cfg,
            profile="low_memory",
            output_dir=out_dir,
            runtime={"engine": "wan22_a14b", "ollama_url": server.url},
        )
    if kind in {"animatediff_sd15", "animatediff_sdxl"}:
        wf = ANIMATEDIFF_SD15 if kind == "animatediff_sd15" else ANIMATEDIFF_SDXL
        job = _make_job(
            job_id,
            "animated portrait test",
            engine_preference="custom",
            selected_engine="custom",
            asset_map={
                "CHECKPOINT": "test.safetensors",
                "MOTION_MODEL": "motion.ckpt",
                "BETA_SCHEDULE": "autoselect",
                "SAMPLER_NAME": "euler",
                "SCHEDULER": "normal",
                "OUTPUT_PREFIX": "avatar_v2/therm_ad",
            },
        )
        return QueuedRender(
            id=job_id,
            job=job,
            workflow=wf,
            provider_config=cfg,
            profile="low_memory",
            output_dir=out_dir,
            runtime={"ollama_url": server.url},
        )
    # Other unrecognized local ComfyUI workflow
    wf_path = _make_custom_workflow(tmp_path)
    job = _make_job(
        job_id,
        "custom local workflow",
        engine_preference="custom",
        selected_engine="custom",
        asset_map={"CHECKPOINT": "custom.safetensors", "OUTPUT_PREFIX": "avatar_v2/therm_custom"},
    )
    return QueuedRender(
        id=job_id,
        job=job,
        workflow=wf_path,
        provider_config=cfg,
        profile="low_memory",
        output_dir=out_dir,
        runtime={"ollama_url": server.url},
    )


def _remaining_grants(q: RenderQueue) -> list[str]:
    db_path = q.work_dir / "admissions.sqlite3"
    if not db_path.exists():
        return []
    with sqlite3.connect(db_path) as conn:
        return [row[0] for row in conn.execute("SELECT job FROM dispatch_authorizations").fetchall()]


def _run_one_queued(
    tmp_path: Path,
    item: QueuedRender,
    *,
    memory_manager: GPUMemoryManager | None = None,
    planner: ResourcePlanner | None = None,
    timeout_s: float = 10.0,
) -> tuple[RenderQueue, dict[str, Any]]:
    q = RenderQueue(
        work_dir=tmp_path / "q",
        history_dir=tmp_path / "h",
        memory_manager=memory_manager or GPUMemoryManager(enabled=True),
        ollama_url_resolver=lambda: str(item.runtime.get("ollama_url") or ""),
    )
    if planner is not None:
        q.resource_planner = planner
    q.memory_manager.set_ownership_authorizer(lambda _prov, _op: (True, "test_owned"))
    q.add(item)
    receipt = q.history_dir / f"{item.id}.json"
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if receipt.exists():
            break
        time.sleep(0.05)
    assert receipt.exists(), f"Job {item.id} did not reach terminal history state"
    data = json.loads(receipt.read_text(encoding="utf-8"))
    return q, data


@pytest.mark.parametrize(
    "workflow_kind",
    ["flux2_9b", "wan22_a14b", "animatediff_sd15", "animatediff_sdxl", "custom_local"],
)
@pytest.mark.parametrize(
    ("temp_c", "expected_posts"),
    [
        (48, 1),
        (83, 1),
        (84, 0),
        (86, 0),
    ],
)
def test_thermal_matrix_all_local_gpu_workflows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    workflow_kind: str,
    temp_c: int,
    expected_posts: int,
) -> None:
    """Verify 48°C/83°C admit (1 POST) and 84°C/86°C refuse (0 POSTs) for every local GPU workflow."""
    assert TEMP_EMERGENCY_C == 84
    server = _LoopbackComfyServer(tmp_path / "out")
    try:
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(temp_c)])
        item = _build_local_item(workflow_kind, server, tmp_path, job_id=f"{workflow_kind}_{temp_c}")
        q, receipt = _run_one_queued(tmp_path, item)
        try:
            assert len(server.prompt_posts) == expected_posts
            if expected_posts == 0:
                assert receipt["status"] == "error"
                assert receipt["phase"] == "failed"
                assert receipt.get("prompt_id") in (None, "")
                assert "therm" in str(receipt.get("error") or "").lower()
                assert receipt.get("error_category") == "thermal_emergency"
                assert "cool" in str(receipt.get("error_message") or "").lower()
                # No dangling dispatch grant left behind
                assert _remaining_grants(q) == []
        finally:
            q.shutdown()
    finally:
        server.close()


def test_missing_temperature_telemetry_fails_closed_for_local_gpu(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing/N/A/partial GPU temperature telemetry must never produce an unverified approval."""
    # Direct parser & helper checks
    parsed_na = parse_nvidia_smi_telemetry("0, Test GPU, 512, 8192, 7680, N/A, 0\n")
    assert len(parsed_na) == 1 and parsed_na[0].temp_c is None
    assert measured_gpu_temperature(parsed_na) is None
    assert measured_gpu_temperature([_gpu(48), GPUTelemetry(1, "GPU1", 512, 8192, 7680, temp_c=None)]) is None
    assert measured_gpu_temperature([]) is None

    # ResourcePlanner.plan_execution with require_gpu_telemetry=True must also refuse temp_c=None
    planner = ResourcePlanner()
    snap_missing_temp = planner.guard.evaluate(
        host=_healthy_host(),
        gpus=[_gpu(None)],
        storage=StorageStatus("/tmp", 200.0, 120.0, "normal"),
    )
    plan = planner.plan_execution(
        WorkloadRequest(model_id="flux2_9b", workflow="builtin:flux2_txt2img"),
        snapshot=snap_missing_temp,
        storage_check=StorageCheck(True, "normal", 100.0, 0.0, 100.0, 15.0),
        require_gpu_telemetry=True,
    )
    assert plan.admitted is False
    assert "temperature telemetry" in plan.admission_reason.lower()

    # End-to-end queue: healthy VRAM (7,680 MiB free) but temp_c=None -> 0 /prompt POSTs
    for case_name, gpus in [
        ("temp_none_animatediff", [_gpu(None)]),
        ("partial_multi_gpu", [_gpu(48), GPUTelemetry(1, "GPU1", 512, 8192, 7680, temp_c=None)]),
        ("empty_gpu_list", []),
    ]:
        case_dir = tmp_path / case_name
        server = _LoopbackComfyServer(case_dir / "out")
        try:
            _patch_healthy_host_and_storage(monkeypatch, lambda g=gpus: g)
            item = _build_local_item("animatediff_sd15", server, case_dir, job_id=case_name)
            q, receipt = _run_one_queued(case_dir, item)
            try:
                assert len(server.prompt_posts) == 0
                assert receipt["status"] == "error"
                assert receipt["phase"] == "failed"
                assert receipt.get("prompt_id") in (None, "")
                if gpus:
                    assert receipt.get("error_category") == "thermal_telemetry_unavailable"
                    assert "temperature telemetry" in str(receipt.get("error") or "").lower()
            finally:
                q.shutdown()
        finally:
            server.close()


def test_stale_temperature_telemetry_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stale or future-timestamped telemetry snapshots must be refused (0 /prompt POSTs)."""
    planner = ResourcePlanner()
    now_t = time.monotonic()
    stale_snap = ResourceSnapshot(
        timestamp=now_t - 45.0,
        host=_healthy_host(),
        gpus=[_gpu(48)],
        storage=StorageStatus("/tmp", 200.0, 120.0, "normal"),
        temp_severity="normal",
    )
    future_snap = ResourceSnapshot(
        timestamp=now_t + 15.0,
        host=_healthy_host(),
        gpus=[_gpu(48)],
        storage=StorageStatus("/tmp", 200.0, 120.0, "normal"),
        temp_severity="normal",
    )
    res_stale = planner.check_local_gpu_thermal_admission(snapshot=stale_snap, now=now_t)
    assert res_stale["admitted"] is False
    assert res_stale["telemetry_status"] == "stale"
    assert res_stale["error_category"] == "thermal_telemetry_unavailable"

    res_future = planner.check_local_gpu_thermal_admission(snapshot=future_snap, now=now_t)
    assert res_future["admitted"] is False
    assert res_future["telemetry_status"] == "stale"

    # End-to-end queue test when guard.evaluate returns a stale snapshot for unrecognized workflow
    server = _LoopbackComfyServer(tmp_path / "out")
    try:
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(48)])
        stale_planner = ResourcePlanner()
        monkeypatch.setattr(stale_planner.guard, "evaluate", lambda **_kw: stale_snap)
        item = _build_local_item("animatediff_sd15", server, tmp_path, job_id="stale_ad")
        q, receipt = _run_one_queued(tmp_path, item, planner=stale_planner)
        try:
            assert len(server.prompt_posts) == 0
            assert receipt["status"] == "error"
            assert receipt["phase"] == "failed"
            assert receipt.get("error_category") == "thermal_telemetry_unavailable"
            assert "stale" in str(receipt.get("error") or "").lower()
        finally:
            q.shutdown()
    finally:
        server.close()


@pytest.mark.parametrize("workflow_kind", ["flux2_9b", "animatediff_sd15"])
def test_temperature_rising_during_preflight_blocks_before_submission(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    workflow_kind: str,
) -> None:
    """If GPU starts at 48°C and rises to 85°C during resource cleanup, submission MUST be refused."""
    server = _LoopbackComfyServer(tmp_path / "out")
    try:
        state = {"temp_c": 48}
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(state["temp_c"])])
        mgr = GPUMemoryManager(enabled=True)
        orig_cleanup = mgr.maybe_cleanup

        def heating_cleanup(*args: Any, **kwargs: Any) -> dict[str, Any]:
            ev = orig_cleanup(*args, **kwargs)
            # Simulate GPU heating up to emergency temperature during preflight cleanup!
            if str(kwargs.get("reason") or "").startswith("pre-render"):
                state["temp_c"] = 85
            return ev

        monkeypatch.setattr(mgr, "maybe_cleanup", heating_cleanup)
        item = _build_local_item(workflow_kind, server, tmp_path, job_id=f"rise_{workflow_kind}")
        q, receipt = _run_one_queued(tmp_path, item, memory_manager=mgr)
        try:
            assert len(server.prompt_posts) == 0
            assert receipt["status"] == "error"
            assert receipt["phase"] == "failed"
            assert receipt.get("error_category") == "thermal_emergency"
            thermal_events = [e for e in receipt.get("memory_events", []) if e.get("reason") == "pre-comfy-thermal"]
            assert thermal_events and thermal_events[-1]["admitted"] is False
            assert thermal_events[-1]["temp_c"] == 85
        finally:
            q.shutdown()
    finally:
        server.close()


def test_hysteresis_and_valid_post_cooldown_admission(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After an 86°C refusal, hysteresis holds at 78°C and admits cleanly after cooldown to 70°C."""
    server = _LoopbackComfyServer(tmp_path / "out")
    try:
        state = {"temp_c": 86}
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(state["temp_c"])])
        shared_planner = ResourcePlanner(guard=ResourceGuard())

        # 1. 86°C -> refused
        q = RenderQueue(
            work_dir=tmp_path / "q",
            history_dir=tmp_path / "h",
            memory_manager=GPUMemoryManager(enabled=True),
            ollama_url_resolver=lambda: server.url,
        )
        q.resource_planner = shared_planner
        q.memory_manager.set_ownership_authorizer(lambda _prov, _op: (True, "test_owned"))
        try:
            def submit_and_wait(job_id: str) -> dict[str, Any]:
                item = _build_local_item("animatediff_sd15", server, tmp_path, job_id=job_id)
                q.add(item)
                receipt = q.history_dir / f"{job_id}.json"
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline and not receipt.exists():
                    time.sleep(0.05)
                assert receipt.exists()
                return json.loads(receipt.read_text(encoding="utf-8"))

            r_hot = submit_and_wait("cool_1_86c")
            assert len(server.prompt_posts) == 0
            assert r_hot["error_category"] == "thermal_emergency"

            # 2. 78°C (within hysteresis band: emergency persists until <=75°C) -> still refused!
            state["temp_c"] = 78
            r_hyst = submit_and_wait("cool_2_78c")
            assert len(server.prompt_posts) == 0
            assert r_hyst["error_category"] == "thermal_emergency"
            assert "cooldown" in str(r_hyst.get("error") or "").lower()

            # 3. 70°C (valid post-cooldown) -> admitted and reaches renderer (1 POST)!
            state["temp_c"] = 70
            _ = submit_and_wait("cool_3_70c")
            assert len(server.prompt_posts) == 1
        finally:
            q.shutdown()
    finally:
        server.close()


def test_cloud_provider_isolated_from_local_gpu_thermal_emergency(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cloud-only workflows (uses_local_gpu=False) must NOT be blocked by local GPU heat or missing GPU."""
    rw = _LoopbackRunwayServer(tmp_path)
    monkeypatch.setattr(runway_api, "RUNWAY_API_BASE", rw.url)
    monkeypatch.setattr(runway_api, "ALLOWED_BASE_URLS", frozenset({rw.url}))
    monkeypatch.setattr(runway_api, "get_secret", lambda _name: ("rw_test_loopback_only", "test"))

    def _loopback_download(self: Any, url: str, destination_dir: Path, stem: str) -> Path:
        import httpx

        destination_dir.mkdir(parents=True, exist_ok=True)
        out = destination_dir / f"{stem}.png"
        resp = httpx.get(url, timeout=10.0)
        resp.raise_for_status()
        out.write_bytes(resp.content)
        return out

    monkeypatch.setattr(runway_api.RunwayClient, "download", _loopback_download)
    try:
        # Both 88°C emergency and completely missing local GPU telemetry must allow cloud workflow
        for idx, gpus in enumerate(([_gpu(88)], [])):
            _patch_healthy_host_and_storage(monkeypatch, lambda g=gpus: g)
            out_dir = tmp_path / f"cloud_out_{idx}"
            out_dir.mkdir()
            spec = {
                "version": 1,
                "model": "gen4_image",
                "params": {"prompt": "cloud still test", "ratio": "1080:1440", "seed": 1},
                "media": {},
                "estimate": {"credits": 8},
                "max_credits": 100,
            }
            job = _make_job(
                f"cloud_therm_{idx}",
                "cloud still test",
                engine_preference="runway",
                selected_engine="runway",
                asset_map={"RUNWAY_SPEC": json.dumps(spec)},
            )
            cfg = ProviderConfig(
                provider="runway",
                base_url=rw.url,
                output_dir=str(out_dir),
                timeout_s=30,
                poll_interval_s=0.5,
            )
            item = QueuedRender(
                id=f"cloud_therm_{idx}",
                job=job,
                workflow="runway:still",
                provider_config=cfg,
                profile="balanced",
                output_dir=str(out_dir),
            )
            q, receipt = _run_one_queued(tmp_path / f"cloud_q_{idx}", item)
            try:
                assert receipt["status"] == "done", receipt
                assert rw.task_posts == idx + 1
            finally:
                q.shutdown()
    finally:
        rw.close()


@pytest.mark.parametrize("workflow_kind", ["flux2_9b", "animatediff_sd15"])
def test_disabled_optional_autoclean_cannot_bypass_thermal_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    workflow_kind: str,
) -> None:
    """Disabling AVATAR_V2_GPU_AUTOCLEAN (memory_manager.enabled=False) must NOT bypass thermal refusal."""
    server = _LoopbackComfyServer(tmp_path / "out")
    try:
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(86)])
        item = _build_local_item(workflow_kind, server, tmp_path, job_id=f"no_autoclean_{workflow_kind}")
        q, receipt = _run_one_queued(tmp_path, item, memory_manager=GPUMemoryManager(enabled=False))
        try:
            assert len(server.prompt_posts) == 0
            assert receipt["status"] == "error"
            assert receipt["phase"] == "failed"
            assert receipt.get("error_category") == "thermal_emergency"
        finally:
            q.shutdown()
    finally:
        server.close()


def test_restart_and_retry_cannot_bypass_final_thermal_check(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both crash-recovery retry and queue restart reload must pass fresh thermal admission."""
    # Part A: Restart/reload of a durably authorized queued AnimateDiff job at 86°C -> 0 POSTs.
    server = _LoopbackComfyServer(tmp_path / "out_restart")
    try:
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(86)])
        qdir, hdir = tmp_path / "q_restart", tmp_path / "h_restart"
        q1 = RenderQueue(work_dir=qdir, history_dir=hdir, ollama_url_resolver=lambda: server.url)
        q1.shutdown()  # Stop worker before enqueueing so item stays durably queued for restart.
        item = _build_local_item("animatediff_sd15", server, tmp_path, job_id="restart_hot_ad")
        q1.add(item)
        assert len(server.prompt_posts) == 0

        # Fresh queue process starts and restores the authorized job while GPU is 86°C.
        q2 = RenderQueue(work_dir=qdir, history_dir=hdir, ollama_url_resolver=lambda: server.url)
        q2.memory_manager.set_ownership_authorizer(lambda _prov, _op: (True, "test_owned"))
        try:
            receipt = hdir / "restart_hot_ad.json"
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline and not receipt.exists():
                time.sleep(0.05)
            assert receipt.exists()
            data = json.loads(receipt.read_text(encoding="utf-8"))
            assert len(server.prompt_posts) == 0
            assert data["status"] == "error"
            assert data["phase"] == "failed"
            assert data["error_category"] == "thermal_emergency"
            assert _remaining_grants(q2) == []
        finally:
            q2.shutdown()
    finally:
        server.close()

    # Part B: Pre-submit crash retry (comfyui_unavailable at 48°C -> engine restarts -> GPU now 86°C) -> 0 POSTs.
    server2 = _LoopbackComfyServer(tmp_path / "out_retry")
    try:
        state = {"temp_c": 48, "attempt": 0}
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(state["temp_c"])])
        qdir2, hdir2 = tmp_path / "q_retry", tmp_path / "h_retry"
        q_retry = RenderQueue(work_dir=qdir2, history_dir=hdir2, ollama_url_resolver=lambda: server2.url)
        q_retry.shutdown()
        q_retry.memory_manager.set_ownership_authorizer(lambda _prov, _op: (True, "test_owned"))
        q_retry.engine_ready_wait_s = 2.0

        # Simulate initial pre-submit failure (ConnectionError) during _execute, triggering 1 retry
        # with temperature rising to 86°C before the retry executes!
        orig_verify_headroom = q_retry._verify_local_gpu_headroom

        def flaky_then_hot_headroom(*args: Any, **kwargs: Any) -> dict[str, Any]:
            state["attempt"] += 1
            if state["attempt"] == 1:
                raise ConnectionError("ComfyUI restarting before submit")
            return orig_verify_headroom(*args, **kwargs)

        def on_restart() -> None:
            state["temp_c"] = 86

        q_retry._engine_restart = on_restart
        monkeypatch.setattr(q_retry, "_verify_local_gpu_headroom", flaky_then_hot_headroom)

        item2 = _build_local_item("animatediff_sd15", server2, tmp_path, job_id="retry_hot_ad")
        try:
            q_retry._execute(item2)
            assert False, "First attempt should have raised ConnectionError"
        except ConnectionError as exc:
            q_retry._handle_failure(item2, exc)
        # Crash recovery scheduled 1 retry and re-queued the item!
        assert item2.status == "queued"
        assert item2.runtime.get("recover_attempts") == 1
        assert state["temp_c"] == 86

        # Now run the retry: MUST fail thermal admission with 0 /prompt POSTs!
        with pytest.raises(RuntimeError, match="emergency thermal"):
            q_retry._execute(item2)
        assert len(server2.prompt_posts) == 0
    finally:
        server2.close()


def test_corrective_local_submission_enforces_thermal_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Corrective local GPU execution in DesktopAPI must also refuse 86°C before any /prompt POST."""
    from types import SimpleNamespace
    from avatar_v2 import desktop

    server = _LoopbackComfyServer(tmp_path / "out_cor")
    try:
        _patch_healthy_host_and_storage(monkeypatch, lambda: [_gpu(86)])
        api = desktop.DesktopAPI()
        api.queue.shutdown()
        api.queue.memory_manager.set_ownership_authorizer(lambda _prov, _op: (True, "test_owned"))
        item = _build_local_item("flux2_9b", server, tmp_path, job_id="cor_hot")
        step = SimpleNamespace(
            strategy="prompt_refinement",
            model_id="flux2_9b",
            workflow="builtin:flux2_txt2img",
            revised_prompt="clear portrait",
            seed=99,
            generation_settings={"width": 512, "height": 512},
            reference_paths=[],
            mask_path="",
        )
        with pytest.raises(RuntimeError, match="emergency thermal"):
            api._execute_local_correction_step(item, step)
        assert len(server.prompt_posts) == 0
        assert not item.runtime.get("corrective_submissions")
    finally:
        server.close()
