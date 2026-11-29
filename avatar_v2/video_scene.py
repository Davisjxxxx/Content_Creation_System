"""Shared Make and Free builder entry point for local video scenes."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

from PIL import Image

from . import local_engine, offline_builder
from .integrity import sha256_file


def selection(api, options, previous=()):
    manager = api._reference_manager()
    refs = []
    primary = options.get("image")
    if primary:
        refs.append(("primary_starter", primary, options.get("image_sha256"), True))
    for entry in (options.get("subject_references") or {}).get("references", []):
        refs.append(
            (
                entry["role"],
                entry["path"],
                entry.get("asset_fingerprint"),
                bool(entry.get("locked")),
            )
        )
    if len(refs) > 4:
        raise ValueError(
            "FLUX.2 takes up to four selected pictures including the primary. Save the full set and deselect extra views for this job."
        )
    if options.get("end_image"):
        refs.append(
            ("end_keyframe", options["end_image"], options.get("end_sha256"), True)
        )
    checked = []
    for role, path, fingerprint, locked in refs:
        if not manager.is_path_authorized(path):
            saved = next(
                (r for r in previous if r["role"] == role and r["path"] == path), None
            )
            if saved and sha256_file(path) == saved["sha256"]:
                manager.register_selected([path], workflow="multi_reference")
                fingerprint = saved["sha256"]
        info = manager.authorize_existing(path, workflow="multi_reference")
        if not info.ok:
            raise ValueError(info.error)
        if fingerprint and fingerprint != info.sha256:
            raise ValueError(
                f"{role} changed since selection. Relink it before generating."
            )
        checked.append(
            dict(role=role, path=info.path, sha256=info.sha256, locked=locked)
        )
    return checked


def preparation_record(history, job_id):
    if not isinstance(job_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", job_id):
        raise ValueError("Choose a prepared keyframe job.")
    path = history / f"{job_id}.json"
    if not path.is_file():
        raise ValueError(
            "The keyframe has no completed receipt yet. Check its queue status."
        )
    record = json.loads(path.read_text())
    if (
        record.get("id") != job_id
        or (record.get("scene_provenance") or {}).get("stage") != "prepare"
    ):
        raise ValueError("Choose a completed scene preparation.")
    return record


def reviewed_frame(history, job_id, spec):
    record = preparation_record(history, job_id)
    ctx = record["scene_provenance"]
    final = record.get("renderer_finality") or {}
    contract = record.get("effective_contract") or {}
    digest = final.get("submitted_graph_sha256")
    if (
        record.get("id") != job_id
        or record.get("provider") != "comfyui"
        or record.get("status") != "done"
        or record.get("phase") != "complete"
        or ctx.get("stage") != "prepare"
        or ctx.get("spec") != spec
        or not digest
        or final.get("echoed_graph_verified") is not True
        or final.get("echoed_graph_sha256") != digest
        or contract.get("resolved_graph_sha256") != digest
        or not record.get("prompt_id")
        or final.get("prompt_id") != record["prompt_id"]
    ):
        raise ValueError(
            "The preparation receipt does not confirm this selection and graph. Prepare a fresh keyframe."
        )
    if len(record.get("outputs", [])) != 1 or len(final.get("final_outputs", [])) != 1:
        raise ValueError("Preparation must identify one final keyframe.")
    actual = contract.get("reference_fingerprints") or {}
    for slot, fp in ctx.get("graph_inputs", {}).items():
        if actual.get(slot) != fp:
            raise ValueError(f"The renderer receipt did not confirm {slot}.")
    for output in record.get("outputs", []):
        fp = (record.get("output_hashes") or {}).get(output)
        if (
            fp
            and (final.get("files") or {}).get(output) == fp
            and sha256_file(output) == fp
        ):
            data = Path(output).read_bytes()
            if hashlib.sha256(data).hexdigest() != fp:
                raise ValueError("Prepared keyframe changed during review.")
            with Image.open(io.BytesIO(data)) as img:
                img.load()
                img.thumbnail((1400, 1400))
                buffer = io.BytesIO()
                img.convert("RGB").save(buffer, format="JPEG", quality=90)
            preview = "data:image/jpeg;base64," + base64.b64encode(
                buffer.getvalue()
            ).decode("ascii")
            return output, fp, digest, preview
    raise ValueError(
        "The prepared keyframe is missing, changed, or lacks a final output receipt."
    )


def bind_item(item, ctx, index, count):
    spec = ctx["spec"]
    refs = spec["references"]
    slots = {
        key: sha256_file(value)
        for key, value in item.job.asset_map.items()
        if value
        and (
            key in ("INIT_IMAGE", "LAST_FRAME") or re.fullmatch(r"REF_IMAGE_[1-4]", key)
        )
    }
    if ctx["stage"] in {"prepare", "automatic_starter"}:
        required = [r["sha256"] for r in refs if r["role"] != "end_keyframe"]
        if Counter(required) != Counter(slots.values()):
            raise ValueError(
                "The selected reference set does not match the FLUX conditioning slots."
            )
    else:
        if slots.get("INIT_IMAGE") != ctx["starter_sha256"]:
            raise ValueError("Starting picture changed before Wan admission.")
        end = next((r["sha256"] for r in refs if r["role"] == "end_keyframe"), None)
        if slots.get("LAST_FRAME") != (end if index == count - 1 else None):
            raise ValueError(
                "The selected ending picture does not match the last Wan shot."
            )
        if spec["editor"] == "make":
            item.runtime["studio_action"] = "scene"
        ver = deepcopy(item.runtime.get("verification_record") or {})
        if ver:
            if ctx.get("keyframe_job"):
                for ref in ver.get("reference_requirements", []):
                    if ref.get("role") == "start_frame":
                        ref["origin"] = "generated_intermediate"
            ver["compiled_prompt"] = item.job.prompt
            ver["compiled_negative"] = item.job.asset_map["WAN_NEGATIVE"]
            ver["reference_requirements"] = [
                r
                for r in ver.get("reference_requirements", [])
                if r.get("role") != "end_keyframe" or slots.get("LAST_FRAME")
            ]
            item.runtime["verification_record"] = ver
        item.runtime.setdefault("requested_params", {})["prompt"] = spec["shots"][index]
        if index:
            slots.pop("INIT_IMAGE")
    item.runtime["scene_provenance"] = {
        **ctx,
        "shot_index": index + 1,
        "graph_inputs": slots,
        "chain_from": item.runtime.get("chain_from_id"),
    }


def request(api, options, history: Path):
    op = options.get("operation")
    if op == "pending":
        # Opening an editor never resumes or submits work. Offer its latest finished preparation.
        jobs = []
        for path in sorted(
            history.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            try:
                job = json.loads(path.read_text())
            except (ValueError, OSError):
                continue
            if isinstance(job, dict) and job.get("scene_provenance"):
                jobs.append(job)
        for job in sorted(jobs, key=lambda j: j.get("queued_at") or 0, reverse=True):
            ctx = job.get("scene_provenance") or {}
            if (
                ctx.get("stage") == "prepare"
                and ctx["spec"]["editor"] == options.get("editor")
                and job["status"] == "done"
            ):
                if not any(
                    (j.get("scene_provenance") or {}).get("keyframe_job") == job["id"]
                    for j in jobs
                ):
                    return {"ok": True, "job_id": job["id"], "spec": ctx["spec"]}
        return {"ok": True}
    if op not in ("estimate", "submit", "review") or options.get("action") != "scene":
        raise ValueError("Select the video scene action.")
    shots = options.get("shots")
    if (
        not isinstance(shots, list)
        or not 1 <= len(shots) <= 12
        or any(
            not isinstance(s, str)
            or not s.strip()
            or len(s) > offline_builder.PROMPT_MAX_CHARS
            for s in shots
        )
    ):
        raise ValueError("Describe each shot, starting with Shot 1 (up to 12).")
    video = options.get("video_model", "a14b")
    photo = options.get("photo_model") or offline_builder.DEFAULT_PHOTO_MODEL
    shape = options.get("shape", "tall")
    if (
        video not in local_engine.VIDEO_MODELS
        or photo not in offline_builder.PHOTO_MODELS
        or shape not in local_engine.SHAPES
    ):
        raise ValueError(
            "Choose a supported Wan model, starter image model and video shape."
        )
    supplement = (options.get("subject_references") or {}).get("references", [])
    prepare = bool(supplement)
    needs_flux = prepare or not options.get("image")
    pipeline = (
        "Reference preparation → Approved keyframe → Wan video → Validation"
        if supplement
        else "FLUX starter image → Wan video → Validation (automatic continuation)"
        if needs_flux
        else "Reference selection → Wan video → Validation (supplied starter bypasses FLUX)"
    )
    minutes = len(shots) * local_engine.VIDEO_MODELS[video]["estimated_minutes"]
    if needs_flux:
        minutes += offline_builder.PHOTO_MODELS[photo]["estimated_minutes"]
    if needs_flux and not options.get("keyframe_id"):
        offline_builder.photo_model_choice(photo)
    if op == "estimate":
        if len(supplement) + bool(options.get("image")) > 4:
            raise ValueError(
                "Select up to four pictures for FLUX preparation. Your saved set can contain more."
            )
        return dict(ok=True, minutes=minutes, pipeline=pipeline, prepare=prepare)
    if op == "review" and not prepare:
        raise ValueError(
            "A supplied starter bypasses preparation. Use Make video to submit."
        )
    previous = ()
    if prepare and options.get("keyframe_id"):
        receipt = preparation_record(history, options["keyframe_id"])
        previous = receipt["scene_provenance"]["spec"]["references"]
    refs = selection(api, options, previous)
    spec = dict(
        references=refs,
        excluded_views=options.get("excluded_views") or [],
        shots=shots,
        narration_id=options.get("narration_id") or "",
        preservation={
            k: bool((options.get("subject_references") or {}).get(k, True))
            for k in ("preserve_identity", "preserve_appearance", "preserve_wardrobe")
        },
        guided=options.get("guided"),
        shape=shape,
        shot_plan=options.get("shot_plan"),
        photo_model=photo,
        video_model=video,
        editor=options.get("editor"),
    )
    args = {
        **options,
        "prompt": shots[0],
        "video_model": video,
        "photo_model": photo,
        "shape": shape,
    }
    if needs_flux and not prepare:
        return api._forge_submit(
            args, scene_context=dict(spec=spec, stage="automatic_starter")
        )
    ctx = dict(spec=spec, stage="video")
    if prepare:
        job_id = options.get("keyframe_id")
        if not job_id:
            if op != "submit":
                raise ValueError("Prepare the keyframe before reviewing it.")
            result = api._forge_submit(
                {**args, "action": "photo", "count": 1, "auto_correct": False},
                scene_context=dict(spec=spec, stage="prepare"),
            )
            return {**result, "prepared_only": True}
        frame, fp, digest, preview = reviewed_frame(history, job_id, spec)
        if op == "review":
            slots = receipt["scene_provenance"]["graph_inputs"]
            conditioned = [
                {
                    **ref,
                    "slot": next(
                        k for k, value in slots.items() if value == ref["sha256"]
                    ),
                }
                for ref in refs
                if ref["role"] != "end_keyframe"
            ]
            return dict(
                ok=True,
                frame=frame,
                sha256=fp,
                preview=preview,
                conditioned=conditioned,
            )
        if options.get("approved_sha256") != fp:
            raise ValueError(
                "Review and approve the exact prepared keyframe before making the video."
            )
        args.update(image=frame, subject_references=None)
        ctx.update(keyframe_job=job_id, preparation_graph=digest, starter_sha256=fp)
    else:
        ctx["starter_sha256"] = refs[0]["sha256"]
    return api._forge_submit(args, scene_context=ctx)
