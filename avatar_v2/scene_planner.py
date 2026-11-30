"""Local continuity planning. Model output can select phases, never supply shot text."""

from __future__ import annotations

import json
import re

from . import offline_builder as ob
from .intent_interpreter import interpret_natural_language
from .resource_monitor import ResourceGuard
from .ollama_client import (
    LocalOllamaClient,
    choose_llm_execution_schedule,
    select_intelligence_model,
)


def exclusions(instruction: str) -> list[str]:
    terms: list[str] = []
    for match in re.finditer(
        r"\b(?:no|without|avoid|exclude|never(?:\s+(?:add|include|introduce|show))?|"
        r"(?:do\s+not|don['’]t|must\s+not)\s+(?:add|include|introduce|show))\s+([^.!?;\n]+)",
        instruction,
        re.I,
    ):
        for word in re.split(r",\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+", match[1]):
            cleaned = re.sub(r"^(?:no|without|not|any)\s+", "", word.strip(), flags=re.I).strip()
            if cleaned:
                terms.append(cleaned)
    return list(dict.fromkeys(terms))


_CAMERA_DIRECTIVE_ONLY = re.compile(
    r"^\s*(?:static|fixed|locked[- ]off)\s+camera\.?\s*$",
    re.I,
)
_CAMERA_MOTION_START = re.compile(
    r"^\s*(?:(?:a|the)\s+(?:(?:slow|gentle|smooth|steady|subtle|gradual)\s+)*camera\s+"
    r"(?:(?:slowly|gently|smoothly|steadily)\s+)*"
    r"(?:push(?:es|ing)?|pull(?:s|ing)?|zoom(?:s|ing)?|doll(?:y|ies|ying)|pan(?:s|ning)?|tilt(?:s|ing)?|track(?:s|ing)?)"
    r"|(?:push(?:es)?|pull(?:s)?|zoom(?:s)?|dolly)\s+(?:in|out|back|forward))\b",
    re.I,
)
_CAMERA_TARGET = re.compile(r"\b(?:toward(?:s)?|away\s+from|onto|on)\s+(.+)", re.I)
_REMOVED_OBJECT = re.compile(
    r"\b(?:remov(?:e[s]?|ing)|tak(?:e[s]?|ing)\s+off|strip[s]?\s+(?:down|off))\s+"
    r"(?:(?:the|his|her|their|its|a|an)\s+)?([a-z][a-z0-9\-]*(?:\s+[a-z][a-z0-9\-]*){0,2})",
    re.I,
)


def _strip_removed_descriptors(line: str, removed_nouns: list[str]) -> str:
    """Drop prepositional wearing/holding descriptors referencing an already-removed item (A-08)."""
    out = line
    for noun in removed_nouns:
        pat = re.compile(
            r"\s*\b(?:in|wearing|with|holding|carrying)\s+"
            r"(?:(?:a|an|the|his|her|their|its)\s+)?"
            r"(?:[a-z0-9\-]+\s+){0,3}"
            + re.escape(noun)
            + r"\b",
            re.I,
        )
        out = pat.sub("", out)
    out = re.sub(r"\s{2,}", " ", out)
    out = re.sub(r"\s+([.,!?;])", r"\1", out)
    return out.strip()


def _extract_subject_inventory(inventory: list[str]) -> list[str]:
    """Keep all scene-establishing sentences intact while dropping redundant camera-motion clauses (A-08)."""
    non_camera: list[str] = []
    camera_candidates: list[tuple[int, str]] = []
    for idx, sentence in enumerate(inventory):
        if _CAMERA_DIRECTIVE_ONLY.match(sentence):
            continue
        if _CAMERA_MOTION_START.match(sentence):
            target_match = _CAMERA_TARGET.search(sentence)
            if target_match:
                camera_candidates.append((idx, target_match[1].strip()))
        else:
            non_camera.append(sentence)

    established_text = " ".join(non_camera).lower()
    ordered: list[tuple[int, str]] = []
    for idx, sentence in enumerate(inventory):
        if _CAMERA_DIRECTIVE_ONLY.match(sentence):
            continue
        if _CAMERA_MOTION_START.match(sentence):
            target_match = _CAMERA_TARGET.search(sentence)
            if not target_match:
                continue
            target = target_match[1].strip()
            # Keep the camera target ONLY if it introduces subjects not already described
            # in non-camera sentences (e.g. "A slow camera push toward three red mugs on a wooden table.").
            target_words = [
                w for w in re.findall(r"[a-z]{3,}", target.lower())
                if w not in {"the", "this", "that", "these", "those", "them", "its", "her", "his", "their"}
            ]
            if not non_camera or not target_words or not all(w in established_text for w in target_words):
                ordered.append((idx, target))
        else:
            ordered.append((idx, sentence))
    return [text for _i, text in ordered if text]


_REMOVAL = re.compile(
    r"\b(?:remov(?:e[s]?|ing)|tak(?:e[s]?|ing) off|strip[s]? (?:down|off))\b", re.I
)
_NEGATED_REMOVAL = re.compile(
    r"\b(?:do(?:es)? not|don.t|doesn.t|must not|never|avoid|without|no)\b[^.!?;]*$",
    re.I,
)


def removal_instruction(sentence):
    action = _REMOVAL.search(sentence)
    return bool(action and not _NEGATED_REMOVAL.search(sentence[: action.start()]))


def local_phase_choice(instruction, phases):
    snapshot = ResourceGuard().evaluate()
    if snapshot.active_memory_pressure or snapshot.ram_severity in {
        "intervention",
        "emergency",
    }:
        return None
    client = LocalOllamaClient(timeout_s=8)
    model = select_intelligence_model(client.list_models())
    if not model:
        return None
    result = client.complete_json(
        model=model.name,
        schedule=choose_llm_execution_schedule(
            snapshot=snapshot, allow_sequential_gpu=False
        ),
        system_prompt="Choose one or two consecutive camera phases from the supplied ordered list. "
        'Return only {"steps":["phase_id"]}. Do not supply prose.',
        user_prompt=json.dumps({"instruction": instruction, "phases": phases}),
        max_tokens=64,
    )
    return result.data if result.ok else None


def plan_shots(shots, *, locked_attributes=None, choose=None):
    if (
        not isinstance(shots, list)
        or not shots
        or not isinstance(shots[0], str)
        or not shots[0].strip()
    ):
        raise ValueError("Write Shot 1 before filling in the video.")
    if len(shots) > ob.SCENE_MAX_SHOTS or any(
        not isinstance(s, str) or len(s) > ob.PROMPT_MAX_CHARS for s in shots
    ):
        raise ValueError("Use up to 12 shots within the prompt length limit.")
    original = shots[0]
    if all(not s.strip() for s in shots[1:]):
        shots = [original]
    intent = interpret_natural_language(
        original, requested_action="scene", use_llm=False
    )
    evidence = [
        r
        for r in intent.mandatory_requirements
        if r.get("provenance") == "user_explicit"
    ]
    sentences = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", original.strip()) if s.strip()
    ]
    restrictions = [
        s
        for s in sentences
        if exclusions(s)
        or re.search(
            r"\b(?:keep|must|never|do\s+not|don['’]t|stationary|unchanged|locked)\b", s, re.I
        )
    ]
    inventory = [s for s in sentences if s not in restrictions]
    push = re.search(
        r"\b(?:push(?:es)? (?:in|toward)|zoom(?:s)? in|dolly in)\b", original, re.I
    )
    pull = re.search(
        r"\b(?:pull(?:s)? back|zoom(?:s)? out|dolly out)\b", original, re.I
    )
    locked = re.search(
        r"\b(?:static camera|fixed camera|locked.off|no camera (?:movement|motion)|no zoom)\b",
        original,
        re.I,
    )
    if push and not pull and not locked:
        beats = {
            "closer": "Continue the approach at the established pace from the preceding framing.",
            "finish": "Ease to the closest framing along that same camera path.",
        }
    elif pull and not push and not locked:
        beats = {
            "wider": "Continue the withdrawal at the established pace along the established path.",
            "finish": "Ease into the wider framing, preserving the composition.",
        }
    else:
        beats = {
            "continue": (
                "Hold the established framing and preserve the subject motion from Shot 1."
                if locked
                else "Continue from the preceding frame with the same camera direction and subject motion."
            )
        }
    # A-08: Preserve every established subject sentence across camera-motion clauses instead of
    # discarding sentences that precede "toward / away from".
    anchor_sentences = _extract_subject_inventory(inventory)
    anchor = " ".join(anchor_sentences)
    context = " ".join(
        filter(
            None,
            [
                ("Keep the established scene: " + anchor) if anchor else "",
                *restrictions,
            ],
        )
    )
    # A removal is a transition with an end state. Replaying its imperative or wearing descriptor
    # from a chained final frame invites the renderer to reconstruct the removed object.
    removal_clauses = [line for line in sentences if removal_instruction(line)]
    final_appearance = []
    if removal_clauses:
        removed_nouns: list[str] = []
        for line in removal_clauses:
            for m in _REMOVED_OBJECT.finditer(line):
                phrase = m[1].strip().rstrip(".,!?;")
                words = [w for w in phrase.split() if w.lower() not in {"from", "off", "of", "and", "then", "revealing"}]
                if words:
                    removed_nouns.append(words[-1])
        removed_nouns = list(dict.fromkeys(removed_nouns))
        for line in sentences:
            target = re.search(
                r"\b(?:reveal(?:s|ing)?|replac(?:e|es|ing) (?:it|them|[^.!?;]+?) with)\s+([^.!?;]+)",
                line,
                re.I,
            )
            if target and not _NEGATED_REMOVAL.search(line[: target.start()]):
                final_appearance.append(target[1].strip())
        persistent = []
        for line in sentences:
            if line in removal_clauses or re.search(r"\b(?:reveals?|revealing)\b", line, re.I):
                continue
            cleaned_line = _strip_removed_descriptors(line, removed_nouns) if (removed_nouns and line not in restrictions) else line
            if cleaned_line:
                persistent.append(cleaned_line)
        # A prohibition embedded in the same sentence as the action still applies.
        embedded = [term for line in removal_clauses for term in exclusions(line)]
        if embedded:
            persistent.append("No " + ", ".join(embedded) + ".")
        if final_appearance:
            persistent.insert(
                0,
                "Retain the specified final appearance: "
                + ". ".join(final_appearance)
                + ".",
            )
        context = " ".join(persistent)
        beats = {
            "hold_result": "Continue from the preceding final frame with the completed change intact."
        }
    generated = []
    mode = "manual"
    if len(shots) == 1:
        phases = list(beats)
        mode = "deterministic"
        if choose:
            try:
                reply = choose(original, phases)
            except (OSError, ValueError, RuntimeError):
                reply = None
            if isinstance(reply, dict) and set(reply) == {"steps"}:
                ids = reply["steps"]
                if isinstance(ids, list) and ids and ids == phases[: len(ids)]:
                    phases = ids
                    mode = "local_model"
        generated = [" ".join([beats[key], context]).strip() for key in phases]
        if any(len(s) > ob.PROMPT_MAX_CHARS for s in generated):
            raise ValueError(
                "The continuation would exceed the prompt limit. Shorten Shot 1 or add shots manually."
            )
    texts = list(shots) + generated
    return {
        "original_instruction": original,
        "subject_inventory": [
            clause for clause in re.split(r"(?<=[.!?])\s+", anchor) if clause
        ],
        "mandatory_requirements": evidence,
        "specified_final_appearance": final_appearance,
        "permanent_attributes": locked_attributes or {},
        "appearance_and_quantity_constraints": [
            r["description"] for r in evidence if r["category"] != "exclusion"
        ],
        "explicit_prohibitions": exclusions(original),
        "continuity_constraints": restrictions,
        "source": mode,
        "shots": texts,
        "steps": [
            {
                "shot_index": i + 1,
                "text": text,
                "intended_motion": original
                if i == 0
                else "Continue established subject motion",
                "camera_motion": text.split(". ")[0],
                "starting_frame_relationship": "primary keyframe"
                if i == 0
                else "preceding final frame",
                "ending_frame_relationship": "next shot start"
                if i + 1 < len(texts)
                else "scene endpoint",
            }
            for i, text in enumerate(texts)
        ],
    }
