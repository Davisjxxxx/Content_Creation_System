from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
import re
import secrets
import shutil
import sqlite3
from contextlib import closing, contextmanager
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from . import cloud_ledger
from .errors import classify_exception
from .gpu_memory import GPUMemoryManager
from .integrity import hash_files, sha256_file
from .models import ProviderConfig, RenderJob
from .ownership import (
    DirectoryWriterLock,
    copy_file_exclusive,
    read_json_safe,
    register_managed_asset,
    reserve_fresh_output_path,
)
from .providers import ComfyUIProvider, RunwayProvider
from .providers.comfyui import (
    ComfyUICancelledError,
    ComfyUIExecutionError,
    RendererSubmissionError,
    comfy_graph_sha256,
)
from .resource_monitor import MAX_SNAPSHOT_AGE_S, check_storage_for_job, estimate_job_storage_bytes
from .resource_planner import ResourcePlanner, WorkloadRequest

JobStatus = Literal["queued", "running", "done", "error", "cancelled"]
JobPhase = Literal[
    "queued",
    "preparing",
    "submitted",
    "rendering",
    "output_received",
    "inspecting",
    "correcting",
    "persisting",
    "complete",
    "cancelled",
    "failed",
    "recovery_required",
]
POST_SUBMIT_PHASES = {"submitted", "rendering", "output_received", "inspecting", "correcting", "persisting"}
ADMISSION_STATES = {
    "provisional",
    "committed",
    "dispatch_unresolved",
    "dispatch_authorized",
    "remote_submitted",
    "remote_reconciled",
    "recovery_required",
    "terminal_completed",
    "terminal_failed",
    "terminal_cancelled",
}
RECOVERY_HOLD_CATEGORIES = {
    "admission_indeterminate",
    "admission_unconfirmed",
    "checkpoint_corrupt",
    "persistence_failed",
    "receipt_unconfirmed",
}
# A page submission identity (uuid4 hex) chosen by the app window before it sends a request.
SUBMISSION_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
# Cryptographically bound confirmation receipt: r1.<submission_id>.<batch_digest>.<nonce>.<mac>
RECEIPT_PATTERN = re.compile(r"^r1\.([0-9a-f]{32})\.([0-9a-f]{32})\.([0-9a-f]{32})\.([0-9a-f]{64})$")
NOT_ACTIVATED_ON_RESTORE = (
    "Not started: the app closed before this request was confirmed, so it will not run automatically. "
    "Cancel it, then make it again if you still want it."
)
RECEIPT_UNCONFIRMED = (
    "Not started: the app window never confirmed it received this request, so it will not run automatically. "
    "Cancel it, then make it again if you still want it."
)
MEMORY_SENSITIVE_PROFILES = {"int8_12gb", "low_memory", "low_memory_quality"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv"}


def _uses_local_gpu(provider: Any) -> bool:
    """Local renderers (ComfyUI) need VRAM management; cloud providers declare uses_local_gpu = False."""
    return bool(getattr(provider, "uses_local_gpu", True))


def _keeps_image_models_loaded(item: "QueuedRender") -> bool:
    """FLUX.2 photo jobs keep their models loaded between runs so the next image replays fast.

    Only the image path (builtin:flux2_txt2img) opts into this: the Wan video weights are far
    larger (8.75 GB) and keep their unload-after-render behavior.
    """
    return item.workflow == "builtin:flux2_txt2img"


class PostReplaceSyncError(OSError):
    """Raised when parent-directory fsync fails after ``os.replace`` already exposed the new file."""


def write_durable(path: Path, text: str) -> None:
    """Atomically replace ``path`` via unique temp file + fsync, so crashes/concurrent writes never corrupt state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    replaced = False
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        replaced = True
        try:
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError as exc:
            if os.name == "posix":
                raise PostReplaceSyncError(exc.errno, exc.strerror, str(path.parent)) from exc
    except BaseException:
        if not replaced:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def _is_still_image_item(item: "QueuedRender") -> bool:
    wf = str(item.workflow or "").lower()
    if wf in {"builtin:flux2_txt2img", "builtin:flux2_masked_edit"}:
        return True
    eng = str(item.runtime.get("engine") or "").lower()
    if eng in {"flux2_txt2img", "flux2_masked_edit"}:
        return True
    act = str(item.runtime.get("studio_action") or "").lower()
    if act in {"forge_photo", "presenter", "angles", "sharpen"}:
        return True
    return False


def _extract_resolved_workflow_params(resolved: dict[str, Any]) -> dict[str, Any]:
    """Extract exact sampler seed, dimensions, frames, steps, cfg, and model directly from the resolved ComfyUI graph (RC-13)."""
    import hashlib as _hashlib

    if not isinstance(resolved, dict) or not resolved:
        return {}
    out: dict[str, Any] = {}
    seeds: list[int] = []
    for _nid, node in resolved.items():
        if not isinstance(node, dict):
            continue
        ctype = str(node.get("class_type") or "")
        inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        if ctype == "RandomNoise" and "noise_seed" in inputs:
            try:
                seeds.append(int(inputs["noise_seed"]))
            except (TypeError, ValueError):
                pass
        elif ctype == "KSamplerAdvanced":
            if "noise_seed" in inputs and str(inputs.get("add_noise", "enable")).lower() != "disable":
                try:
                    seeds.append(int(inputs["noise_seed"]))
                except (TypeError, ValueError):
                    pass
            elif "noise_seed" in inputs and not seeds:
                try:
                    seeds.append(int(inputs["noise_seed"]))
                except (TypeError, ValueError):
                    pass
            if "steps" in inputs and "steps" not in out:
                try:
                    out["steps"] = int(inputs["steps"])
                except (TypeError, ValueError):
                    pass
            if "cfg" in inputs and "cfg" not in out:
                try:
                    out["cfg"] = float(inputs["cfg"])
                except (TypeError, ValueError):
                    pass
        elif ctype == "KSampler":
            if "seed" in inputs:
                try:
                    seeds.append(int(inputs["seed"]))
                except (TypeError, ValueError):
                    pass
            if "steps" in inputs and "steps" not in out:
                try:
                    out["steps"] = int(inputs["steps"])
                except (TypeError, ValueError):
                    pass
            if "cfg" in inputs and "cfg" not in out:
                try:
                    out["cfg"] = float(inputs["cfg"])
                except (TypeError, ValueError):
                    pass
        elif ctype in {"EmptyFlux2LatentImage", "EmptyLatentImage"}:
            if "width" in inputs:
                try:
                    out["width"] = int(inputs["width"])
                except (TypeError, ValueError):
                    pass
            if "height" in inputs:
                try:
                    out["height"] = int(inputs["height"])
                except (TypeError, ValueError):
                    pass
            out.setdefault("frames", 1)
        elif ctype in {"WanImageToVideo", "WanFirstLastFrameToVideo", "WanFunControlToVideo"}:
            for k_src, k_dst in (("width", "width"), ("height", "height"), ("length", "frames")):
                if k_src in inputs:
                    try:
                        out[k_dst] = int(inputs[k_src])
                    except (TypeError, ValueError):
                        pass
        elif ctype in {"UnetLoaderGGUF", "UNETLoader"} and "unet_name" in inputs and "model" not in out:
            if isinstance(inputs["unet_name"], str) and inputs["unet_name"].strip():
                out["model"] = inputs["unet_name"].strip()
    if seeds:
        out["seed"] = seeds[0]
        out["resolved_seeds"] = list(dict.fromkeys(seeds))
    try:
        out["resolved_graph_sha256"] = _hashlib.sha256(
            json.dumps(resolved, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
    except (TypeError, ValueError):
        pass
    return out


def _snapshot_submitted_params(item: "QueuedRender", job: RenderJob) -> dict[str, Any]:
    """Capture the actual effective graph parameters submitted to the renderer (RC-13)."""
    amap = dict(job.asset_map or {})
    shot = job.shot

    def _int_opt(*keys: str, default: int) -> int:
        for k in keys:
            val = amap.get(k)
            if val is not None and str(val).strip() != "":
                try:
                    return int(float(val))
                except (TypeError, ValueError):
                    continue
        return default

    is_still = _is_still_image_item(item)
    seed = _int_opt("WAN_NOISE_SEED", "NOISE_SEED", "WAN_SEED", "SEED", default=int(shot.seed))
    width = _int_opt("WIDTH", "WAN_WIDTH", default=int(item.runtime.get("width") or shot.width))
    height = _int_opt("HEIGHT", "WAN_HEIGHT", default=int(item.runtime.get("height") or shot.height))
    frames = 1 if is_still else _int_opt("FRAMES", "WAN_LENGTH", default=int(item.runtime.get("frames") or shot.frames))
    steps = amap.get("STEPS") if amap.get("STEPS") is not None else item.runtime.get("steps")
    cfg = amap.get("CFG") if amap.get("CFG") is not None else item.runtime.get("cfg")
    model_file = (
        amap.get("FORGE_UNET")
        or amap.get("WAN5B_MODEL")
        or amap.get("WAN_HIGH_MODEL")
        or amap.get("WAN_DIFFUSION_MODEL")
        or item.runtime.get("model")
    )
    wf_sha = ""
    if item.workflow and not str(item.workflow).startswith(("builtin:", "runway:")):
        wf_p = Path(str(item.workflow)).expanduser()
        if wf_p.is_file():
            wf_sha = sha256_file(wf_p) or ""
    ref_keys = ("INIT_IMAGE", "LAST_FRAME", "SOURCE_IMAGE", "MASK_IMAGE", "REF_IMAGE_1", "REF_IMAGE_2", "REF_IMAGE_3", "REF_IMAGE_4")
    staged_refs = {k: str(amap[k]) for k in ref_keys if amap.get(k)}
    return {
        "seed": seed,
        "width": width,
        "height": height,
        "frames": frames,
        "steps": steps,
        "cfg": cfg,
        "model": str(model_file) if model_file is not None else None,
        "workflow": str(item.workflow or ""),
        "workflow_sha256": wf_sha,
        "staged_references": staged_refs,
    }


def _probe_output_media(outputs: list[str]) -> list[dict[str, Any]]:
    from .media_validation import validate_media
    return [validate_media(Path(output)) for output in outputs]


def _cloud_memory_event(reason: str) -> dict[str, Any]:
    return {
        "reason": reason,
        "skipped": True,
        "cleanup_requested": False,
        "detail": "Cloud provider job: no local GPU work, so local VRAM cleanup is not applicable.",
    }


@dataclass
class QueuedRender:
    job: RenderJob
    workflow: str
    provider_config: ProviderConfig
    profile: str
    runtime: dict[str, Any] = field(default_factory=dict)
    output_dir: str | None = None
    archive_dir: str | None = None
    chain_from_previous: bool = False
    label: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: JobStatus = "queued"
    phase: JobPhase = "queued"
    error: str = ""
    error_category: str = ""
    error_message: str = ""
    prompt_id: str | None = None
    outputs: list[str] = field(default_factory=list)
    partial_outputs: list[str] = field(default_factory=list)
    memory_events: list[dict[str, Any]] = field(default_factory=list)
    gpu_trace: dict[str, Any] = field(default_factory=dict)
    candidate_qa: dict[str, Any] = field(default_factory=dict)
    cloud_receipt: dict[str, Any] = field(default_factory=dict)
    output_hashes: dict[str, str] = field(default_factory=dict)
    submitted_params: dict[str, Any] = field(default_factory=dict)
    observed_media: list[dict[str, Any]] = field(default_factory=list)
    state_revision: int = 0
    queued_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None

    def public(self) -> dict[str, Any]:
        shot = self.job.shot
        sub = self.submitted_params or {}
        obs0 = next((m for m in (self.observed_media or []) if m.get("exists") and m.get("width")), {})
        eff_seed = sub.get("seed") if sub.get("seed") is not None else shot.seed
        eff_w = obs0.get("width") or sub.get("width") or self.runtime.get("width") or shot.width
        eff_h = obs0.get("height") or sub.get("height") or self.runtime.get("height") or shot.height
        eff_frames = obs0.get("frames") or sub.get("frames") or self.runtime.get("frames") or shot.frames
        return {
            "id": self.id,
            "job_id": self.job.job_id,
            "label": self.label or shot.shot_id,
            "engine": self.job.selected_engine,
            "provider": self.provider_config.provider,
            "cloud_receipt": self.cloud_receipt,
            "cloud_estimate": self.runtime.get("estimate_credits") if self.provider_config.provider != "comfyui" else None,
            "output_hashes": self.output_hashes,
            "requested_params": self.runtime.get("requested_params") or {},
            "effective_contract": self.runtime.get("effective_contract") or {},
            "submitted_params": self.submitted_params,
            "observed_media": self.observed_media,
            "state_revision": self.state_revision,
            "candidate_slot": self.runtime.get("candidate_slot"),
            "studio_action": self.runtime.get("studio_action"),
            "scene_provenance": self.runtime.get("scene_provenance"),
            "profile": self.profile,
            "seed": eff_seed,
            "status": self.status,
            "phase": self.phase,
            "error": self.error,
            "error_category": self.error_category,
            "error_message": self.error_message,
            "prompt_id": self.prompt_id,
            "renderer_endpoint": self.runtime.get("renderer_endpoint"),
            "renderer_finality": self.runtime.get("renderer_finality"),
            "corrective_submissions": self.runtime.get("corrective_submissions", []),
            "outputs": self.outputs,
            "partial_outputs": self.partial_outputs,
            "memory_events": self.memory_events,
            "gpu_trace": self.gpu_trace,
            "candidate_qa": self.candidate_qa,
            "verification_record": self.runtime.get("verification_record"),
            "chain_from_previous": self.chain_from_previous,
            "queued_at": self.queued_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_s": (
                ((self.finished_at or time.time()) - self.started_at)
                if self.started_at is not None
                else 0.0
            ),
            "avatar": self.job.avatar.display_name,
            "prompt": self.job.prompt[:400],
            "model": self.runtime.get("model") or sub.get("model"),
            "workflow": Path(self.workflow).name if self.workflow else "",
            "resolution": [int(eff_w), int(eff_h)],
            "frames": int(eff_frames),
            "duration_s": obs0.get("duration_s") or shot.duration_s,
            "steps": sub.get("steps") if sub.get("steps") is not None else self.runtime.get("steps"),
            "cfg": sub.get("cfg") if sub.get("cfg") is not None else self.runtime.get("cfg"),
        }


class AdmissionRejected(OSError):
    """The queue did not commit admission for this batch."""


class AdmissionIndeterminate(OSError):
    """The durable decision could not be read. The caller must reconcile the supplied job IDs."""

    def __init__(self, ids: list[str]):
        self.job_ids = tuple(ids)
        super().__init__(f"Admission outcome unknown for {', '.join(ids)}. Reconcile these job IDs before retrying.")

    def public(self) -> dict[str, Any]:
        return {"ok": False, "code": "admission_indeterminate", "job_ids": list(self.job_ids), "error": str(self)}


class RenderQueue:
    def __init__(
        self,
        work_dir: Path,
        memory_manager: GPUMemoryManager | None = None,
        history_dir: Path | None = None,
        candidate_qa_runner: Callable[[QueuedRender], dict[str, Any]] | None = None,
        ledger_path: Path | None = None,
        engine_restart: Callable[[], Any] | None = None,
        managed_assets_path: Path | None = None,
        on_job_finished: Callable[[QueuedRender], None] | None = None,
        comfy_ownership_authorizer: Any = None,
        comfy_instance_identity: Callable[[str], str | None] | None = None,
        ollama_url_resolver: Callable[[], str | None] | None = None,
        *,
        acquire_lock: bool = True,
    ):
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._dir_lock: DirectoryWriterLock | None = None
        if not acquire_lock:
            raise ValueError("A persistent render queue requires an exclusive writer lock")
        self._dir_lock = DirectoryWriterLock(self.work_dir / ".queue.lock")
        self._dir_lock.acquire()
        self._ledger_path = Path(ledger_path) if ledger_path else self.work_dir.parent / "cloud_ledger.jsonl"
        self._managed_assets_path = (
            Path(managed_assets_path) if managed_assets_path else self.work_dir.parent / "managed_assets.json"
        )
        self._on_job_finished = on_job_finished
        self._comfy_ownership_authorizer = comfy_ownership_authorizer
        self._comfy_instance_identity = comfy_instance_identity
        self._ollama_url_resolver = ollama_url_resolver
        self.history_dir = Path(history_dir) if history_dir else self.work_dir / "history"
        self.history_dir.mkdir(parents=True, exist_ok=True)
        self.memory_manager = memory_manager or GPUMemoryManager.from_environment()
        self.candidate_qa_runner = candidate_qa_runner
        # When a local render dies because the engine crashed or CUDA broke, the queue asks the app
        # to restart its own ComfyUI process once, then retries that shot. Never a process kill:
        # engine_restart is the app's idempotent engine_autostart, which only launches its own engine.
        self._engine_restart = engine_restart
        self._items: list[QueuedRender] = []
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_provider: ComfyUIProvider | None = None
        self._active_id: str | None = None
        self._last_local_workflow: str | None = None
        self._last_local_model_id: str | None = None
        self._last_local_endpoint: str | None = None
        self._last_local_instance_id: str | None = None
        self._last_local_torch_vram_mb: int | None = None
        self._last_local_prompt_id: str | None = None
        self._last_local_failed: bool = False
        self.resource_planner = ResourcePlanner()
        # Two-phase page admission (F10 / R-1). A batch submitted from the app window is accepted and
        # sealed, but it is not executable (now or after a restart) until the window confirms it
        # received the accepted result. token -> {"submission_id", "ids", "nonce", "accepted_at"}.
        self._awaiting_receipt: dict[str, dict[str, Any]] = {}
        # submission_id -> {"receipt_hash", "batch_digest", "tokens", "job_ids", "activation_recorded"}
        self._confirmed_receipts: dict[str, dict[str, Any]] = {}
        # submission_id -> {"tokens": {token: {"ids": [...], "state": ...}}}: idempotent replay this session.
        self._submissions: dict[str, dict[str, Any]] = {}
        self._inflight_submissions: set[str] = set()
        self._abandoned_submissions: set[str] = set()
        self._submission_ctx = threading.local()
        self._restore()
        self._thread = threading.Thread(target=self._worker, daemon=True, name="avatar-v2-render-queue")
        self._thread.start()

    def get_cancel_event(self, item_id: str) -> threading.Event:
        with self._lock:
            events = getattr(self, "_cancel_events", None)
            if events is None:
                events = {}
                self._cancel_events = events
            ev = events.get(item_id)
            if ev is None:
                ev = threading.Event()
                events[item_id] = ev
            return ev

    def add(self, item: QueuedRender) -> str:
        return self.add_many([item])[0]

    @contextmanager
    def _admission_writer(self):
        with self._lock:
            # Offline producers may stage a batch after shutdown, but only while
            # holding the same OS lock as the worker which will later restore it.
            if self._stop.is_set():
                lock = DirectoryWriterLock(self.work_dir / ".queue.lock")
                lock.acquire()
                try:
                    yield
                finally:
                    lock.release()
            else:
                yield

    def add_many(self, items: list[QueuedRender]) -> list[str]:
        if not items:
            return []
        ids = [item.id for item in items]
        token = uuid.uuid4().hex
        submission_id = self._current_submission()
        with self._admission_writer():
            if len(set(ids)) != len(ids) or any(
                item.id in ids for item in self._items
            ) or any((self.history_dir / f"{job_id}.json").exists() or
                     (self.work_dir / "items" / f"{job_id}.json").exists() for job_id in ids):
                raise ValueError("Queue item IDs must be unique")
            existing_sql = self._all_sqlite_admitted_ids()
            if any(job_id in existing_sql for job_id in ids):
                raise ValueError("Queue item IDs must be unique")
            for item in items:
                if not item.id or Path(item.id).name != item.id:
                    raise ValueError("Invalid queue item ID")
                item.runtime["admission_token"] = token
                item.runtime["admission_state"] = "provisional"
                item.runtime["dispatch_authorized"] = False
                item.runtime["recovery_hold"] = False
                item.state_revision += 1
            self._note_submission(submission_id, token, ids, "admitting")
            try:
                self._admitting = items
                self._admitting_by_id = {item.id: item for item in items}
                self._persist()
            except Exception as exc:
                self._discard_provisional(items)
                self._note_submission(submission_id, token, ids, "rejected")
                raise AdmissionRejected(str(exc)) from exc
            finally:
                self._admitting = None

            try:
                try:
                    self._commit_admission(token, ids)
                except Exception as exc:
                    # A commit, connection close, or storage error can be reported after SQLite
                    # committed. Never remove checkpoints or refund a budget on that basis alone.
                    try:
                        committed = self._admission_members(token)
                    except (sqlite3.Error, OSError, ValueError) as read_error:
                        self._set_recovery_hold(ids, token=token, reason="admission_commit_unreadable")
                        self._show_indeterminate_admission(items)
                        self._note_submission(submission_id, token, ids, "held")
                        raise AdmissionIndeterminate(ids) from read_error
                    if not committed:
                        self._discard_provisional(items)
                        self._note_submission(submission_id, token, ids, "rejected")
                        raise AdmissionRejected(str(exc)) from exc
                    if committed != set(ids):
                        self._set_recovery_hold(ids, token=token, reason="admission_partial_commit")
                        self._show_indeterminate_admission(items)
                        self._note_submission(submission_id, token, ids, "held")
                        raise AdmissionIndeterminate(ids) from exc

                # Phase 2: Authorize dispatch in SQLite FIRST, then seal each per-item checkpoint.
                # Because per-item checkpoints remain dispatch_authorized=False until AFTER SQLite
                # commit+readback succeeds, a late SQLite commit error (even when items/ is unwritable)
                # can NEVER leave a restart-executable checkpoint on disk.
                try:
                    self._authorize_dispatch(token, ids, items)
                except (sqlite3.Error, OSError, ValueError) as auth_exc:
                    self._set_recovery_hold(ids, token=token, reason="dispatch_authorization_unresolved", revoke_auth=True)
                    self._show_indeterminate_admission(items)
                    self._note_submission(submission_id, token, ids, "held")
                    raise AdmissionIndeterminate(ids) from auth_exc
            finally:
                self._admitting_by_id = {}

            # The caller result is now fixed as ACCEPTED. No branch above that raised
            # AdmissionIndeterminate or AdmissionRejected reaches this point.
            if submission_id:
                # F10 two-phase acknowledgement: the app window must confirm it received this result
                # (confirm_submission) before the batch is activated. Until then the worker skips it,
                # and a restart holds it, because the activation row does not exist.
                record = self._submissions.setdefault(submission_id, {"tokens": {}})
                # One secret nonce per submission; the receipt itself binds submission_id + batch_digest + nonce + MAC.
                nonce = record.setdefault("receipt_nonce", secrets.token_hex(16))
                self._awaiting_receipt[token] = {
                    "submission_id": submission_id,
                    "ids": list(ids),
                    "nonce": nonce,
                    "accepted_at": time.time(),
                }
                self._note_submission(submission_id, token, ids, "awaiting_receipt")
            self._items.extend(items)
            if not submission_id:
                # F10 activation fence for in-process producers (scene continuation, script broker, CLI):
                # they receive this result directly, so activation follows acceptance. If this write
                # fails, the accepted batch still runs in this session but waits for the owner after a
                # restart; it can never make a held or indeterminate batch executable.
                self._activate_batch(token, source="producer")
            try:
                self._persist_index()
            except OSError:
                pass  # Derived display index. Restore uses the committed job records.
        self._wake.set()
        return ids

    # ------------------------------------------------------------------ page submissions (two-phase)

    @staticmethod
    def valid_submission_id(submission_id: Any) -> str | None:
        value = submission_id if isinstance(submission_id, str) else ""
        return value if SUBMISSION_ID_PATTERN.fullmatch(value) else None

    @staticmethod
    def _receipt_batch_digest(submission_id: str, tokens: list[str], job_ids: list[str]) -> str:
        canonical = json.dumps(
            {"job_ids": sorted(set(job_ids)), "submission_id": submission_id, "tokens": sorted(set(tokens))},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()[:32]

    @staticmethod
    def _receipt_mac(submission_id: str, batch_digest: str, nonce: str) -> str:
        return hashlib.sha256(f"r1-confirm-v1|{submission_id}|{batch_digest}|{nonce}".encode("utf-8")).hexdigest()

    @classmethod
    def _build_receipt(cls, submission_id: str, tokens: list[str], job_ids: list[str], nonce: str) -> tuple[str, str]:
        batch_digest = cls._receipt_batch_digest(submission_id, tokens, job_ids)
        mac = cls._receipt_mac(submission_id, batch_digest, nonce)
        return f"r1.{submission_id}.{batch_digest}.{nonce}.{mac}", batch_digest

    @classmethod
    def _parse_receipt(cls, receipt: Any) -> tuple[str, str, str, str] | None:
        if not isinstance(receipt, str):
            return None
        match = RECEIPT_PATTERN.fullmatch(receipt)
        if not match:
            return None
        receipt_sid, batch_digest, nonce, mac = match.groups()
        expected_mac = cls._receipt_mac(receipt_sid, batch_digest, nonce)
        if not secrets.compare_digest(mac, expected_mac):
            return None
        return receipt_sid, batch_digest, nonce, mac

    @staticmethod
    def _receipt_hash(receipt: str) -> str:
        return hashlib.sha256(receipt.encode("utf-8")).hexdigest()

    def _awaiting_receipt_binding(self, submission_id: str) -> tuple[list[str], list[str], str, str] | None:
        tokens: list[str] = []
        job_ids: list[str] = []
        nonce: str | None = None
        for token, rec in self._awaiting_receipt.items():
            if rec["submission_id"] == submission_id:
                tokens.append(token)
                job_ids.extend(rec["ids"])
                if nonce is None:
                    nonce = rec["nonce"]
        if not tokens or not nonce:
            return None
        receipt, batch_digest = self._build_receipt(submission_id, tokens, job_ids, nonce)
        return tokens, job_ids, receipt, batch_digest

    @staticmethod
    def _confirm_failure(
        submission_id: str,
        *,
        code: str,
        error: str,
        summary: dict[str, Any] | None = None,
        state: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": False,
            "code": code,
            "error": error,
            "submission_id": submission_id,
        }
        if summary is not None:
            for key, value in summary.items():
                if key != "receipt":
                    payload[key] = value
        if state is not None:
            payload["state"] = state
        payload.setdefault("job_ids", [])
        payload.setdefault("held_ids", [])
        return payload

    def _read_durable_confirmation(self, submission_id: str) -> dict[str, Any] | None:
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return None
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='submission_confirmations'"
            ).fetchone()
            if not table:
                return None
            row = db.execute(
                "SELECT receipt_hash, batch_digest, tokens_json, job_ids_json, state, confirmed_at "
                "FROM submission_confirmations WHERE submission_id=?",
                (submission_id,),
            ).fetchone()
            if row is None:
                return None
            tokens = json.loads(str(row[2]))
            job_ids = json.loads(str(row[3]))
            if not isinstance(tokens, list) or not isinstance(job_ids, list):
                raise ValueError("Corrupt submission_confirmations record")
            return {
                "receipt_hash": str(row[0]),
                "batch_digest": str(row[1]),
                "tokens": [str(t) for t in tokens],
                "job_ids": [str(j) for j in job_ids],
                "state": str(row[4]),
                "confirmed_at": float(row[5] or 0.0),
            }

    def _activate_submission_batches(
        self,
        submission_id: str,
        tokens: list[str],
        job_ids: list[str],
        receipt_hash: str,
        batch_digest: str,
        *,
        source: str = "client_receipt",
    ) -> bool:
        now = time.time()
        sorted_tokens = sorted(set(tokens))
        sorted_ids = sorted(set(job_ids))
        try:
            with closing(sqlite3.connect(self.work_dir / "admissions.sqlite3")) as db, db:
                self._ensure_admission_schema(db)
                for token in sorted_tokens:
                    db.execute(
                        "INSERT OR IGNORE INTO dispatch_activations (token, activated_at, source) VALUES (?, ?, ?)",
                        (token, now, source),
                    )
                db.execute(
                    "INSERT OR REPLACE INTO submission_confirmations "
                    "(submission_id, receipt_hash, batch_digest, tokens_json, job_ids_json, state, confirmed_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, 'confirmed', ?, ?)",
                    (submission_id, receipt_hash, batch_digest, json.dumps(sorted_tokens), json.dumps(sorted_ids), now, now),
                )
            return True
        except (sqlite3.Error, OSError):
            try:
                durable = self._read_durable_confirmation(submission_id)
                return (
                    all(self._is_batch_activated(token) for token in sorted_tokens)
                    and durable is not None
                    and durable.get("state") == "confirmed"
                    and secrets.compare_digest(str(durable.get("receipt_hash") or ""), receipt_hash)
                    and secrets.compare_digest(str(durable.get("batch_digest") or ""), batch_digest)
                )
            except (sqlite3.Error, OSError, ValueError):
                return False

    def _current_submission(self) -> str | None:
        ctx = getattr(self, "_submission_ctx", None)
        return getattr(ctx, "submission_id", None) if ctx is not None else None

    @contextmanager
    def client_submission(self, submission_id: str):
        """Run one page request under its submission identity.

        Yields ``None`` when the request is new; every ``add_many`` in this thread is then recorded
        under ``submission_id`` and waits for ``confirm_submission``. Yields the existing status
        instead when the identity was already used, is still in flight, or was abandoned, so a
        retried or duplicated request can never create a second batch.
        """
        sid = self.valid_submission_id(submission_id)
        if sid is None:
            raise ValueError("Invalid submission ID")
        with self._lock:
            prior = None
            if sid in self._inflight_submissions:
                prior = {"submission_id": sid, "state": "in_progress"}
            elif sid in self._abandoned_submissions:
                prior = {"submission_id": sid, "state": "abandoned"}
            elif sid in self._submissions:
                prior = self._submission_summary(sid)
            else:
                durable = self._durable_submission_tokens(sid)
                if durable is None:
                    prior = {"submission_id": sid, "state": "indeterminate"}
                elif durable:
                    prior = self.submission_status(sid)
            if prior is None:
                self._inflight_submissions.add(sid)
        if prior is not None:
            yield prior
            return
        ctx = self._submission_ctx
        previous = getattr(ctx, "submission_id", None)
        ctx.submission_id = sid
        try:
            yield None
        finally:
            ctx.submission_id = previous
            with self._lock:
                self._inflight_submissions.discard(sid)
                self._submissions.setdefault(sid, {"tokens": {}})

    def _note_submission(self, submission_id: str | None, token: str, ids: list[str], state: str) -> None:
        if not submission_id:
            return
        record = self._submissions.setdefault(submission_id, {"tokens": {}})
        record["tokens"][token] = {"ids": list(ids), "state": state}

    def _durable_submission_tokens(self, submission_id: str) -> list[str] | None:
        """Tokens durably admitted under ``submission_id``; ``None`` when the database cannot be read."""
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return []
        except OSError:
            return None
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                table = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='client_submissions'"
                ).fetchone()
                if not table:
                    return []
                return [str(row[0]) for row in db.execute(
                    "SELECT token FROM client_submissions WHERE submission_id=? ORDER BY created_at", (submission_id,)
                )]
        except (sqlite3.Error, OSError, ValueError):
            return None

    def _is_hold(self, item: QueuedRender) -> bool:
        return item.status == "error" and item.phase == "recovery_required" and (
            item.error_category in RECOVERY_HOLD_CATEGORIES or bool(item.runtime.get("recovery_hold"))
        )

    def _token_state(self, token: str, ids: list[str], noted: str) -> str:
        if token in (getattr(self, "_awaiting_receipt", None) or {}):
            return "awaiting_receipt"
        if noted in {"rejected", "admitting"}:
            return noted
        by_id = {item.id: item for item in self._items}
        members = [by_id[job_id] for job_id in ids if job_id in by_id]
        if noted == "held" or any(self._is_hold(item) for item in members):
            return "held"
        if members and len(members) == len(ids):
            return "cancelled" if all(item.status == "cancelled" for item in members) else "accepted"
        return self._durable_token_state(token, ids)

    def _durable_token_state(self, token: str, ids: list[str]) -> str:
        """State of a batch that is no longer (fully) in memory, from SQLite: what the owner can rely on."""
        database = self.work_dir / "admissions.sqlite3"
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                rows = {str(job): (str(state), int(hold or 0)) for job, state, hold in db.execute(
                    "SELECT job, state, recovery_hold FROM admission_records WHERE token=?", (token,))}
        except (sqlite3.Error, OSError, ValueError):
            return "indeterminate"
        states = [rows.get(job_id, ("", 0)) for job_id in ids]
        if any(state == "terminal_completed" for state, _hold in states):
            return "accepted"
        if states and not any(hold for _state, hold in states) and all(
            state in {"terminal_completed", "terminal_failed"} for state, _hold in states
        ):
            return "accepted"
        if states and all(state == "terminal_cancelled" for state, _hold in states):
            return "cancelled"
        if any(hold or state != "dispatch_authorized" for state, hold in states):
            return "held"
        try:
            return "accepted" if self._is_batch_activated(token) else "held"
        except (sqlite3.Error, OSError, ValueError):
            return "indeterminate"

    def _submission_summary(self, submission_id: str) -> dict[str, Any]:
        record = self._submissions.get(submission_id) or {"tokens": {}}
        accepted: list[str] = []
        awaiting: list[str] = []
        held: list[str] = []
        states: list[str] = []
        receipt = None
        for token, entry in record["tokens"].items():
            state = self._token_state(token, entry["ids"], entry["state"])
            states.append(state)
            if state == "awaiting_receipt":
                awaiting.extend(entry["ids"])
            elif state == "accepted":
                accepted.extend(entry["ids"])
            elif state == "held":
                held.extend(entry["ids"])
        if awaiting:
            binding = self._awaiting_receipt_binding(submission_id)
            if binding is not None:
                receipt = binding[2]
        if "awaiting_receipt" in states:
            overall = "awaiting_receipt"
        elif "accepted" in states:
            overall = "accepted"
        elif "held" in states:
            overall = "held"
        elif "admitting" in states or "indeterminate" in states:
            overall = "indeterminate"  # an admission that never reported back (process fault mid-call)
        elif "cancelled" in states:
            overall = "cancelled"
        elif states:
            overall = "rejected"
        else:
            overall = "unknown"  # the request ran but queued nothing
        summary: dict[str, Any] = {
            "submission_id": submission_id,
            "state": overall,
            "job_ids": accepted + awaiting,
            "held_ids": held,
        }
        if receipt:
            summary["receipt"] = receipt
        return summary

    def submission_status(self, submission_id: Any, *, finalize: bool = False) -> dict[str, Any]:
        """Authoritative state of one page submission.

        ``unknown`` means nothing was admitted under this identity and no request with it is running.
        With ``finalize`` an unknown identity is also fenced, so a request still in transit with it is
        refused later instead of creating work the window has already given up on.
        """
        sid = self.valid_submission_id(submission_id)
        if sid is None:
            return {"submission_id": None, "state": "invalid"}
        with self._lock:
            if sid in self._inflight_submissions:
                return {"submission_id": sid, "state": "in_progress"}
            if sid in self._submissions:
                return self._submission_summary(sid)
            if sid in self._abandoned_submissions:
                return {"submission_id": sid, "state": "abandoned", "job_ids": [], "held_ids": []}
            tokens = self._durable_submission_tokens(sid)
            if tokens is None:
                return {"submission_id": sid, "state": "indeterminate", "job_ids": [], "held_ids": []}
            if not tokens:
                if finalize:
                    self._abandoned_submissions.add(sid)
                    return {"submission_id": sid, "state": "abandoned", "job_ids": [], "held_ids": []}
                return {"submission_id": sid, "state": "unknown", "job_ids": [], "held_ids": []}
            # Admitted by an earlier process: restart already decided (held unless it was activated).
            record = {"tokens": {}}
            for token in tokens:
                try:
                    members = sorted(self._admission_members(token))
                except (sqlite3.Error, OSError, ValueError):
                    return {"submission_id": sid, "state": "indeterminate", "job_ids": [], "held_ids": []}
                record["tokens"][token] = {"ids": members, "state": "restored"}
            self._submissions[sid] = record
            return self._submission_summary(sid)

    def confirm_submission(self, submission_id: Any, receipt: Any = None) -> dict[str, Any]:
        """The app window received the accepted result: activate those batches (F10 two-phase).

        Every confirmation is cryptographically bound to the original submission identity, the exact
        batch set, the authorized receipt, persisted confirmation state, and the current valid
        authorization lifecycle. Repeated identical valid confirmations are idempotent (including
        after restart); malformed, modified, wrong-batch, stale or revoked confirmations always fail.
        """
        sid = self.valid_submission_id(submission_id)
        if sid is None:
            return {
                "ok": False,
                "code": "invalid_submission_id",
                "error": "Invalid submission ID",
                "submission_id": None,
                "state": "invalid",
            }
        with self._admission_writer():
            binding = self._awaiting_receipt_binding(sid)
            if binding is not None:
                tokens, job_ids, expected_receipt, expected_digest = binding
                parsed = self._parse_receipt(receipt)
                if parsed is None:
                    return self._confirm_failure(
                        sid,
                        code="malformed_receipt",
                        error="Malformed confirmation receipt.",
                        summary=self._submission_summary(sid),
                    )
                receipt_sid, receipt_digest, _nonce, _mac = parsed
                if not secrets.compare_digest(receipt_sid, sid):
                    return self._confirm_failure(
                        sid,
                        code="wrong_submission",
                        error="This confirmation belongs to a different submission.",
                        summary=self._submission_summary(sid),
                    )
                if not secrets.compare_digest(receipt_digest, expected_digest):
                    return self._confirm_failure(
                        sid,
                        code="wrong_batch",
                        error="This confirmation does not match the accepted batch.",
                        summary=self._submission_summary(sid),
                    )
                if not secrets.compare_digest(receipt, expected_receipt):
                    return self._confirm_failure(
                        sid,
                        code="receipt_mismatch",
                        error="This confirmation does not match the accepted result.",
                        summary=self._submission_summary(sid),
                    )
                by_id = {item.id: item for item in self._items}
                if any(
                    (by_id.get(jid) is None or by_id[jid].status != "queued" or self._is_hold(by_id[jid]))
                    for jid in job_ids
                ):
                    for token in tokens:
                        self._awaiting_receipt.pop(token, None)
                    return self._confirm_failure(
                        sid,
                        code="confirmation_revoked",
                        error="This submission is no longer eligible for confirmation.",
                        summary=self._submission_summary(sid),
                    )
                receipt_hash = self._receipt_hash(receipt)
                activation_recorded = self._activate_submission_batches(
                    sid, tokens, job_ids, receipt_hash, expected_digest, source="client_receipt"
                )
                for token in tokens:
                    self._awaiting_receipt.pop(token, None)
                    entry = (self._submissions.get(sid) or {"tokens": {}})["tokens"].get(token)
                    if entry is not None:
                        entry["state"] = "accepted"
                self._confirmed_receipts[sid] = {
                    "receipt_hash": receipt_hash,
                    "batch_digest": expected_digest,
                    "tokens": sorted(set(tokens)),
                    "job_ids": sorted(set(job_ids)),
                    "activation_recorded": activation_recorded,
                }
                status = self.submission_status(sid)
                self._wake.set()
                return {"ok": True, **status, "activation_recorded": activation_recorded}

            status = self.submission_status(sid)
            state = status.get("state")
            if state in {"held", "cancelled", "rejected", "abandoned", "unknown", "in_progress", "indeterminate"}:
                code = "confirmation_revoked" if state in {"held", "cancelled"} else "confirmation_stale"
                return self._confirm_failure(
                    sid,
                    code=code,
                    error=f"Submission cannot be confirmed in state '{state}'.",
                    summary=status,
                )

            parsed = self._parse_receipt(receipt)
            if parsed is None:
                return self._confirm_failure(
                    sid,
                    code="malformed_receipt",
                    error="Malformed confirmation receipt.",
                    state="invalid_receipt",
                )
            receipt_sid, receipt_digest, _nonce, _mac = parsed
            if not secrets.compare_digest(receipt_sid, sid):
                return self._confirm_failure(
                    sid,
                    code="wrong_submission",
                    error="This confirmation belongs to a different submission.",
                    state="invalid_receipt",
                )

            try:
                durable_rec = self._read_durable_confirmation(sid)
                db_readable = True
            except (sqlite3.Error, OSError, ValueError):
                durable_rec = None
                db_readable = False

            mem_rec = self._confirmed_receipts.get(sid)
            if db_readable and durable_rec is not None:
                if durable_rec.get("state") != "confirmed":
                    return self._confirm_failure(
                        sid,
                        code="confirmation_revoked",
                        error="This confirmation has been revoked.",
                        state="invalid_receipt",
                    )
                expected_rec = durable_rec
            elif mem_rec is not None and not mem_rec.get("activation_recorded"):
                expected_rec = mem_rec
            elif not db_readable:
                return self._confirm_failure(
                    sid,
                    code="confirmation_unverifiable",
                    error="Persisted confirmation state could not be verified.",
                    state="indeterminate",
                )
            else:
                return self._confirm_failure(
                    sid,
                    code="confirmation_stale",
                    error="No persisted confirmation record exists for this submission.",
                    state="invalid_receipt",
                )

            if not secrets.compare_digest(receipt_digest, str(expected_rec["batch_digest"])):
                return self._confirm_failure(
                    sid,
                    code="wrong_batch",
                    error="This confirmation does not match the confirmed batch.",
                    state="invalid_receipt",
                )
            if not secrets.compare_digest(self._receipt_hash(receipt), str(expected_rec["receipt_hash"])):
                return self._confirm_failure(
                    sid,
                    code="receipt_mismatch",
                    error="This confirmation does not match the original receipt.",
                    state="invalid_receipt",
                )

            rec_tokens = list(expected_rec["tokens"])
            rec_job_ids = list(expected_rec["job_ids"])
            if not secrets.compare_digest(self._receipt_batch_digest(sid, rec_tokens, rec_job_ids), receipt_digest):
                return self._confirm_failure(
                    sid,
                    code="wrong_batch",
                    error="Persisted batch binding does not match this confirmation.",
                    state="invalid_receipt",
                )

            if db_readable and durable_rec is not None:
                durable_tokens = self._durable_submission_tokens(sid)
                if durable_tokens is None or not set(rec_tokens).issubset(set(durable_tokens)):
                    return self._confirm_failure(
                        sid,
                        code="wrong_batch",
                        error="Confirmed batch is not bound to this submission.",
                        state="invalid_receipt",
                    )
                try:
                    admitted_ids: set[str] = set()
                    for tok in rec_tokens:
                        tok_members = sorted(self._admission_members(tok))
                        admitted_ids.update(tok_members)
                        if self._durable_token_state(tok, tok_members) != "accepted":
                            return self._confirm_failure(
                                sid,
                                code="confirmation_revoked",
                                error="Authorization lifecycle for this batch is no longer active.",
                                state="invalid_receipt",
                            )
                except (sqlite3.Error, OSError, ValueError):
                    return self._confirm_failure(
                        sid,
                        code="confirmation_unverifiable",
                        error="Persisted batch membership could not be verified.",
                        state="indeterminate",
                    )
                if admitted_ids != set(rec_job_ids):
                    return self._confirm_failure(
                        sid,
                        code="wrong_batch",
                        error="Confirmed job IDs do not match persisted admission members.",
                        state="invalid_receipt",
                    )
                activation_recorded = True
            else:
                activation_recorded = False

            return {
                "ok": True,
                **status,
                "idempotent": True,
                "activation_recorded": activation_recorded,
            }

    def reconcile_submissions(self, claimed: Any) -> dict[str, Any]:
        """Called when the app window (re)loads with the submission identities it is still waiting on.

        Returns the authoritative state of each claimed identity (fencing unknown ones). Every other
        accepted batch still waiting for a confirmation has no window left to confirm it: it becomes a
        durable, visible, cancellable hold and will not run automatically.
        """
        wanted = [sid for sid in (claimed or []) if self.valid_submission_id(sid)] if isinstance(claimed, list) else []
        statuses = {sid: self.submission_status(sid, finalize=True) for sid in wanted}
        orphaned: list[str] = []
        with self._admission_writer():
            for token, rec in list(self._awaiting_receipt.items()):
                if rec["submission_id"] in wanted or rec["submission_id"] in self._inflight_submissions:
                    continue
                members = [item for item in self._items if item.runtime.get("admission_token") == token
                           and item.status == "queued"]
                self._hold_unconfirmed(token, members)
                self._awaiting_receipt.pop(token, None)
                entry = (self._submissions.get(rec["submission_id"]) or {"tokens": {}})["tokens"].get(token)
                if entry is not None:
                    entry["state"] = "held"
                orphaned.extend(item.id for item in members)
        return {"ok": True, "submissions": statuses, "held_unclaimed": orphaned}

    def _hold_unconfirmed(self, token: str, items: list[QueuedRender]) -> None:
        ids = [item.id for item in items]
        if ids:
            self._set_recovery_hold(ids, token=token, reason="receipt_unconfirmed", revoke_auth=True)
        for item in items:
            item.status, item.phase = "error", "recovery_required"
            item.error_category = "receipt_unconfirmed"
            item.error = item.error_message = RECEIPT_UNCONFIRMED
            item.runtime["dispatch_authorized"] = False
            item.runtime["recovery_hold"] = True
            item.runtime["admission_state"] = "dispatch_unresolved"
            item.state_revision += 1
            try:
                write_durable(self.work_dir / "items" / f"{item.id}.json", json.dumps(self._item_to_dict(item), indent=2))
            except OSError:
                pass  # No activation row exists for this batch, so a restart holds it regardless.
        try:
            self._persist_index()
        except OSError:
            pass

    @staticmethod
    def _ensure_admission_schema(db: sqlite3.Connection) -> None:
        db.execute("PRAGMA synchronous=EXTRA")
        db.execute("CREATE TABLE IF NOT EXISTS admissions (job TEXT PRIMARY KEY, token TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS dispatch_authorizations (job TEXT PRIMARY KEY, token TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS dispatch_sealed_batches ("
            "token TEXT PRIMARY KEY, "
            "member_count INTEGER NOT NULL, "
            "sealed_at REAL NOT NULL DEFAULT 0)"
        )
        # F10 activation fence: restart dispatch also requires this row. It is written only after the
        # caller-visible result is fixed as accepted (page submissions: after the window confirms it
        # received that result), so no held, indeterminate or rejected outcome can ever create it.
        db.execute(
            "CREATE TABLE IF NOT EXISTS dispatch_activations ("
            "token TEXT PRIMARY KEY, "
            "activated_at REAL NOT NULL DEFAULT 0, "
            "source TEXT NOT NULL DEFAULT '')"
        )
        # Idempotent page submission identity, committed atomically with the admission itself.
        db.execute(
            "CREATE TABLE IF NOT EXISTS client_submissions ("
            "submission_id TEXT NOT NULL, "
            "token TEXT NOT NULL, "
            "created_at REAL NOT NULL DEFAULT 0, "
            "PRIMARY KEY (submission_id, token))"
        )
        # Durable confirmation receipts bound to submission identity, batch digest, and lifecycle state.
        db.execute(
            "CREATE TABLE IF NOT EXISTS submission_confirmations ("
            "submission_id TEXT PRIMARY KEY, "
            "receipt_hash TEXT NOT NULL, "
            "batch_digest TEXT NOT NULL, "
            "tokens_json TEXT NOT NULL, "
            "job_ids_json TEXT NOT NULL, "
            "state TEXT NOT NULL, "
            "confirmed_at REAL NOT NULL DEFAULT 0, "
            "updated_at REAL NOT NULL DEFAULT 0)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS admission_records ("
            "job TEXT PRIMARY KEY, "
            "token TEXT NOT NULL, "
            "state TEXT NOT NULL, "
            "recovery_hold INTEGER NOT NULL DEFAULT 0, "
            "hold_reason TEXT NOT NULL DEFAULT '', "
            "payload_json TEXT NOT NULL DEFAULT '', "
            "prompt_id TEXT NOT NULL DEFAULT '', "
            "updated_at REAL NOT NULL DEFAULT 0)"
        )

    def _all_sqlite_admitted_ids(self) -> set[str]:
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return set()
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admissions'").fetchone()
                if not table:
                    return set()
                return {row[0] for row in db.execute("SELECT job FROM admissions")}
        except (sqlite3.Error, OSError):
            return set()

    def _commit_admission(self, token: str, ids: list[str]) -> None:
        # SQLite's rollback journal makes the decision atomic even if removing a
        # provisional job file also fails. Both tables and job snapshots commit as a batch.
        by_id = getattr(self, "_admitting_by_id", None) or {}
        now = time.time()
        record_rows = []
        for job_id in ids:
            item = by_id.get(job_id)
            payload_json = ""
            if item is not None:
                snap = self._item_to_dict(item)
                snap.setdefault("runtime", {})["admission_state"] = "committed"
                snap["runtime"]["dispatch_authorized"] = False
                payload_json = json.dumps(snap)
            record_rows.append((job_id, token, "committed", 0, "", payload_json, "", now))
        submission_id = self._current_submission()
        with closing(sqlite3.connect(self.work_dir / "admissions.sqlite3")) as db, db:
            self._ensure_admission_schema(db)
            db.executemany("INSERT INTO admissions VALUES (?, ?)", ((job_id, token) for job_id in ids))
            if submission_id:
                db.execute(
                    "INSERT OR IGNORE INTO client_submissions (submission_id, token, created_at) VALUES (?, ?, ?)",
                    (submission_id, token, now),
                )
            db.executemany(
                "INSERT OR REPLACE INTO admission_records "
                "(job, token, state, recovery_hold, hold_reason, payload_json, prompt_id, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                record_rows,
            )

    def _set_recovery_hold(
        self,
        ids: list[str],
        *,
        token: str | None = None,
        reason: str = "dispatch_unresolved",
        revoke_auth: bool = False,
    ) -> bool:
        """Best-effort durable SQLite recovery hold preventing automatic execution on restart.

        Returns True only when the SQLite transaction actually committed.
        """
        if not ids and not token:
            return False
        now = time.time()
        try:
            with closing(sqlite3.connect(self.work_dir / "admissions.sqlite3")) as db, db:
                self._ensure_admission_schema(db)
                if revoke_auth:
                    revoked_tokens: list[str] = []
                    if token:
                        db.execute("DELETE FROM dispatch_authorizations WHERE token=?", (token,))
                        db.execute("DELETE FROM dispatch_sealed_batches WHERE token=?", (token,))
                        db.execute("DELETE FROM dispatch_activations WHERE token=?", (token,))
                        revoked_tokens.append(token)
                    elif ids:
                        db.executemany("DELETE FROM dispatch_authorizations WHERE job=?", ((jid,) for jid in ids))
                        for jid in ids:
                            row = db.execute("SELECT token FROM admissions WHERE job=?", (jid,)).fetchone()
                            if row is not None:
                                tok_str = str(row[0])
                                db.execute("DELETE FROM dispatch_sealed_batches WHERE token=?", (tok_str,))
                                db.execute("DELETE FROM dispatch_activations WHERE token=?", (tok_str,))
                                revoked_tokens.append(tok_str)
                    for tok_str in dict.fromkeys(revoked_tokens):
                        for conf_sid, conf_tokens_json in db.execute(
                            "SELECT sc.submission_id, sc.tokens_json FROM submission_confirmations sc "
                            "JOIN client_submissions cs ON cs.submission_id = sc.submission_id "
                            "WHERE cs.token=?",
                            (tok_str,),
                        ).fetchall():
                            try:
                                conf_tokens = json.loads(str(conf_tokens_json))
                            except ValueError:
                                conf_tokens = []
                            if isinstance(conf_tokens, list) and tok_str in conf_tokens:
                                db.execute(
                                    "UPDATE submission_confirmations SET state='revoked', updated_at=? "
                                    "WHERE submission_id=?",
                                    (now, str(conf_sid)),
                                )
                if ids:
                    for job_id in ids:
                        row = db.execute("SELECT token, payload_json, prompt_id FROM admission_records WHERE job=?", (job_id,)).fetchone()
                        if row is not None:
                            db.execute(
                                "UPDATE admission_records SET state='dispatch_unresolved', recovery_hold=1, "
                                "hold_reason=?, updated_at=? WHERE job=?",
                                (reason, now, job_id),
                            )
                        elif token:
                            db.execute(
                                "INSERT OR IGNORE INTO admission_records "
                                "(job, token, state, recovery_hold, hold_reason, payload_json, prompt_id, updated_at) "
                                "VALUES (?, ?, 'dispatch_unresolved', 1, ?, '', '', ?)",
                                (job_id, token, reason, now),
                            )
                elif token:
                    db.execute(
                        "UPDATE admission_records SET state='dispatch_unresolved', recovery_hold=1, "
                        "hold_reason=?, updated_at=? WHERE token=?",
                        (reason, now, token),
                    )
            return True
        except (sqlite3.Error, OSError):
            return False

    def _checkpoints_all_sealed_on_disk(self, token: str, ids: list[str]) -> bool:
        """Authoritative on-disk readback checking whether every batch item is already durably sealed (F10)."""
        items_dir = self.work_dir / "items"
        for job_id in ids:
            path = items_dir / f"{job_id}.json"
            data = read_json_safe(path, None, quarantine=False, expected_type=dict)
            if not isinstance(data, dict) or str(data.get("id") or "") != job_id:
                return False
            if data.get("status") != "queued":
                return False
            rt = data.get("runtime") if isinstance(data.get("runtime"), dict) else {}
            if rt.get("admission_token") != token or rt.get("dispatch_authorized") is not True:
                return False
            if rt.get("recovery_hold") or rt.get("admission_indeterminate"):
                return False
        return bool(ids)

    def _reconcile_terminal_sqlite(self, job_id: str, committed: dict[str, Any]) -> None:
        """Idempotently reconcile durable terminal/recovery history back into SQLite, retiring stale grants (F18)."""
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return
        status = str(committed.get("status") or "")
        phase = str(committed.get("phase") or "")
        prompt_id = str(committed.get("prompt_id") or "")
        if status == "done":
            state, hold, reason = "terminal_completed", 0, ""
        elif status == "cancelled":
            state, hold, reason = "terminal_cancelled", 0, ""
        elif phase == "recovery_required":
            # F18: Lost remote acknowledgement or unresolved recovery state must NOT be flattened into terminal_failed!
            state = "recovery_required"
            hold = 1
            reason = str(committed.get("error_category") or "recovery_required")
        else:
            state, hold, reason = "terminal_failed", 0, ""
        now = time.time()
        try:
            with closing(sqlite3.connect(database)) as db, db:
                self._ensure_admission_schema(db)
                db.execute("DELETE FROM dispatch_authorizations WHERE job=?", (job_id,))
                existing = db.execute("SELECT 1 FROM admission_records WHERE job=?", (job_id,)).fetchone()
                if existing:
                    db.execute(
                        "UPDATE admission_records SET state=?, recovery_hold=?, hold_reason=?, "
                        "prompt_id=CASE WHEN ? != '' THEN ? ELSE prompt_id END, updated_at=? WHERE job=?",
                        (state, hold, reason, prompt_id, prompt_id, now, job_id),
                    )
                else:
                    row = db.execute("SELECT token FROM admissions WHERE job=?", (job_id,)).fetchone()
                    if row is not None:
                        db.execute(
                            "INSERT OR IGNORE INTO admission_records "
                            "(job, token, state, recovery_hold, hold_reason, payload_json, prompt_id, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, '', ?, ?)",
                            (job_id, str(row[0]), state, hold, reason, prompt_id, now),
                        )
        except (sqlite3.Error, OSError):
            pass

    def _update_admission_state(
        self,
        item: QueuedRender,
        state: str,
        *,
        recovery_hold: bool | None = None,
        hold_reason: str | None = None,
        persist_payload: bool = False,
    ) -> None:
        """Best-effort update of the authoritative SQLite admission state machine."""
        if state not in ADMISSION_STATES:
            return
        item.runtime["admission_state"] = state
        if recovery_hold is not None:
            item.runtime["recovery_hold"] = bool(recovery_hold)
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return
        now = time.time()
        payload_json = json.dumps(self._item_to_dict(item)) if persist_payload else None
        try:
            with closing(sqlite3.connect(database)) as db, db:
                self._ensure_admission_schema(db)
                existing = db.execute("SELECT 1 FROM admission_records WHERE job=?", (item.id,)).fetchone()
                if not existing:
                    return
                if payload_json is not None and recovery_hold is not None:
                    db.execute(
                        "UPDATE admission_records SET state=?, recovery_hold=?, hold_reason=?, "
                        "payload_json=?, prompt_id=?, updated_at=? WHERE job=?",
                        (state, 1 if recovery_hold else 0, hold_reason or "", payload_json, str(item.prompt_id or ""), now, item.id),
                    )
                elif payload_json is not None:
                    db.execute(
                        "UPDATE admission_records SET state=?, payload_json=?, prompt_id=?, updated_at=? WHERE job=?",
                        (state, payload_json, str(item.prompt_id or ""), now, item.id),
                    )
                elif recovery_hold is not None:
                    db.execute(
                        "UPDATE admission_records SET state=?, recovery_hold=?, hold_reason=?, prompt_id=?, updated_at=? WHERE job=?",
                        (state, 1 if recovery_hold else 0, hold_reason or "", str(item.prompt_id or ""), now, item.id),
                    )
                else:
                    db.execute(
                        "UPDATE admission_records SET state=?, prompt_id=?, updated_at=? WHERE job=?",
                        (state, str(item.prompt_id or ""), now, item.id),
                    )
        except (sqlite3.Error, OSError):
            pass

    def _is_batch_sealed(self, token: str, *, expected_count: int | None = None) -> bool:
        """Read back whether Step 3 committed the single authoritative batch seal in SQLite."""
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return False
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatch_sealed_batches'"
            ).fetchone()
            if not table:
                return False
            row = db.execute(
                "SELECT member_count FROM dispatch_sealed_batches WHERE token=?",
                (token,),
            ).fetchone()
            if row is None:
                return False
            sealed_count = int(row[0] or 0)
            if sealed_count <= 0:
                return False
            if expected_count is not None and sealed_count != int(expected_count):
                return False
            return True

    def _authorize_dispatch(self, token: str, ids: list[str], items: list[QueuedRender]) -> None:
        """Persist post-commit dispatch authorization using a single authoritative SQLite seal (F10 / A-01).

        Three-step ordering invariant:
        1. Commit per-job ``dispatch_authorizations`` in SQLite while per-item checkpoints still have
           ``dispatch_authorized=False`` and ``dispatch_sealed_batches`` has NO row for ``token``.
           If Step 1 fails, checkpoints on disk remain unsealed (RC7 ``LateAfterCommit`` invariant).
        2. Seal every per-item checkpoint with ``dispatch_authorized=True`` via ``write_durable``.
           If ANY error occurs here — including post-replace directory fsync ``EMFILE`` or transient
           readback faults — ``dispatch_sealed_batches`` STILL has no row for ``token``. Even if
           best-effort revocation also fails under FD exhaustion, restart will refuse execution (0 POSTs).
        3. Commit ``dispatch_sealed_batches(token, len(ids))`` in a single atomic SQLite transaction.
           This single SQLite commit is the SOLE activation point that makes the batch executable on
           restart, eliminating split-brain between caller truth and restart truth.
        """
        now = time.time()
        try:
            with closing(sqlite3.connect(self.work_dir / "admissions.sqlite3")) as db, db:
                self._ensure_admission_schema(db)
                db.executemany(
                    "INSERT OR IGNORE INTO dispatch_authorizations VALUES (?, ?)",
                    ((job_id, token) for job_id in ids),
                )
                db.executemany(
                    "UPDATE admission_records SET state='dispatch_authorized', updated_at=? "
                    "WHERE job=? AND token=? AND recovery_hold=0",
                    ((now, job_id, token) for job_id in ids),
                )
        except (sqlite3.Error, OSError, ValueError):
            if self._dispatch_authorized_members(token, require_batch_sealed=False) != set(ids):
                raise

        items_dir = self.work_dir / "items"
        try:
            for item in items:
                item.runtime["dispatch_authorized"] = True
                item.runtime["admission_state"] = "dispatch_authorized"
                item.runtime["recovery_hold"] = False
                item.state_revision += 1
                write_durable(items_dir / f"{item.id}.json", json.dumps(self._item_to_dict(item), indent=2))
        except OSError:
            # Step 3 has NOT run, so ``dispatch_sealed_batches`` has no row for ``token``.
            # Even if best-effort revocation fails (e.g. EMFILE or lock contention), restart
            # cannot execute this batch (0 POSTs).
            self._set_recovery_hold(ids, token=token, reason="checkpoint_seal_failed", revoke_auth=True)
            for item in items:
                item.runtime["dispatch_authorized"] = False
                item.runtime["admission_state"] = "dispatch_unresolved"
                item.runtime["recovery_hold"] = True
            raise

        batch_sealed_committed = False
        try:
            with closing(sqlite3.connect(self.work_dir / "admissions.sqlite3")) as db:
                self._ensure_admission_schema(db)
                db.execute(
                    "INSERT OR REPLACE INTO dispatch_sealed_batches (token, member_count, sealed_at) "
                    "VALUES (?, ?, ?)",
                    (token, len(ids), time.time()),
                )
                db.commit()
                batch_sealed_committed = True
        except (sqlite3.Error, OSError, ValueError):
            if not batch_sealed_committed:
                try:
                    if self._is_batch_sealed(token, expected_count=len(ids)):
                        batch_sealed_committed = True
                except (sqlite3.Error, OSError, ValueError):
                    pass
            if not batch_sealed_committed:
                self._set_recovery_hold(ids, token=token, reason="batch_seal_commit_failed", revoke_auth=True)
                for item in items:
                    item.runtime["dispatch_authorized"] = False
                    item.runtime["admission_state"] = "dispatch_unresolved"
                    item.runtime["recovery_hold"] = True
                raise

    def _activate_batch(self, token: str, *, source: str) -> bool:
        """F10 activation fence: the only write that lets a restart auto-dispatch an accepted batch.

        Callers reach this only after the caller-visible result is fixed as accepted. A failure can
        only make that accepted batch wait for the owner after a restart (visible, cancellable); it can
        never make a held or indeterminate batch executable. Returns whether the row is known durable.
        """
        try:
            with closing(sqlite3.connect(self.work_dir / "admissions.sqlite3")) as db, db:
                self._ensure_admission_schema(db)
                db.execute(
                    "INSERT OR IGNORE INTO dispatch_activations (token, activated_at, source) VALUES (?, ?, ?)",
                    (token, time.time(), source),
                )
            return True
        except (sqlite3.Error, OSError):
            try:  # the commit may have become durable before it reported an error
                return self._is_batch_activated(token)
            except (sqlite3.Error, OSError, ValueError):
                return False

    def _is_batch_activated(self, token: str) -> bool:
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return False
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatch_activations'"
            ).fetchone()
            if not table:
                return False
            return db.execute("SELECT 1 FROM dispatch_activations WHERE token=?", (token,)).fetchone() is not None

    def _dispatch_authorized_members(self, token: str, *, require_batch_sealed: bool = True) -> set[str]:
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return set()
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatch_authorizations'").fetchone()
            if not table:
                return set()
            if require_batch_sealed:
                has_sealed = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatch_sealed_batches'"
                ).fetchone()
                if has_sealed:
                    sealed_row = db.execute(
                        "SELECT member_count FROM dispatch_sealed_batches WHERE token=?",
                        (token,),
                    ).fetchone()
                    if sealed_row is None:
                        return set()
                    sealed_count = int(sealed_row[0] or 0)
                    admitted_row = db.execute(
                        "SELECT COUNT(*) FROM admissions WHERE token=?",
                        (token,),
                    ).fetchone()
                    admitted_count = int(admitted_row[0] or 0) if admitted_row is not None else 0
                    if sealed_count <= 0 or sealed_count != admitted_count:
                        return set()
                    # F10 / R-1: a sealed batch is executable on restart only once activated. The seal
                    # commit's acknowledgement can be lost; activation is never attempted on any path
                    # that reported the batch as held, indeterminate or rejected.
                    has_activations = db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatch_activations'"
                    ).fetchone()
                    if not has_activations or db.execute(
                        "SELECT 1 FROM dispatch_activations WHERE token=?", (token,)
                    ).fetchone() is None:
                        return set()
            has_records = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admission_records'").fetchone()
            if has_records:
                return {
                    row[0]
                    for row in db.execute(
                        "SELECT da.job FROM dispatch_authorizations da "
                        "LEFT JOIN admission_records ar ON ar.job = da.job "
                        "WHERE da.token=? AND COALESCE(ar.recovery_hold, 0) = 0 "
                        "AND COALESCE(ar.state, 'dispatch_authorized') = 'dispatch_authorized'",
                        (token,),
                    )
                }
            return {row[0] for row in db.execute("SELECT job FROM dispatch_authorizations WHERE token=?", (token,))}

    def _discard_provisional(self, items: list[QueuedRender]) -> None:
        for item in items:
            try:
                self._drop_item_file(item)
            except OSError:
                pass  # Without a committed admission row, restore cannot execute the file.

    def _show_indeterminate_admission(self, items: list[QueuedRender]) -> None:
        items_dir = self.work_dir / "items"
        for item in items:
            item.status, item.phase = "error", "recovery_required"
            item.error_category = "admission_indeterminate"
            item.error = item.error_message = "Admission could not be verified. Reconcile this job ID before retrying."
            item.runtime["admission_indeterminate"] = True
            item.runtime["dispatch_authorized"] = False
            item.runtime["admission_state"] = "dispatch_unresolved"
            item.runtime["recovery_hold"] = True
            item.state_revision += 1
            if not any(existing.id == item.id for existing in self._items):
                self._items.append(item)
            try:
                # Durably record the indeterminate recovery state so restart requires explicit
                # reconciliation instead of blindly auto-executing an unacknowledged job.
                write_durable(items_dir / f"{item.id}.json", json.dumps(self._item_to_dict(item), indent=2))
            except OSError:
                pass
        try:
            self._persist_index()
        except OSError:
            pass  # The original provisional checkpoints and the database remain available for reconciliation.

    def _admission_members(self, token: str) -> set[str]:
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return set()
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admissions'").fetchone()
            if not table:
                return set()
            return {row[0] for row in db.execute("SELECT job FROM admissions WHERE token=?", (token,))}

    def _item_view(self, item: QueuedRender) -> dict[str, Any]:
        committed = self._has_committed_terminal_history(item.id)
        if committed is None:
            return item.public()
        cleanup = [event for event in item.memory_events if event.get("reason") == "checkpoint-retirement-failed"]
        if cleanup:
            return {**committed, "memory_events": [*(committed.get("memory_events") or []), *cleanup]}
        return committed

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            awaiting = getattr(self, "_awaiting_receipt", None) or {}
            entries = []
            for item in self._items:
                view = self._item_view(item)
                if item.status == "queued" and item.runtime.get("admission_token") in awaiting:
                    view = {**view, "awaiting_confirmation": True}
                entries.append(view)
        from .inspection_contract import present_job
        return [present_job(entry) for entry in entries]

    def held(self) -> list[dict[str, Any]]:
        """Every nonterminal recovery hold, with whether "it will not run automatically" is durably true.

        ``durable_hold`` is computed from what is on disk now (the checkpoint and SQLite), modelling
        what the next launch would do. When it is not yet true, the hold marker is written again: a
        hold write is the only retry here, never a retry of the work itself.
        """
        with self._lock:
            candidates = [item for item in self._items
                          if self._is_hold(item) and self._has_committed_terminal_history(item.id) is None]
        views: list[dict[str, Any]] = []
        for item in candidates:
            durable = self._hold_survives_restart(item)
            if durable is not True:
                try:
                    with self._admission_writer():
                        if self._is_hold(item):
                            write_durable(self.work_dir / "items" / f"{item.id}.json",
                                          json.dumps(self._item_to_dict(item), indent=2))
                except OSError:
                    pass
                durable = self._hold_survives_restart(item)
            views.append({
                "id": item.id,
                "label": item.label or item.job.shot.shot_id,
                "category": item.error_category or "recovery_required",
                "reason": item.error_message or item.error,
                "action": item.runtime.get("studio_action"),
                "provider": item.provider_config.provider,
                "queued_at": item.queued_at,
                "durable_hold": durable is True,
            })
        return views

    def _hold_survives_restart(self, item: QueuedRender) -> bool | None:
        """Would the next launch hold this job again (never dispatch it)? ``None`` if storage is unreadable.

        Mirrors ``_restore``: hold markers in the checkpoint always hold; a missing or damaged
        checkpoint becomes a reconstructed hold; a queued checkpoint is dispatched only when SQLite
        has its grant, an unheld record, the batch seal and the activation row; a running checkpoint
        that never reached the renderer is requeued, so it does not count as held.
        """
        path = self.work_dir / "items" / f"{item.id}.json"
        try:
            path.stat()
        except FileNotFoundError:
            return True
        except OSError:
            return None
        data = read_json_safe(path, None, quarantine=False, expected_type=dict)
        if not isinstance(data, dict) or str(data.get("id") or "") != item.id:
            return True
        runtime = data.get("runtime") if isinstance(data.get("runtime"), dict) else {}
        if (data.get("error_category") in RECOVERY_HOLD_CATEGORIES
                or runtime.get("recovery_hold") or runtime.get("admission_indeterminate")):
            return True
        status = data.get("status")
        if status == "running":
            return bool(data.get("prompt_id") or runtime.get("submission_token")
                        or data.get("phase") in POST_SUBMIT_PHASES)
        if status != "queued":
            return True
        token = runtime.get("admission_token")
        if not token or runtime.get("dispatch_authorized") is not True:
            return True
        try:
            if item.id not in self._dispatch_authorized_members(str(token)):
                return True
        except (sqlite3.Error, OSError, ValueError):
            return None
        return False

    def memory_status(self) -> dict[str, Any]:
        return self.memory_manager.status()

    def clear_finished(self) -> int:
        with self._lock:
            before = len(self._items)
            self._items = [
                item for item in self._items
                if (
                    item.status in {"queued", "running"}
                    or item.error_category in RECOVERY_HOLD_CATEGORIES
                    or item.runtime.get("recovery_hold")
                )
            ]
            removed = before - len(self._items)
            self._persist()
            return removed

    @staticmethod
    def _interrupt_provider(provider: Any, prompt_id: str | None) -> None:
        interrupt = getattr(provider, "interrupt", None)
        if not callable(interrupt):
            return
        try:
            sig = inspect.signature(interrupt)
            params = sig.parameters
            if "prompt_id" in params:
                kwargs: dict[str, Any] = {"prompt_id": prompt_id}
                if "allow_global" in params:
                    kwargs["allow_global"] = False
                interrupt(**kwargs)
                return
        except (TypeError, ValueError):
            pass
        # A provider without a prompt-scoped cancel operation cannot be interrupted safely.

    def cancel(self, item_id: str) -> bool:
        cancelled_queued_item: QueuedRender | None = None
        with self._lock:
            for item in self._items:
                if item.id != item_id:
                    continue
                is_recovery_hold = (
                    item.error_category in RECOVERY_HOLD_CATEGORIES
                    or bool(item.runtime.get("recovery_hold"))
                )
                if item.status == "queued" or (item.status == "error" and item.phase == "recovery_required" and is_recovery_hold):
                    self.get_cancel_event(item.id).set()
                    item.status = "cancelled"
                    item.phase = "cancelled"
                    if is_recovery_hold:
                        item.error_category = "cancelled_during_recovery"
                        item.error = item.error_message = "Cancelled during admission recovery."
                        item.runtime["recovery_hold"] = False
                        item.runtime["dispatch_authorized"] = False
                    item.state_revision += 1
                    item.finished_at = time.time()
                    if not self._finalize_terminal(item):
                        return False
                    try:
                        self._persist_index()
                    except OSError:
                        pass  # The terminal receipt is already authoritative.
                    cancelled_queued_item = item
                    break
                if item.status == "running":
                    if item.phase == "recovery_required":
                        return False
                    ev = self.get_cancel_event(item.id)
                    ev.set()
                    prev_phase = item.phase
                    item.runtime["cancelled_during_phase"] = prev_phase
                    if (prev_phase not in {"inspecting", "correcting", "persisting", "output_received"}
                            and self._active_id == item.id and self._active_provider is not None):
                        try:
                            self._interrupt_provider(self._active_provider, item.prompt_id)
                        except Exception:
                            pass
                    item.status = "cancelled"
                    item.phase = "cancelled"
                    item.state_revision += 1
                    item.finished_at = time.time()
                    committed = self._finalize_terminal(item)
                    try:
                        self._persist_index()
                    except OSError:
                        pass
                    return committed
                return False
        if cancelled_queued_item is not None:
            with self._lock:
                token = cancelled_queued_item.runtime.get("admission_token")
                awaiting = getattr(self, "_awaiting_receipt", None) or {}
                if token in awaiting and not any(
                    it.runtime.get("admission_token") == token and it.status == "queued" for it in self._items
                ):
                    awaiting.pop(token, None)
            # F13 / RC-19: Release staged reference pins on queued cancellation as well as worker finish!
            on_finished = getattr(self, "_on_job_finished", None)
            if callable(on_finished):
                try:
                    on_finished(cancelled_queued_item)
                except Exception:
                    pass
            return True
        return False

    def _release_dir_lock(self) -> None:
        lock = getattr(self, "_dir_lock", None)
        if lock is not None:
            lock.release()

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        self.memory_manager.stop_trace()
        thread = getattr(self, "_thread", None)
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        # RC-18: NEVER release the single-writer directory lock while the worker thread
        # is still alive (e.g. finishing QA/persistence); _worker's outer finally releases it.
        if thread is None or not thread.is_alive():
            self._release_dir_lock()

    def _persist_index(self) -> None:
        views = [self._item_view(item) for item in self._items]
        write_durable(self.work_dir / "queue_state.json", json.dumps(views, indent=2))

    def _persist(self) -> None:
        items_dir = self.work_dir / "items"
        items_dir.mkdir(parents=True, exist_ok=True)
        for item in getattr(self, "_admitting", None) or self._items:
            if item.status in {"queued", "running"}:
                write_durable(items_dir / f"{item.id}.json", json.dumps(self._item_to_dict(item), indent=2))
        self._persist_index()

    def _item_to_dict(self, item: QueuedRender) -> dict[str, Any]:
        return {
            "id": item.id,
            "job": item.job.model_dump_json(),
            "workflow": item.workflow,
            "provider_config": item.provider_config.model_dump(),
            "profile": item.profile,
            "runtime": {
                k: v
                for k, v in (item.runtime or {}).items()
                if not (str(k).startswith("_") and callable(v))
            },
            "output_dir": item.output_dir,
            "archive_dir": item.archive_dir,
            "chain_from_previous": item.chain_from_previous,
            "label": item.label,
            "status": item.status,
            "phase": item.phase,
            "error": item.error,
            "error_category": item.error_category,
            "error_message": item.error_message,
            "prompt_id": item.prompt_id,
            "outputs": item.outputs,
            "partial_outputs": item.partial_outputs,
            "memory_events": item.memory_events,
            "gpu_trace": item.gpu_trace,
            "candidate_qa": item.candidate_qa,
            "cloud_receipt": item.cloud_receipt,
            "output_hashes": item.output_hashes,
            "submitted_params": item.submitted_params,
            "observed_media": item.observed_media,
            "state_revision": item.state_revision,
            "queued_at": item.queued_at,
            "started_at": item.started_at,
            "finished_at": item.finished_at,
        }

    def _item_from_dict(self, data: dict[str, Any]) -> QueuedRender:
        status = data.get("status", "queued")
        raw_phase = str(data.get("phase") or "")
        phase: str = raw_phase or ("queued" if status == "queued" else "preparing" if status == "running" else "complete" if status == "done" else "cancelled" if status == "cancelled" else "failed")
        provider = (data.get("provider_config") or {}).get("provider", "comfyui")
        submission = str(((data.get("cloud_receipt") or {}).get("submission") or {}).get("state") or "")
        if status == "running" and provider != "comfyui" and data.get("prompt_id"):
            # The cloud task was already created (and may be billing). Reconcile it by polling
            # the existing task on the next run instead of failing it or creating a duplicate.
            status = "queued"
            phase = "queued"
            receipt = dict(data.get("cloud_receipt") or {})
            receipt["reconcile_after_restart"] = True
            data["cloud_receipt"] = receipt
        elif status == "running" and provider != "comfyui" and submission != "preparing":
            # The app stopped while (or possibly after) sending the create request. Runway may have
            # accepted and billed it, so never call it unbilled and never resubmit automatically.
            status = "error"
            phase = "recovery_required"
            receipt = dict(data.get("cloud_receipt") or {})
            receipt.update({"status": "UNCERTAIN", "charge_status": "unknown", "credits_charged": None})
            receipt.setdefault("submission", {})["state"] = "uncertain"
            data["cloud_receipt"] = receipt
            data["error"] = data.get("error") or "The app stopped while submitting this job to Runway."
            data["error_category"] = "cloud_submission_uncertain"
            data["error_message"] = (
                "Runway may have accepted and billed this task before the app stopped. It was not resubmitted; check "
                "your Runway usage, then resolve it under Presenter → Providers & budget."
            )
            data["finished_at"] = data.get("finished_at") or time.time()
        elif status == "running":
            status = "error"
            if provider == "comfyui" and (data.get("prompt_id") or (data.get("runtime") or {}).get("submission_token") or raw_phase in POST_SUBMIT_PHASES):
                # RC-10: Local job already crossed submission to ComfyUI. Never blindly resubmit!
                phase = "recovery_required"
                data["error"] = data.get("error") or (
                    "Local render was interrupted after submission to ComfyUI; inspect the previous output or retry explicitly."
                )
                data["error_category"] = "recovery_required"
                data["error_message"] = data["error"]
            else:
                phase = "failed"
                interrupted = "Render was interrupted by an application restart."
                if provider != "comfyui":
                    interrupted += (
                        " No request had reached Runway's task API, so no generation was billed; queue it again to retry."
                    )
                data["error"] = data.get("error") or interrupted
                data["error_category"] = data.get("error_category") or "render_failed"
                data["error_message"] = data.get("error_message") or data["error"]
            data["finished_at"] = data.get("finished_at") or time.time()
        return QueuedRender(
            id=data["id"],
            job=RenderJob.model_validate_json(data["job"]),
            workflow=data["workflow"],
            provider_config=ProviderConfig.model_validate(data["provider_config"]),
            profile=data.get("profile") or "auto",
            runtime=data.get("runtime") or {},
            output_dir=data.get("output_dir"),
            archive_dir=data.get("archive_dir"),
            chain_from_previous=bool(data.get("chain_from_previous")),
            label=data.get("label") or "",
            status=status,  # type: ignore[arg-type]
            phase=phase,  # type: ignore[arg-type]
            error=data.get("error") or "",
            error_category=data.get("error_category") or "",
            error_message=data.get("error_message") or "",
            prompt_id=data.get("prompt_id"),
            outputs=list(data.get("outputs") or []),
            partial_outputs=list(data.get("partial_outputs") or []),
            memory_events=list(data.get("memory_events") or []),
            gpu_trace=dict(data.get("gpu_trace") or {}),
            candidate_qa=dict(data.get("candidate_qa") or {}),
            cloud_receipt=dict(data.get("cloud_receipt") or {}),
            output_hashes=dict(data.get("output_hashes") or {}),
            submitted_params=dict(data.get("submitted_params") or {}),
            observed_media=list(data.get("observed_media") or []),
            state_revision=int(data.get("state_revision") or 0),
            queued_at=float(data.get("queued_at") or time.time()),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
        )

    def _has_committed_terminal_history(self, item_id: str) -> dict[str, Any] | None:
        """Return committed terminal history record for ``item_id`` if it already exists on disk (F07)."""
        hist_path = self.history_dir / f"{item_id}.json"
        if not hist_path.is_file():
            return None
        existing = read_json_safe(hist_path, None, quarantine=False, expected_type=dict)
        if not isinstance(existing, dict):
            return None
        st = str(existing.get("status") or "")
        ph = str(existing.get("phase") or "")
        if st == "done" or (st in {"cancelled", "error"} and ph in {"complete", "cancelled", "failed", "recovery_required"}):
            return existing
        return None

    def _load_sqlite_admission_snapshot(
        self,
    ) -> tuple[dict[str, str], dict[str, str], dict[str, dict[str, Any]], bool]:
        """Read all durable admission tables once for restore.

        Returns ``(admissions_by_job, auth_by_job, records_by_job, db_unreadable)``.
        """
        database = self.work_dir / "admissions.sqlite3"
        try:
            database.stat()
        except FileNotFoundError:
            return {}, {}, {}, False
        except OSError:
            return {}, {}, {}, True
        admissions: dict[str, str] = {}
        authorized: dict[str, str] = {}
        records: dict[str, dict[str, Any]] = {}
        try:
            with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                tables = {
                    row[0]
                    for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                }
                if "admissions" in tables:
                    for job_id, tok in db.execute("SELECT job, token FROM admissions"):
                        admissions[str(job_id)] = str(tok)
                if "dispatch_authorizations" in tables:
                    for job_id, tok in db.execute("SELECT job, token FROM dispatch_authorizations"):
                        authorized[str(job_id)] = str(tok)
                if "admission_records" in tables:
                    for row in db.execute(
                        "SELECT job, token, state, recovery_hold, hold_reason, payload_json, prompt_id, updated_at "
                        "FROM admission_records"
                    ):
                        records[str(row[0])] = {
                            "job": str(row[0]),
                            "token": str(row[1]),
                            "state": str(row[2]),
                            "recovery_hold": bool(row[3]),
                            "hold_reason": str(row[4] or ""),
                            "payload_json": str(row[5] or ""),
                            "prompt_id": str(row[6] or ""),
                            "updated_at": float(row[7] or 0.0),
                        }
        except (sqlite3.Error, OSError, ValueError):
            return {}, {}, {}, True
        return admissions, authorized, records, False

    def _reconstruct_recovery_item(
        self,
        job_id: str,
        token: str,
        rec: dict[str, Any] | None,
        *,
        error_category: str = "checkpoint_corrupt",
        error_message: str = (
            "Committed queue checkpoint was damaged or missing and was quarantined. "
            "Review and cancel or resubmit explicitly; it will not auto-execute."
        ),
    ) -> QueuedRender:
        item: QueuedRender | None = None
        payload_raw = (rec or {}).get("payload_json") or ""
        if payload_raw:
            try:
                parsed = json.loads(payload_raw)
                if isinstance(parsed, dict) and str(parsed.get("id") or "") == job_id:
                    item = self._item_from_dict(parsed)
            except (ValueError, KeyError, OSError, TypeError):
                item = None
        if item is None:
            from .composer import build_job
            from .models import AvatarManifest, ShotSpec

            av = AvatarManifest(
                avatar_id="recovery_placeholder",
                display_name="Recovered Queue Entry",
                subjects=[{"id": "primary", "description": "recovered placeholder"}],
            )
            sh = ShotSpec(shot_id=f"recovery-{job_id}", user_prompt="Recovered damaged queue checkpoint")
            item = QueuedRender(
                id=job_id,
                job=build_job(av, sh),
                workflow="recovered:damaged_checkpoint",
                provider_config=ProviderConfig(base_url="http://127.0.0.1:8188"),
                profile="auto",
                label=f"Recovered checkpoint ({job_id})",
            )
        item.status = "error"
        item.phase = "recovery_required"
        item.error_category = error_category
        item.error = item.error_message = error_message
        if (rec or {}).get("prompt_id") and not item.prompt_id:
            item.prompt_id = str(rec["prompt_id"])
        item.runtime["admission_token"] = token
        item.runtime["dispatch_authorized"] = False
        item.runtime["recovery_hold"] = True
        item.runtime["admission_state"] = "dispatch_unresolved"
        item.runtime["checkpoint_reconstructed_from_sqlite"] = True
        item.state_revision += 1
        return item

    def _hold_item_for_recovery(
        self,
        item: QueuedRender,
        *,
        error_category: str,
        message: str,
        token: str | None = None,
        hold_reason: str = "dispatch_unresolved",
    ) -> None:
        item.status, item.phase = "error", "recovery_required"
        item.error_category = error_category
        item.error = item.error_message = message
        item.runtime["admission_indeterminate"] = (error_category == "admission_indeterminate")
        item.runtime["dispatch_authorized"] = False
        item.runtime["recovery_hold"] = True
        item.runtime["admission_state"] = "dispatch_unresolved"
        item.state_revision += 1
        self._set_recovery_hold([item.id], token=token or item.runtime.get("admission_token"), reason=hold_reason, revoke_auth=True)
        try:
            write_durable(
                self.work_dir / "items" / f"{item.id}.json",
                json.dumps(self._item_to_dict(item), indent=2),
            )
        except OSError:
            pass

    def _restore(self) -> None:
        items_dir = self.work_dir / "items"
        sql_admissions, sql_authorized, sql_records, db_unreadable = self._load_sqlite_admission_snapshot()
        reconciled_ids: set[str] = set()
        quarantined_ids: set[str] = set()
        damaged_checkpoint_ids: set[str] = set()
        raw_items: list[tuple[Path, str, dict[str, Any]]] = []

        if items_dir.is_dir():
            for path in sorted(items_dir.glob("*.json")):
                stem = path.stem
                data = read_json_safe(path, None, quarantine=True, expected_type=dict)
                if data is None:
                    quarantined_ids.add(stem)
                    continue
                item_id = str(data.get("id") or "")
                if item_id != stem:
                    quarantined_ids.add(stem)
                    continue
                raw_items.append((path, item_id, data))

        # Detect any batch token that is incomplete, mismatched, or held so no sibling in a partially
        # authorized batch can auto-execute on restart.
        held_tokens: set[str] = set()
        raw_by_id = {item_id: data for _p, item_id, data in raw_items}
        for job_id, tok in sql_admissions.items():
            if self._has_committed_terminal_history(job_id) is not None:
                continue
            rec = sql_records.get(job_id)
            rec_state = str((rec or {}).get("state") or "")
            if rec_state in {"terminal_completed", "terminal_failed", "terminal_cancelled"}:
                continue
            if rec and (rec.get("recovery_hold") or rec_state in {"provisional", "committed", "dispatch_unresolved", "recovery_required"}):
                held_tokens.add(tok)
                continue
            if job_id in quarantined_ids:
                held_tokens.add(tok)
                continue
            raw = raw_by_id.get(job_id)
            if raw is None:
                held_tokens.add(tok)
                continue
            rt = raw.get("runtime") if isinstance(raw.get("runtime"), dict) else {}
            if rt.get("admission_token") != tok:
                held_tokens.add(tok)
            elif raw.get("error_category") in RECOVERY_HOLD_CATEGORIES or rt.get("admission_indeterminate") or rt.get("recovery_hold"):
                held_tokens.add(tok)
            elif raw.get("status") == "queued" and rt.get("dispatch_authorized") is not True:
                held_tokens.add(tok)

        for path, item_id, data in raw_items:
            # F07 / RC-10 / RC-18: Committed terminal history ALWAYS takes precedence over a stale active
            # checkpoint left behind if the process crashed before retiring items/<id>.json!
            committed = self._has_committed_terminal_history(item_id)
            if committed is not None:
                self._reconcile_terminal_sqlite(item_id, committed)
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                reconciled_ids.add(item_id)
                continue
            try:
                (self.history_dir / f"{item_id}.json").stat()
            except FileNotFoundError:
                history_unresolved = False
            except OSError:
                history_unresolved = True
            else:
                history_unresolved = True
            if history_unresolved:
                try:
                    pending = self._item_from_dict(data)
                except (KeyError, OSError, ValueError, TypeError):
                    damaged_checkpoint_ids.add(item_id)
                    continue
                pending.status, pending.phase = "error", "recovery_required"
                pending.error_category = "persistence_failed"
                pending.error = pending.error_message = "Existing history could not be verified. Review before retrying."
                pending.runtime["recovery_hold"] = True
                pending.runtime["dispatch_authorized"] = False
                self._items.append(pending)
                reconciled_ids.add(item_id)
                continue
            rt_raw = data.get("runtime")
            runtime_data = rt_raw if isinstance(rt_raw, dict) else {}
            token = runtime_data.get("admission_token")
            if token:
                if not isinstance(token, str) or len(token) != 32 or any(c not in "0123456789abcdef" for c in token):
                    damaged_checkpoint_ids.add(item_id)
                    continue
                try:
                    members = self._admission_members(token)
                except (sqlite3.Error, OSError, ValueError):
                    try:
                        pending = self._item_from_dict(data)
                    except (KeyError, OSError, ValueError, TypeError):
                        damaged_checkpoint_ids.add(item_id)
                        continue
                    self._show_indeterminate_admission([pending])
                    reconciled_ids.add(item_id)
                    continue
                if item_id not in members:
                    # If item_id IS admitted in SQLite under a different token, leave it unreconciled
                    # so the F18 SQLite recovery loop reconstructs a visible, cancellable hold!
                    if item_id in sql_admissions:
                        damaged_checkpoint_ids.add(item_id)
                    continue
            elif data.get("status") == "queued":
                if item_id in sql_admissions:
                    damaged_checkpoint_ids.add(item_id)
                    continue
                try:
                    data.update(status="error", phase="recovery_required", error_category="admission_unconfirmed",
                                error="Legacy queue admission cannot be established. Review and resubmit explicitly.")
                    legacy = self._item_from_dict(data)
                except (KeyError, OSError, ValueError, TypeError):
                    damaged_checkpoint_ids.add(item_id)
                    continue
                self._items.append(legacy)
                self._finalize_terminal(legacy)
                reconciled_ids.add(item_id)
                continue

            if (
                data.get("error_category") in RECOVERY_HOLD_CATEGORIES
                or runtime_data.get("admission_indeterminate")
                or runtime_data.get("recovery_hold")
            ):
                try:
                    pending = self._item_from_dict(data)
                except (KeyError, OSError, ValueError, TypeError):
                    damaged_checkpoint_ids.add(item_id)
                    continue
                cat = str(data.get("error_category") or "admission_indeterminate")
                if cat not in RECOVERY_HOLD_CATEGORIES:
                    cat = "admission_indeterminate"
                msg = str(
                    data.get("error")
                    or "Admission outcome was unverified prior to restart. Cancel or reconcile this job ID explicitly."
                )
                self._hold_item_for_recovery(pending, error_category=cat, message=msg, token=token, hold_reason=cat)
                self._items.append(pending)
                reconciled_ids.add(item_id)
                continue

            if token and data.get("status") == "queued":
                rec = sql_records.get(item_id)
                try:
                    sql_auth_members = self._dispatch_authorized_members(token)
                except (sqlite3.Error, OSError, ValueError):
                    sql_auth_members = set()
                sql_state_ok = (
                    rec is None
                    or (not rec.get("recovery_hold") and rec.get("state") == "dispatch_authorized")
                )
                authorized = (
                    not db_unreadable
                    and token not in held_tokens
                    and runtime_data.get("dispatch_authorized") is True
                    and item_id in sql_auth_members
                    and sql_state_ok
                )
                if not authorized:
                    try:
                        pending = self._item_from_dict(data)
                    except (KeyError, OSError, ValueError, TypeError):
                        damaged_checkpoint_ids.add(item_id)
                        continue
                    try:
                        never_activated = not db_unreadable and not self._is_batch_activated(token)
                    except (sqlite3.Error, OSError, ValueError):
                        never_activated = False
                    self._hold_item_for_recovery(
                        pending,
                        error_category="admission_indeterminate",
                        message=NOT_ACTIVATED_ON_RESTORE if never_activated else (
                            "Admission lacked verified dispatch authorization prior to restart. "
                            "Cancel or reconcile this job ID explicitly."
                        ),
                        token=token,
                        hold_reason="not_activated_on_restore" if never_activated else "dispatch_unverified_on_restore",
                    )
                    self._items.append(pending)
                    reconciled_ids.add(item_id)
                    continue

            if data.get("status") == "queued" and (data.get("prompt_id") or
                    data.get("phase") in POST_SUBMIT_PHASES or runtime_data.get("submission_token")):
                # Cloud resume with a known task id polls the original task.
                data["status"] = "running"
                data["phase"] = "submitted"
            try:
                was_running = data.get("status") == "running"
                item = self._item_from_dict(data)
            except (KeyError, OSError, ValueError, TypeError):
                damaged_checkpoint_ids.add(item_id)
                continue
            self._items.append(item)
            reconciled_ids.add(item_id)
            if not was_running and item.status in {"done", "error", "cancelled"}:
                self._finalize_terminal(item)
            elif was_running and item.status == "error":
                if (
                    item.provider_config.provider == "comfyui"
                    and item.phase != "recovery_required"
                    and item.runtime.get("dispatch_authorized") is not False
                    and not item.runtime.get("admission_indeterminate")
                    and not item.runtime.get("recovery_hold")
                ):
                    # Only pre-submission local renders (no prompt_id / submission_token yet) safely requeue.
                    item.status = "queued"
                    item.phase = "queued"
                    item.state_revision += 1
                    item.error = ""
                    item.error_category = ""
                    item.error_message = ""
                    item.started_at = None
                    item.runtime["retry_after"] = time.time() + 120  # ComfyUI needs about a minute to boot
                    item.memory_events.append({"reason": "interrupted-by-restart-retry", "retry_after_s": 120})
                else:
                    # Post-submission local recovery_required OR interrupted cloud submission:
                    # record durably once and retire the active item file so it cannot blindly resubmit.
                    try:
                        self._record_cloud_final(item)
                        self._finalize_terminal(item)
                    except OSError:
                        pass

        # F18: Reconcile EVERY non-terminal SQLite admission to a visible, cancellable recovery
        # placeholder even if its checkpoint is missing, truncated, structurally invalid, has a
        # mismatched token, or has an empty SQL payload. Also reconcile durable terminal history
        # back into SQLite idempotently to retire stale grants after interrupted cancellation.
        if not db_unreadable:
            for job_id, tok in sorted(sql_admissions.items()):
                if job_id in reconciled_ids:
                    continue
                committed = self._has_committed_terminal_history(job_id)
                if committed is not None:
                    self._reconcile_terminal_sqlite(job_id, committed)
                    reconciled_ids.add(job_id)
                    continue
                rec = sql_records.get(job_id)
                rec_state = str((rec or {}).get("state") or "")
                if rec_state in {"terminal_completed", "terminal_failed", "terminal_cancelled"}:
                    continue
                is_corrupt = job_id in quarantined_ids or job_id in damaged_checkpoint_ids
                cat = (
                    "checkpoint_corrupt"
                    if is_corrupt
                    else ("admission_indeterminate" if (rec and (rec.get("recovery_hold") or rec_state != "dispatch_authorized")) else "checkpoint_corrupt")
                )
                recovered = self._reconstruct_recovery_item(job_id, tok, rec, error_category=cat)
                self._hold_item_for_recovery(
                    recovered,
                    error_category=cat,
                    message=recovered.error,
                    token=tok,
                    hold_reason="checkpoint_corrupt_or_missing",
                )
                self._items.append(recovered)
                reconciled_ids.add(job_id)

        try:
            self._persist()  # keep queue_state.json in step with the restored items (scenes wait on them)
        except OSError:
            pass

    def _drop_item_file(self, item: QueuedRender) -> None:
        path = self.work_dir / "items" / f"{item.id}.json"
        try:
            path.unlink()
        except FileNotFoundError:
            pass

    def _persist_history(self, item: QueuedRender) -> None:
        existing = self._has_committed_terminal_history(item.id)
        if existing is None:
            path = self.history_dir / f"{item.id}.json"
            if path.exists():
                if item.status == "cancelled" and item.error_category == "cancelled_during_recovery":
                    # A-06: Preserve the damaged/unverifiable history bytes beside the file
                    # so an explicit operator cancellation can retire the recovery hold cleanly.
                    quarantine = path.with_name(f"{path.stem}.corrupt.{int(time.time())}.{uuid.uuid4().hex[:6]}.json")
                    os.replace(path, quarantine)
                else:
                    raise OSError("An existing history record could not be verified")
            if item.phase == "recovery_required" or item.candidate_qa.get("recovery_required"):
                self._finish_execution(item, False, False)
            if item.status not in {"done", "error", "cancelled"}:
                raise ValueError("Only terminal jobs may enter history")
            item.state_revision += 1
            snapshot = item.public()
            try:
                write_durable(path, json.dumps(snapshot, indent=2))
            except OSError:
                # A directory flush may fail after replacement. When the receipt is
                # observable, its state is authoritative in all current views.
                if self._has_committed_terminal_history(item.id) != json.loads(json.dumps(snapshot)):
                    raise
            existing = snapshot

        item.status, item.phase = existing["status"], existing.get("phase") or "complete"
        item.state_revision = max(item.state_revision, int(existing.get("state_revision") or 0))
        if item.status == "done":
            item.runtime["admission_state"] = "terminal_completed"
            item.runtime["recovery_hold"] = False
        elif item.status == "cancelled":
            item.runtime["admission_state"] = "terminal_cancelled"
            item.runtime["recovery_hold"] = False
        elif item.phase == "recovery_required":
            item.runtime["admission_state"] = "recovery_required"
            item.runtime["recovery_hold"] = True
        else:
            item.runtime["admission_state"] = "terminal_failed"
            item.runtime["recovery_hold"] = False
        self._reconcile_terminal_sqlite(item.id, existing)
        try:
            self._drop_item_file(item)
        except OSError as exc:
            item.memory_events.append({"reason": "checkpoint-retirement-failed", "error": str(exc)})

    def _finalize_terminal(self, item: QueuedRender) -> bool:
        try:
            self._persist_history(item)
        except OSError as exc:
            item.status, item.phase = "error", "recovery_required"
            item.error_category = "persistence_failed"
            item.error = item.error_message = f"Terminal history commit unavailable: {exc}"
            item.finished_at = item.finished_at or time.time()
            try:
                self._persist_item_durable(item)
            except OSError:
                pass  # The previous durable submission marker still prevents replay.
            return False
        return True

    def _next(self) -> QueuedRender | None:
        broken: set[str] = set()
        with self._lock:
            now = time.time()
            awaiting = getattr(self, "_awaiting_receipt", None) or {}
            statuses = {item.id: item.status for item in self._items}
            for item in self._items:
                if item.status != "queued":
                    continue
                if item.runtime.get("admission_token") in awaiting:
                    continue  # F10 two-phase: not executable until the app window confirms receipt
                if float(item.runtime.get("retry_after") or 0) > now:
                    continue  # a shot awaiting its engine-restart retry
                chain = str(item.runtime.get("chain_from_id") or "")
                if chain and statuses.get(chain) not in {None, "done"}:
                    if statuses[chain] in {"error", "cancelled"}:
                        broken.add(chain)  # the previous shot died: stop the chain, never wait forever
                    continue  # wait for the previous shot (or its retry) before starting this one
                return item
        for failed_id in broken:
            self._cancel_downstream(failed_id)
        return None

    def _cancel_downstream(self, failed_id: str) -> int:
        """A chained scene stops at its first failure: cancel every queued shot after the failed one.

        Each cancellation is recorded durably (history record + retired item file) so an app
        restart cannot resurrect the shot as "queued" from a stale queue file.
        """
        cancelled: list[QueuedRender] = []
        with self._lock:
            pending = [failed_id]
            changed = True
            while changed:
                changed = False
                for item in self._items:
                    if item.status == "queued" and str(item.runtime.get("chain_from_id") or "") in pending:
                        item.status, item.phase = "cancelled", "cancelled"
                        item.error = "Scene stopped: the previous shot failed."
                        item.finished_at = time.time()
                        pending.append(item.id)
                        cancelled.append(item)
                        changed = True
            for item in cancelled:
                self._finalize_terminal(item)
            if cancelled:
                try:
                    self._persist_index()
                except OSError:
                    pass
        return len(cancelled)

    def _previous_output(self, current: QueuedRender) -> str | None:
        wanted = str(current.runtime.get("chain_from_id") or "")
        if wanted:
            # Explicit chain (scene shots): only that exact item's video, never a fallback to an older one.
            with self._lock:
                for item in self._items:
                    if item.id == wanted:
                        if item.status != "done":
                            return None
                        return next((o for o in item.outputs if Path(o).suffix.lower() in VIDEO_SUFFIXES and Path(o).is_file()), None)
            record_path = self.history_dir / f"{wanted}.json"  # it was cleared from the list: use its record
            try:
                record = json.loads(record_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return None
            if record.get("status") != "done":
                return None
            return next((o for o in record.get("outputs") or [] if Path(str(o)).suffix.lower() in VIDEO_SUFFIXES and Path(str(o)).is_file()), None)
        with self._lock:
            try:
                index = self._items.index(current)
            except ValueError:
                return None
            for item in reversed(self._items[:index]):
                if item.status == "done" and item.outputs:
                    for output in item.outputs:
                        if Path(output).suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}:
                            return output
        return None

    def _extract_last_frame(self, video: str, target: Path, *, admit=None) -> Path:
        if not shutil.which("ffmpeg"):
            raise RuntimeError("ffmpeg is required for last-frame chaining")
        target.parent.mkdir(parents=True, exist_ok=True)
        from .safe_output import render_output
        return render_output(["ffmpeg", "-sseof", "-0.08", "-i", video, "-frames:v", "1"], target, admit=admit)

    def _resolve_outputs(self, item: QueuedRender, outputs: list[str]) -> list[str]:
        root = item.output_dir or item.provider_config.output_dir
        root_resolved = Path(root).expanduser().resolve() if root else None
        resolved: list[str] = []
        for output in outputs:
            path = Path(output)
            if ".." in path.parts:
                raise ValueError(f"Refusing renderer output path with parent traversal: {output!r}")
            if not path.is_absolute() and root_resolved is not None:
                candidate = (root_resolved / path).resolve()
                if not candidate.is_relative_to(root_resolved):
                    raise ValueError(f"Renderer output path escapes configured output_dir: {output!r}")
                path = candidate
            resolved.append(str(path))
        return resolved

    def _managed_output_admitter(self, item: QueuedRender, origin: Literal["generated_output", "managed_archive_copy"]):
        registry_path = getattr(self, "_managed_assets_path", None)
        if registry_path is None:
            return None

        def admit(asset):
            register_managed_asset(registry_path, asset, origin=origin, job_id=item.id)

        return admit

    def _archive_outputs(self, item: QueuedRender) -> list[str]:
        target = Path(item.archive_dir).expanduser() / item.id
        target.mkdir(parents=True, exist_ok=True)
        archived: list[str] = []
        for output in item.outputs:
            src = Path(output)
            if not src.is_file():
                archived.append(output)
                continue
            try:
                # F02 / RC-02: Exclusively create a brand-new archive file (O_CREAT|O_EXCL|O_NOFOLLOW).
                # NEVER overwrite a pre-existing unregistered file at target / src.name!
                dest = copy_file_exclusive(src, target, admit=self._managed_output_admitter(item, "managed_archive_copy"))
                archived.append(str(dest))
            except OSError:
                # Preserve external reference on copy/lock failure without registering or overwriting.
                archived.append(output)
        return archived

    def _extract_candidate_frame(self, item: QueuedRender) -> None:
        """Turn a stabilized H3 designer clip into an accept/reject still candidate."""
        video = next(
            (
                Path(output)
                for output in item.outputs
                if Path(output).suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}
            ),
            None,
        )
        if video is None or not video.is_file():
            raise RuntimeError("H3 Avatar Designer completed without a readable video output")
        target = reserve_fresh_output_path(video.parent, f"{video.stem}_candidate.png")
        frame = self._extract_last_frame(str(video), target, admit=self._managed_output_admitter(item, "generated_output"))
        item.outputs.append(str(frame))

    def _persist_item_durable(self, item: QueuedRender) -> None:
        """Durably write one item's record. Raises on failure, so callers can stop safely."""
        with self._lock:
            write_durable(self.work_dir / "items" / f"{item.id}.json", json.dumps(self._item_to_dict(item), indent=2))
            try:
                self._persist_index()
            except OSError:
                pass  # The item checkpoint is authoritative.

    def _record_cloud_submission(self, item: QueuedRender, receipt: dict[str, Any]) -> None:
        """Durably note that a create request is about to be sent (raises, aborting the send, on failure)."""
        with self._lock:
            item.cloud_receipt = {**item.cloud_receipt, **dict(receipt)}
            self._persist_item_durable(item)

    def _record_cloud_task(self, item: QueuedRender, task_id: str, receipt: dict[str, Any]) -> None:
        """Durably persist a cloud task id the moment it exists (raises on failure; the provider then cancels)."""
        with self._lock:
            item.prompt_id = task_id
            item.cloud_receipt = {**item.cloud_receipt, **dict(receipt)}
            self._persist_item_durable(item)
        try:
            cloud_ledger.record(
                getattr(self, "_ledger_path", None),
                {
                    "task_id": task_id,
                    "queue_id": item.id,
                    "label": item.label,
                    "provider": item.provider_config.provider,
                    "model": receipt.get("model"),
                    "status": "CREATED",
                    "estimate_credits": (receipt.get("estimate") or {}).get("credits"),
                    "api_estimated_credits": receipt.get("api_estimated_credits"),
                },
            )
        except OSError as exc:  # the task id itself is already durable in the item record
            item.memory_events.append({"reason": "cloud-ledger-write-failed", "error": f"{type(exc).__name__}: {exc}"})

    def _record_cloud_final(self, item: QueuedRender) -> None:
        if item.provider_config.provider == "comfyui":
            return
        receipt = item.cloud_receipt or {}
        task_id = str(receipt.get("task_id") or item.prompt_id or "")
        submission = receipt.get("submission") or {}
        estimate = (receipt.get("estimate") or {}).get("credits")
        if estimate is None:
            estimate = item.runtime.get("estimate_credits")
        base = {
            "queue_id": item.id,
            "label": item.label,
            "provider": item.provider_config.provider,
            "model": receipt.get("model") or item.runtime.get("model"),
            "estimate_credits": estimate,
            "api_estimated_credits": receipt.get("api_estimated_credits"),
            "failure_code": receipt.get("failure_code"),
            "outputs": len(item.outputs),
        }
        if not task_id:
            if submission.get("state") not in {"sending", "uncertain"}:
                return  # nothing reached Runway's task API, so nothing could be billed
            cloud_ledger.record(
                getattr(self, "_ledger_path", None),
                {**base, "request_key": submission.get("request_key") or f"req:{item.id}", "status": "UNCERTAIN",
                 "charge_status": "unknown", "credits_charged": None},
            )
            return
        status = str(receipt.get("status") or "")
        if status not in cloud_ledger.FINAL_STATUSES:
            status = "SUCCEEDED" if item.status == "done" else "CANCELLED" if item.status == "cancelled" else "FAILED"
        charge = receipt.get("charge_status")
        if charge not in {"actual", "none"}:
            charge = "unknown"  # the estimate stays reserved until Runway's charge is known or resolved
        cloud_ledger.record(
            getattr(self, "_ledger_path", None),
            {**base, "task_id": task_id, "status": status, "charge_status": charge,
             "credits_charged": receipt.get("credits_charged") if charge == "actual" else (0 if charge == "none" else None)},
        )

    def _record_resolved_params(self, item: QueuedRender, resolved_workflow: dict[str, Any]) -> None:
        """Merge exact resolved ComfyUI graph parameters and freeze the immutable effective contract (F13)."""
        extracted = _extract_resolved_workflow_params(resolved_workflow)
        canonical_sha = comfy_graph_sha256(resolved_workflow)
        if canonical_sha:
            extracted["resolved_graph_sha256"] = canonical_sha
        if not extracted:
            return
        with self._lock:
            merged = {**dict(item.submitted_params or {}), **extracted}
            if _is_still_image_item(item):
                merged["frames"] = 1
            item.submitted_params = merged
            item.runtime["submitted_params"] = merged
            # Freeze an immutable effective-generation contract from the resolved workflow + mandatory user request.
            if not item.runtime.get("effective_contract"):
                ver = item.runtime.get("verification_record")
                ref_fps: dict[str, str] = {}
                mandatory_locks: list[str] = []
                if isinstance(ver, dict):
                    for rr in ver.get("reference_requirements") or []:
                        if isinstance(rr, dict):
                            key = str(rr.get("asset_id") or rr.get("role") or "")
                            fp = str(rr.get("asset_fingerprint") or "")
                            if key and fp:
                                ref_fps[key] = fp
                    for crit in ver.get("mandatory_acceptance_criteria") or []:
                        if isinstance(crit, dict) and (crit.get("locked") or crit.get("mandatory")):
                            cid = str(crit.get("criterion_id") or "")
                            if cid:
                                mandatory_locks.append(cid)
                for rk, rpath in (merged.get("staged_references") or {}).items():
                    if rk not in ref_fps and rpath and Path(str(rpath)).is_file():
                        fp = sha256_file(Path(str(rpath))) or ""
                        if fp:
                            ref_fps[rk] = fp
                contract = {
                    "contract_version": "1.0",
                    "frozen_at": time.time(),
                    "media_kind": "image" if _is_still_image_item(item) else "video",
                    "workflow": str(merged.get("workflow") or item.workflow or ""),
                    "workflow_sha256": str(merged.get("workflow_sha256") or ""),
                    "resolved_graph_sha256": str(merged.get("resolved_graph_sha256") or ""),
                    "model": merged.get("model"),
                    "width": merged.get("width"),
                    "height": merged.get("height"),
                    "frames": merged.get("frames"),
                    "seed": merged.get("seed"),
                    "steps": merged.get("steps"),
                    "cfg": merged.get("cfg"),
                    "reference_fingerprints": ref_fps,
                    "mandatory_locks": mandatory_locks,
                }
                item.runtime["effective_contract"] = contract
                if isinstance(ver, dict):
                    exec_cfg = ver.setdefault("execution_configuration", {})
                    if isinstance(exec_cfg, dict):
                        exec_cfg["effective_contract"] = dict(contract)

    # Calibrated workload-specific free VRAM budgets (MiB) + safety margins (F14).
    _COLD_WORKLOAD_VRAM_MB: dict[str, int] = {
        "flux2_4b": 4608,     # 4.5 GiB base + 512 MiB margin = 5,120 MiB
        "flux2_9b": 5120,     # 5.0 GiB base + 512 MiB margin = 5,632 MiB
        "wan22_5b": 4352,     # 4.25 GiB base + 512 MiB margin = 4,864 MiB
        "wan22_a14b": 5120,   # 5.0 GiB base + 512 MiB margin = 5,632 MiB (streams with --lowvram on 8 GiB RTX 4070)
    }
    _COLD_DEFAULT_VRAM_MB: int = 3072
    _COLD_SAFETY_MARGIN_MB: int = 512
    _WARM_REUSE_BASE_MB: int = 1024
    _WARM_SAFETY_MARGIN_MB: int = 256

    def _resolve_local_model_id(self, item: QueuedRender) -> str | None:
        planner: ResourcePlanner | None = getattr(self, "resource_planner", None)
        if planner is None:
            planner = ResourcePlanner()
            self.resource_planner = planner
        return planner.registry.resolve_model_id(item.workflow, item.runtime, item.job.asset_map)

    def _clear_warm_residency(self) -> None:
        """Invalidate cached warm-renderer state so the next local job uses cold-load VRAM budgets (F14)."""
        self._last_local_workflow = None
        self._last_local_model_id = None
        self._last_local_endpoint = None
        self._last_local_instance_id = None
        self._last_local_torch_vram_mb = None
        self._last_local_prompt_id = None

    def _renderer_instance_identity(self, base_url: str, stats: dict[str, Any] | None = None) -> str | None:
        """Identify the current ComfyUI renderer process/instance when supported ownership or stats exist (F14 / A-02)."""
        parts: list[str] = []
        id_fn = getattr(self, "_comfy_instance_identity", None)
        if callable(id_fn):
            try:
                inst = id_fn(base_url)
            except Exception:
                inst = None
            if inst:
                parts.append(str(inst))
        auth = getattr(self, "_comfy_ownership_authorizer", None) or getattr(self, "comfy_ownership_authorizer", None)
        if auth is not None and not parts:
            for attr in ("current_instance_id", "instance_id"):
                val = getattr(auth, attr, None)
                val = val(base_url) if callable(val) else val
                if val:
                    parts.append(str(val))
                    break
            if not parts:
                pid = getattr(auth, "pid", None)
                start_ts = getattr(auth, "start_time", None) or getattr(auth, "started_at", None)
                if pid:
                    parts.append(f"pid:{pid}:start:{start_ts or ''}")
        if isinstance(stats, dict):
            sys_info = stats.get("system") if isinstance(stats.get("system"), dict) else {}
            for key in ("instance_id", "session_id", "boot_id", "pid"):
                val = sys_info.get(key)
                if val is not None and str(val).strip():
                    parts.append(f"{key}:{val}")
        return "|".join(parts) if parts else None

    @staticmethod
    def _extract_comfy_torch_vram_mb(stats: dict[str, Any] | None) -> int | None:
        """Return ComfyUI's live CUDA torch VRAM footprint in MiB from /system_stats (F14 / A-02).

        Fails closed (returns None) whenever torch_vram_total or torch_vram_free is missing,
        boolean, non-finite, negative, or inconsistent (torch_vram_free > torch_vram_total).
        """
        import math as _math

        if not isinstance(stats, dict):
            return None
        devices = stats.get("devices")
        if not isinstance(devices, list):
            return None
        cuda_devs = [d for d in devices if isinstance(d, dict) and str(d.get("type") or "").lower() == "cuda"]
        if not cuda_devs:
            return None
        dev = cuda_devs[0]
        torch_total = dev.get("torch_vram_total")
        torch_free = dev.get("torch_vram_free")
        if (
            isinstance(torch_total, bool)
            or isinstance(torch_free, bool)
            or not isinstance(torch_total, (int, float))
            or not isinstance(torch_free, (int, float))
        ):
            return None
        if not (_math.isfinite(float(torch_total)) and _math.isfinite(float(torch_free))):
            return None
        if torch_total < 0 or torch_free < 0 or torch_free > torch_total:
            return None
        return int((torch_total - torch_free) // (1024 * 1024))

    def _probe_live_warm_residency(
        self,
        item: QueuedRender,
        model_id: str | None,
        *,
        provider: Any | None = None,
    ) -> tuple[bool, int | None, str | None]:
        """Verify live renderer instance identity and actual model VRAM residency before warm reuse (F14 / A-02).

        Never infers warm residency solely from prior job history, retention policy, or unverified
        external processes. Returns ``(is_verified_warm, live_torch_vram_mb, live_instance_id)``.
        """
        endpoint = item.provider_config.base_url.rstrip("/")
        prov = provider
        if prov is None:
            try:
                prov = self._make_provider(item.provider_config)
            except Exception:
                return False, None, None
        stats_fn = getattr(prov, "system_stats", None) or getattr(prov, "health", None)
        if not callable(stats_fn):
            return False, None, None
        try:
            stats = stats_fn()
        except Exception:
            return False, None, None
        if not isinstance(stats, dict) or not stats:
            return False, None, None

        # 1. Require a non-empty, verified live renderer instance identity matching the previous job.
        recorded_inst = getattr(self, "_last_local_instance_id", None)
        live_inst = self._renderer_instance_identity(endpoint, stats)
        if not recorded_inst or not live_inst or live_inst != recorded_inst:
            return False, None, live_inst

        # 2. If the renderer exposes explicit loaded/resident model inventory, require current model match.
        for key in ("loaded_models", "resident_models"):
            if key in stats:
                loaded = stats.get(key)
                if not isinstance(loaded, list) or not loaded:
                    return False, 0, live_inst
                low_loaded = " ".join(str(x).lower() for x in loaded)
                if model_id and str(model_id).lower() not in low_loaded:
                    toks = [t for t in str(model_id).lower().split("_") if len(t) >= 2]
                    if not toks or not all(t in low_loaded for t in toks):
                        return False, 0, live_inst

        # 3. Require valid live ComfyUI CUDA torch VRAM residency consistent with our last post-render footprint.
        live_torch_mb = self._extract_comfy_torch_vram_mb(stats)
        if live_torch_mb is None or live_torch_mb < self._WARM_REUSE_BASE_MB:
            return False, live_torch_mb, live_inst
        prev_torch_mb = getattr(self, "_last_local_torch_vram_mb", None)
        if not isinstance(prev_torch_mb, (int, float)) or prev_torch_mb < self._WARM_REUSE_BASE_MB:
            return False, live_torch_mb, live_inst
        if live_torch_mb < int(prev_torch_mb * 0.85) or live_torch_mb > int(prev_torch_mb * 1.25):
            return False, live_torch_mb, live_inst

        # 4. Defense in depth against foreign prompts on the same ComfyUI instance (A-02 warm-foreign):
        #    if ComfyUI /history shows a newer/foreign prompt executed (or history was cleared), refuse warm reuse.
        last_pid = getattr(self, "_last_local_prompt_id", None)
        latest_fn = getattr(prov, "latest_history_prompt_id", None)
        if last_pid and callable(latest_fn):
            try:
                latest_pid = latest_fn()
            except Exception:
                latest_pid = None
            if latest_pid is not None and latest_pid != last_pid:
                return False, live_torch_mb, live_inst

        return True, live_torch_mb, live_inst

    def _is_verified_warm_same_model(
        self,
        item: QueuedRender,
        model_id: str | None,
        *,
        models_unloaded: bool = False,
        provider: Any | None = None,
    ) -> bool:
        """True ONLY when the exact same model is confirmed live & resident on the same renderer instance (F14)."""
        if models_unloaded or not model_id or bool(getattr(self, "_last_local_failed", False)):
            return False
        if getattr(self, "_last_local_model_id", None) != model_id:
            return False
        if getattr(self, "_last_local_workflow", None) != item.workflow:
            return False
        endpoint = item.provider_config.base_url.rstrip("/")
        if getattr(self, "_last_local_endpoint", None) != endpoint:
            return False
        if not _keeps_image_models_loaded(item):
            return False
        verified, _torch_mb, _inst = self._probe_live_warm_residency(item, model_id, provider=provider)
        if not verified:
            self._clear_warm_residency()
            return False
        return True

    def _required_gpu_headroom_mb(
        self,
        item: QueuedRender,
        model_id: str | None,
        *,
        admission_mode: Literal["cold_load", "verified_warm_reuse", "conflicting_transition"],
    ) -> tuple[int, int, int]:
        """Return ``(required_total_free_mb, workload_base_mb, safety_margin_mb)``."""
        if admission_mode == "verified_warm_reuse":
            base_mb = self._WARM_REUSE_BASE_MB
            margin_mb = self._WARM_SAFETY_MARGIN_MB
            return base_mb + margin_mb, base_mb, margin_mb
        base_mb = self._COLD_WORKLOAD_VRAM_MB.get(str(model_id or ""), self._COLD_DEFAULT_VRAM_MB)
        margin_mb = self._COLD_SAFETY_MARGIN_MB
        return base_mb + margin_mb, base_mb, margin_mb

    def _verify_local_gpu_headroom(
        self,
        item: QueuedRender,
        *,
        model_id: str | None = None,
        admission_mode: Literal["cold_load", "verified_warm_reuse", "conflicting_transition"] = "cold_load",
        ollama_status: str = "clean",
        ollama_vram_mb: int = 0,
    ) -> dict[str, Any]:
        """Measure fresh physical GPU headroom and enforce workload-specific budget + safety margin (F14)."""
        from .resource_monitor import measured_gpu_headroom, query_gpu_telemetry

        resolved_model = model_id if model_id is not None else self._resolve_local_model_id(item)
        required_mb, base_mb, margin_mb = self._required_gpu_headroom_mb(
            item,
            resolved_model,
            admission_mode=admission_mode,
        )
        gpus = query_gpu_telemetry()
        free_mb = measured_gpu_headroom(gpus)
        total_mb = min((g.total_mb for g in gpus), default=None) if free_mb is not None else None
        used_mb = max((g.used_mb for g in gpus), default=None) if free_mb is not None else None

        event: dict[str, Any] = {
            "reason": "pre-comfy-headroom",
            "admission_mode": admission_mode,
            "model_id": resolved_model or "unknown_local_model",
            "telemetry_status": "unavailable" if free_mb is None else "complete",
            "free_mb": free_mb,
            "used_mb": used_mb,
            "total_mb": total_mb,
            "required_free_mb": required_mb,
            "workload_base_mb": base_mb,
            "safety_margin_mb": margin_mb,
            "ollama_status": ollama_status,
            "ollama_vram_mb": ollama_vram_mb,
            "renderer_warm_model": getattr(self, "_last_local_model_id", None),
        }

        if free_mb is None:
            event["admitted"] = False
            event["detail"] = "Fresh NVIDIA GPU telemetry is unavailable or incomplete; failing closed."
            item.memory_events.append(event)
            raise RuntimeError("Cannot confirm available local GPU headroom (telemetry unavailable); refusing renderer dispatch")

        if free_mb < required_mb:
            event["admitted"] = False
            event["detail"] = (
                f"Insufficient free GPU VRAM for {admission_mode} of {resolved_model or item.workflow}: "
                f"measured {free_mb} MiB free < required {required_mb} MiB ({base_mb} MiB workload + {margin_mb} MiB margin)."
            )
            item.memory_events.append(event)
            raise RuntimeError(
                f"Insufficient local GPU headroom for {admission_mode} ({resolved_model or item.workflow}): "
                f"{free_mb} MiB free < {required_mb} MiB required; refusing renderer dispatch"
            )

        event["admitted"] = True
        event["detail"] = (
            f"Verified {free_mb} MiB free VRAM >= {required_mb} MiB required for {admission_mode} "
            f"({resolved_model or item.workflow})."
        )
        item.memory_events.append(event)
        return event

    def _ensure_resource_planner(self) -> ResourcePlanner:
        planner: ResourcePlanner | None = getattr(self, "resource_planner", None)
        if planner is None:
            planner = ResourcePlanner()
            self.resource_planner = planner
        return planner

    def _verify_local_gpu_thermal(
        self,
        item: QueuedRender,
        *,
        planner: ResourcePlanner | None = None,
        model_id: str | None = None,
        snapshot: Any | None = None,
    ) -> dict[str, Any]:
        """Enforce fresh emergency-thermal admission immediately before local GPU submission."""
        active_planner = planner or self._ensure_resource_planner()
        resolved_model = model_id if model_id is not None else self._resolve_local_model_id(item)
        result = active_planner.check_local_gpu_thermal_admission(snapshot=snapshot)
        event: dict[str, Any] = {
            "reason": "pre-comfy-thermal",
            "model_id": resolved_model or "unknown_local_model",
            "workflow": item.workflow,
            **result,
        }
        item.memory_events.append(event)
        if not event["admitted"]:
            err = RuntimeError(event["detail"])
            err.error_category = event["error_category"]  # type: ignore[attr-defined]
            if event["error_category"] == "thermal_emergency":
                err.error_message = (  # type: ignore[attr-defined]
                    "GPU temperature reached the thermal safety limit. Wait for the GPU to cool down, then retry."
                )
            else:
                err.error_message = (  # type: ignore[attr-defined]
                    "Could not verify GPU temperature safely (telemetry missing or stale). Check GPU monitoring and retry."
                )
            raise err
        return event

    def _ensure_ollama_vram_released_before_comfy(
        self,
        item: QueuedRender,
        *,
        base_url: str | None = None,
        model_id: str | None = None,
        admission_mode: Literal["cold_load", "verified_warm_reuse", "conflicting_transition"] | None = None,
        check_headroom: bool = True,
    ) -> dict[str, Any]:
        """Bidirectional VRAM handoff: refuse ComfyUI GPU dispatch if Ollama holds VRAM, residency is partial/unknown, or GPU headroom is insufficient (F10 / F14)."""
        from .ollama_client import (
            DEFAULT_OLLAMA_URL,
            LocalOllamaClient,
            fetch_ollama_ps_state,
            verify_ollama_vram_released,
        )

        resolved_cfg_url = None
        url_resolver = getattr(self, "_ollama_url_resolver", None)
        if callable(url_resolver):
            try:
                resolved_cfg_url = url_resolver()
            except Exception:
                resolved_cfg_url = None
        ollama_url = str(base_url or item.runtime.get("ollama_url") or resolved_cfg_url or DEFAULT_OLLAMA_URL)
        ps_state, running, ps_err = fetch_ollama_ps_state(ollama_url, timeout_s=1.5)
        if ps_state == "unknown":
            # F10 / F14: Timeout, HTTP error, or partial/malformed /api/ps means residency is UNKNOWN -> fail closed!
            ev = {
                "reason": "pre-comfy-ollama-handoff",
                "released": False,
                "status": "unknown",
                "error": ps_err,
            }
            item.memory_events.append(ev)
            raise RuntimeError(
                f"Cannot verify local Ollama VRAM release (status=unknown: {ps_err}); "
                "refusing ComfyUI launch to prevent VRAM contention."
            )
        gpu_holders = [
            (str(m.get("name") or m.get("model") or ""), int(m.get("size_vram") or 0))
            for m in running
            if int(m.get("size_vram") or 0) > 0
        ]
        ollama_vram_mb = int(sum(v for _, v in gpu_holders) // (1024 * 1024))
        if gpu_holders:
            client = LocalOllamaClient(base_url=ollama_url, timeout_s=5.0)
            unload_attempts: list[dict[str, Any]] = []
            for model_name, _vram_bytes in gpu_holders:
                if model_name:
                    res = client.unload_model(model_name, timeout_s=5.0)
                    unload_attempts.append(res)
            rel = verify_ollama_vram_released(ollama_url, timeout_s=4.0, poll_interval_s=0.2)
            ev = {
                "reason": "pre-comfy-ollama-handoff",
                "unload_attempts": unload_attempts,
                "initial_ollama_vram_mb": ollama_vram_mb,
                **rel,
            }
            item.memory_events.append(ev)
            if not rel.get("released"):
                failed_unloads = [u.get("error") for u in unload_attempts if not u.get("ok") and u.get("error")]
                err_suffix = f" unload_errors={failed_unloads}" if failed_unloads else ""
                raise RuntimeError(
                    f"Local Ollama still holds GPU VRAM ({[n for n, _ in gpu_holders]}; status={rel.get('status')}{err_suffix}); "
                    "refusing ComfyUI launch to prevent VRAM contention."
                )
            ollama_vram_mb = 0

        resolved_model = model_id if model_id is not None else self._resolve_local_model_id(item)
        eff_mode = admission_mode
        if eff_mode is None:
            eff_mode = (
                "verified_warm_reuse"
                if self._is_verified_warm_same_model(item, resolved_model)
                else "cold_load"
            )
        if check_headroom:
            return self._verify_local_gpu_headroom(
                item,
                model_id=resolved_model,
                admission_mode=eff_mode,
                ollama_status=ps_state,
                ollama_vram_mb=ollama_vram_mb,
            )
        return {"ollama_status": ps_state, "ollama_vram_mb": ollama_vram_mb, "admission_mode": eff_mode}

    def _claim_prompt(self, item: QueuedRender, prompt_id: str, attempt: str, endpoint: str | None) -> None:
        import hashlib
        from urllib.parse import urlsplit

        if not str(prompt_id).strip():
            raise RendererSubmissionError("Renderer acknowledgement has no identifier")
        configured = item.provider_config.base_url.rstrip("/")
        endpoint = endpoint or configured
        claim_dir = self.work_dir / "prompt_claims"
        claim = {"item": item.id, "attempt": attempt, "renderer_endpoint": endpoint, "prompt_id": str(prompt_id)}

        def claim_path(identity: list[str]) -> Path:
            key = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
            return claim_dir / f"{key}.json"

        # Preserve RC5 claims on upgrade, including the old localhost spelling.
        legacy_endpoints = {configured, endpoint}
        parsed = urlsplit(endpoint)
        if parsed.hostname in {"127.0.0.1", "::1"}:
            legacy_endpoints.add(parsed._replace(netloc=f"localhost:{parsed.port}").geturl())
        for former in legacy_endpoints:
            path = claim_path([former, str(prompt_id)])
            if path.exists():
                recorded = read_json_safe(path, None, quarantine=False, expected_type=dict)
                if recorded != {"item": item.id, "attempt": attempt}:
                    raise RendererSubmissionError("Renderer prompt identifier already belongs to another submission")
        path = claim_path(["connected-endpoint-v2", endpoint, str(prompt_id)])
        if path.exists():
            if read_json_safe(path, None, quarantine=False, expected_type=dict) != claim:
                raise RendererSubmissionError("Renderer prompt identifier already belongs to another submission")
        else:
            write_durable(path, json.dumps(claim))

    def corrective_submission(self, item: QueuedRender, attempt: dict, prompt_id: str | None = None,
                              *, endpoint: str | None = None) -> None:
        with self._lock:
            if item.phase == "recovery_required" or self.get_cancel_event(item.id).is_set():
                raise ComfyUICancelledError("Correction admission stopped")
            try:
                if prompt_id is None:
                    item.runtime.setdefault("corrective_submissions", []).append(attempt)
                else:
                    self._claim_prompt(item, prompt_id, attempt["token"], endpoint)
                    attempt["prompt_id"] = prompt_id
                    attempt["renderer_endpoint"] = endpoint
                item.state_revision += 1
                self._persist_item_durable(item)
            except (OSError, ValueError):
                item.phase = "recovery_required"
                self.get_cancel_event(item.id).set()
                raise

    def _record_local_submitted(self, item: QueuedRender, prompt_id: str, *, endpoint: str | None = None) -> None:
        """Persist local ComfyUI prompt_id durably BEFORE waiting so crashes can reconcile safely (F08 / RC-10)."""
        with self._lock:
            item.phase = "rendering"
            item.state_revision += 1
            try:
                self._claim_prompt(item, prompt_id, item.runtime.get("submission_token") or "base", endpoint)
                item.prompt_id = str(prompt_id)
                item.runtime["renderer_endpoint"] = endpoint
                self._persist_item_durable(item)
                self._update_admission_state(item, "remote_submitted", persist_payload=True)
            except OSError as exc:
                item.runtime["unconfirmed_acknowledgement"] = str(prompt_id)
                item.runtime["ack_persist_error"] = f"{type(exc).__name__}: {exc}"
                item.phase = "recovery_required"
                item.memory_events.append(
                    {"reason": "local-submit-persist-failed", "error": f"{type(exc).__name__}: {exc}"}
                )
                # F08: Do NOT continue with a diverged in-memory prompt_id and stale on-disk checkpoint!
                raise RuntimeError(
                    f"Failed to durably persist acknowledged ComfyUI prompt_id '{prompt_id}': {exc}"
                ) from exc

    @staticmethod
    def _call_provider_render(
        provider: Any,
        workflow: str,
        job: RenderJob,
        *,
        on_resolved: Callable[[dict[str, Any]], None] | None = None,
        on_submitted: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        render_fn = provider.render
        kwargs: dict[str, Any] = {}
        try:
            params = inspect.signature(render_fn).parameters
            if "on_resolved" in params and on_resolved is not None:
                kwargs["on_resolved"] = on_resolved
            if "on_submitted" in params and on_submitted is not None:
                kwargs["on_submitted"] = on_submitted
            if "cancel_event" in params and cancel_event is not None:
                kwargs["cancel_event"] = cancel_event
        except (TypeError, ValueError):
            pass
        return render_fn(workflow, job, **kwargs)

    def _handle_failure(self, item: QueuedRender, exc: BaseException) -> None:
        """Record a render failure, then either recover once (local engine crash) or stop the chain."""
        if isinstance(exc, ComfyUICancelledError):
            partial_raw = list(getattr(exc, "partial_outputs", None) or [])
            with self._lock:
                if partial_raw:
                    try:
                        item.partial_outputs = self._resolve_outputs(item, partial_raw)
                    except Exception:
                        item.partial_outputs = partial_raw
                item.status = "cancelled"
                item.phase = "cancelled"
            return

        classified = classify_exception(exc)
        partial_raw = list(getattr(exc, "partial_outputs", None) or [])
        with self._lock:
            already_submitted = bool(
                item.prompt_id
                or item.phase in POST_SUBMIT_PHASES
                or item.runtime.get("submission_token")
            )
            receipt = getattr(exc, "receipt", None)
            if isinstance(receipt, dict) and receipt:
                item.cloud_receipt = {**item.cloud_receipt, **dict(receipt)}
            if partial_raw:
                try:
                    item.partial_outputs = self._resolve_outputs(item, partial_raw)
                except Exception:
                    item.partial_outputs = partial_raw
            if item.status != "cancelled":
                item.status = "error"
                # F06 / F08: Once a prompt was submitted/acknowledged (or timeout/ack-persist failed after submit),
                # NEVER clear prompt_id or automatically schedule a duplicate fresh submission!
                if already_submitted and (
                    classified.category == "timeout"
                    or isinstance(exc, RendererSubmissionError)
                    or item.runtime.get("ack_persist_error")
                    or item.phase == "recovery_required"
                ):
                    item.phase = "recovery_required"
                else:
                    item.phase = "failed"
                item.state_revision += 1
                item.error = f"{type(exc).__name__}: {exc}"
                item.error_category = classified.category
                item.error_message = classified.message
        # One automatic recovery for local renders ONLY when failure happened strictly BEFORE
        # renderer submission/acknowledgement (never clearing an acknowledged prompt_id or replaying timeouts!).
        if (
            item.provider_config.provider == "comfyui"
            and item.status == "error"
            and not already_submitted
            and int(item.runtime.get("recover_attempts") or 0) < 1
            and item.error_category in {"comfyui_unavailable", "cuda_oom", "cuda_error_999"}
        ):
            item.runtime["recover_attempts"] = int(item.runtime.get("recover_attempts") or 0) + 1
            item.memory_events.append({"reason": "engine-crash-recovery", "error": item.error})
            restart_error = None
            if self._engine_restart is not None:
                try:
                    self._engine_restart()
                except Exception as restart_exc:
                    restart_error = f"{type(restart_exc).__name__}: {restart_exc}"
            if restart_error:
                item.memory_events.append({"reason": "engine-restart-failed", "error": restart_error})
            # Wait for the restarted engine to actually answer before the retry can run, so the
            # single retry isn't wasted against a still-booting ComfyUI. (A healthy HTTP server
            # counts as ready; the render itself is re-submitted from scratch.)
            ready = False
            wait_s = float(getattr(self, "engine_ready_wait_s", 240.0))
            deadline = time.monotonic() + wait_s
            probe = self._make_provider(item.provider_config)
            while time.monotonic() < deadline and not self._stop.is_set():
                try:
                    probe.health()
                    ready = True
                    break
                except Exception:
                    time.sleep(2.0)
            item.runtime["retry_after"] = time.time() + (30.0 if ready else 45.0)
            item.memory_events.append({"reason": "engine-ready-wait", "ready": ready})
            cleanup = self.memory_manager.maybe_cleanup(
                self._active_provider,
                reason="pre-retry",
                force=True,
                unload_models=True,
            )
            item.memory_events.append(cleanup)
            with self._lock:
                item.status = "queued"
                item.phase = "queued"
                item.prompt_id = None
                item.error = None
                item.error_category = None
                item.error_message = None
                item.started_at = None
            try:
                self._persist()
            except OSError:
                pass
            self._wake.set()
        elif item.provider_config.provider == "comfyui" and item.status == "error":
            self._cancel_downstream(item.id)  # a scene stops at its first broken shot

    def _make_provider(self, config: ProviderConfig) -> Any:
        # Resolve the module-level provider names at call time so tests can substitute fakes.
        if config.provider == "runway":
            return RunwayProvider(config)
        authorizer = getattr(self, "_comfy_ownership_authorizer", None)
        if authorizer is not None:
            try:
                if "ownership_authorizer" in inspect.signature(ComfyUIProvider.__init__).parameters:
                    return ComfyUIProvider(config, ownership_authorizer=authorizer)
            except (TypeError, ValueError):
                pass
        return ComfyUIProvider(config)

    def _execute(self, item: QueuedRender) -> None:
        job = copy.deepcopy(item.job)
        if item.chain_from_previous:
            previous = self._previous_output(item)
            if not previous:
                error = RuntimeError("No successful previous video is available for chaining")
                error.error_category = "scene_chain_broken"  # type: ignore[attr-defined]
                error.error_message = (
                    "The previous shot's video is no longer available (it was interrupted or "
                    "deleted), so the scene stopped. Start the scene again."
                )
                raise error
            frame = self._extract_last_frame(previous, self.work_dir / "chains" / f"{item.id}.png")
            job.asset_map["INIT_IMAGE"] = str(frame)
            job.asset_map["INIT_IMAGE_SHA256"] = sha256_file(frame)
            provenance = item.runtime.get("scene_provenance")
            if provenance:
                provenance["graph_inputs"]["INIT_IMAGE"] = job.asset_map["INIT_IMAGE_SHA256"]
                for ref in (item.runtime.get("verification_record") or {}).get("reference_requirements", []):
                    if ref.get("role") == "start_frame":
                        ref.update(path=str(frame), asset_fingerprint=job.asset_map["INIT_IMAGE_SHA256"],
                                   origin="generated_intermediate")
            if job.selected_engine == "h3_ref2va" and "H3_PICTURE_1" in job.asset_map:
                job.asset_map["H3_PICTURE_1"] = str(frame)

        provider = self._make_provider(item.provider_config)
        self._active_provider = provider
        self._active_id = item.id

        if _uses_local_gpu(provider):
            planner = self._ensure_resource_planner()

            model_id = planner.registry.resolve_model_id(item.workflow, item.runtime, job.asset_map)
            upcoming_model_id = self._peek_next_local_model_id(exclude_id=item.id)
            storage_guard_on = getattr(self, "storage_guard_enabled", True)

            force_preclean = item.profile in MEMORY_SENSITIVE_PROFILES
            last_workflow = getattr(self, "_last_local_workflow", None)
            switched_workflow = bool(last_workflow and last_workflow != item.workflow)
            respect_retention = False

            if model_id is not None:
                req = WorkloadRequest(
                    model_id=model_id,
                    workflow=item.workflow,
                    width=item.job.shot.width,
                    height=item.job.shot.height,
                    frames=item.job.shot.frames,
                    local_only=True,
                    requires_vlm_qa=bool(item.runtime.get("candidate_qa")),
                    output_dir=item.output_dir or item.provider_config.output_dir or str(self.work_dir),
                    explicit_vram_mode=str(item.runtime.get("vram_mode") or "") or None,
                )
                dummy_storage = None
                if not storage_guard_on:
                    from .resource_monitor import StorageCheck

                    dummy_storage = StorageCheck(True, "normal", 100.0, 0.0, 100.0, 15.0)
                current_model_id = getattr(self, "_last_local_model_id", None)
                if current_model_id is None and last_workflow:
                    current_model_id = planner.registry.resolve_model_id(last_workflow)
                plan = planner.plan_execution(
                    req,
                    current_model_id=current_model_id,
                    upcoming_model_id=upcoming_model_id,
                    prior_failed_or_cancelled=bool(getattr(self, "_last_local_failed", False)),
                    storage_check=dummy_storage,
                    max_snapshot_age_s=MAX_SNAPSHOT_AGE_S,
                )
                item.runtime["execution_plan"] = plan.public()
                if not plan.admitted:
                    item.memory_events.append({"reason": "resource-planner-blocked", "plan": plan.public()})
                    raise RuntimeError(plan.admission_reason)
                if plan.wan_clip_device == "cpu" and job.asset_map.get("WAN_CLIP_DEVICE") == "default":
                    job.asset_map["WAN_CLIP_DEVICE"] = "cpu"
                if plan.vae_strategy == "tiled" and str(item.workflow).startswith("builtin:"):
                    job.asset_map.setdefault("TILED_VAE", True)
                unload_models = plan.pre_unload_models or (switched_workflow and current_model_id is None)
                respect_retention = plan.respect_retention_above_threshold and not unload_models
                keep_loaded = not unload_models
                if switched_workflow and (plan.transition_kind == "cross_family" or current_model_id is None):
                    force_preclean = True
                reason = (
                    f"pre-render:{item.profile}"
                    + (
                        " · keep image models"
                        if _keeps_image_models_loaded(item) and keep_loaded
                        else " · model switch"
                        if switched_workflow and unload_models
                        else f" · {plan.retention_strategy}"
                        if keep_loaded
                        else ""
                    )
                )
            else:
                if storage_guard_on:
                    kind = "image" if _keeps_image_models_loaded(item) else "video"
                    est = estimate_job_storage_bytes(
                        kind=kind,
                        width=item.job.shot.width,
                        height=item.job.shot.height,
                        frames=item.job.shot.frames,
                    )
                    storage_target = item.output_dir or item.provider_config.output_dir or str(self.work_dir)
                    storage_check = check_storage_for_job(storage_target, estimated_bytes=est)
                    if not storage_check.allowed:
                        item.memory_events.append({"reason": "storage-guard-blocked", **storage_check.public()})
                        raise RuntimeError(storage_check.reason)
                keep_loaded = _keeps_image_models_loaded(item) and not switched_workflow
                unload_models = not keep_loaded
                reason = (
                    f"pre-render:{item.profile}"
                    + (" · keep image models" if keep_loaded else " · model switch" if switched_workflow else "")
                )

            # RC-14 / F14: Ensure local Ollama is not holding GPU VRAM before dispatching ComfyUI.
            # When switching away from a warm renderer model, defer the post-unload headroom check
            # until immediately after ComfyUI's /free unload runs, then verify fresh measured VRAM
            # against the next workload's required budget + safety margin (never trusting /free 200 alone!).
            handoff_info = self._ensure_ollama_vram_released_before_comfy(
                item,
                model_id=model_id,
                check_headroom=False,
            )

            pre_cleanup_mode: Literal["cold_load", "verified_warm_reuse", "conflicting_transition"]
            if switched_workflow or (unload_models and getattr(self, "_last_local_model_id", None) is not None):
                pre_cleanup_mode = "conflicting_transition"
            elif self._is_verified_warm_same_model(item, model_id, models_unloaded=unload_models, provider=provider):
                pre_cleanup_mode = "verified_warm_reuse"
            else:
                pre_cleanup_mode = "cold_load"

            req_free_mb, _base_mb, _margin_mb = self._required_gpu_headroom_mb(
                item,
                model_id,
                admission_mode=pre_cleanup_mode,
            )
            cleanup_kwargs: dict[str, Any] = {
                "reason": reason,
                "force": force_preclean or switched_workflow,
                "unload_models": unload_models,
            }
            if isinstance(self.memory_manager, GPUMemoryManager):
                cleanup_kwargs["respect_retention"] = respect_retention
                cleanup_kwargs["required_free_mb"] = req_free_mb
            cleanup_event = self.memory_manager.maybe_cleanup(provider, **cleanup_kwargs)
            item.memory_events.append(cleanup_event)
            did_unload = bool(cleanup_event.get("unload_models")) and not bool(cleanup_event.get("models_retained"))
            if did_unload:
                self._clear_warm_residency()

            final_admission_mode: Literal["cold_load", "verified_warm_reuse", "conflicting_transition"]
            if pre_cleanup_mode == "conflicting_transition":
                final_admission_mode = "conflicting_transition"
            elif self._is_verified_warm_same_model(item, model_id, models_unloaded=did_unload, provider=provider):
                final_admission_mode = "verified_warm_reuse"
            else:
                final_admission_mode = "cold_load"

            # A-03: When cold_load is required (unverified residency, e.g. fresh app session with an
            # outliving owned ComfyUI still holding prior weights) and retention skipped unloading,
            # reclaim unverified weights via authorized /free BEFORE failing headroom check!
            if final_admission_mode == "cold_load" and not did_unload:
                from .resource_monitor import measured_gpu_headroom, query_gpu_telemetry

                cold_req_mb, _, _ = self._required_gpu_headroom_mb(item, model_id, admission_mode="cold_load")
                current_free_mb = measured_gpu_headroom(query_gpu_telemetry())
                if current_free_mb is not None and current_free_mb < cold_req_mb:
                    reclaim_kwargs: dict[str, Any] = {
                        "reason": f"{reason} · cold-load-reclaim",
                        "force": True,
                        "unload_models": True,
                    }
                    if isinstance(self.memory_manager, GPUMemoryManager):
                        reclaim_kwargs["respect_retention"] = False
                        reclaim_kwargs["required_free_mb"] = cold_req_mb
                    reclaim_event = self.memory_manager.maybe_cleanup(provider, **reclaim_kwargs)
                    item.memory_events.append(reclaim_event)
                    if bool(reclaim_event.get("unload_models")) and not bool(reclaim_event.get("models_retained")):
                        did_unload = True
                        self._clear_warm_residency()

            # F14: Always verify fresh measured VRAM after any cleanup and BEFORE submission!
            self._verify_local_gpu_headroom(
                item,
                model_id=model_id,
                admission_mode=final_admission_mode,
                ollama_status=str(handoff_info.get("ollama_status") or "clean"),
                ollama_vram_mb=int(handoff_info.get("ollama_vram_mb") or 0),
            )
            # Thermal P1: Always verify fresh local-GPU thermal admission immediately before
            # submission (after all cleanup that can alter GPU state), regardless of whether
            # ModelRegistry resolved a model_id or whether auto-cleanup is enabled.
            self._verify_local_gpu_thermal(item, planner=planner, model_id=model_id)

            self._last_local_workflow = item.workflow
            self._last_local_model_id = model_id
            self._last_local_endpoint = item.provider_config.base_url.rstrip("/")
            self._last_local_failed = False
            # Capture live renderer instance identity before submission; post-render stats below
            # refresh actual resident torch VRAM and prompt_id once weights are loaded.
            try:
                stats_fn = getattr(provider, "system_stats", None) or getattr(provider, "health", None)
                pre_stats = stats_fn() if callable(stats_fn) else None
            except Exception:
                pre_stats = None
            self._last_local_instance_id = self._renderer_instance_identity(self._last_local_endpoint, pre_stats)
            self._last_local_torch_vram_mb = self._extract_comfy_torch_vram_mb(pre_stats)

            self.memory_manager.start_trace(item.id)
            cancel_event = self.get_cancel_event(item.id)
            try:
                with self._lock:
                    req_params = _snapshot_submitted_params(item, job)
                    if not item.runtime.get("requested_params"):
                        item.runtime["requested_params"] = dict(req_params)
                    item.submitted_params = dict(req_params)
                    item.runtime["submitted_params"] = item.submitted_params
                    item.phase = "submitted"
                    item.state_revision += 1
                    item.runtime["submission_token"] = uuid.uuid4().hex
                    # RC-10: Persist submission transition durably BEFORE contacting the renderer
                    # so a crash after ComfyUI accepts the prompt (before on_submitted runs) NEVER
                    # replays accepted work on restart, and durability failure refuses dispatch.
                    self._persist_item_durable(item)
                    self._update_admission_state(item, "remote_submitted", persist_payload=True)
                result = self._call_provider_render(
                    provider,
                    item.workflow,
                    job,
                    on_resolved=lambda wf: self._record_resolved_params(item, wf),
                    on_submitted=lambda pid: self._record_local_submitted(
                        item, pid, endpoint=getattr(provider, "submission_endpoint", None)),
                    cancel_event=cancel_event,
                )
            finally:
                item.gpu_trace = self.memory_manager.stop_trace()
        else:
            item.memory_events.append(_cloud_memory_event(f"pre-render:{item.profile}"))
            item.submitted_params = _snapshot_submitted_params(item, job)
            if item.prompt_id:
                job.asset_map["RUNWAY_RESUME_TASK_ID"] = item.prompt_id
            else:
                # Durable marker: until the provider reports "sending", nothing can have been billed.
                with self._lock:
                    item.cloud_receipt = {**item.cloud_receipt, "submission": {"state": "preparing"}}
                    self._persist_item_durable(item)
            if hasattr(provider, "on_submission_started"):
                provider.on_submission_started = lambda receipt: self._record_cloud_submission(item, receipt)
            if hasattr(provider, "on_task_created"):
                provider.on_task_created = lambda task_id, receipt: self._record_cloud_task(item, task_id, receipt)
            result = provider.render(item.workflow, job)

        with self._lock:
            if _uses_local_gpu(provider) and not item.prompt_id:
                self._record_local_submitted(item, result["prompt_id"], endpoint=getattr(provider, "submission_endpoint", None))
            if item.prompt_id and item.prompt_id != result["prompt_id"]:
                item.phase = "recovery_required"
                raise ValueError("Completion identifier differs from acknowledged renderer request")
            item.prompt_id = result["prompt_id"]
            item.phase = "output_received"
            item.state_revision += 1
            self._update_admission_state(item, "remote_reconciled")
        # F14 / A-02: Capture POST-render live renderer identity, resident torch VRAM, and prompt_id
        # after weights have actually loaded on ComfyUI (pre-render cold start had torch_mb == 0!).
        if _uses_local_gpu(provider):
            try:
                stats_fn = getattr(provider, "system_stats", None) or getattr(provider, "health", None)
                post_stats = stats_fn() if callable(stats_fn) else None
            except Exception:
                post_stats = None
            post_endpoint = item.provider_config.base_url.rstrip("/")
            self._last_local_instance_id = self._renderer_instance_identity(post_endpoint, post_stats)
            self._last_local_torch_vram_mb = self._extract_comfy_torch_vram_mb(post_stats)
            self._last_local_prompt_id = str(item.prompt_id or "") or None
        if result.get("cloud_receipt"):
            item.cloud_receipt = {**item.cloud_receipt, **dict(result["cloud_receipt"])}
        item.outputs = self._resolve_outputs(item, result["outputs"])
        if _uses_local_gpu(provider) and getattr(provider, "submission_client_id", None):
            item.runtime["renderer_finality"] = {
                "prompt_id": item.prompt_id,
                "endpoint": item.runtime.get("renderer_endpoint"),
                "client_id": provider.submission_client_id,
                "final_outputs": list(item.outputs),
                "echoed_graph_verified": getattr(provider, "last_echoed_graph_verified", result.get("echoed_graph_verified")),
                "echoed_graph_sha256": getattr(provider, "last_echoed_graph_sha256", result.get("echoed_graph_sha256") or ""),
                "submitted_graph_sha256": getattr(provider, "last_submitted_graph_sha256", result.get("submitted_graph_sha256") or ""),
            }
        if item.archive_dir:
            item.outputs = self._archive_outputs(item)
        # F02 / RC-02: Never grant physical deletion authority to unarchived external provider paths!
        if item.runtime.get("extract_candidate_frame"):
            self._extract_candidate_frame(item)
        # F11 / RC-16: Require at least one readable expected final artifact before declaring local render success!
        if _uses_local_gpu(provider):
            image_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
            readable = [p for p in item.outputs if p and Path(p).is_file() and Path(p).stat().st_size > 0]
            if not readable:
                raise ComfyUIExecutionError(
                    "ComfyUI reported completion without producing any readable final output artifact.",
                    partial_outputs=list(item.outputs),
                )
            if _is_still_image_item(item) and not any(Path(p).suffix.lower() in image_exts for p in readable):
                raise ComfyUIExecutionError(
                    "ComfyUI image job completed without producing a readable final image file.",
                    partial_outputs=list(item.outputs),
                )
            wf_lower = str(item.workflow or "").lower()
            act_lower = str(item.runtime.get("studio_action") or "").lower()
            # forge_scene is an action shared by a FLUX starter and its Wan children.
            # Only the known intermediate workflow may complete this stage with an image.
            scene_starter = item.workflow == "builtin:flux2_txt2img" and bool(item.runtime.get("forge_scene"))
            expects_video = not scene_starter and (
                "wan22" in wf_lower
                or act_lower in {"scene", "move", "forge_scene"}
                or str(item.runtime.get("engine") or "").startswith("wan22_")
            )
            if expects_video and not any(Path(p).suffix.lower() in VIDEO_SUFFIXES for p in readable):
                raise ComfyUIExecutionError(
                    "ComfyUI video job completed without producing a readable final video file.",
                    partial_outputs=list(item.outputs),
                )
        if not item.outputs:
            raise ComfyUIExecutionError("Renderer supplied no final output", partial_outputs=[])
        item.observed_media = _probe_output_media(item.outputs)
        record = item.runtime.get("verification_record") or {}
        effective = item.runtime.get("effective_contract") or {}
        exp_out = record.get("expected_output") or {}
        expected = effective.get("media_kind") or exp_out.get("media_kind")
        if not expected and item.provider_config.provider == "runway" and str(item.workflow).startswith("runway:"):
            expected = {"still": "image", "video": "video"}.get(item.workflow.split(":")[1])
        if expected and not any(media["kind"] == expected for media in item.observed_media):
            rejected = list(item.outputs)
            item.outputs = []
            raise ComfyUIExecutionError(f"Renderer returned no valid {expected} output", partial_outputs=rejected)
        # F16: Validate decoded media dimensions and per-render frame count against the frozen effective contract.
        if _uses_local_gpu(provider) and (effective or exp_out):
            exp_kind = expected or ("image" if _is_still_image_item(item) else "video")
            exp_w = effective.get("width") or exp_out.get("width")
            exp_h = effective.get("height") or exp_out.get("height")
            exp_frames = effective.get("frames") or exp_out.get("frames")
            matching_kind = [m for m in item.observed_media if m.get("kind") == exp_kind]
            if not matching_kind:
                rejected = list(item.outputs)
                item.outputs = []
                raise ComfyUIExecutionError(
                    f"Renderer returned no valid {exp_kind} output matching frozen contract",
                    partial_outputs=rejected,
                )
            contract_failures: list[str] = []
            for m in matching_kind:
                mw, mh = m.get("width"), m.get("height")
                mf = m.get("frames")
                if exp_w and exp_h and (mw != int(exp_w) or mh != int(exp_h)):
                    contract_failures.append(f"dimensions {mw}x{mh} != expected {int(exp_w)}x{int(exp_h)}")
                if exp_kind == "video" and exp_frames and int(exp_frames) > 0 and mf != int(exp_frames):
                    contract_failures.append(f"frames {mf} != expected {int(exp_frames)}")
            if contract_failures:
                rejected = list(item.outputs)
                item.outputs = []
                raise ComfyUIExecutionError(
                    f"Output violated frozen media contract ({'; '.join(contract_failures)})",
                    partial_outputs=rejected,
                )
        item.output_hashes = {entry["path"]: entry["sha256"] for entry in item.observed_media}

    def _run_candidate_qa(self, item: QueuedRender, *, render_succeeded: bool = True) -> None:
        has_hook = bool(item.runtime.get("candidate_qa") or item.runtime.get("verification_record"))
        if not render_succeeded or item.status in {"error", "cancelled"} or not has_hook or self.candidate_qa_runner is None:
            return
        if self.get_cancel_event(item.id).is_set():
            return
        with self._lock:
            item.phase = "inspecting"
        try:
            item.candidate_qa = self.candidate_qa_runner(item)
        except Exception as exc:
            item.candidate_qa = {
                "ok": False,
                "decision": "unavailable",
                "advisory": True,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def _peek_next_local_model_id(self, *, exclude_id: str | None = None) -> str | None:
        planner: ResourcePlanner | None = getattr(self, "resource_planner", None)
        if planner is None:
            return None
        with self._lock:
            for candidate in self._items:
                if candidate.id == exclude_id or candidate.status != "queued":
                    continue
                if candidate.provider_config.provider != "comfyui":
                    continue
                return planner.registry.resolve_model_id(
                    candidate.workflow, candidate.runtime, candidate.job.asset_map
                )
        return None

    def _post_cleanup(self, item: QueuedRender, provider: Any, *, render_succeeded: bool | None = None) -> dict[str, Any]:
        """One post-render memory event coordinated with ResourcePlanner."""
        effective_status = (
            "done"
            if (render_succeeded is True and item.status == "running")
            else item.status
        )
        is_cloud = (
            not _uses_local_gpu(provider)
            if provider is not None
            else item.provider_config.provider != "comfyui"
        )
        if is_cloud:
            return _cloud_memory_event(f"post-render:{effective_status}")
        force_postclean = effective_status in {"error", "cancelled"} or item.profile in {
            "low_memory",
            "low_memory_quality",
        }
        failed = effective_status in {"error", "cancelled"}
        self._last_local_failed = failed

        planner: ResourcePlanner | None = getattr(self, "resource_planner", None)
        respect_retention = False
        if planner is not None and not failed:
            completed_model = planner.registry.resolve_model_id(item.workflow, item.runtime, item.job.asset_map)
            next_model = self._peek_next_local_model_id(exclude_id=item.id)
            post_plan = planner.plan_post_render(
                completed_model_id=completed_model,
                next_queued_model_id=next_model,
                job_status=effective_status,
                requires_vlm_qa=bool(item.runtime.get("candidate_qa") or item.runtime.get("visual_inspection_vlm")),
            )
            keep_loaded = not post_plan["unload_models"]
            respect_retention = bool(post_plan["respect_retention"])
            reason = (
                f"post-render:{effective_status} · keep image models"
                if _keeps_image_models_loaded(item) and keep_loaded
                else post_plan["reason"]
            )
        else:
            keep_loaded = _keeps_image_models_loaded(item) and not failed
            reason = f"post-render:{effective_status}" + (" · keep image models" if keep_loaded else "")

        if not keep_loaded:
            self._clear_warm_residency()

        cleanup_kwargs: dict[str, Any] = {
            "reason": reason,
            "force": force_postclean,
            "unload_models": not keep_loaded,
        }
        if isinstance(self.memory_manager, GPUMemoryManager):
            cleanup_kwargs["respect_retention"] = respect_retention
        ev = self.memory_manager.maybe_cleanup(provider, **cleanup_kwargs)
        if keep_loaded and not failed and not (ev.get("unload_models") and not ev.get("models_retained")):
            try:
                stats_fn = getattr(provider, "system_stats", None) or getattr(provider, "health", None)
                post_stats = stats_fn() if callable(stats_fn) else None
            except Exception:
                post_stats = None
            endpoint = item.provider_config.base_url.rstrip("/")
            self._last_local_instance_id = self._renderer_instance_identity(endpoint, post_stats)
            self._last_local_torch_vram_mb = self._extract_comfy_torch_vram_mb(post_stats)
        else:
            self._clear_warm_residency()
        return ev

    @staticmethod
    def _finish_execution(item: QueuedRender, succeeded: bool, cancelled: bool) -> None:
        if item.phase == "recovery_required" or item.candidate_qa.get("recovery_required"):
            item.status, item.phase = "error", "recovery_required"
            item.error_category = item.error_category or "recovery_required"
            item.error_message = item.error = item.error or item.candidate_qa.get("error") or "Checkpoint requires recovery."
        elif item.status == "cancelled" or cancelled:
            item.status, item.phase = "cancelled", "cancelled"
        elif succeeded and item.candidate_qa.get("ok") is False and any(
            item.runtime.get(k) for k in ("forge_scene", "scene_shots", "studio_voiceover")
        ):
            item.status, item.phase = "error", "failed"
            item.error = str(item.candidate_qa.get("scene") or item.candidate_qa.get("voiceover")
                             or "Requested media postprocessing failed")
        elif succeeded and item.status == "running":
            item.status, item.phase = "done", "complete"
        elif item.status == "error":
            item.phase = "failed"

    def _worker(self) -> None:
        try:
            self._worker_loop()
        finally:
            self._release_dir_lock()

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            item = self._next()
            if item is None:
                self._wake.wait(timeout=1.0)
                self._wake.clear()
                continue

            cancel_event = self.get_cancel_event(item.id)
            with self._lock:
                if item.status != "queued" or cancel_event.is_set():
                    continue
                if item.runtime.get("admission_token") in (getattr(self, "_awaiting_receipt", None) or {}):
                    continue
                item.status = "running"
                item.phase = "preparing"
                item.started_at = time.time()
                try:
                    self._persist()
                except OSError as exc:
                    item.status, item.phase = "error", "recovery_required"
                    item.error = f"Failed to persist job start: {exc}"
                    self._finalize_terminal(item)
                    try:
                        self._persist_index()
                    except OSError:
                        pass
                    continue

            render_succeeded = False
            try:
                self._execute(item)
                render_succeeded = True
            except Exception as exc:  # surface exact renderer failures for tuning
                self._handle_failure(item, exc)
            finally:
                provider = self._active_provider
                try:
                    item.memory_events.append(
                        self._post_cleanup(item, provider, render_succeeded=render_succeeded)
                    )
                except Exception as exc:
                    item.memory_events.append(
                        {
                            "reason": "post-render-cleanup-exception",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                    )

                # RC-10: Keep item.status == "running" across QA & correction so cancellation still works
                # and UI never declares completion before inspection/correction & history persistence finish!
                self._run_candidate_qa(item, render_succeeded=render_succeeded)
                if render_succeeded and item.outputs:
                    try:
                        # QA may add a new export or correction to the original outputs.
                        item.observed_media = _probe_output_media(item.outputs)
                        item.output_hashes = {m["path"]: m["sha256"] for m in item.observed_media}
                        if item.runtime.get("renderer_finality"):
                            item.runtime["renderer_finality"]["files"] = dict(item.output_hashes)
                    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                        item.status, item.phase = "error", "failed"
                        item.error = f"Final media validation failed: {exc}"
                with self._lock:
                    self._finish_execution(item, render_succeeded, cancel_event.is_set())

                    try:
                        self._record_cloud_final(item)
                    except OSError as exc:
                        item.memory_events.append({"reason": "cloud-ledger-write-failed", "error": f"{type(exc).__name__}: {exc}"})

                    item.finished_at = None if item.status == "queued" else time.time()
                    self._active_provider = None
                    self._active_id = None
                    if item.status == "done":
                        item.phase = "complete"
                    if item.status == "queued":
                        try:
                            self._persist_item_durable(item)
                        except OSError as exc:
                            item.status, item.phase = "error", "recovery_required"
                            item.error = f"Retry checkpoint failed: {exc}"
                            self._finalize_terminal(item)
                    else:
                        self._finalize_terminal(item)
                    try:
                        self._persist_index()
                    except OSError as exc:
                        item.memory_events.append({"reason": "queue-persist-failed", "error": str(exc)})
                    self._cancel_events.pop(item.id, None)
                on_finished = getattr(self, "_on_job_finished", None)
                if item.status != "queued" and callable(on_finished):
                    try:
                        on_finished(item)
                    except Exception:
                        pass
