import json

from scripts.wan_precision_graph import BASELINE, Q5_FILES, graph_template


def test_precision_comparison_only_substitutes_the_two_experts():
    baseline = json.loads(BASELINE.read_bytes())
    assert graph_template("A") == baseline
    for node, filename in zip(("1", "2"), Q5_FILES, strict=True):
        baseline[node]["inputs"]["unet_name"] = filename
    assert graph_template("C") == baseline


def test_standard_sampling_bypasses_both_lightning_adapters():
    graph = graph_template("B")
    assert not any(node["class_type"] == "LoraLoaderModelOnly" for node in graph.values())
    for shift, expert in (("5", "1"), ("6", "2")):
        assert graph[shift]["inputs"] == {"model": [expert, 0], "shift": 8.0}
    for node, shift, start, stop in (("13", "5", 0, 10), ("14", "6", 10, 10000)):
        inputs = graph[node]["inputs"]
        assert inputs["model"] == [shift, 0]
        assert (inputs["steps"], inputs["cfg"]) == (20, 3.5)
        assert (inputs["sampler_name"], inputs["scheduler"]) == ("euler", "simple")
        assert (inputs["start_at_step"], inputs["end_at_step"]) == (start, stop)
    assert graph["14"]["inputs"]["latent_image"] == ["13", 0]
    assert graph["14"]["inputs"]["add_noise"] == "disable"
