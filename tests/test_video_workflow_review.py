from pathlib import Path

import pytest


STILL = (
    "A slow camera push toward three red mugs on a wooden table. A brass lamp stands to their right. "
    "Keep everything stationary. No people, hands, pouring or new objects."
)


def test_editor_does_not_assign_presenter_template():
    html = (Path(__file__).parents[1] / "avatar_v2/ui/index.html").read_text()
    assert "st.sceneShots=[...SCENE_TEMPLATE]" not in html
    assert html.count("Fill in a full video") >= 2


def test_plan_preserves_first_and_manual_shots():
    from avatar_v2.scene_planner import plan_shots

    plan = plan_shots([STILL], choose=lambda *_: {"steps": ["add presenter"]})
    assert plan["shots"][0] == STILL
    assert 1 < len(set(plan["shots"])) <= 12
    for step in plan["steps"][1:]:
        assert "three red mugs" in step["text"].lower()
        assert "No people, hands, pouring or new objects." in step["text"]
        assert "presenter" not in step["text"]
    manual = [STILL, "Hold this exact framing."]
    assert plan_shots(manual)["shots"] == manual
    with pytest.raises(ValueError):
        plan_shots(["  "])


def test_negative_graph_terms():
    from avatar_v2.scene_planner import exclusions

    assert exclusions(STILL) == ["people", "hands", "pouring", "new objects"]


@pytest.mark.parametrize(
    "response", [None, {}, {"steps": "closer"}, {"steps": ["finish", "closer"]}]
)
def test_bad_planner_responses_use_owner_constraints(response):
    from avatar_v2.scene_planner import plan_shots

    plan = plan_shots([STILL], choose=lambda *_: response)
    assert plan["source"] == "deterministic"
    assert plan["explicit_prohibitions"] == [
        "people",
        "hands",
        "pouring",
        "new objects",
    ]
    assert [s["shot_index"] for s in plan["steps"]] == [1, 2, 3]


def test_valid_local_selection_and_unavailable_model():
    from avatar_v2.scene_planner import plan_shots

    def unavailable(*_):
        raise OSError("no model service")

    locks = {"coat": "blue"}
    for chooser, expected in [
        (lambda *_: {"steps": ["closer"]}, "local_model"),
        (unavailable, "deterministic"),
    ]:
        plan = plan_shots([STILL], locked_attributes=locks, choose=chooser)
        assert plan["source"] == expected and plan["permanent_attributes"] == locks
    static = plan_shots(["A blue vase. Fixed camera. No motion."])
    assert len(static["shots"]) == 2 and "closer" not in static["shots"][1]


def test_real_model_template_refuses_unsupported_endpoint():
    from avatar_v2.workflows_builder import with_wan_end_frame

    with pytest.raises(ValueError, match="ending picture"):
        with_wan_end_frame(
            {"1": {"class_type": "EmptyLatentImage", "inputs": {}}}, "end.png"
        )


def test_completed_removal_continues_from_revealed_surface():
    from avatar_v2.scene_planner import plan_shots

    instruction = (
        "Remove the paper sleeve from a glass jar. Reveal clear glass. "
        "Keep the jar stationary. No labels, tape, bands or new objects."
    )
    plan = plan_shots([instruction])
    assert plan["shots"][0] == instruction
    assert len(plan["shots"]) == 2
    continuation = plan["shots"][1]
    assert "Remove the paper sleeve" not in continuation
    assert "clear glass" in continuation
    assert "No labels, tape, bands or new objects." in continuation
    assert plan["steps"][1]["starting_frame_relationship"] == "preceding final frame"


def test_explicit_replacement_is_preserved_and_a_prohibition_is_not_performed():
    from avatar_v2.scene_planner import plan_shots

    replacement = plan_shots(["Remove the red label and replace it with blue tape."])
    assert "blue tape" in replacement["shots"][-1]
    assert "Remove the red label" not in replacement["shots"][-1]
    forbidden = plan_shots(["Hold on a labelled jar. Do not remove its label."])
    assert "Do not remove its label" in forbidden["shots"][-1]
