"""Clip-to-Scene Studio: local short-video inspection, keyframe staging, shot planning, and queue submission.

All inspection, validation, keyframe extraction, and shot planning run strictly locally with
ffprobe/ffmpeg and Pillow without loading GPU models. Generation always delegates into the
existing local FLUX.2 / Wan 2.2 queue path (F10/R-1 two-phase authorization, ResourcePlanner,
GPUMemoryManager, post-cleanup thermal check, and F16 81-frame/16-fps validation).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from . import local_engine, offline_builder as ob
from .integrity import sha256_file
from .ownership import register_managed_asset, write_json_atomic
from .resource_monitor import (
    TEMP_EMERGENCY_C,
    check_storage_for_job,
    estimate_job_storage_bytes,
    measured_gpu_headroom,
    query_gpu_telemetry,
    query_host_memory,
)
from .resource_planner import (
    DEFAULT_WORKLOAD_MIN_COLD_VRAM_MB,
    DEFAULT_WORKLOAD_MIN_RAM_MB,
    WORKLOAD_MIN_COLD_VRAM_MB,
    WORKLOAD_MIN_RAM_MB,
    ResourcePlanner,
)
from .safe_output import render_output

SUPPORTED_CLIP_SUFFIXES: frozenset[str] = frozenset({".mp4", ".mov", ".webm", ".mkv"})
SUPPORTED_CLIP_CONTAINERS: dict[str, set[str]] = {
    ".mp4": {"mp4", "mov"},
    ".mov": {"mov", "mp4"},
    ".webm": {"webm", "matroska"},
    ".mkv": {"matroska", "webm"},
}
MAX_CLIP_DURATION_S: float = 60.0
MAX_CLIP_FILE_BYTES: int = 1024 * 1024 * 1024  # 1 GiB safety limit
MAX_FOLDER_CLIPS: int = 200

SEGMENT_FRAMES: int = int(local_engine.FRAMES)  # 81
SEGMENT_FPS: int = int(local_engine.FPS)  # 16
SEGMENT_DURATION_S: float = round(SEGMENT_FRAMES / SEGMENT_FPS, 4)  # 5.0625s
MAX_SHOTS: int = int(ob.SCENE_MAX_SHOTS)  # 12

CLIP_MODES: tuple[str, ...] = ("recreate", "continue", "before")

MODE_METADATA: dict[str, dict[str, str]] = {
    "recreate": {
        "label": "Recreate",
        "summary": (
            "Generate a visually similar new sequence preserving intended subjects, composition, "
            "actions, and camera movement as closely as the available models permit."
        ),
        "honesty_note": (
            "Recreate builds a new sequence guided by extracted reference keyframes and your requested changes. "
            "Available local models (FLUX.2 Klein 9B / Wan 2.2) cannot guarantee pixel-identical recreation, "
            "exact motion reconstruction, or perfect temporal consistency across shots."
        ),
    },
    "continue": {
        "label": "Continue",
        "summary": "Use the ending visual context of the reference clip to generate the next scene.",
        "honesty_note": (
            "Continue anchors Shot 1 directly to the final extracted frame of your reference clip and chains "
            "81-frame (5.06s, 16 fps) Wan 2.2 segments forward. Gradual visual or motion drift can still occur "
            "across multi-shot chains."
        ),
    },
    "before": {
        "label": "Before",
        "summary": "Infer and generate a plausible preceding scene that connects to the beginning of the reference.",
        "honesty_note": (
            "Before infers a plausible preceding sequence using FLUX.2 Klein 9B for the opening frame and "
            "anchors the final generated shot's ending frame (LAST_FRAME) to the start of your reference clip. "
            "Exact reverse motion reconstruction is not guaranteed."
        ),
    },
}

GENERAL_CAPABILITY_DISCLAIMER: str = (
    "Local Wan 2.2 / FLUX.2 generation uses 81-frame, 16-fps (5.06s) segments and keyframe conditioning. "
    "It does not produce pixel-identical copies, exact motion reconstruction, or guaranteed temporal consistency "
    "beyond model capabilities. Original video files are never modified."
)


def _parse_rate(rate_text: Any) -> float | None:
    raw = str(rate_text or "").strip()
    if not raw or raw in {"0/0", "N/A"}:
        return None
    try:
        if "/" in raw:
            num_s, den_s = raw.split("/", 1)
            num, den = float(num_s), float(den_s)
            if den <= 0:
                return None
            val = num / den
        else:
            val = float(raw)
        if math.isfinite(val) and val > 0:
            return round(val, 3)
    except (ValueError, ZeroDivisionError):
        return None
    return None


def _recommended_shape(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "tall"
    ratio = width / height
    if ratio >= 1.15:
        return "wide"
    if ratio <= 0.87:
        return "tall"
    return "square"


def _encode_image_data_url(path: Path, *, max_dim: int = 480, quality: int = 82) -> str:
    with Image.open(path) as opened:
        img = opened.convert("RGB")
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _file_stat_sig(path: Path) -> tuple[int, int, int, int]:
    st = path.stat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns)


def list_folder_videos(folder: str | Path) -> list[dict[str, Any]]:
    """List supported local video files in a user-selected directory (non-recursive, read-only)."""
    root = Path(str(folder or "")).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Choose an existing local folder.")
    found: list[dict[str, Any]] = []
    entries = sorted(root.iterdir(), key=lambda p: (p.name.lower(), p.name))
    for entry in entries:
        if len(found) >= MAX_FOLDER_CLIPS:
            break
        try:
            if not entry.is_file() or entry.suffix.lower() not in SUPPORTED_CLIP_SUFFIXES:
                continue
            st = entry.stat()
            found.append(
                {
                    "path": str(entry.resolve()),
                    "name": entry.name,
                    "size_bytes": st.st_size,
                    "size_mb": round(st.st_size / (1024 * 1024), 2),
                    "suffix": entry.suffix.lower(),
                }
            )
        except OSError:
            continue
    return found


def probe_video_clip(raw_path: str | Path) -> dict[str, Any]:
    """Validate and inspect a local MP4/MOV/WebM/MKV clip via ffprobe without loading GPU models.

    Original file is never modified; checks stat signature before and after hashing.
    """
    text = str(raw_path or "").strip()
    if not text:
        raise ValueError("Select a local MP4, MOV, WebM, or MKV video file.")
    candidate = Path(text).expanduser()
    try:
        resolved = candidate.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ValueError(f"Video '{candidate.name}' is missing or was moved.") from exc
    except PermissionError as exc:
        raise ValueError(f"Permission denied reading '{candidate.name}'.") from exc
    except OSError as exc:
        raise ValueError(f"Could not access '{candidate.name}': {exc}") from exc

    if not resolved.is_file():
        raise ValueError(f"'{resolved.name}' is not a regular video file.")

    suffix = resolved.suffix.lower()
    if suffix not in SUPPORTED_CLIP_SUFFIXES:
        raise ValueError(
            f"Unsupported video format '{suffix or 'unknown'}'. Choose an MP4, MOV, WebM, or MKV file."
        )

    before_sig = _file_stat_sig(resolved)
    size_bytes = before_sig[2]
    if size_bytes <= 0:
        raise ValueError(f"Video '{resolved.name}' is empty (0 bytes).")
    if size_bytes > MAX_CLIP_FILE_BYTES:
        mb = round(size_bytes / (1024 * 1024), 1)
        raise ValueError(f"Video '{resolved.name}' is {mb} MB; maximum supported size is 1024 MB.")

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ValueError("ffprobe is not installed; install ffmpeg/ffprobe to inspect local videos.")

    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(resolved),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Timed out inspecting '{resolved.name}' with ffprobe.") from exc
    except OSError as exc:
        raise ValueError(f"Could not run ffprobe on '{resolved.name}': {exc}") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "invalid or corrupted video").strip().splitlines()
        msg = detail[-1] if detail else "unreadable media"
        raise ValueError(f"Video '{resolved.name}' failed validation: {msg}")

    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"Could not parse ffprobe metadata for '{resolved.name}'.") from exc

    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    streams = data.get("streams") if isinstance(data.get("streams"), list) else []
    format_names = {part.strip().lower() for part in str(fmt.get("format_name") or "").split(",") if part.strip()}
    expected_containers = SUPPORTED_CLIP_CONTAINERS[suffix]
    if not (format_names & expected_containers):
        raise ValueError(
            f"Container format ({fmt.get('format_name') or 'unknown'}) does not match '{suffix}' for '{resolved.name}'."
        )

    video_stream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"), None)
    if not video_stream:
        raise ValueError(f"'{resolved.name}' contains no decodable video stream.")

    audio_stream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"), None)

    try:
        width = int(video_stream.get("width") or 0)
        height = int(video_stream.get("height") or 0)
    except (TypeError, ValueError):
        width, height = 0, 0
    if width <= 0 or height <= 0:
        raise ValueError(f"'{resolved.name}' reported invalid video dimensions ({width}x{height}).")

    duration_s: float | None = None
    for raw_dur in (fmt.get("duration"), video_stream.get("duration")):
        if raw_dur is None or str(raw_dur).strip() in {"", "N/A"}:
            continue
        try:
            cand = float(raw_dur)
            if math.isfinite(cand) and cand > 0:
                duration_s = round(cand, 3)
                break
        except (TypeError, ValueError):
            continue

    fps = _parse_rate(video_stream.get("avg_frame_rate")) or _parse_rate(video_stream.get("r_frame_rate"))

    if duration_s is None:
        # Fallback: try nb_frames / fps if container lacked duration header (common in some MKV/WebM files).
        try:
            nb_f = int(video_stream.get("nb_frames") or 0)
            if nb_f > 0 and fps and fps > 0:
                duration_s = round(nb_f / fps, 3)
        except (TypeError, ValueError):
            pass

    if duration_s is None or duration_s <= 0:
        raise ValueError(f"Could not determine a valid positive duration for '{resolved.name}'.")

    validation_warnings: list[str] = []
    if duration_s > MAX_CLIP_DURATION_S:
        raise ValueError(
            f"Clip '{resolved.name}' is {duration_s:.1f}s long; maximum supported duration is {int(MAX_CLIP_DURATION_S)} seconds."
        )
    if duration_s < 0.25:
        validation_warnings.append("Very short clip (<0.25s); extracted start and end keyframes may be identical.")
    if min(width, height) < 128:
        validation_warnings.append(f"Low source resolution ({width}x{height}); generated output will be framed to Wan dimensions.")

    source_sha256 = sha256_file(resolved)
    if not source_sha256:
        raise ValueError(f"Could not compute SHA-256 fingerprint for '{resolved.name}'.")
    if _file_stat_sig(resolved) != before_sig:
        raise ValueError(f"Video '{resolved.name}' changed on disk during validation.")

    nb_frames_raw = video_stream.get("nb_frames")
    frame_count: int | None = None
    if nb_frames_raw not in (None, "", "N/A"):
        try:
            frame_count = int(nb_frames_raw)
        except (TypeError, ValueError):
            frame_count = None
    if frame_count is None and fps:
        frame_count = max(1, int(round(duration_s * fps)))

    has_audio = audio_stream is not None
    audio_codec = str(audio_stream.get("codec_name") or "") if has_audio else ""
    audio_channels = int(audio_stream.get("channels") or 0) if has_audio and audio_stream.get("channels") else 0
    audio_sample_rate = int(audio_stream.get("sample_rate") or 0) if has_audio and audio_stream.get("sample_rate") else 0

    return {
        "ok": True,
        "source_path": str(resolved),
        "source_name": resolved.name,
        "source_sha256": source_sha256,
        "source_size_bytes": size_bytes,
        "source_size_mb": round(size_bytes / (1024 * 1024), 2),
        "source_mtime_ns": resolved.stat().st_mtime_ns,
        "suffix": suffix,
        "container": str(fmt.get("format_name") or ""),
        "video_codec": str(video_stream.get("codec_name") or "unknown"),
        "width": width,
        "height": height,
        "duration_s": duration_s,
        "fps": fps or 0.0,
        "frame_count": frame_count or 0,
        "has_audio": has_audio,
        "audio_codec": audio_codec,
        "audio_channels": audio_channels,
        "audio_sample_rate": audio_sample_rate,
        "recommended_shape": _recommended_shape(width, height),
        "validation": {
            "valid": True,
            "max_duration_s": MAX_CLIP_DURATION_S,
            "warnings": validation_warnings,
            "summary": (
                f"Valid {suffix.lstrip('.').upper()} · {duration_s:.2f}s · {width}×{height}"
                + (f" · {fps:.2f} fps" if fps else "")
                + (f" · Audio: {audio_codec or 'present'}" if has_audio else " · No audio")
            ),
        },
    }


def _keyframe_schedule(duration_s: float) -> list[tuple[str, float]]:
    """Return ordered (role, timestamp_s) targets covering start, middle beats, and end."""
    end_ts = max(0.0, round(duration_s - 0.12, 3))
    if duration_s < 1.2:
        return [("start", 0.0), ("end", end_ts)]
    if duration_s < 4.0:
        return [
            ("start", 0.0),
            ("mid_1", round(duration_s * 0.5, 3)),
            ("end", end_ts),
        ]
    if duration_s < 15.0:
        return [
            ("start", 0.0),
            ("mid_1", round(duration_s * 0.33, 3)),
            ("mid_2", round(duration_s * 0.67, 3)),
            ("end", end_ts),
        ]
    return [
        ("start", 0.0),
        ("mid_1", round(duration_s * 0.25, 3)),
        ("mid_2", round(duration_s * 0.50, 3)),
        ("mid_3", round(duration_s * 0.75, 3)),
        ("end", end_ts),
    ]


def _extract_single_frame(ffmpeg: str, source: Path, timestamp_s: float, target: Path, *, is_end: bool = False) -> Path:
    """Extract one PNG keyframe atomically into isolated staging without mutating the source clip."""
    attempts: list[list[str]] = []
    if is_end and timestamp_s > 0.05:
        attempts.append([ffmpeg, "-v", "error", "-sseof", "-0.12", "-i", str(source), "-frames:v", "1", "-q:v", "2"])
    if timestamp_s > 0.0:
        attempts.append([ffmpeg, "-v", "error", "-ss", f"{timestamp_s:.3f}", "-i", str(source), "-frames:v", "1", "-q:v", "2"])
    attempts.append([ffmpeg, "-v", "error", "-i", str(source), "-frames:v", "1", "-q:v", "2"])

    last_exc: Exception | None = None
    for cmd in attempts:
        try:
            out = render_output(cmd, target, timeout=30)
            if out.is_file() and out.stat().st_size > 0:
                return out
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            last_exc = exc
    raise ValueError(f"Could not extract keyframe at {timestamp_s:.2f}s from '{source.name}': {last_exc}")


def stage_clip_keyframes(
    clip_info: dict[str, Any],
    *,
    staging_root: Path,
    ownership_path: Path | None = None,
) -> dict[str, Any]:
    """Extract fingerprinted PNG keyframes into an isolated staging folder and persist durable provenance."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("ffmpeg is not installed; install ffmpeg to extract video keyframes.")

    source = Path(clip_info["source_path"]).resolve(strict=True)
    before_sig = _file_stat_sig(source)
    source_sha = str(clip_info["source_sha256"])

    clip_dir = staging_root / f"clip_{source_sha[:16]}"
    clip_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = clip_dir / "clip_manifest.json"

    schedule = _keyframe_schedule(float(clip_info["duration_s"]))
    keyframes: list[dict[str, Any]] = []

    for idx, (role, ts) in enumerate(schedule):
        out_path = clip_dir / f"kf_{idx:02d}_{role}.png"
        need_extract = True
        if out_path.is_file() and out_path.stat().st_size > 0:
            try:
                with Image.open(out_path) as check_img:
                    check_img.verify()
                need_extract = False
            except Exception:
                need_extract = True
        if need_extract:
            _extract_single_frame(ffmpeg, source, ts, out_path, is_end=(role == "end"))
        if ownership_path is not None:
            try:
                register_managed_asset(ownership_path, out_path, origin="ephemeral_staging", job_id=source_sha[:16])
            except OSError:
                pass
        with Image.open(out_path) as opened:
            w, h = opened.size
        kf_sha = sha256_file(out_path) or ""
        if not kf_sha:
            raise ValueError(f"Could not fingerprint extracted keyframe '{out_path.name}'.")
        keyframes.append(
            {
                "index": idx,
                "role": role,
                "label": "Start frame" if role == "start" else ("End frame" if role == "end" else f"Beat {idx}"),
                "timestamp_s": ts,
                "path": str(out_path.resolve()),
                "sha256": kf_sha,
                "width": w,
                "height": h,
                "preview_data_url": _encode_image_data_url(out_path, max_dim=480, quality=84),
            }
        )

    if _file_stat_sig(source) != before_sig:
        raise ValueError(f"Original video '{source.name}' changed while extracting keyframes.")

    thumbnail_data_url = (
        _encode_image_data_url(Path(keyframes[0]["path"]), max_dim=360, quality=80) if keyframes else ""
    )

    manifest_disk = {
        "schema_version": 1,
        "staged_at": datetime.now(timezone.utc).isoformat(),
        "source_path": clip_info["source_path"],
        "source_name": clip_info["source_name"],
        "source_sha256": source_sha,
        "source_size_bytes": clip_info["source_size_bytes"],
        "source_mtime_ns": clip_info["source_mtime_ns"],
        "duration_s": clip_info["duration_s"],
        "width": clip_info["width"],
        "height": clip_info["height"],
        "fps": clip_info["fps"],
        "video_codec": clip_info["video_codec"],
        "has_audio": clip_info["has_audio"],
        "audio_codec": clip_info["audio_codec"],
        "recommended_shape": clip_info["recommended_shape"],
        "keyframes": [
            {k: v for k, v in kf.items() if k != "preview_data_url"}
            for kf in keyframes
        ],
    }
    write_json_atomic(manifest_path, manifest_disk)
    if ownership_path is not None:
        try:
            register_managed_asset(ownership_path, manifest_path, origin="ephemeral_staging", job_id=source_sha[:16])
        except OSError:
            pass

    return {
        **clip_info,
        "staging_dir": str(clip_dir.resolve()),
        "manifest_path": str(manifest_path.resolve()),
        "thumbnail_data_url": thumbnail_data_url,
        "keyframes": keyframes,
    }


def _default_shot_count(duration_s: float, mode: str, *, target_duration_s: float | None = None) -> int:
    if target_duration_s is not None:
        try:
            td = float(target_duration_s)
            if math.isfinite(td) and td > 0:
                return max(1, min(MAX_SHOTS, int(round(td / SEGMENT_DURATION_S))))
        except (TypeError, ValueError):
            pass
    if mode == "recreate":
        return max(1, min(MAX_SHOTS, int(round(duration_s / SEGMENT_DURATION_S))))
    return 1


def _default_shot_prompts(
    *,
    clip_info: dict[str, Any],
    mode: str,
    changes: str,
    shot_count: int,
) -> list[str]:
    """Generate coherent deterministic editable shot descriptions without loading GPU models."""
    clean_changes = " ".join(str(changes or "").split()).strip()
    change_clause = f" Apply requested adjustments: {clean_changes}." if clean_changes else ""
    clip_name = Path(str(clip_info.get("source_name") or "reference clip")).stem.replace("_", " ").strip()
    framing = str(clip_info.get("recommended_shape") or "tall")
    framing_hint = {"wide": "wide horizontal framing", "tall": "vertical portrait framing", "square": "square framing"}.get(
        framing, "balanced framing"
    )

    prompts: list[str] = []
    for idx in range(shot_count):
        step_num = idx + 1
        if mode == "recreate":
            if shot_count == 1:
                base = (
                    f"Recreate the visual scene from '{clip_name}' in {framing_hint}, preserving the primary subject, "
                    f"setting, composition, natural lighting, and camera movement from the opening to ending keyframe."
                )
            elif idx == 0:
                base = (
                    f"Shot 1 of {shot_count}: Establish the opening composition, subject appearance, lighting, and "
                    f"initial motion from '{clip_name}' in {framing_hint}."
                )
            elif idx == shot_count - 1:
                base = (
                    f"Shot {step_num} of {shot_count}: Carry the motion smoothly toward the closing pose, framing, and "
                    f"lighting seen at the end of '{clip_name}'."
                )
            else:
                base = (
                    f"Shot {step_num} of {shot_count}: Continue the mid-sequence action, subject continuity, and "
                    f"consistent camera movement established in Shot {step_num - 1}."
                )
        elif mode == "continue":
            if idx == 0:
                base = (
                    f"Continue seamlessly from the final frame of '{clip_name}' in {framing_hint}, maintaining the "
                    f"exact subject, wardrobe, lighting, and environment as the next moment unfolds naturally."
                )
            else:
                base = (
                    f"Shot {step_num} of {shot_count}: Continue forward smoothly from Shot {step_num - 1} with "
                    f"consistent subject identity, lighting, and natural camera flow."
                )
        else:  # before
            if shot_count == 1:
                base = (
                    f"Show the plausible moment immediately before '{clip_name}' begins in {framing_hint}, with "
                    f"matching subject, wardrobe, environment, and motion leading naturally into the opening frame."
                )
            elif idx == 0:
                base = (
                    f"Shot 1 of {shot_count}: Open the preceding scene before '{clip_name}' in {framing_hint}, "
                    f"introducing the subject, setting, and lighting before the reference clip begins."
                )
            elif idx == shot_count - 1:
                base = (
                    f"Shot {step_num} of {shot_count}: Bridge smoothly from Shot {step_num - 1} so the subject, "
                    f"framing, and motion converge naturally onto the opening frame of '{clip_name}'."
                )
            else:
                base = (
                    f"Shot {step_num} of {shot_count}: Develop the preceding action smoothly toward the setup "
                    f"leading into '{clip_name}'."
                )
        prompts.append((base + change_clause)[: ob.PROMPT_MAX_CHARS])
    return prompts


def _plan_digest(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def check_clip_readiness(
    api: Any,
    *,
    video_model: str,
    photo_model: str,
    use_flux_preparation: bool,
    shot_count: int,
    shape: str,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Read-only preflight check for models, host RAM, storage reserve, GPU VRAM, and GPU temperature.

    Never loads GPU models and never bypasses RenderQueue's authoritative dispatch-time checks.
    """
    blockers: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    settings = api._settings()
    engine_info = local_engine.inspect(settings)
    vid_models = engine_info.get("video_models") or {}
    vid_entry = vid_models.get(video_model) if isinstance(vid_models, dict) else None
    vid_label = local_engine.VIDEO_MODELS[video_model]["label"]
    if not engine_info.get("installed"):
        blockers.append(
            {
                "category": "missing_models",
                "message": "Local ComfyUI engine is not installed on this computer.",
            }
        )
    elif isinstance(vid_entry, dict) and not vid_entry.get("installed"):
        missing = list(vid_entry.get("missing_models") or [])
        blockers.append(
            {
                "category": "missing_models",
                "message": f"{vid_label} is missing required local model file(s): {', '.join(missing[:3]) or 'check Settings'}.",
            }
        )

    if use_flux_preparation:
        try:
            ob.photo_model_choice(photo_model)
        except ValueError as exc:
            blockers.append({"category": "missing_models", "message": str(exc)})
        else:
            photo_cfg = ob.PHOTO_MODELS[photo_model]
            ob_info = ob.inspect(settings)
            ob_model = (ob_info.get("models") or {}).get(photo_model) if isinstance(ob_info, dict) else None
            missing_flux = list((ob_model or {}).get("missing_models") or [])
            if ob_model is None or missing_flux:
                blockers.append(
                    {
                        "category": "missing_models",
                        "message": f"{photo_cfg['label']} is missing model file(s): {', '.join(missing_flux) or 'not installed'}.",
                    }
                )

    # Physical RAM floor check
    reg_model_id = "wan22_a14b" if video_model == "a14b" else "wan22_5b"
    required_ram_mb = WORKLOAD_MIN_RAM_MB.get(reg_model_id, DEFAULT_WORKLOAD_MIN_RAM_MB)
    host_mem = query_host_memory()
    if host_mem.ram_total_mb <= 0:
        blockers.append({"category": "insufficient_ram", "message": "Host RAM telemetry is unavailable."})
    elif host_mem.ram_available_mb < required_ram_mb:
        blockers.append(
            {
                "category": "insufficient_ram",
                "message": (
                    f"Insufficient available RAM for {vid_label}: {host_mem.ram_available_mb} MiB available "
                    f"< {required_ram_mb} MiB required."
                ),
            }
        )

    # Storage reserve check (15 GiB protected reserve)
    width, height = local_engine.SHAPES[shape]
    est_bytes = estimate_job_storage_bytes(
        kind="scene" if shot_count > 1 else "video",
        width=width,
        height=height,
        frames=SEGMENT_FRAMES,
        shots=shot_count,
    )
    target_storage = output_dir or str(settings.get("preferred_output_dir") or Path.home())
    storage_check = check_storage_for_job(target_storage, estimated_bytes=est_bytes)
    if not storage_check.allowed:
        blockers.append({"category": "insufficient_storage", "message": storage_check.reason})
    elif storage_check.tier == "warning":
        warnings.append(
            {
                "category": "low_storage",
                "message": f"Disk space is in warning tier ({storage_check.free_gb:.1f} GB free; 30 GB recommended).",
            }
        )

    # GPU VRAM & Thermal check (fresh telemetry, fail-closed)
    planner = getattr(getattr(api, "queue", None), "resource_planner", None) or ResourcePlanner()
    gpus = query_gpu_telemetry()
    free_vram_mb = measured_gpu_headroom(gpus)
    req_vram_mb = WORKLOAD_MIN_COLD_VRAM_MB.get(reg_model_id, DEFAULT_WORKLOAD_MIN_COLD_VRAM_MB)
    if free_vram_mb is None:
        blockers.append(
            {
                "category": "gpu_telemetry_unavailable",
                "message": "NVIDIA GPU telemetry is unavailable or incomplete; local GPU admission will refuse dispatch.",
            }
        )
    elif free_vram_mb < req_vram_mb:
        warnings.append(
            {
                "category": "low_vram",
                "message": (
                    f"Current free VRAM ({free_vram_mb} MiB) is below the {req_vram_mb} MiB cold floor for {vid_label}; "
                    "queue pre-cleanup will attempt reclaim or refuse dispatch if headroom remains insufficient."
                ),
            }
        )

    thermal = planner.check_local_gpu_thermal_admission(gpus=gpus)
    if not thermal["admitted"]:
        blockers.append(
            {
                "category": str(thermal.get("error_category") or "thermal_emergency"),
                "message": str(thermal.get("detail") or f"GPU temperature admission refused (threshold {TEMP_EMERGENCY_C}°C)."),
            }
        )

    return {
        "can_dispatch_now": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "host_ram_available_mb": host_mem.ram_available_mb,
        "required_ram_mb": required_ram_mb,
        "storage_free_gb": storage_check.free_gb,
        "storage_allowed": storage_check.allowed,
        "gpu_free_vram_mb": free_vram_mb,
        "required_vram_mb": req_vram_mb,
        "gpu_temp_c": thermal.get("temp_c"),
        "gpu_thermal_admitted": bool(thermal.get("admitted")),
    }


def build_clip_shot_plan(
    api: Any,
    clip_staged: dict[str, Any],
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an editable, mode-specific Clip-to-Scene shot plan bound to a canonical plan_sha256."""
    opts = dict(options or {})
    mode = str(opts.get("mode") or "recreate").strip().lower()
    if mode not in CLIP_MODES:
        raise ValueError("Choose a valid Clip-to-Scene mode: Recreate, Continue, or Before.")

    video_model = str(opts.get("video_model") or "a14b").strip()
    if video_model not in local_engine.VIDEO_MODELS:
        raise ValueError("Choose a supported local Wan video model (a14b or 5b).")

    photo_model = str(opts.get("photo_model") or ob.DEFAULT_PHOTO_MODEL).strip()
    if photo_model not in ob.PHOTO_MODELS:
        raise ValueError("Choose a supported local FLUX starter model.")

    shape = str(opts.get("shape") or clip_staged.get("recommended_shape") or "tall").strip()
    if shape not in local_engine.SHAPES:
        raise ValueError("Choose a supported video shape (tall, wide, or square).")

    changes = " ".join(str(opts.get("changes") or "").split())[: ob.PROMPT_MAX_CHARS]
    keyframes = list(clip_staged.get("keyframes") or [])
    if not keyframes:
        raise ValueError("No extracted keyframes were found for this video clip.")
    start_kf = next((k for k in keyframes if k["role"] == "start"), keyframes[0])
    end_kf = next((k for k in keyframes if k["role"] == "end"), keyframes[-1])

    raw_custom_shots = opts.get("shots")
    explicit_count = opts.get("shot_count")
    target_duration_s = opts.get("target_duration_s")
    if explicit_count is not None and str(explicit_count).strip() != "":
        try:
            shot_count = max(1, min(MAX_SHOTS, int(explicit_count)))
        except (TypeError, ValueError) as exc:
            raise ValueError("Shot count must be an integer between 1 and 12.") from exc
    elif isinstance(raw_custom_shots, list) and any(isinstance(s, str) and s.strip() for s in raw_custom_shots):
        shot_count = max(1, min(MAX_SHOTS, len(raw_custom_shots)))
    else:
        shot_count = _default_shot_count(float(clip_staged["duration_s"]), mode, target_duration_s=target_duration_s)

    generated_prompts = _default_shot_prompts(
        clip_info=clip_staged,
        mode=mode,
        changes=changes,
        shot_count=shot_count,
    )
    if isinstance(raw_custom_shots, list) and raw_custom_shots:
        shots_text: list[str] = []
        for idx in range(shot_count):
            if idx < len(raw_custom_shots) and isinstance(raw_custom_shots[idx], str) and raw_custom_shots[idx].strip():
                text = " ".join(raw_custom_shots[idx].split())[: ob.PROMPT_MAX_CHARS]
            else:
                text = generated_prompts[idx]
            shots_text.append(text)
    else:
        shots_text = generated_prompts

    # Determine FLUX preparation default per mode unless explicitly chosen by user
    raw_flux = opts.get("use_flux_preparation")
    if raw_flux is None:
        if mode == "before":
            use_flux_preparation = True
        elif mode == "recreate":
            use_flux_preparation = bool(changes)
        else:  # continue
            use_flux_preparation = False
    else:
        use_flux_preparation = bool(raw_flux)

    # Conditioning mapping onto real FLUX.2 / Wan 2.2 slots
    flux_refs: list[dict[str, Any]] = []
    start_image_kf: dict[str, Any] | None = None
    end_image_kf: dict[str, Any] | None = None
    mode_warnings: list[str] = []

    if mode == "recreate":
        if use_flux_preparation:
            # Up to 4 keyframes conditioned into FLUX.2 Klein 9B multi-reference starter preparation
            flux_refs = keyframes[:4]
            if not changes:
                end_image_kf = end_kf
        else:
            start_image_kf = start_kf
            end_image_kf = end_kf
    elif mode == "continue":
        if use_flux_preparation:
            # Condition FLUX on ending context (+ nearest preceding beat if available)
            flux_refs = [end_kf] + ([keyframes[-2]] if len(keyframes) >= 2 and keyframes[-2]["path"] != end_kf["path"] else [])
            flux_refs = flux_refs[:4]
        else:
            start_image_kf = end_kf
    else:  # before
        end_image_kf = start_kf
        if use_flux_preparation:
            flux_refs = [start_kf]
        else:
            start_image_kf = start_kf
            mode_warnings.append(
                "FLUX opening-frame synthesis is disabled; Shot 1 will start from the reference opening frame as well as ending on it."
            )

    if clip_staged.get("has_audio"):
        mode_warnings.append(
            "The source clip contains audio. Wan 2.2 generates silent video segments; original audio is not automatically re-synced."
        )

    width, height = local_engine.SHAPES[shape]
    planned_duration_s = round(shot_count * SEGMENT_DURATION_S, 2)
    est_minutes = shot_count * local_engine.VIDEO_MODELS[video_model]["estimated_minutes"]
    if use_flux_preparation:
        est_minutes += ob.PHOTO_MODELS[photo_model]["estimated_minutes"]

    shot_rows: list[dict[str, Any]] = []
    for idx, text in enumerate(shots_text):
        anchors: list[str] = []
        if idx == 0:
            if use_flux_preparation:
                anchors.append(f"FLUX.2 ({ob.PHOTO_MODELS[photo_model]['label'].split(' (')[0]}) starter from {len(flux_refs)} keyframe(s)")
            elif start_image_kf:
                anchors.append(f"Start frame: {start_image_kf['label']} ({start_image_kf['timestamp_s']:.2f}s)")
        else:
            anchors.append(f"Chained from Shot {idx} final frame")
        if idx == shot_count - 1 and end_image_kf:
            anchors.append(f"End frame (LAST_FRAME): {end_image_kf['label']} ({end_image_kf['timestamp_s']:.2f}s)")
        shot_rows.append(
            {
                "index": idx + 1,
                "label": f"Shot {idx + 1}",
                "prompt": text,
                "frames": SEGMENT_FRAMES,
                "fps": SEGMENT_FPS,
                "duration_s": SEGMENT_DURATION_S,
                "start_s": round(idx * SEGMENT_DURATION_S, 2),
                "end_s": round((idx + 1) * SEGMENT_DURATION_S, 2),
                "anchors": anchors,
            }
        )

    output_dir = str(opts.get("output_dir") or "").strip()
    conditioning = {
        "use_flux_preparation": use_flux_preparation,
        "start_keyframe": (
            {"role": start_image_kf["role"], "path": start_image_kf["path"], "sha256": start_image_kf["sha256"]}
            if start_image_kf
            else None
        ),
        "end_keyframe": (
            {"role": end_image_kf["role"], "path": end_image_kf["path"], "sha256": end_image_kf["sha256"]}
            if end_image_kf
            else None
        ),
        "flux_keyframes": [
            {"role": k["role"], "path": k["path"], "sha256": k["sha256"]}
            for k in flux_refs
        ],
    }

    digest_input = {
        "source_sha256": clip_staged["source_sha256"],
        "mode": mode,
        "changes": changes,
        "shots": shots_text,
        "video_model": video_model,
        "photo_model": photo_model,
        "shape": shape,
        "output_dir": output_dir,
        "conditioning": conditioning,
        "segment_frames": SEGMENT_FRAMES,
        "segment_fps": SEGMENT_FPS,
    }
    plan_sha256 = _plan_digest(digest_input)

    readiness = check_clip_readiness(
        api,
        video_model=video_model,
        photo_model=photo_model,
        use_flux_preparation=use_flux_preparation,
        shot_count=shot_count,
        shape=shape,
        output_dir=output_dir or None,
    )

    pipeline_summary = (
        f"Reference keyframes → FLUX.2 ({photo_model.upper()}) starter → {shot_count}× Wan 2.2 ({video_model.upper()}, 81f/16fps) → Validation"
        if use_flux_preparation
        else f"Reference keyframe(s) → {shot_count}× Wan 2.2 ({video_model.upper()}, 81f/16fps) → Validation"
    )

    return {
        "ok": True,
        "plan_sha256": plan_sha256,
        "mode": mode,
        "mode_label": MODE_METADATA[mode]["label"],
        "mode_summary": MODE_METADATA[mode]["summary"],
        "honesty_note": MODE_METADATA[mode]["honesty_note"],
        "capability_disclaimer": GENERAL_CAPABILITY_DISCLAIMER,
        "changes": changes,
        "video_model": video_model,
        "video_model_label": local_engine.VIDEO_MODELS[video_model]["label"],
        "photo_model": photo_model,
        "photo_model_label": ob.PHOTO_MODELS[photo_model]["label"],
        "shape": shape,
        "width": width,
        "height": height,
        "segment_frames": SEGMENT_FRAMES,
        "segment_fps": SEGMENT_FPS,
        "segment_duration_s": SEGMENT_DURATION_S,
        "shot_count": shot_count,
        "planned_duration_s": planned_duration_s,
        "estimated_minutes": est_minutes,
        "use_flux_preparation": use_flux_preparation,
        "pipeline": pipeline_summary,
        "output_dir": output_dir,
        "shots": shot_rows,
        "conditioning": conditioning,
        "warnings": mode_warnings,
        "readiness": readiness,
        "local_only": True,
        "total_credits": 0,
    }


def submit_clip_to_scene(
    api: Any,
    clip_staged: dict[str, Any],
    options: dict[str, Any],
) -> dict[str, Any]:
    """Validate explicit approval & integrity, then queue strictly via the existing F10/R-1 local path."""
    opts = dict(options or {})

    # Never permit automatic or accidental paid cloud provider invocation from Clip-to-Scene.
    requested_provider = str(opts.get("provider") or "comfyui").strip().lower()
    if requested_provider != "comfyui" or opts.get("local_only") is False:
        raise ValueError("Clip-to-Scene runs strictly on local GPU models (Wan 2.2 / FLUX.2); paid cloud providers are disabled.")

    if opts.get("approved") is not True:
        raise ValueError("Review the extracted keyframes and shot plan and explicitly approve before queueing renders.")

    plan = build_clip_shot_plan(api, clip_staged, opts)
    approved_sha = str(opts.get("approved_plan_sha256") or "").strip()
    if not approved_sha or approved_sha != plan["plan_sha256"]:
        raise ValueError(
            "The shot plan or settings changed since review. Review the updated plan and approve again before queueing."
        )

    # Re-verify original video and all staged keyframe SHA-256 fingerprints before admission.
    source_path = Path(clip_staged["source_path"])
    if not source_path.is_file() or sha256_file(source_path) != clip_staged["source_sha256"]:
        raise ValueError("The source video is missing or changed on disk. Re-select and inspect it before queueing.")

    mgr = api._reference_manager()
    conditioning = plan["conditioning"]
    to_verify: list[dict[str, Any]] = []
    if conditioning.get("start_keyframe"):
        to_verify.append(conditioning["start_keyframe"])
    if conditioning.get("end_keyframe"):
        to_verify.append(conditioning["end_keyframe"])
    to_verify.extend(conditioning.get("flux_keyframes") or [])

    for kf in to_verify:
        kp = Path(kf["path"])
        if not kp.is_file() or sha256_file(kp) != kf["sha256"]:
            raise ValueError(f"Staged keyframe '{kp.name}' is missing or changed. Re-inspect the clip before queueing.")
        mgr.register_selected([kp], workflow="multi_reference")

    # Validate optional user-chosen output folder (must be authorized & existing dir).
    output_dir = str(plan.get("output_dir") or "").strip()
    if output_dir:
        resolved_out = Path(output_dir).expanduser().resolve(strict=False)
        if not resolved_out.is_dir():
            raise ValueError("Selected output folder does not exist anymore.")
        if not mgr.is_directory_authorized(resolved_out):
            raise ValueError("Output folder must be selected through the native folder picker.")
        output_dir = str(resolved_out)

    # Enforce truthful preflight refusal on missing models, RAM, storage, or unsafe GPU temperature.
    readiness = plan["readiness"]
    if not readiness["can_dispatch_now"]:
        first_blocker = readiness["blockers"][0]
        raise ValueError(first_blocker["message"])

    shot_prompts = [s["prompt"] for s in plan["shots"]]
    forge_args: dict[str, Any] = {
        "action": "scene",
        "prompt": shot_prompts[0],
        "shots": shot_prompts,
        "video_model": plan["video_model"],
        "photo_model": plan["photo_model"],
        "shape": plan["shape"],
        "vram_mode": opts.get("vram_mode"),
        "visual_inspection_vlm": opts.get("visual_inspection_vlm"),
        "auto_correct": opts.get("auto_correct"),
    }
    if output_dir:
        forge_args["output_dir"] = output_dir

    if conditioning.get("end_keyframe"):
        forge_args["end_image"] = conditioning["end_keyframe"]["path"]

    if conditioning["use_flux_preparation"]:
        role_names = ("front_body", "three_quarter", "left_side", "right_side")
        forge_args["subject_references"] = {
            "references": [
                {
                    "role": role_names[idx % len(role_names)],
                    "path": kf["path"],
                    "asset_fingerprint": kf["sha256"],
                    "locked": idx == 0,
                    "preserve_identity": True,
                    "preserve_appearance": True,
                    "preserve_wardrobe": True,
                }
                for idx, kf in enumerate((conditioning.get("flux_keyframes") or [])[:4])
            ],
            "preserve_identity": True,
            "preserve_appearance": True,
            "preserve_wardrobe": True,
        }
    else:
        start_kf = conditioning.get("start_keyframe")
        if not start_kf:
            raise ValueError("No start keyframe is bound for direct Wan video conditioning.")
        forge_args["image"] = start_kf["path"]

    clip_provenance = {
        "workflow": "clip_to_scene",
        "mode": plan["mode"],
        "source_path": clip_staged["source_path"],
        "source_name": clip_staged["source_name"],
        "source_sha256": clip_staged["source_sha256"],
        "source_duration_s": clip_staged["duration_s"],
        "source_width": clip_staged["width"],
        "source_height": clip_staged["height"],
        "source_has_audio": clip_staged["has_audio"],
        "staged_manifest_path": clip_staged["manifest_path"],
        "plan_sha256": plan["plan_sha256"],
        "approved_plan_sha256": approved_sha,
        "changes": plan["changes"],
        "conditioning": conditioning,
        "segment_frames": SEGMENT_FRAMES,
        "segment_fps": SEGMENT_FPS,
        "shot_count": plan["shot_count"],
        "approved_at": datetime.now(timezone.utc).isoformat(),
    }

    result = api._forge_submit(forge_args, clip_provenance=clip_provenance)
    if not result.get("ok"):
        return result
    return {
        **result,
        "workflow": "clip_to_scene",
        "mode": plan["mode"],
        "plan_sha256": plan["plan_sha256"],
        "local_only": True,
        "total_credits": 0,
    }
