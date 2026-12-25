"""Join broken pieces of one person's track, after detection. Works on stored tracks, no GPU."""
from dataclasses import replace

import numpy as np

from pod.tracks import _iou
from vs.store import Track

MAX_GAP_S, SAME_LOOK, SAME_PLACE, DUPLICATE = 5.0, 0.8, 0.3, 0.6


def overlap(a, b) -> float:
    return _iou((a[0], a[1], a[0] + a[2], a[1] + a[3]), (b[0], b[1], b[0] + b[2], b[1] + b[3]))


def _same(a: Track, b: Track) -> bool:
    if a.label != b.label or not a.boxes or not b.boxes:
        return False
    shared = a.boxes.keys() & b.boxes.keys()
    if shared:  # at the same time: only a duplicate box if they sit on top of each other
        return np.mean([overlap(a.boxes[s], b.boxes[s]) for s in shared]) >= DUPLICATE
    look = float(a.image_vec @ b.image_vec / ((np.linalg.norm(a.image_vec) * np.linalg.norm(b.image_vec)) or 1.0))
    return (0 <= b.start_s - a.end_s <= MAX_GAP_S and look >= SAME_LOOK
            and overlap(a.boxes[max(a.boxes)], b.boxes[min(b.boxes)]) >= SAME_PLACE)


def _merge(a: Track, b: Track) -> Track:
    crops = a.crops + b.crops
    if len(crops) > 5:
        crops = [crops[i] for i in np.linspace(0, len(crops) - 1, 5).round().astype(int)]
    weights = len(a.boxes), len(b.boxes)
    return replace(
        a, start_s=min(a.start_s, b.start_s), end_s=max(a.end_s, b.end_s), crops=crops,
        image_vec=(a.image_vec * weights[0] + b.image_vec * weights[1]) / sum(weights),
        boxes={**b.boxes, **a.boxes},
    )


def join_tracks(tracks: list[Track]) -> list[Track]:
    joined: list[Track] = []
    for track in sorted(tracks, key=lambda t: (t.start_s, -len(t.boxes))):
        match = next((i for i, earlier in enumerate(joined) if _same(earlier, track)), None)
        if match is None:
            joined.append(track)
        else:
            joined[match] = _merge(joined[match], track)
    return joined
