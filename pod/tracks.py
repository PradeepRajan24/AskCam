from dataclasses import dataclass, field
from typing import Callable, Iterable

import numpy as np

BLOCK = 32
RECHECK_S = 5.0
MAX_CROPS = 5


@dataclass(frozen=True)
class Detection:
    label: str
    box: tuple[int, int, int, int]
    score: float


@dataclass(eq=False)  # compared by identity: crops are arrays
class RawTrack:
    label: str
    start_s: float
    end_s: float
    crops: list[np.ndarray] = field(default_factory=list)
    boxes: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)


def _changed(before: np.ndarray, after: np.ndarray, threshold: float) -> bool:
    # per block, so one small moving person is not averaged away by a still scene
    diff = np.abs(after.astype(np.int16) - before).mean(axis=2)
    rows = np.add.reduceat(diff, range(0, diff.shape[0], BLOCK), axis=0)
    blocks = np.add.reduceat(rows, range(0, diff.shape[1], BLOCK), axis=1)
    return blocks.max() / BLOCK**2 >= threshold


def _iou(a, b) -> float:
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    both = width * height
    total = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both
    return both / total if total else 0.0


def build_tracks(
    frames: Iterable[tuple[float, np.ndarray]],
    detect: Callable[[np.ndarray], list[Detection]],
    still_threshold: float = 8.0,
) -> list[RawTrack]:
    # ponytail: greedy box overlap, keeps every detection; swap for a real tracker if ids switch too often
    done: list[RawTrack] = []
    live: list[list] = []  # [track, last box, crop stride, samples seen]
    reference, found, detected_at = None, [], 0.0
    for at, image in frames:
        # also re-run on a still scene, so one missed detection cannot hide someone for the whole still period
        if reference is None or at - detected_at >= RECHECK_S or _changed(reference, image, still_threshold):
            reference, detected_at = image, at
            found = [d for d in detect(image) if d.box[2] > d.box[0] and d.box[3] > d.box[1]]
        height, width = image.shape[:2]
        gone = [entry for entry in live if at - entry[0].end_s > 2.0]
        done += [entry[0] for entry in gone]
        live = [entry for entry in live if at - entry[0].end_s <= 2.0]
        free = list(live)
        for item in sorted(found, key=lambda d: -d.score):
            same = [e for e in free if e[0].label == item.label]
            entry = max(same, key=lambda e: _iou(e[1], item.box), default=None)
            if entry is None or _iou(entry[1], item.box) < 0.3:
                entry = [RawTrack(item.label, at, at), item.box, 1, 0]
                live.append(entry)
            else:
                free.remove(entry)
            track, _, stride, seen = entry
            x1, y1, x2, y2 = item.box
            track.end_s, entry[1], entry[3] = at, item.box, seen + 1
            track.boxes.setdefault(
                int(at), (x1 / width * 100, y1 / height * 100, (x2 - x1) / width * 100, (y2 - y1) / height * 100))
            if seen % stride == 0:
                pad_x, pad_y = (x2 - x1) // 10, (y2 - y1) // 10
                track.crops.append(
                    image[max(0, y1 - pad_y):y2 + pad_y, max(0, x1 - pad_x):x2 + pad_x].copy())
                if len(track.crops) >= MAX_CROPS * 2:
                    track.crops, entry[2] = track.crops[::2], stride * 2
    done += [entry[0] for entry in live]
    for track in done:
        if len(track.crops) > MAX_CROPS:
            track.crops = [track.crops[i] for i in np.linspace(0, len(track.crops) - 1, MAX_CROPS).round().astype(int)]
    return sorted(done, key=lambda t: t.start_s)


def to_verdict(reply: str) -> str:
    word = reply.strip().lower().rstrip(".!")
    return word if word in ("yes", "no") else "cant_tell"
