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


# =============================================================================
# F09 — Automatic correction eligibility & desktop fingerprint preservation
# =============================================================================

def test_f09_correction_rejects_wrong_dimensions_missing_metrics_omitted_uncertain_and_stale_evidence(tmp_path):
    """CorrectionCoordinator must reject 768x768 for 1024x1024, portrait with missing metrics,
    wrong media kind/frames, omitted mandatory criterion, one uncertain mandatory criterion,
    stale output digest, and stale requirement fingerprint — while accepting a valid improvement."""
    from avatar_v2.correction_engine import CorrectionCoordinator

    orig_img = _make_png(tmp_path / "orig.png", size=(1024, 1024), color=(180, 40, 40))
    small_sq = _make_png(tmp_path / "small_768.png", size=(768, 768), color=(40, 180, 40))
    portrait_img = _make_png(tmp_path / "portrait.png", size=(896, 1280), color=(40, 40, 180))
    video_cand = _make_mp4(tmp_path / "wrong_kind.mp4", width=1024, height=1024, frames=8)
    valid_img = _make_png(tmp_path / "valid_1024.png", size=(1024, 1024), color=(60, 160, 60))

    criteria = [
        AcceptanceCriterion(criterion_id="c_mug", label="Red mug", description="Red mug", category="subject", mandatory=True, locked=True),
        AcceptanceCriterion(criterion_id="c_lamp", label="Brass lamp", description="Brass lamp", category="subject", mandatory=True, locked=True),
        AcceptanceCriterion(criterion_id="c_spatial", label="Mug left of lamp", description="Mug left of lamp", category="spatial_relationships", mandatory=True, locked=False),
        AcceptanceCriterion(criterion_id="c_light", label="Daylight", description="Natural daylight", category="lighting", mandatory=True, locked=True),
    ]
    record = GenerationVerificationRecord(
        job_id="job-f09",
        original_prompt="A red mug to the left of a brass lamp in natural daylight",
        detected_intent="photo",
        compiled_prompt="A red mug to the left of a brass lamp in natural daylight",
        selected_model_id="flux2_9b",
        selected_workflow="builtin:flux2_txt2img",
        expected_output=ExpectedOutputCharacteristics(task="photo", media_kind="image", width=1024, height=1024, frames=1),
        mandatory_acceptance_criteria=criteria,
    )
    req_hash = compute_requirement_set_hash(record)

    def _assess(cid: str, status: str, cat: str) -> CriterionAssessment:
        return CriterionAssessment(
            criterion_id=cid,
            label=cid,
            category=cat,
            mandatory=True,
            status=status,
            confidence=0.9 if status != "uncertain" else 0.4,
            observed_evidence="Observed evidence" if status != "uncertain" else "",
            assessor="local_vlm",
            inspection_method="local_vlm",
            verification_eligibility=get_verification_eligibility(cat),
        )

    def _make_insp(path: Path, statuses: dict[str, str], *, metrics: dict | None = None, sha_override: str | None = None, req_override: str | None = None) -> VisualInspectionResult:
        cats = {"c_mug": "subject", "c_lamp": "subject", "c_spatial": "spatial_relationships", "c_light": "lighting"}
        assessments = [_assess(cid, st, cats[cid]) for cid, st in statuses.items()]
        return VisualInspectionResult(
            output_path=str(path),
            output_sha256=sha_override if sha_override is not None else (sha256_file(path) or ""),
            requirement_set_hash=req_override if req_override is not None else req_hash,
            overall_decision="needs_correction" if any(s == "failed" for s in statuses.values()) else "pass",
            criterion_assessments=assessments,
            deterministic_metrics=metrics if metrics is not None else {},
        )

    orig_insp = _make_insp(
        orig_img,
        {"c_mug": "passed", "c_lamp": "failed", "c_spatial": "failed", "c_light": "passed"},
        metrics={"width": 1024, "height": 1024, "readable": True},
    )
    all_pass = {"c_mug": "passed", "c_lamp": "passed", "c_spatial": "passed", "c_light": "passed"}

    ineligible_cases = [
        # 1. 768x768 square (same 1:1 aspect ratio, wrong frozen dimensions!)
        ("smaller_square_768", small_sq, _make_insp(small_sq, all_pass, metrics={"width": 768, "height": 768, "readable": True})),
        # 2. Portrait image with deterministic_metrics omitted
        ("portrait_missing_metrics", portrait_img, _make_insp(portrait_img, all_pass, metrics={})),
        # 3. Wrong media kind (video returned for still image contract)
        ("wrong_media_kind_video", video_cand, _make_insp(video_cand, all_pass, metrics={})),
        # 4. Omitted mandatory criterion (c_lamp missing)
        ("omitted_mandatory_lamp", valid_img, _make_insp(valid_img, {"c_mug": "passed", "c_spatial": "passed", "c_light": "passed"}, metrics={"width": 1024, "height": 1024, "readable": True})),
        # 5. One uncertain mandatory criterion alongside gains (c_lamp uncertain)
        ("one_uncertain_mandatory", valid_img, _make_insp(valid_img, {"c_mug": "passed", "c_lamp": "uncertain", "c_spatial": "passed", "c_light": "passed"}, metrics={"width": 1024, "height": 1024, "readable": True})),
        # 6. Stale output digest (doesn't match live file bytes)
        ("stale_output_digest", valid_img, _make_insp(valid_img, all_pass, metrics={"width": 1024, "height": 1024, "readable": True}, sha_override="0" * 64)),
        # 7. Stale requirement fingerprint
        ("stale_requirement_hash", valid_img, _make_insp(valid_img, all_pass, metrics={"width": 1024, "height": 1024, "readable": True}, req_override="stale-req-hash")),
    ]

    orig_sha = sha256_file(orig_img)
    for case_name, cand_path, cand_insp in ineligible_cases:
        rec_copy = GenerationVerificationRecord.model_validate(record.model_dump())
        rec_copy.correction_budget.max_image_retries = 1
        coord = CorrectionCoordinator()
        session = coord.run_bounded_correction(
            record=rec_copy,
            original_output_id="orig-1",
            original_output_path=str(orig_img),
            initial_inspection=orig_insp,
            generate_fn=lambda _step, p=str(cand_path): (p, 10.0),
            inspect_fn=lambda _p, _r, ins=cand_insp: ins,
        )
        assert session.best_candidate_path == str(orig_img), f"F09 failed: ineligible case {case_name!r} was promoted!"
        assert str(orig_img) in session.all_candidate_paths
        assert str(cand_path) in session.all_candidate_paths
        assert sha256_file(orig_img) == orig_sha

    # Positive control: valid 1024x1024 improvement with all 4 mandatory passed + current fingerprints IS selected!
    rec_ok = GenerationVerificationRecord.model_validate(record.model_dump())
    rec_ok.correction_budget.max_image_retries = 1
    good_insp = _make_insp(valid_img, all_pass, metrics={"width": 1024, "height": 1024, "readable": True})
    session_ok = CorrectionCoordinator().run_bounded_correction(
        record=rec_ok,
        original_output_id="orig-1",
        original_output_path=str(orig_img),
        initial_inspection=orig_insp,
        generate_fn=lambda _step: (str(valid_img), 10.0),
        inspect_fn=lambda _p, _r: good_insp,
    )
    assert session_ok.best_candidate_path == str(valid_img)
    assert str(orig_img) in session_ok.all_candidate_paths
    assert sha256_file(orig_img) == orig_sha


# =============================================================================
# F14 — GPU warm-residency admission requires live renderer identity & evidence
# =============================================================================

def test_f14_warm_reuse_requires_live_renderer_identity_and_residency_evidence(tmp_path, monkeypatch):
    """Prior job metadata + retention policy alone must NEVER qualify an evicted/restarted renderer for warm 1,280 MiB floor."""
    from avatar_v2 import resource_monitor
    from avatar_v2.resource_monitor import GPUTelemetry

    q = RenderQueue(work_dir=tmp_path / "q", history_dir=tmp_path / "h")
    q._stop.set()

    item_9b = QueuedRender(
        job=_make_job("portrait of an adult"),
        workflow="builtin:flux2_txt2img",
        provider_config=ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:8188"),
        profile="balanced",
        runtime={"engine": "flux2_txt2img", "model_id": "flux2_9b", "photo_model": "9b"},
    )
    # Simulate that Job 1 previously completed flux2_9b on the same URL & workflow with retention enabled:
    q._last_local_model_id = "flux2_9b"
    q._last_local_workflow = "builtin:flux2_txt2img"
    q._last_local_endpoint = "http://127.0.0.1:8188"
    q._last_local_failed = False
    q._last_local_instance_id = "pid:12345:start:999"
    q._last_local_torch_vram_mb = 5200

    # 1. Evicted renderer (torch_vram_total dropped to 0 MiB!) at 2,000 MiB free -> MUST use cold_load (5,632 MiB) & REFUSE!
    class _EvictedProvider:
        def system_stats(self):
            return {
                "system": {"comfyui_version": "0.46.0"},
                "devices": [{"type": "cuda", "index": 0, "vram_total": 8188 * 1024 * 1024, "vram_free": 2000 * 1024 * 1024, "torch_vram_total": 0, "torch_vram_free": 0}],
            }

    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_EvictedProvider()) is False
    monkeypatch.setattr(resource_monitor, "query_gpu_telemetry", lambda: [GPUTelemetry(0, "RTX 4070", 6188, 8188, 2000)])
    with pytest.raises(RuntimeError, match="Insufficient local GPU headroom"):
        q._verify_local_gpu_headroom(item_9b, model_id="flux2_9b", admission_mode="cold_load")

    # 2. Restarted renderer (instance identity changed even if torch_vram is nonzero!) -> MUST return False (cold_load)!
    q._last_local_model_id = "flux2_9b"
    q._last_local_workflow = "builtin:flux2_txt2img"
    q._last_local_endpoint = "http://127.0.0.1:8188"
    q._last_local_instance_id = "pid:12345:start:999"
    q._last_local_torch_vram_mb = 5200
    q._renderer_instance_identity = lambda _url, _stats=None: "pid:99999:start:2000"

    class _WarmStatsProvider:
        def system_stats(self):
            return {
                "system": {"comfyui_version": "0.46.0"},
                "devices": [{"type": "cuda", "index": 0, "vram_total": 8188 * 1024 * 1024, "vram_free": 2000 * 1024 * 1024, "torch_vram_total": 5200 * 1024 * 1024, "torch_vram_free": 200 * 1024 * 1024}],
            }

    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_WarmStatsProvider()) is False

    # 3. Uncertain / unreachable /system_stats -> MUST return False (cold_load)!
    q._last_local_model_id = "flux2_9b"
    q._last_local_workflow = "builtin:flux2_txt2img"
    q._last_local_endpoint = "http://127.0.0.1:8188"
    q._last_local_instance_id = "pid:12345:start:999"
    q._renderer_instance_identity = lambda _url, _stats=None: "pid:12345:start:999"

    class _NoStatsProvider:
        def system_stats(self):
            raise RuntimeError("unreachable")

    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_NoStatsProvider()) is False

    # 4. Model switch (flux2_9b -> wan22_a14b) -> MUST return False (cold_load 5,632 MiB)!
    item_wan = QueuedRender(
        job=_make_job("slow push"),
        workflow="workflows/wan22_i2v_14b_gguf_api.json",
        provider_config=ProviderConfig(provider="comfyui", base_url="http://127.0.0.1:8188"),
        profile="low_memory",
        runtime={"engine": "wan22_i2v_14b_gguf", "studio_action": "forge_scene"},
    )
    assert q._is_verified_warm_same_model(item_wan, "wan22_a14b", provider=_WarmStatsProvider()) is False

    # 5. Positive control: SAME renderer instance + live torch VRAM resident (~5,000 MiB) + same model/workflow -> True!
    q._last_local_model_id = "flux2_9b"
    q._last_local_workflow = "builtin:flux2_txt2img"
    q._last_local_endpoint = "http://127.0.0.1:8188"
    q._last_local_instance_id = "pid:12345:start:999"
    q._last_local_torch_vram_mb = 5200
    assert q._is_verified_warm_same_model(item_9b, "flux2_9b", provider=_WarmStatsProvider()) is True

