import os
from pathlib import Path

import pytest


@pytest.fixture
def measured_local_gpu(monkeypatch):
    """Supply measured headroom to renderer doubles in tests that require successful admission."""
    commands = Path(__file__).parent / "fixtures" / "rc5" / "telemetry-bin"
    monkeypatch.setenv("PATH", str(commands) + os.pathsep + os.environ["PATH"])


def register_owned_fixture(registry, path, **options):
    """Publish fixture bytes through the same descriptor-backed acquisition as real media."""
    import os

    from avatar_v2.ownership import register_managed_asset
    from avatar_v2.safe_output import publish_managed_output

    data = path.read_bytes()
    path.unlink()
    records = []
    try:
        publish_managed_output(path, lambda fd: os.write(fd, data),
                               lambda asset: records.append(register_managed_asset(registry, asset, **options)))
    finally:
        if not path.exists():
            path.write_bytes(data)
    return records[0]
