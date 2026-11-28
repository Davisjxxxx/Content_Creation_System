"""Fault checks on the archived correction and ownership registration boundaries."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if not os.environ.get("RC6_SOURCE"):
    import archive_loader
from PIL import Image
from avatar_v2 import desktop, desktop_studio, offline_builder, visual_inspector
from avatar_v2.inspection_contract import (GenerationVerificationRecord, ExpectedOutputCharacteristics,
                                          CriterionAssessment, VisualInspectionResult)
from avatar_v2.models import ProviderConfig
from avatar_v2.ownership import verify_managed_asset_ownership
from avatar_v2.render_queue import RenderQueue

root = Path.home()
assert root == Path("/home/test")
api = desktop.DesktopAPI()
api.queue.shutdown()
still = root / "base.png"
candidate = root / "improved.png"
Image.new("RGB", (64, 48), "red").save(still)
Image.new("RGB", (64, 48), "blue").save(candidate)
record = GenerationVerificationRecord(verification_id="corrective", detected_intent="image_generate",
    original_prompt="A red mug on a table", compiled_prompt="A red mug on a table",
    selected_model_id="flux2_9b", selected_workflow="builtin:flux2_txt2img",
    expected_output=ExpectedOutputCharacteristics(task="image_generate", media_kind="image", width=256, height=256))

def create(name):
    with patch.object(offline_builder, "inspect", return_value={"models":{"4b":{"missing_models":[]}}}):
        item = api._forge_photo_item(prompt="red mug", shape="portrait", photo_model="4b", label=name)
    item.id = name
    item.provider_config = ProviderConfig(output_dir=str(root))
    item.archive_dir = None
    item.status, item.phase, item.prompt_id = "running", "inspecting", "base-" + name
    item.outputs = [str(still)]
    item.runtime.update(verification_record=record.public(), visual_inspection_vlm=False, auto_correct=True)
    return item

observed = {}
persist = api.queue._persist_item_durable
for mode in ("initial", "candidate", "healthy"):
    calls = []
    item = create(mode)
    def fail_on_transition(job):
        calls.append(list(job.outputs))
        if mode == "initial" or (mode == "candidate" and str(candidate) in job.outputs):
            raise OSError("fixture checkpoint fault")
        persist(job)
    seen_reinspection = []
    class Inspector:
        def __init__(self, **_):
            pass
        def inspect_image(self, target, record, **_):
            if Path(target) == candidate:
                receipt = desktop.QUEUE_DIR / "items" / f"{item.id}.json"
                seen_reinspection.append(json.loads(receipt.read_text())["outputs"])
            return VisualInspectionResult(output_path=str(target), overall_decision="needs_correction",
                criterion_assessments=[CriterionAssessment(criterion_id="c1", category="colors",
                    original_requirement="Red mug", mandatory=True, status="failed", observed_evidence="Wrong color")])
    gen = []
    def generate(step):
        gen.append(step.strategy)
        return str(candidate), 5
    item.runtime["_corrective_generate_hook"] = generate
    with patch.object(visual_inspector, "VisualInspector", Inspector), \
         patch.object(api.queue, "_persist_item_durable", side_effect=fail_on_transition):
        item.candidate_qa = api._run_visual_inspection(item)
    RenderQueue._finish_execution(item, True, api.queue.get_cancel_event(item.id).is_set())
    observed[mode] = {"phase":item.phase,"status":item.status,"generation_calls":gen,
                      "checkpoints_attempted":calls,"reinspection_checkpoints":seen_reinspection}
assert observed["initial"]["generation_calls"] == []
assert len(observed["candidate"]["generation_calls"]) == 1
assert not observed["candidate"]["reinspection_checkpoints"]
assert all(observed[mode]["phase"] == "recovery_required" for mode in ("initial","candidate"))
assert observed["healthy"]["reinspection_checkpoints"]
ack = create("ack")
attempt = {"token":"fixture-corrective-token","workflow":"builtin:flux2_txt2img"}
api.queue.corrective_submission(ack, attempt)
api.queue.corrective_submission(ack, attempt, "corrective-ack")
checkpoint = json.loads((desktop.QUEUE_DIR / "items/ack.json").read_text())
observed["acknowledgement"] = {"base":checkpoint["prompt_id"],"corrections":checkpoint["runtime"]["corrective_submissions"]}

# Dispatch through the archived corrective executor and its real archive path.
correction = create("archive")
correction.archive_dir = str(root / "archive")
correction_dir = Path(correction.archive_dir) / correction.id
correction_dir.mkdir(parents=True)
protected = correction_dir / candidate.name
protected.write_bytes(still.read_bytes())
before = protected.read_bytes()
class FixtureProvider:
    def render(self, workflow, job, *, on_submitted, cancel_event):
        on_submitted("archived-correction-ack")
        return {"prompt_id":"archived-correction-ack","outputs":[candidate.name]}
step = SimpleNamespace(strategy="seed_variation", workflow="builtin:flux2_txt2img",
                       model_id="flux2_4b", revised_prompt="A red mug", generation_settings={},
                       seed=38, reference_paths=[])
with patch.object(api.queue, "_ensure_ollama_vram_released_before_comfy"), \
     patch.object(api, "_build_comfy_provider", return_value=FixtureProvider()):
    corrected, elapsed_ms = api._execute_local_correction_step(correction, step)
observed["correction_archive"] = {"new_file":Path(corrected).name, "original_preserved":protected.read_bytes()==before,
                                  "candidate_matches":Path(corrected).read_bytes()==candidate.read_bytes()}
assert observed["correction_archive"]["original_preserved"] and observed["correction_archive"]["candidate_matches"]

# Interpose only between successful publication and registry admission. No deletion is performed.
shell = Path("/src/tests/fixtures/rc5/clip.mp4")
vid = root / "source.mp4"
vid.write_bytes(shell.read_bytes())
external = root / "external-original.mp4"
external.write_bytes(vid.read_bytes())
original_inode = external.stat().st_ino
audio = root / "audio.wav"
import subprocess
subprocess.run(["/usr/bin/ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=1", str(audio)], check=True)
mux = SimpleNamespace(id="late-binding", outputs=[str(vid)], runtime={"studio_voiceover":str(audio)}, output_hashes={})
register = desktop_studio.register_managed_asset
def replace_after_publication(path, file, **kw):
    emitted = Path(file)
    emitted.rename(emitted.with_name("preserved-generated.mp4"))
    external.rename(emitted)
    assert emitted.stat().st_ino == original_inode
    return register(path, file, **kw)
with patch.object(desktop_studio, "register_managed_asset", side_effect=replace_after_publication):
    output = api._studio_mux_voiceover(mux)
replacement = root / "source_voiceover.mp4"
owns, reason = verify_managed_asset_ownership(desktop.MANAGED_ASSETS_PATH, replacement)
from avatar_v2.ownership import delete_managed_asset_if_owned
assert not delete_managed_asset_if_owned(desktop.MANAGED_ASSETS_PATH, replacement)[0]
assert replacement.stat().st_ino == original_inode
observed["late_registry_replacement"] = {"voiceover_claim":output,"external_inode":original_inode,
    "registered_path_inode":replacement.stat().st_ino,"verified_managed":owns,"reason":str(reason)}
assert not owns and not output["ok"]
print(json.dumps(observed, indent=2))
