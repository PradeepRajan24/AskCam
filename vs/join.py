"""Join broken pieces of one person's track, after detection. Works on stored tracks, no GPU."""
from dataclasses import replace

import numpy as np

from pod.tracks import _iou
from vs.store import Track

CERTAIN, CERTAIN_GAP_S = 0.97, 60.0
MAX_GAP_S, SAME_LOOK, SAME_PLACE, DUPLICATE = 5.0, 0.8, 0.3, 0.6
SAME_PERSON = 0.885  # CLIP-ReID score; lets through about 1 different pair in 6 on office crops
# grouping has no time or place to go on, so it asks more; small far-off figures still get mixed
GROUP_PERSON = 0.93


def overlap(a, b) -> float:
    return _iou((a[0], a[1], a[0] + a[2], a[1] + a[3]), (b[0], b[1], b[0] + b[2], b[1] + b[3]))


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1.0))


def together(a: Track, b: Track) -> bool:
    """On screen at the same time in different places, so they cannot be one person."""
    shared = a.boxes.keys() & b.boxes.keys()
    return (a.video_id == b.video_id and len(shared) > 2
            and float(np.mean([overlap(a.boxes[s], b.boxes[s]) for s in shared])) < DUPLICATE)


def _same(a: Track, b: Track) -> bool:
    if a.label != b.label or not a.boxes or not b.boxes:
        return False
    shared = a.boxes.keys() & b.boxes.keys()
    scored = a.person_vec is not None and b.person_vec is not None
    if scored and cosine(a.person_vec, b.person_vec) >= CERTAIN and b.start_s - a.end_s <= CERTAIN_GAP_S:
        near = shared or (max(a.boxes), min(b.boxes))
        first = [a.boxes[s] for s in shared] or [a.boxes[near[0]]]
        second = [b.boxes[s] for s in shared] or [b.boxes[near[1]]]
        if np.mean([overlap(x, y) for x, y in zip(first, second)]) >= SAME_PLACE:
            return True
    if shared:  # at the same time: only a duplicate box if they sit on top of each other
        return np.mean([overlap(a.boxes[s], b.boxes[s]) for s in shared]) >= DUPLICATE
    if a.person_vec is not None and b.person_vec is not None:
        alike = cosine(a.person_vec, b.person_vec) >= SAME_PERSON
    else:
        alike = cosine(a.image_vec, b.image_vec) >= SAME_LOOK
    return (0 <= b.start_s - a.end_s <= MAX_GAP_S and alike
            and overlap(a.boxes[max(a.boxes)], b.boxes[min(b.boxes)]) >= SAME_PLACE)


def _merge(a: Track, b: Track) -> Track:
    crops = a.crops + b.crops
    if len(crops) > 5:
        crops = [crops[i] for i in np.linspace(0, len(crops) - 1, 5).round().astype(int)]
    weights = len(a.boxes), len(b.boxes)
    person = a.person_vec if a.person_vec is not None else b.person_vec
    if a.person_vec is not None and b.person_vec is not None:
        person = (a.person_vec * weights[0] + b.person_vec * weights[1]) / sum(weights)
    return replace(
        a, person_vec=person, start_s=min(a.start_s, b.start_s), end_s=max(a.end_s, b.end_s), crops=crops,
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


def same_people(tracks: list[Track]) -> list[list[Track]]:
    """Group entries that look like one person. Rough: it can both split and mix people."""
    groups: list[list[Track]] = []
    for track in sorted(tracks, key=lambda t: -len(t.boxes)):
        best, score = None, GROUP_PERSON
        for i, group in enumerate(groups):
            together = any(o.video_id == track.video_id and len(o.boxes.keys() & track.boxes.keys()) > 2 for o in group)
            if together or track.person_vec is None:
                continue
            alike = max((cosine(track.person_vec, o.person_vec) for o in group if o.person_vec is not None), default=0.0)
            if alike >= score:
                best, score = i, alike
        if best is None:
            groups.append([track])
        else:
            groups[best] = [*groups[best], track]
    return groups


def _inside(a, b) -> float:
    """Share of box a that lies within box b."""
    width = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    height = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    return width * height / (a[2] * a[3])


def doubtful(tracks: list[Track]) -> set[str]:
    """Blips, and part-boxes inside a much longer one. Never dropped: it may be a real person behind another."""
    found = set()
    for track in tracks:
        if not track.boxes:
            continue
        if track.end_s - track.start_s < 1:
            found.add(track.id)
            continue
        for host in tracks:
            shared = track.boxes.keys() & host.boxes.keys()
            if (host.video_id == track.video_id and len(host.boxes) >= 2 * len(track.boxes) and shared
                    and np.mean([_inside(track.boxes[s], host.boxes[s]) for s in shared]) >= 0.9):
                found.add(track.id)
                break
    return found
