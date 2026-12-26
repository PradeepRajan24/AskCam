"""python -m vs.seats VIDEO_ID SECONDS  -> which seats stayed empty for at least that long."""
import json
import re
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import numpy as np

from vs.join import overlap
from vs.store import Store, Track, Video

SEATED_SHARE, IN_SEAT = 0.6, 0.3


def propose_seats(tracks: list[Track], duration_s: float) -> dict[str, tuple]:
    seats: list[tuple] = []
    for track in tracks:
        if track.label == "person" and len(track.boxes) >= SEATED_SHARE * duration_s:
            box = tuple(float(v) for v in np.median(list(track.boxes.values()), axis=0))
            if all(overlap(box, other) < IN_SEAT for other in seats):
                seats.append(box)
    return {f"seat-{n}": box for n, box in enumerate(seats, 1)}


def longest_empty(seat: tuple, tracks: list[Track], duration_s: float) -> tuple[int, int]:
    """(from, to) seconds of the longest stretch with nobody in the seat."""
    taken = {s for t in tracks if t.label == "person" for s, box in t.boxes.items() if overlap(seat, box) >= IN_SEAT}
    best, start = (0, 0), None
    for second in range(int(duration_s) + 1):
        if second in taken or second >= duration_s:
            if start is not None and second - start > best[1] - best[0]:
                best = (start, second)
            start = None
        elif start is None:
            start = second
    return best


@dataclass(frozen=True)
class Empty:
    video: Video
    seat: str
    box: tuple
    start: int
    end: int


def seats_for(store: Store, camera: str) -> dict[str, tuple]:
    """Saved per camera so they can be corrected by hand; first proposed from its longest footage."""
    path = store.data_dir / f"seats-{re.sub(r'[^\w-]', '_', camera)}.json"
    if path.exists():
        return {name: tuple(box) for name, box in json.loads(path.read_text()).items()}
    videos = store.videos(camera, indexed=True)
    if not videos:
        return {}
    longest = max(videos, key=lambda v: v.duration_s)
    seats = propose_seats(store.tracks([longest.id]), longest.duration_s)
    if seats:
        path.write_text(json.dumps(seats, indent=1))
    return seats


def longest_gaps(store: Store, video: Video) -> list[Empty]:
    """Longest empty stretch of each seat, longest first; one person's two seat boxes count once."""
    tracks = store.tracks([video.id])
    gaps = sorted(
        (Empty(video, name, box, *longest_empty(box, tracks, video.duration_s))
         for name, box in seats_for(store, video.camera).items()),
        key=lambda g: g.start - g.end)
    kept: list[Empty] = []
    for gap in gaps:
        twin = any(overlap(gap.box, other.box) > 0 and
                   min(gap.end, other.end) - max(gap.start, other.start)
                   >= 0.8 * (max(gap.end, other.end) - min(gap.start, other.start))
                   for other in kept)
        if gap.end > gap.start and not twin:
            kept.append(gap)
    return kept


def main():
    video_id, limit = sys.argv[1], float(sys.argv[2])
    store = Store(Path("data"))
    video = store.video(video_id)
    tracks = store.tracks([video_id])
    seats = seats_for(store, video.camera)
    print(f"{len(seats)} seats")
    for name, box in seats.items():
        start, end = longest_empty(tuple(box), tracks, video.duration_s)
        if end - start >= limit:
            at = video.started_at + timedelta(seconds=start)
            print(f"{name}: empty for {end - start}s from {at:%H:%M:%S}")


if __name__ == "__main__":
    main()
