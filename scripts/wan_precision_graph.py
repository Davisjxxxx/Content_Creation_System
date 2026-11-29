"""Construct isolated Wan A14B comparison graphs without submitting a job."""

import argparse
import json
from pathlib import Path

BASELINE = Path(__file__).resolve().parents[1] / "workflows/wan22_i2v_14b_gguf_api.json"
Q5_FILES = (
    "Wan2.2-I2V-A14B-HighNoise-Q5_K_M.gguf",
    "Wan2.2-I2V-A14B-LowNoise-Q5_K_M.gguf",
)


def graph_template(configuration: str) -> dict:
    graph = json.loads(BASELINE.read_bytes())
    if configuration == "A":
        return graph
    if configuration == "C":
        for node, filename in zip(("1", "2"), Q5_FILES, strict=True):
            graph[node]["inputs"]["unet_name"] = filename
        return graph
    if configuration != "B":
        raise ValueError("Choose configuration A, B or C.")

    # The ComfyUI_examples Wan 2.2 14B image-to-video graph uses the two base
    # experts directly. Its 10000 endpoint means all remaining scheduled steps.
    del graph["3"], graph["4"]
    for shift_node, expert in (("5", "1"), ("6", "2")):
        graph[shift_node]["inputs"].update(model=[expert, 0], shift=8.0)
    for node, start, end in (("13", 0, 10), ("14", 10, 10000)):
        graph[node]["inputs"].update(steps=20, cfg=3.5, start_at_step=start, end_at_step=end)
        graph[node].pop("_meta", None)
    graph["9"].pop("_meta", None)
    return graph


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("configuration", choices="ABC")
    print(json.dumps(graph_template(parser.parse_args().configuration), indent=2))
