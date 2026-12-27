from pathlib import Path

from tests.conftest import make_video
from vs.find import BATCH, pod_first, scan
from vs.worker_api import WorkerUnavailable

BOX = [0.1, 0.1, 0.2, 0.2, 0.9]


class Video:
    def __init__(self, path, seconds):
        self.path, self.duration_s = path, seconds


class Pod:
    def __init__(self, broken=False):
        self.broken, self.sizes = broken, []

    def find(self, pictures, word):
        if self.broken:
            raise WorkerUnavailable("no tunnel")
        self.sizes.append(len(pictures))
        return [[BOX] for _ in pictures]


def scanned(tmp_path, finder):
    seen = []
    video = Video(make_video(tmp_path / "v.mp4", seconds=6), 6)
    scan(video, "box", finder, lambda frames, total: seen.append((len(frames), total)))
    return seen[-1]


def test_a_connected_pod_gets_the_pictures_in_batches_and_the_mac_model_is_not_loaded(tmp_path):
    pod = Pod()

    def load():
        raise AssertionError("the Mac model was loaded")

    done, total = scanned(tmp_path, pod_first(pod, load))
    assert done == total == sum(pod.sizes)
    assert max(pod.sizes) == BATCH


def test_without_a_pod_the_mac_looks_at_every_picture_itself(tmp_path):
    looked = []
    done, total = scanned(tmp_path, pod_first(Pod(broken=True), lambda: lambda path, word: looked.append(path) or []))
    assert done == total == len(looked)
