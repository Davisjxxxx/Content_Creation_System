"""The Free builder: prompt-first offline image + video scene toolset (no network here)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from avatar_v2 import desktop, local_engine, offline_builder as ob, secret_store
from avatar_v2.desktop import DesktopAPI
from avatar_v2.js_bridge import JS_API_METHODS
from avatar_v2.library import LibraryStore


class _Memory:
    def update_settings(self, **_kwargs):
        pass


class FakeQueue:
    def __init__(self):
        self.items = []
        self.memory_manager = _Memory()

    def add_many(self, items):
        self.items.extend(items)
        return [item.id for item in items]

    def list(self):
        return [item.public() for item in self.items]


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name, value in {
        "APP_HOME": tmp_path,
        "CONFIG_PATH": tmp_path / "desktop.json",
        "RUNS_DIR": tmp_path / "runs",
        "HISTORY_DIR": tmp_path / "history",
        "RUNWAY_AVATARS_PATH": tmp_path / "runway_avatars.json",
        "CLOUD_LEDGER_PATH": tmp_path / "cloud_ledger.jsonl",
        "VOICEOVER_DIR": tmp_path / "voiceover",
        "LESSONS_PATH": tmp_path / "lessons.json",
    }.items():
        monkeypatch.setattr(desktop, name, value)
    (tmp_path / "history").mkdir()
    monkeypatch.setattr(secret_store, "SECRETS_DIR", tmp_path / "secrets")
    monkeypatch.setattr(secret_store, "_keyring", lambda: None)
    monkeypatch.delenv("RUNWAYML_API_SECRET", raising=False)
    return tmp_path


@pytest.fixture
def api(home):
    instance = DesktopAPI.__new__(DesktopAPI)
    instance.queue = FakeQueue()
    instance.library = LibraryStore(home / "library")
    return instance


def _png(path: Path, size=(1080, 1440), color=(150, 120, 110)) -> Path:
    from PIL import Image

    Image.new("RGB", size, color).save(path)
    return path


def _fake_builder_engine(tmp_path: Path, monkeypatch, *, include_9b: bool = True, include_5b: bool = True) -> Path:
    comfy = tmp_path / "engine" / "comfyui"
    (comfy / "custom_nodes" / "ComfyUI-GGUF").mkdir(parents=True, exist_ok=True)
    (comfy / "main.py").write_text("# fake")
    python = tmp_path / "engine" / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text("")
    files = [
        (subfolder, name)
        for subfolder, name in ob.SHARED_MODELS.values()
    ]
    files.append(("diffusion_models", ob.PHOTO_MODELS["4b"]["unet"]))
    files.append(("text_encoders", ob.PHOTO_MODELS["4b"]["text_encoder"]))
    if include_9b:
        files.append(("diffusion_models", ob.PHOTO_MODELS["9b"]["unet"]))
        files.append(("text_encoders", ob.PHOTO_MODELS["9b"]["text_encoder"]))
    else:
        (comfy / "models" / "diffusion_models" / ob.PHOTO_MODELS["9b"]["unet"]).unlink(missing_ok=True)
    files.extend(local_engine.MODELS.values())
    if include_5b:
        files.append(("diffusion_models", local_engine.MODELS_5B["WAN5B_MODEL"][1]))
        files.append(("vae", local_engine.MODELS_5B["WAN5B_VAE"][1]))
    for subfolder, name in files:
        target = comfy / "models" / subfolder
        target.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes(b"x")
    monkeypatch.setattr(desktop, "ENGINE_HOME", tmp_path / "engine")
    return comfy


def _ready(api):
    monkeypatch_state = {"started": False}

    def status():
        return {"state": "READY", "ready": True, "pid": 1234}

    return status


# ------------------------------------------------------------------ prompt splitting


def test_split_scene_prompt_handles_sizes_and_caps():
    assert ob.split_scene_prompt("") == []
    assert ob.split_scene_prompt("   ") == []
    assert ob.split_scene_prompt("She waves.") == ["She waves."]
    short = "She smiles. She nods. She waves."
    assert ob.split_scene_prompt(short) == ["She smiles. She nods. She waves."]
    long_sentence = "x" * 300
    shots = ob.split_scene_prompt(f"{long_sentence}. Another {long_sentence}.")
    assert len(shots) == 2 and all(len(s) <= 320 for s in shots)
    many = ". ".join([f"shot number {i} " + "y" * 260 for i in range(30)]) + "."
    shots = ob.split_scene_prompt(many)
    assert len(shots) == ob.SCENE_MAX_SHOTS == 12
    assert ob.split_scene_prompt("no periods here just words" * 5) == ["no periods here just words" * 5]


# ------------------------------------------------------------------ workflow graphs


def test_flux2_txt2img_workflow_graph():
    from avatar_v2.workflows_builder import build_flux2_txt2img_workflow
    from avatar_v2.providers.comfyui import replace_placeholders

    mapping = {
        "PROMPT": "a woman",
        "NEGATIVE_PROMPT": "text",
        "WIDTH": 896,
        "HEIGHT": 1280,
        "SEED": 5,
        "STEPS": 8,
        "CFG": 1.2,
        "SAMPLER_NAME": "euler",
        "OUTPUT_PREFIX": "avatar_v2/test",
        **ob.image_placeholders("4b"),
    }
    graph = build_flux2_txt2img_workflow(mapping)
    classes = {node["class_type"] for node in graph.values()}
    assert {
        "UnetLoaderGGUF",
        "CLIPLoaderGGUF",
        "VAELoader",
        "CLIPTextEncode",
        "EmptySD3LatentImage",
        "Flux2Scheduler",
        "RandomNoise",
        "KSamplerSelect",
        "CFGGuider",
        "SamplerCustomAdvanced",
        "VAEDecode",
        "SaveImage",
    } <= classes
    clip = next(node for node in graph.values() if node["class_type"] == "CLIPLoaderGGUF")
    assert clip["inputs"]["type"] == "flux2"  # Qwen3 GGUF encoder; CPU by default in ComfyUI 0.46
    assert clip["inputs"]["clip_name"] == ob.PHOTO_MODELS["4b"]["text_encoder"]
    latent = next(node for node in graph.values() if node["class_type"] == "EmptySD3LatentImage")
    assert (latent["inputs"]["width"], latent["inputs"]["height"]) == (896, 1280)
    scheduler = next(node for node in graph.values() if node["class_type"] == "Flux2Scheduler")
    assert scheduler["inputs"]["steps"] == 8
    resolved = replace_placeholders(graph, mapping)
    assert "${" not in json.dumps(resolved)


def test_wan5b_workflow_resolves_every_slot(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()  # installs the presenter profile the local jobs build from
    image = _png(home / "start.png")
    item = api._local_wan_item(image=str(image), text="She waves.", shape="tall", label="clip",
                               action="scene", video_model="5b")
    from avatar_v2.providers.comfyui import replace_placeholders

    workflow = json.loads(local_engine.WORKFLOW_5B.read_text())
    resolved = replace_placeholders(workflow, item.job.asset_map)
    assert "${" not in json.dumps(resolved)
    assert resolved["1"]["inputs"]["unet_name"] == local_engine.MODELS_5B["WAN5B_MODEL"][1]
    assert resolved["6"]["inputs"]["vae_name"] == local_engine.MODELS_5B["WAN5B_VAE"][1]  # 48-ch Wan 2.2 VAE
    assert resolved["3"]["inputs"]["device"] == "default"  # balanced mode keeps the encoder on the GPU
    assert resolved["9"]["inputs"]["steps"] == 4 and resolved["9"]["inputs"]["cfg"] == 1.0


def test_cpu_offload_moves_the_wan_encoder_to_the_cpu(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    image = _png(home / "start.png")
    item = api._local_wan_item(image=str(image), text="She waves.", shape="tall", label="clip",
                               action="scene", video_model="a14b", vram_mode="cpu_offload")
    assert item.job.asset_map["WAN_CLIP_DEVICE"] == "cpu"


# ------------------------------------------------------------------ forge actions


def test_forge_photo_is_free_and_queues_one_flux_item(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    price = api.forge_price({"action": "photo", "prompt": "A confident instructor in her 30s."})
    assert price["ok"] is True and price["credits"] == 0 and price["local"] is True and price["shots"] == 1
    go = api.forge_go({"action": "photo", "prompt": "A confident instructor in her 30s.", "photo_model": "9b"})
    assert go["ok"] is True and go["local"] is True and go["minutes"] == ob.PHOTO_MODELS["9b"]["estimated_minutes"]
    item = api.queue.items[0]
    assert item.workflow == "builtin:flux2_txt2img" and item.profile == "low_memory"  # forced GPU cleanup first
    assert item.runtime["studio_action"] == "forge_photo" and item.runtime["engine"] == "flux2_txt2img"
    assert item.job.asset_map["FORGE_TEXT_ENCODER"] == "Qwen3-8B-Q4_K_M.gguf"  # runs on the CPU by default
    assert item.job.asset_map["PROMPT"] == "A confident instructor in her 30s."
    assert (item.job.asset_map["WIDTH"], item.job.asset_map["HEIGHT"]) == ob.PHOTO_SHAPES["portrait"]


def test_forge_photo_9b_license_is_flagged_and_missing_models_refused(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch, include_9b=True)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    price = api.forge_price({"action": "photo", "prompt": "A woman.", "photo_model": "9b"})
    assert price["ok"] is True
    assert any("non-commercial" in warning for warning in price["warnings"])
    _fake_builder_engine(home, monkeypatch, include_9b=False)
    refused = api.forge_price({"action": "photo", "prompt": "A woman.", "photo_model": "9b"})
    assert refused["ok"] is False and "setup_offline_builder.sh" in refused["error"]


def test_forge_scene_splits_prompt_and_uses_the_chosen_video_model(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    image = _png(home / "start.png")
    prompt = ("She sits at the desk. " + "a" * 300 + ". Then she stands up. " + "b" * 300 + ".")
    price = api.forge_price({"action": "scene", "prompt": prompt, "image": str(image), "video_model": "5b"})
    assert price["ok"] is True and price["shots"] >= 2 and price["photo_first"] is False
    go = api.forge_go({"action": "scene", "prompt": prompt, "image": str(image), "video_model": "5b", "shape": "wide"})
    assert go["ok"] is True and go["shots"] == price["shots"]
    items = api.queue.items
    assert all(item.workflow == str(local_engine.WORKFLOW_5B) for item in items)
    assert all(item.runtime["studio_action"] == "forge_scene" for item in items)  # shown in the Free builder, not Make
    assert items[0].job.asset_map["INIT_IMAGE"] == str(image)
    assert items[1].chain_from_previous and items[1].runtime["chain_from_id"] == items[0].id
    assert items[-1].runtime.get("scene_shots") == [item.id for item in items]  # stitched on the last shot
    assert (items[0].job.asset_map["WAN_WIDTH"], items[0].job.asset_map["WAN_HEIGHT"]) == local_engine.SHAPES["wide"]


def test_forge_scene_without_image_is_two_stage_and_continues_itself(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    prompt = "She walks in. " + "c" * 300 + ". She sits down. " + "d" * 300 + "."
    go = api.forge_go({"action": "scene", "prompt": prompt, "video_model": "a14b"})
    assert go["ok"] is True and go["photo_first"] is True
    assert len(api.queue.items) == 1
    photo = api.queue.items[0]
    assert photo.runtime["studio_action"] == "forge_scene" and photo.runtime.get("candidate_qa") is True
    spec = photo.runtime["forge_scene"]
    assert len(spec["shots"]) >= 2 and spec["video_model"] == "a14b"
    # The start photo renders; the queue's done-hook turns it into the scene shots.
    photo.outputs = [str(_png(home / "made.png"))]
    result = api._forge_continue_scene(photo)
    assert result["ok"] is True and result["scene"] == "queued" and result["shots"] == len(spec["shots"])
    scene_items = api.queue.items[1:]
    assert len(scene_items) == len(spec["shots"])
    assert scene_items[0].job.asset_map["INIT_IMAGE"] == str(home / "made.png")
    assert scene_items[0].runtime["studio_action"] == "forge_scene"
    assert scene_items[1].chain_from_previous
    # No usable photo output: the hook reports it instead of queueing junk.
    broken = api.queue.items[0]
    broken.outputs = []
    assert api._forge_continue_scene(broken)["ok"] is False


def test_forge_scene_sends_the_users_words_verbatim(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    image = _png(home / "start.png")
    prompt = "She sits at the desk. " + "a" * 300 + ". Then she stands up. " + "b" * 300 + "."
    go = api.forge_go({"action": "scene", "prompt": prompt, "image": str(image), "video_model": "5b"})
    assert go["ok"] is True
    items = api.queue.items
    split = ob.split_scene_prompt(prompt)
    assert items[0].job.prompt == split[0]  # exactly the user's words
    assert "photorealistic motion" not in items[0].job.prompt.lower()  # no baked-in wording
    assert "no text" not in items[0].job.prompt.lower()
    # Object and character scenes use only explicitly requested motion in both editors.
    make_item = api._local_wan_item(image=str(image), text="She waves.", shape="tall", label="clip", action="scene")
    assert make_item.job.prompt == "She waves."


def test_forge_photo_makes_options_with_fresh_seeds(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    price = api.forge_price({"action": "photo", "prompt": "A woman.", "count": 4})
    assert price["ok"] is True and price["shots"] == 4
    assert price["minutes"] == ob.PHOTO_MODELS["9b"]["estimated_minutes"] * 4
    go = api.forge_go({"action": "photo", "prompt": "A woman.", "photo_model": "9b", "count": 4})
    assert go["ok"] is True and go["shots"] == 4 and len(api.queue.items) == 4
    seeds = {item.job.asset_map["SEED"] for item in api.queue.items}
    assert len(seeds) == 4  # every option gets its own seed, so the images differ
    assert all("Avatar photo" in item.label for item in api.queue.items)


def test_forge_accepts_the_full_prompt_length(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    long_prompt = "A detailed description of the scene. " * 300  # ~12,300 chars, capped at 8,000
    go = api.forge_go({"action": "photo", "prompt": long_prompt, "count": 1})
    assert go["ok"] is True
    assert len(api.queue.items[0].job.asset_map["PROMPT"]) == ob.PROMPT_MAX_CHARS


def test_forge_refuses_minors_and_needs_a_prompt(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    refused = api.forge_price({"action": "photo", "prompt": "a 15-year-old girl"})
    assert refused["ok"] is False and "adult" in refused["error"]
    assert api.forge_price({"action": "photo", "prompt": ""})["ok"] is False
    assert api.forge_price({"action": "scene", "prompt": ""})["ok"] is False


def test_forge_methods_are_bridged_and_state_reports_models(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    for name in ("forge_state", "forge_price", "forge_go"):
        assert name in JS_API_METHODS
    state = api.forge_state()
    assert state["ok"] is True and state["installed"] is True
    assert [m["id"] for m in state["photo_models"]] == ["9b"]
    assert state["photo_models"][0]["installed"] is True and state["photo_models"][0]["license"] == "flux-non-commercial"
    assert [m["id"] for m in state["video_models"]] == ["a14b", "5b"]
    assert state["video_models"][0]["installed"] is True and state["video_models"][1]["installed"] is True
    assert state["max_shots"] == 12 and state["max_prompt_chars"] == 8000


def test_video_scene_preparation_review_and_bound_wan_graph(api, home, monkeypatch):
    import json
    from avatar_v2.integrity import sha256_file
    from avatar_v2.providers.comfyui import ComfyUIProvider

    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    monkeypatch.setattr(desktop, "HISTORY_DIR", home / "receipts")
    desktop.HISTORY_DIR.mkdir()
    first, side, end, frame = [
        str(_png(home / f"{i}.png", color=(80 * i, 15, 7))) for i in range(4)
    ]
    mgr = api._reference_manager()
    mgr.register_selected([first, side, end, frame], workflow="multi_reference")
    original = "Slow camera push toward three red mugs. Keep them stationary. No people, hands or new objects."
    opts = dict(
        operation="submit",
        editor="make",
        action="scene",
        shape="wide",
        image=first,
        shots=[original, "Hold the closer framing."],
        end_image=end,
        subject_references={
            "references": [
                dict(
                    path=side,
                    role="right_side",
                    locked=True,
                    asset_fingerprint=sha256_file(side),
                )
            ]
        },
    )
    assert api.video_scene({**opts, "operation": "estimate"})["prepare"]
    result = api.video_scene(opts)
    assert result["ok"], result
    (prep,) = api.queue.items
    spec = prep.runtime["scene_provenance"]
    assert spec["stage"] == "prepare" and not prep.runtime.get("forge_scene")
    graph = ComfyUIProvider(prep.provider_config).resolve_workflow(
        prep.workflow, prep.job, stage_assets=False
    )
    assert (
        len([v for v in graph.values() if v["class_type"] == "ReferenceLatent"]) == 4
    )  # positive and negative branches per picture
    assert (prep.job.asset_map["WIDTH"], prep.job.asset_map["HEIGHT"]) == (832, 480)
    fp = sha256_file(frame)
    receipt = {
        **prep.public(),
        "id": prep.id,
        "status": "done",
        "phase": "complete",
        "prompt_id": "fixture-prep",
        "effective_contract": {
            "resolved_graph_sha256": "fixture-graph",
            "reference_fingerprints": spec["graph_inputs"],
        },
        "outputs": [frame],
        "output_hashes": {frame: fp},
        "renderer_finality": {
            "final_outputs": [frame],
            "prompt_id": "fixture-prep",
            "echoed_graph_verified": True,
            "files": {frame: fp},
            "submitted_graph_sha256": "fixture-graph",
            "echoed_graph_sha256": "fixture-graph",
        },
    }
    (desktop.HISTORY_DIR / f"{prep.id}.json").write_text(json.dumps(receipt))
    opts["keyframe_id"] = prep.id
    assert not api.video_scene(opts)["ok"]
    assert api.video_scene({**opts, "operation": "review"})["sha256"] == fp
    result = api.video_scene({**opts, "approved_sha256": fp})
    assert result["ok"], result
    a, b = api.queue.items[1:]
    assert a.job.prompt == original and b.runtime["chain_from_id"] == a.id
    for it in (a, b):
        graph = ComfyUIProvider(it.provider_config).resolve_workflow(
            it.workflow, it.job, stage_assets=False
        )
        assert not any(
            "blink" in str(n) or "micro-expressions" in str(n) for n in graph.values()
        )
        assert set(("people", "hands", "new objects")) <= set(
            it.job.asset_map["WAN_NEGATIVE"].split(", ")
        )
        assert (
            it.job.asset_map["WAN_LENGTH"] == 81
            and it.runtime["scene_provenance"]["keyframe_job"] == prep.id
        )
        assert bool(it.job.asset_map.get("LAST_FRAME")) == (it is b)
        assert any(
            n["class_type"]
            == ("WanFirstLastFrameToVideo" if it is b else "WanImageToVideo")
            for n in graph.values()
        )
    _png(Path(side), color=(5, 5, 5))
    assert not api.video_scene({**opts, "approved_sha256": fp})["ok"]
    Path(side).unlink()
    assert not api.video_scene(opts)["ok"]
    assert len(api.queue.items) == 3


def test_video_scene_direct_and_library_capacity(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    pics = [str(_png(home / f"view{i}.png", color=(i, 15, 25))) for i in range(7)]
    api._reference_manager().register_selected(pics, workflow="multi_reference")
    views = [dict(path=p, role="object_detail", locked=True) for p in pics[1:-1]]
    saved = api.character_profiles(
        dict(
            action="save",
            name="Tabletop",
            starter_image=pics[0],
            references=views,
            end_image=pics[-1],
        )
    )
    assert saved["ok"], saved
    loaded = api.character_profiles({"action": "list"})["profiles"][0]
    assert (
        len(loaded["reference_set"]["references"]) == 5
        and loaded["ending_picture"]["asset_fingerprint"]
    )
    opts = dict(
        action="scene",
        operation="submit",
        editor="forge",
        shots=["A stationary lamp."],
        image=pics[0],
        video_model="5b",
    )
    assert not api.video_scene({**opts, "subject_references": {"references": views}})[
        "ok"
    ]
    assert not api.video_scene({**opts, "video_model": "unknown"})["ok"]
    assert not api.video_scene({**opts, "operation": "review"})["ok"]
    assert not api.queue.items
    assert api.video_scene(opts)["ok"]
    (item,) = api.queue.items
    assert (
        item.runtime["scene_provenance"]["stage"] == "video" and "5b" in item.workflow
    )


@pytest.mark.parametrize(
    "supplied", [True, False], ids=["supplied-start", "automatic-start"]
)
def test_editor_scene_routes_klein9b_and_wan_a14b(api, home, monkeypatch, supplied):
    _fake_builder_engine(home, monkeypatch)
    api.studio_state()
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    image = str(_png(home / "chosen.png")) if supplied else ""
    if image:
        api._reference_manager().register_selected([image], workflow="image_to_video")
    opts = dict(
        action="scene",
        shots=["Camera approaches a red mug."],
        editor="forge",
        image=image,
        shape="wide",
        video_model="a14b",
        photo_model="9b",
    )
    estimate = api.video_scene({**opts, "operation": "estimate"})
    assert estimate["ok"] and not estimate["prepare"]
    response = api.video_scene({**opts, "operation": "submit"})
    assert response["ok"] and not response.get("prepared_only"), response
    (job,) = api.queue.items
    if supplied:
        assert (
            job.runtime["engine"] == local_engine.VIDEO_MODELS["a14b"]["engine"]
            and job.job.asset_map["INIT_IMAGE"]
        )
        assert not job.runtime.get("forge_scene")
    else:
        assert job.job.asset_map["FORGE_UNET"] == ob.PHOTO_MODELS["9b"]["unet"]
        assert job.runtime["forge_scene"]["video_model"] == "a14b"
        assert job.runtime["forge_scene"]["shape"] == "wide"
        assert job.runtime["forge_scene"]["shots"] == opts["shots"]


def test_retired_4b_is_not_a_new_image_route(api, home, monkeypatch):
    _fake_builder_engine(home, monkeypatch)
    monkeypatch.setattr(api, "comfyui_status", _ready(api))
    assert [m["id"] for m in api.forge_state()["photo_models"]] == ["9b"]
    request = {"action": "photo", "prompt": "A glass jar."}
    old = {**request, "photo_model": "4b"}
    assert not api.forge_go(old)["ok"] and not api.forge_price(old)["ok"]
    assert not api.queue.items
    assert api.forge_go(request)["ok"]
    assert api.queue.items[-1].job.asset_map["FORGE_UNET"] == ob.PHOTO_MODELS["9b"]["unet"]
    assert ob.image_placeholders("4b")["FORGE_UNET"] == ob.PHOTO_MODELS["4b"]["unet"]  # saved jobs
