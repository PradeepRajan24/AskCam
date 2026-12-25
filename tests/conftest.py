import subprocess
from pathlib import Path

import pytest

from vs.store import Store


def make_video(path: Path, seconds: int = 2, pattern: str = "testsrc") -> Path:
    source = f"{pattern}=duration={seconds}:size=320x240:rate=10"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


@pytest.fixture
def video_file(tmp_path):
    return make_video(tmp_path / "cam.mp4")
