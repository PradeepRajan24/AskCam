"""python -m vs.seats VIDEO_ID SECONDS  -> which seats stayed empty for at least that long."""
import json
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

from vs.join import overlap
from vs.store import Store, Track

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


def main():
    video_id, limit = sys.argv[1], float(sys.argv[2])
    store = Store(Path("data"))
    video = store.video(video_id)
    tracks = store.tracks([video_id])
    # seats are saved per camera so they can be corrected by hand and reused
    path = store.data_dir / f"seats-{video.camera}.json"
    if not path.exists():
        path.write_text(json.dumps(propose_seats(tracks, video.duration_s), indent=1))
    seats = json.loads(path.read_text())
    print(f"{len(seats)} seats from {path}")
    for name, box in seats.items():
        start, end = longest_empty(tuple(box), tracks, video.duration_s)
        if end - start >= limit:
            at = video.started_at + timedelta(seconds=start)
            print(f"{name}: empty for {end - start}s from {at:%H:%M:%S}")


if __name__ == "__main__":
    main()
