"""Compare my tracker with published ones on the same saved detections.

    uv run python -m eval.compare_trackers VIDEO DETS.json PUBLISHED.json OUT_DIR
"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from pod.tracks import _iou
from vs.join import join_tracks
from vs.reid import load_embedder
from vs.store import Track


def mine(frames):
    """The matching loop of pod/tracks.build_tracks, keeping each frame's box."""
    tracks, live = {}, {}  # id -> [(at, box)], id -> (last box, last seen)
    for frame in frames:
        at = frame["at"]
        live = {i: v for i, v in live.items() if at - v[1] <= 2.0}
        free = dict(live)
        for box in sorted((b for b in frame["boxes"] if b[4] >= 0.35), key=lambda b: -b[4]):
            best = max(free, key=lambda i: _iou(free[i][0], box[:4]), default=None)
            if best is None or _iou(free[best][0], box[:4]) < 0.3:
                best = str(len(tracks))
            free.pop(best, None)
            live[best] = (box[:4], at)
            tracks.setdefault(best, []).append([at, *box[:4]])
    return tracks


def as_tracks(found, images, embed, folder):
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for number, seen in found.items():
        picks = [seen[i] for i in np.linspace(0, len(seen) - 1, min(5, len(seen))).round().astype(int)]
        paths = []
        for i, (at, x1, y1, x2, y2) in enumerate(picks):
            path = folder / f"{number}-{i}.jpg"
            image = images[at]
            cv2.imwrite(str(path), image[max(0, int(y1)):int(y2) + 1, max(0, int(x1)):int(x2) + 1])
            paths.append(path)
        height, width = next(iter(images.values())).shape[:2]
        boxes = {}
        for at, x1, y1, x2, y2 in seen:
            boxes.setdefault(int(at), (x1 / width * 100, y1 / height * 100, (x2 - x1) / width * 100, (y2 - y1) / height * 100))
        vectors = embed(paths)
        vector = np.mean(vectors, axis=0)
        out.append(Track(number, "v", "person", seen[0][0], seen[-1][0], paths, vector, boxes, vector))
    return out


def measure(found):
    sizes = sorted((len(v) for v in found.values()), reverse=True)
    covered = np.cumsum(sizes)
    return len(sizes), sum((v[-1][0] - v[0][0]) >= 60 for v in found.values()), int(np.searchsorted(covered, 0.9 * covered[-1]) + 1), int(covered[-1])


def sheet(found, images, path, rows=14):
    """The longest tracks, six moments each, so a change of person in one row is visible."""
    longest = sorted(found.items(), key=lambda kv: -len(kv[1]))[:rows]
    out = Image.new("RGB", (6 * 150, rows * 170), "black")
    for row, (number, seen) in enumerate(longest):
        for col, i in enumerate(np.linspace(0, len(seen) - 1, 6).round().astype(int)):
            at, x1, y1, x2, y2 = seen[i]
            crop = Image.fromarray(images[at][max(0, int(y1)):int(y2) + 1, max(0, int(x1)):int(x2) + 1][:, :, ::-1])
            scale = min(150 / crop.width, 170 / crop.height)
            out.paste(crop.resize((int(crop.width * scale), int(crop.height * scale))), (col * 150, row * 170))
        ImageDraw.Draw(out).text((3, row * 170 + 2), f"{row + 1}", fill="yellow")
    out.save(path)


def main(video_path, dets_path, published_path, out_dir):
    frames, out_dir = json.load(open(dets_path)), Path(out_dir)
    video, images, wanted = cv2.VideoCapture(video_path), {}, 0.0
    while len(images) < len(frames) and video.grab():
        at = video.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if at >= wanted:
            wanted += 0.25
            images[frames[len(images)]["at"]] = video.retrieve()[1]
    embed = load_embedder(Path("data/models/osnet_ain_msmt17.pth"))
    print("people detected per frame:", np.median([sum(b[4] >= 0.35 for b in f["boxes"]) for f in frames]))
    methods = {"mine": mine(frames), **json.load(open(published_path))}
    print(f"{'method':24} entries  over 1 min  cover 90%  boxes kept  after joining")
    for n, (name, found) in enumerate(methods.items()):
        entries, long, cover, kept = measure(found)
        joined = join_tracks(as_tracks(found, images, embed, out_dir / f"crops{n}"))
        print(f"{name:24} {entries:7} {long:11} {cover:10} {kept:11} {len(joined):14}")
        sheet(found, images, out_dir / f"sheet{n}.png")


if __name__ == "__main__":
    main(*sys.argv[1:])
