"""Find anything named in words, on the Mac. Slow (about a second a picture) but needs no pod."""
import math
import subprocess
import tempfile
from pathlib import Path

from vs.join import overlap

REPO = "IDEA-Research/grounding-dino-base"
FPS = 2


def load_finder():
    import torch
    from PIL import Image
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(REPO)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(REPO, use_safetensors=True).to(device).eval()

    def find(path: Path, word: str) -> list:
        image = Image.open(path).convert("RGB")
        inputs = processor(images=image, text=f"{word}.", return_tensors="pt").to(device)
        with torch.no_grad():
            output = model(**inputs)
        found = processor.post_process_grounded_object_detection(
            output, inputs.input_ids, threshold=0.3, text_threshold=0.25, target_sizes=[image.size[::-1]])[0]
        width, height = image.size
        boxes = sorted(
            ([x / width, y / height, (r - x) / width, (b - y) / height, score]
             for (x, y, r, b), score in zip(found["boxes"].tolist(), found["scores"].tolist())),
            key=lambda box: -box[4])
        kept: list = []
        for box in boxes:  # the same thing often gets two boxes
            if all(overlap(box, other) < 0.5 for other in kept):
                kept.append([round(v, 4) for v in box])
        return kept

    return find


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


def scan(video, word: str, finder, progress) -> None:
    """Look for word in FPS pictures a second; progress(frames so far, total) as it goes."""
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video.path), "-vf", f"fps={FPS}", "-q:v", "3",
                        f"{folder}/%06d.jpg"], check=True)
        pictures = sorted(Path(folder).glob("*.jpg"))
        total = len(pictures) or math.ceil(video.duration_s * FPS)
        frames: list = []
        progress(frames, total)
        for number, picture in enumerate(pictures, 1):
            frames.append(finder(picture, word))
            if number % 20 == 0 or number == len(pictures):
                progress(frames, total)
