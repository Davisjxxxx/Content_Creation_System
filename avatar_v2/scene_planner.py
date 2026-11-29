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
    terms = []
    for match in re.finditer(
        r"\b(?:no|without|avoid|exclude|never add|do not (?:add|include|introduce))\s+([^.!?;\n]+)",
        instruction,
        re.I,
    ):
        for word in re.split(r",\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+", match[1]):
            if word.strip():
                terms.append(word.strip())
    return list(dict.fromkeys(terms))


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
            r"\b(?:keep|must|never|do not|stationary|unchanged|locked)\b", s, re.I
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
    # Remove the initial camera instruction from the subject anchor when its target is explicit.
    anchor = " ".join(inventory)
    match = re.match(r".*?\b(?:toward(?:s)?|away from)\s+(.+)", anchor, re.I)
    if match and (push or pull):
        anchor = match[1]
    context = " ".join(
        filter(
            None,
            [
                ("Keep the established scene: " + anchor) if anchor else "",
                *restrictions,
            ],
        )
    )
    # A removal is a transition with an end state. Replaying its imperative from a
    # chained final frame invites the renderer to reconstruct the removed object.
    removal_clauses = [line for line in sentences if removal_instruction(line)]
    final_appearance = []
    if removal_clauses:
        for line in sentences:
            target = re.search(
                r"\b(?:reveal(?:s|ing)?|replac(?:e|es|ing) (?:it|them|[^.!?;]+?) with)\s+([^.!?;]+)",
                line,
                re.I,
            )
            if target and not _NEGATED_REMOVAL.search(line[: target.start()]):
                final_appearance.append(target[1].strip())
        persistent = [
            line
            for line in sentences
            if line not in removal_clauses
            and not re.search(r"\b(?:reveals?|revealing)\b", line, re.I)
        ]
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
