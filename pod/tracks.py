from dataclasses import dataclass, field, replace
from itertools import count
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


VEHICLE_SCORE = 0.35  # people go to the tracker fainter than this; it has its own thresholds


def greedy() -> Callable:
    """Link boxes by overlap from one sample to the next. Used for vehicles."""
    live: dict[int, tuple[str, tuple, float]] = {}  # key -> label, last box, last seen
    keys = count()

    def assign(at: float, found: list[Detection], image: np.ndarray) -> list[tuple]:
        for key in [k for k, (_, _, seen) in live.items() if at - seen > 2.0]:
            del live[key]
        free = dict(live)
        pairs = []
        for item in sorted(found, key=lambda d: -d.score):
            same = [k for k, (label, _, _) in free.items() if label == item.label]
            key = max(same, key=lambda k: _iou(free[k][1], item.box), default=None)
            if key is None or _iou(free[key][1], item.box) < 0.3:
                key = next(keys)
            free.pop(key, None)
            live[key] = (item.label, item.box, at)
            pairs.append((key, item))
        return pairs

    return assign


def with_tracker(tracker) -> Callable:
    """People are followed by `tracker` (boxmot's interface), everything else by overlap."""
    others = greedy()

    def assign(at: float, found: list[Detection], image: np.ndarray) -> list[tuple]:
        people = [d for d in found if d.label == "person"]
        rows = np.array([[*d.box, d.score, 0] for d in people], dtype=np.float32).reshape(-1, 6)
        # called on empty samples too, so the tracker's sense of time stays right
        tracked = np.asarray(tracker.update(rows, np.ascontiguousarray(image[..., ::-1])))
        pairs = [(("person", int(row[4])), people[int(row[7])]) for row in tracked if row[7] >= 0]
        return pairs + others(at, [d for d in found if d.label != "person" and d.score >= VEHICLE_SCORE], image)

    return assign


def build_tracks(
    frames: Iterable[tuple[float, np.ndarray]],
    detect: Callable[[np.ndarray], list[Detection]],
    still_threshold: float = 8.0,
    assign: Callable | None = None,
) -> list[RawTrack]:
    assign = assign or greedy()
    tracks: dict = {}  # key -> [track, crop stride, samples seen]
    reference, found, detected_at = None, [], 0.0
    for at, image in frames:
        # also re-run on a still scene, so one missed detection cannot hide someone for the whole still period
        if reference is None or at - detected_at >= RECHECK_S or _changed(reference, image, still_threshold):
            reference, detected_at = image, at
            found = [d for d in detect(image) if d.box[2] > d.box[0] and d.box[3] > d.box[1]]
        height, width = image.shape[:2]
        for key, item in assign(at, found, image):
            entry = tracks.setdefault(key, [RawTrack(item.label, at, at), 1, 0])
            track, stride, seen = entry
            x1, y1, x2, y2 = item.box
            track.end_s, entry[2] = at, seen + 1
            track.boxes.setdefault(
                int(at), (x1 / width * 100, y1 / height * 100, (x2 - x1) / width * 100, (y2 - y1) / height * 100))
            if seen % stride == 0:
                pad_x, pad_y = (x2 - x1) // 10, (y2 - y1) // 10
                track.crops.append(
                    image[max(0, y1 - pad_y):y2 + pad_y, max(0, x1 - pad_x):x2 + pad_x].copy())
                if len(track.crops) >= MAX_CROPS * 2:
                    track.crops, entry[1] = track.crops[::2], stride * 2
    done = [entry[0] for entry in tracks.values()]
    for track in done:
        if len(track.crops) > MAX_CROPS:
            track.crops = [track.crops[i] for i in np.linspace(0, len(track.crops) - 1, MAX_CROPS).round().astype(int)]
    return sorted(done, key=lambda t: t.start_s)


def to_verdict(reply: str) -> str:
    word = reply.strip().lower().rstrip(".!")
    return word if word in ("yes", "no") else "cant_tell"


TILE = 0.575  # 2x2 tiles with about 15% overlap, so far-away people are seen larger


def _duplicate(a, b) -> bool:
    if a.label != b.label:
        return False
    iou = _iou(a.box, b.box)
    areas = [(d.box[2] - d.box[0]) * (d.box[3] - d.box[1]) for d in (a, b)]
    both = iou * sum(areas) / (1 + iou)
    # a much smaller box inside a big one may be another person behind, so sizes must be alike
    return iou > 0.5 or (both > 0.8 * min(areas) and min(areas) > 0.5 * max(areas))


BACK_TILE = 0.25  # of the frame: far people end up about 2.3 times bigger than in the four tiles


def _spread(start: int, end: int, size: int) -> list[int]:
    """Tile positions covering start..end with at least 15% overlap."""
    number = 1 + max(0, -(-(end - start - size) // int(size * 0.85)))
    return [start + round(i * (end - start - size) / max(number - 1, 1)) for i in range(number)]


def zoomed(detect: Callable[[np.ndarray], list[Detection]], back=None) -> Callable[[np.ndarray], list[Detection]]:
    """Run the detector on the whole frame, on four tiles, and on small tiles over the far area `back`
    (left, top, right, bottom as fractions of the frame), and merge what they find."""
    def run(image: np.ndarray) -> list[Detection]:
        height, width = image.shape[:2]
        tile_w, tile_h = int(width * TILE), int(height * TILE)
        tiles = [(left, top, tile_w, tile_h) for left in (0, width - tile_w) for top in (0, height - tile_h)]
        if back:
            small_w, small_h = int(width * BACK_TILE), int(height * BACK_TILE)
            tiles += [(left, top, small_w, small_h)
                      for left in _spread(int(back[0] * width), int(back[2] * width), small_w)
                      for top in _spread(int(back[1] * height), int(back[3] * height), small_h)]
        found = list(detect(image))
        extra = []
        for left, top, w, h in tiles:
            for item in detect(image[top:top + h, left:left + w].copy()):
                x1, y1, x2, y2 = item.box
                cut = (x1 < 6 and left) or (y1 < 6 and top) or (
                    x2 > w - 6 and left + w < width) or (y2 > h - 6 and top + h < height)
                if not cut:  # half a person: the full frame or the next tile has the whole one
                    extra.append(Detection(item.label, (x1 + left, y1 + top, x2 + left, y2 + top), item.score))
        for item in sorted(extra, key=lambda d: -d.score):
            same = next((i for i, other in enumerate(found) if _duplicate(item, other)), None)
            if same is None:
                found.append(item)
            elif item.score > found[same].score:
                found[same] = replace(found[same], score=item.score)
        return found

    return run
