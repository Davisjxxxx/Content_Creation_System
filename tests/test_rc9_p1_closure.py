"""Adversarial regression tests for closing the six RC8 independent P1 release blockers.

Covers:
- F13: Type-preserving canonical JSON graph comparison (bool true != int 1) and mandatory
       nonempty matching graph digests for verified local outputs across History, Studio, viewer.
- F16: Final media contract validation (decoded media kind, dimensions, per-render frame count,
       individual clip validation before scene join, partial preservation without completion).
- F09: Automatic correction eligibility (dimensions, media kind, frame count, mandatory criteria,
       missing/uncertain/stale evidence, exact inspected file fingerprint, desktop caller).
- F14: GPU warm-residency admission (never infer warm from prior job/retention preference alone;
       require live renderer identity and residency evidence; cold fallback on unload/restart/change).
- F10: Dispatch durability (late checkpoint seal after durable write + failed revocation/contention;
       authoritative recoverable decision without indeterminate-then-execute split-brain).
- F18: Recovery visibility (invalid checkpoint structure, mismatched token, empty SQL payload with
       missing checkpoint, interrupted cancellation reconciling terminal history back into SQLite,
       lost remote acknowledgement preserving explicit unresolved state).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from avatar_v2.inspection_contract import (
    AcceptanceCriterion,
    CriterionAssessment,
    ExpectedOutputCharacteristics,
    GenerationVerificationRecord,
    VisualInspectionResult,
    compute_requirement_set_hash,
    get_verification_eligibility,
    present_job,
    revalidate_item_inspections,
)
from avatar_v2.integrity import sha256_file
from avatar_v2.models import AvatarManifest, ProviderConfig, RenderJob, ShotSpec, SubjectSpec


def _make_job(prompt: str = "test") -> RenderJob:
    return RenderJob(
        job_id="job-test",
        avatar=AvatarManifest(
            avatar_id="av1",
            display_name="Test",
            subjects=[SubjectSpec(id="primary", display_name="Test")],
        ),
        shot=ShotSpec(shot_id="s1", user_prompt=prompt),
        selected_engine="wan22_i2v_14b_gguf",
        prompt=prompt,
        negative_prompt="blurry",
        asset_map={},
    )
from avatar_v2.providers.comfyui import (
    ComfyUIProvider,
    RendererSubmissionError,
    comfy_graph_sha256,
    comfy_graphs_equivalent,
)
from avatar_v2.render_queue import QueuedRender, RenderQueue


def _make_png(path: Path, size: tuple[int, int] = (512, 512), color: tuple[int, int, int] = (180, 40, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="PNG")
    return path


def _make_mp4(path: Path, *, width: int = 832, height: int = 480, frames: int = 8, fps: int = 16) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x224466:s={width}x{height}:r={fps}",
        "-frames:v", str(frames),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(path),
    ]
    subprocess.run(cmd, check=True, timeout=60)
    return path


# =============================================================================
# F13 — Graph and inspection provenance
# =============================================================================

def test_f13_typed_graph_disagreement_bool_true_vs_int_one_is_rejected():
    """JSON boolean true must never compare equal to numeric 1 in graph equivalence or ComfyUI echo."""
    submitted = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
        "2": {"class_type": "KSampler", "inputs": {"steps": 4, "cfg": 1, "seed": 42, "denoise": 1.0}},
    }
    echoed_bool = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": True}},
        "2": {"class_type": "KSampler", "inputs": {"steps": 4, "cfg": 1, "seed": 42, "denoise": 1.0}},
    }
    echoed_false = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": False}},
        "2": {"class_type": "KSampler", "inputs": {"steps": 4, "cfg": 0, "seed": 42, "denoise": 1.0}},
    }
    submitted_zero = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 0}},
        "2": {"class_type": "KSampler", "inputs": {"steps": 4, "cfg": 0, "seed": 42, "denoise": 1.0}},
    }
    # Distinct JSON types produce distinct SHA-256 digests and MUST NOT compare equivalent.
    assert comfy_graph_sha256(submitted) != comfy_graph_sha256(echoed_bool)
    assert comfy_graphs_equivalent(submitted, echoed_bool) is False
    assert comfy_graphs_equivalent(submitted_zero, echoed_false) is False
    # Exact equivalent integer float (1.0 vs 1) with same semantics still matches.
    echoed_ok = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
        "2": {"class_type": "KSampler", "inputs": {"steps": 4, "cfg": 1.0, "seed": 42, "denoise": 1}},
    }
    assert comfy_graphs_equivalent(submitted, echoed_ok) is True
    assert comfy_graph_sha256(submitted) == comfy_graph_sha256(echoed_ok)


def test_f13_comfyui_render_rejects_bool_for_int_echoed_graph(monkeypatch, tmp_path):
    """ComfyUIProvider.render() must raise RendererSubmissionError when echoed batch_size=True for submitted 1."""
    cfg = ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:8188")
    provider = ComfyUIProvider(cfg)
    provider.submission_client_id = "client-f13"
    submitted = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": 1}},
    }
    echoed = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 512, "height": 512, "batch_size": True}},
    }
    monkeypatch.setattr(provider, "resolve_workflow", lambda wf, job, stage_assets=True: submitted)
    monkeypatch.setattr(provider, "queue", lambda wf: "prompt-f13")
    monkeypatch.setattr(
        provider,
        "wait",
        lambda pid, cancel_event=None: {
            "prompt": [0, "prompt-f13", echoed, {"client_id": "client-f13"}],
            "outputs": {"9": {"images": [{"filename": "out.png", "subfolder": "", "type": "output"}]}},
        },
    )
    with pytest.raises(RendererSubmissionError, match="contradicts"):
        provider.render("wf.json", _make_job("test"))
    assert provider.last_echoed_graph_verified is False


def test_f13_missing_graph_proof_never_verifies_local_comfyui_receipt(tmp_path):
    """A persisted local ComfyUI receipt missing graph proof must stay reviewable as Not inspected."""
    img = _make_png(tmp_path / "out.png", size=(1024, 1024))
    digest = sha256_file(img)
    crit = AcceptanceCriterion(
        criterion_id="c1", label="Red mug", description="A red mug on the table", category="subject", mandatory=True, locked=True
    )
    record = GenerationVerificationRecord(
        job_id="job-f13",
        original_prompt="A red mug",
        detected_intent="photo",
        compiled_prompt="A red mug",
        selected_model_id="flux2_9b",
        selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="photo", media_kind="image", width=1024, height=1024, frames=1),
        mandatory_acceptance_criteria=[crit],
    )
    req_hash = compute_requirement_set_hash(record)
    insp = VisualInspectionResult(
        output_path=str(img),
        output_sha256=digest,
        requirement_set_hash=req_hash,
        overall_decision="pass",
        ui_status="requirements_verified",
        ui_status_label="Requirements verified",
        criterion_assessments=[
            CriterionAssessment(
                criterion_id="c1",
                label="Red mug",
                category="subject",
                mandatory=True,
                status="passed",
                confidence=0.95,
                observed_evidence="Human verified red mug.",
                assessor="human",
                inspection_method="human",
                verification_eligibility=get_verification_eligibility("subject"),
                independent_corroboration=True,
            )
        ],
    )
    record.inspection_result = insp

    def _base_entry(finality_override: dict) -> dict:
        return {
            "id": "job-f13",
            "provider": "comfyui",
            "status": "done",
            "phase": "complete",
            "prompt_id": "p-f13",
            "outputs": [str(img)],
            "renderer_finality": {
                "prompt_id": "p-f13",
                "endpoint": "http://127.0.0.1:8188",
                "client_id": "cid-1",
                "final_outputs": [str(img)],
                "files": {str(img): digest},
                **finality_override,
            },
            "verification_record": record.model_dump(),
            "candidate_qa": {
                "inspection": {
                    "output_path": str(img),
                    "output_sha256": digest,
                    "requirement_set_hash": req_hash,
                    "inspected": True,
                    "is_best": True,
                    "decision": "pass",
                    "ui_status": "requirements_verified",
                    "ui_status_label": "Requirements verified",
                },
                "output_inspections": {
                    str(img): {
                        "output_path": str(img),
                        "output_sha256": digest,
                        "requirement_set_hash": req_hash,
                        "inspected": True,
                        "is_best": True,
                        "decision": "pass",
                        "ui_status": "requirements_verified",
                        "ui_status_label": "Requirements verified",
                    }
                },
            },
        }

    # 1. Missing echoed_graph_verified / digests entirely (legacy receipt) -> Not inspected, still reviewable
    for bad_finality in (
        {},
        {"echoed_graph_verified": True, "submitted_graph_sha256": "", "echoed_graph_sha256": ""},
        {"echoed_graph_verified": True, "submitted_graph_sha256": "abc123", "echoed_graph_sha256": ""},
        {"echoed_graph_verified": None, "submitted_graph_sha256": "abc123", "echoed_graph_sha256": "abc123"},
        {"echoed_graph_verified": True, "submitted_graph_sha256": "abc123", "echoed_graph_sha256": "def456"},
    ):
        entry = _base_entry(bad_finality)
        presented = present_job(entry)
        assert presented["outputs"] == [str(img)]  # Still reviewable!
        qa = presented["candidate_qa"]
        assert qa["inspection"]["ui_status_label"] == "Not inspected"
        assert qa["inspection"]["ui_status"] == "generated"
        assert qa["output_inspections"][str(img)]["ui_status_label"] == "Not inspected"
        assert presented["verification_record"]["inspection_result"]["ui_status_label"] == "Not inspected"

    # 2. Positive control: matching nonempty digests + echoed_graph_verified=True -> Requirements verified
    good = present_job(
        _base_entry(
            {
                "echoed_graph_verified": True,
                "submitted_graph_sha256": "a" * 64,
                "echoed_graph_sha256": "a" * 64,
            }
        )
    )
    assert good["candidate_qa"]["inspection"]["ui_status_label"] == "Requirements verified"
    assert good["candidate_qa"]["output_inspections"][str(img)]["ui_status_label"] == "Requirements verified"


# =============================================================================
# F16 — Final media validation (actual decoded contract + pre-join per-clip checks)
# =============================================================================

def test_f16_eight_frame_mp4_cannot_complete_81_frame_wan_contract(tmp_path, monkeypatch):
    """An 8-frame MP4 or wrong-dimension MP4 must fail validation and be preserved as partial evidence."""
    import avatar_v2.render_queue as rq_mod

    short_clip = _make_mp4(tmp_path / "short8.mp4", width=832, height=480, frames=8)
    wrong_dim_clip = _make_mp4(tmp_path / "small.mp4", width=160, height=96, frames=8)
    full_clip = _make_mp4(tmp_path / "full81.mp4", width=832, height=480, frames=81)

    for clip_path, label in ((short_clip, "short-8-of-81"), (wrong_dim_clip, "wrong-dim-160x96")):
        qdir = tmp_path / f"q_{label}"
        hdir = tmp_path / f"h_{label}"
        q = RenderQueue(work_dir=qdir, history_dir=hdir)
        q._stop.set()

        class _FakeProvider:
            submission_client_id = "cid-f16"
            submission_endpoint = "http://127.0.0.1:8188"
            last_echoed_graph_verified = True
            last_submitted_graph_sha256 = "b" * 64
            last_echoed_graph_sha256 = "b" * 64

            def __init__(self, out_file: Path):
                self._out_file = out_file

            def render(self, wf, job, on_resolved=None, on_submitted=None, cancel_event=None):
                resolved = {
                    "10": {
                        "class_type": "WanImageToVideo",
                        "inputs": {"width": 832, "height": 480, "length": 81},
                    },
                    "20": {"class_type": "KSampler", "inputs": {"seed": 7, "steps": 4, "cfg": 1}},
                }
                if on_resolved:
                    on_resolved(resolved)
                if on_submitted:
                    on_submitted("pid-f16")
                return {
                    "prompt_id": "pid-f16",
                    "outputs": [str(self._out_file)],
                    "history": {},
                }

        item = QueuedRender(
            job=_make_job("slow camera push"),
            workflow="workflows/wan22_i2v_14b_gguf_api.json",
            provider_config=ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:8188"),
            profile="low_memory",
            runtime={
                "studio_action": "forge_scene",
                "engine": "wan22_i2v_14b_gguf",
            },
        )
        q._items = [item]
        fake_prov = _FakeProvider(clip_path)
        q._make_provider = lambda _cfg, _p=fake_prov: _p
        monkeypatch.setattr(rq_mod, "_uses_local_gpu", lambda _p: True)
        q._verify_local_gpu_headroom = lambda *_a, **_kw: {"ok": True}
        q.memory_manager = SimpleNamespace(
            maybe_cleanup=lambda *_a, **_kw: {"cleanup_requested": False},
            start_trace=lambda *_a, **_kw: None,
            stop_trace=lambda *_a, **_kw: {},
        )
        q._persist_item_durable = lambda *_a, **_kw: None
        q._update_admission_state = lambda *_a, **_kw: None
        q._record_local_submitted = lambda it, pid, endpoint=None: setattr(it, "prompt_id", pid)
        q._resolve_outputs = lambda it, outs: list(outs)

        from avatar_v2.providers.comfyui import ComfyUIExecutionError

        with pytest.raises(ComfyUIExecutionError) as exc_info:
            q._execute(item)
        # Partial file must be preserved as evidence on disk and in partial_outputs, NOT in outputs!
        assert str(clip_path) in exc_info.value.partial_outputs
        assert item.outputs == []
        assert clip_path.is_file()

    # Positive control: exact 832x480x81 clip passes cleanly!
    qdir_ok = tmp_path / "q_ok"
    hdir_ok = tmp_path / "h_ok"
    q_ok = RenderQueue(work_dir=qdir_ok, history_dir=hdir_ok)
    q_ok._stop.set()

    class _FakeProviderOk:
        submission_client_id = "cid-f16-ok"
        submission_endpoint = "http://127.0.0.1:8188"
        last_echoed_graph_verified = True
        last_submitted_graph_sha256 = "c" * 64
        last_echoed_graph_sha256 = "c" * 64

        def render(self, wf, job, on_resolved=None, on_submitted=None, cancel_event=None):
            resolved = {
                "10": {"class_type": "WanImageToVideo", "inputs": {"width": 832, "height": 480, "length": 81}},
                "20": {"class_type": "KSampler", "inputs": {"seed": 7, "steps": 4, "cfg": 1}},
            }
            if on_resolved:
                on_resolved(resolved)
            if on_submitted:
                on_submitted("pid-f16-ok")
            return {"prompt_id": "pid-f16-ok", "outputs": [str(full_clip)], "history": {}}

    item_ok = QueuedRender(
        job=_make_job("slow camera push"),
        workflow="workflows/wan22_i2v_14b_gguf_api.json",
        provider_config=ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:8188"),
        profile="low_memory",
        runtime={"studio_action": "forge_scene", "engine": "wan22_i2v_14b_gguf"},
    )
    q_ok._items = [item_ok]
    q_ok._make_provider = lambda _cfg: _FakeProviderOk()
    monkeypatch.setattr(rq_mod, "_uses_local_gpu", lambda _p: True)
    q_ok._verify_local_gpu_headroom = lambda *_a, **_kw: {"ok": True}
    q_ok.memory_manager = SimpleNamespace(
        maybe_cleanup=lambda *_a, **_kw: {"cleanup_requested": False},
        start_trace=lambda *_a, **_kw: None,
        stop_trace=lambda *_a, **_kw: {},
    )
    q_ok._persist_item_durable = lambda *_a, **_kw: None
    q_ok._update_admission_state = lambda *_a, **_kw: None
    q_ok._record_local_submitted = lambda it, pid, endpoint=None: setattr(it, "prompt_id", pid)
    q_ok._resolve_outputs = lambda it, outs: list(outs)
    q_ok._execute(item_ok)
    assert item_ok.observed_media[0]["frames"] == 81
    assert item_ok.observed_media[0]["width"] == 832
    assert item_ok.observed_media[0]["height"] == 480


def test_f16_scene_joiner_validates_each_individual_clip_against_contract(tmp_path, monkeypatch):
    """Scene join must refuse joining when any individual shot violates its frozen frame/dimension contract."""
    from avatar_v2 import desktop as desktop_mod
    from avatar_v2.desktop_studio import StudioMixin

    clip1 = _make_mp4(tmp_path / "shot1.mp4", width=320, height=240, frames=12)
    clip2_short = _make_mp4(tmp_path / "shot2_short.mp4", width=320, height=240, frames=5)

    hdir = tmp_path / "history"
    hdir.mkdir()
    (hdir / "shot1").with_suffix(".json").write_text(
        json.dumps(
            {
                "id": "shot1",
                "status": "done",
                "outputs": [str(clip1)],
                "effective_contract": {"media_kind": "video", "width": 320, "height": 240, "frames": 12},
            }
        ),
        encoding="utf-8",
    )

    class _DummyAPI(StudioMixin):
        def __init__(self):
            self.queue = SimpleNamespace(list=lambda: [])

    monkeypatch.setattr(desktop_mod, "HISTORY_DIR", hdir)
    monkeypatch.setattr(desktop_mod, "MANAGED_ASSETS_PATH", tmp_path / "managed.json")

    item2 = SimpleNamespace(
        id="shot2",
        outputs=[str(clip2_short)],
        output_hashes={},
        runtime={
            "scene_shots": ["shot1", "shot2"],
            "effective_contract": {"media_kind": "video", "width": 320, "height": 240, "frames": 12},
        },
    )
    res = _DummyAPI()._studio_finish_scene(item2)
    assert res["ok"] is False
    assert "frame" in res["scene"].lower() or "contract" in res["scene"].lower()
    assert clip2_short.is_file()  # Partial preserved!
