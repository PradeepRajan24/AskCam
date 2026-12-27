"""Find anything named in words, on the Mac. Slow (about a second a picture) but needs no pod."""
import logging
import math
import subprocess
import tempfile
from pathlib import Path

from pod.find import load_detector
from vs.worker_api import WorkerError, WorkerUnavailable

FPS = 2
BATCH = 8


def load_finder():
    from PIL import Image

    detect = load_detector()
    return lambda path, word: detect([Image.open(path).convert("RGB")], word)[0]


def pod_first(worker, load=load_finder):
    """A finder that uses the pod while it answers, and the Mac's own model when it does not."""
    local: list = []

    def here(path: Path, word: str) -> list:
        if not local:
            local.append(load())
        return local[0](path, word)

    def many(paths: list, word: str) -> list:
        try:
            return worker.find([path.read_bytes() for path in paths], word)
        except (WorkerUnavailable, WorkerError) as error:
            logging.warning("Looking on this Mac, the pod did not answer: %s", error)
            return [here(path, word) for path in paths]

    here.many = many
    return here


def frame(video: Path, at: float, out: Path, box=None, mark=None) -> Path:
    """One picture from the video, cut to box or with mark outlined (both fractions) if given."""
    out.parent.mkdir(parents=True, exist_ok=True)
    cut = []
    if box:
        x, y, w, h = box[:4]
        cut = ["-vf", f"crop=iw*{min(w, 1):.4f}:ih*{min(h, 1):.4f}:iw*{max(x, 0):.4f}:ih*{max(y, 0):.4f}"]
    if mark:
        x, y, w, h = mark[:4]
        cut = ["-vf", f"drawbox=x=iw*{max(x, 0):.4f}:y=ih*{max(y, 0):.4f}:w=iw*{min(w, 1):.4f}:h=ih*{min(h, 1):.4f}"
                      ":color=yellow:t=3"]
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", str(video), *cut,
                    "-frames:v", "1", str(out)], check=True)
    return out


def scan(video, word: str, finder, progress, done=()) -> None:
    """Look for word in FPS pictures a second; progress(frames so far, total) as it goes.

    done holds the pictures already looked at, so a scan cut off part way carries on."""
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video.path), "-vf", f"fps={FPS}", "-q:v", "3",
                        f"{folder}/%06d.jpg"], check=True)
        pictures = sorted(Path(folder).glob("*.jpg"))
        total = len(pictures) or math.ceil(video.duration_s * FPS)
        frames = list(done)
        progress(frames, total)
        many = getattr(finder, "many", lambda batch, word: [finder(picture, word) for picture in batch])
        for start in range(len(frames), len(pictures), BATCH):
            frames.extend(many(pictures[start:start + BATCH], word))
            progress(frames, total)
