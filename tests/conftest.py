import subprocess
from pathlib import Path

import pytest

from vs.store import Store
from vs.worker_api import WorkerTrack, WorkerUnavailable


def make_video(path: Path, seconds: int = 2, pattern: str = "testsrc", keyframe_every: int = 250) -> Path:
    source = f"{pattern}=duration={seconds}:size=320x240:rate=10"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source, "-pix_fmt", "yuv420p", "-g", str(keyframe_every), str(path)],
        check=True,
    )
    return path


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "data")


@pytest.fixture
def video_file(tmp_path):
    return make_video(tmp_path / "cam.mp4")


class FakeWorker:
    def __init__(self, tracks=(), plan=None, verdicts=None, vector=(1.0, 0.0), down=False):
        self.tracks, self.plan, self.verdicts = list(tracks), plan, verdicts or {}
        self.vector, self.down, self.checked, self.batches = list(vector), down, [], []

    def _ping(self):
        if self.down:
            raise WorkerUnavailable("pod is not reachable")

    def index(self, video, zoom=None):
        self.zoom = zoom
        self._ping()
        return self.tracks

    def embed_text(self, text):
        self._ping()
        return self.vector

    def parse(self, question, today, cameras):
        self._ping()
        return self.plan

    def check(self, crop_sets, condition):
        self._ping()
        self.batches.append(len(crop_sets))
        self.checked.extend(crops[0] for crops in crop_sets)
        return [self.verdicts.get(crops[0], "no") for crops in crop_sets]


def worker_track(name, label="person", start=0.0, end=1.0, vec=(1.0, 0.0)):
    return WorkerTrack(label, start, end, [name.encode()], list(vec))
