"""For each indexed person entry, what does the detector see where its box is? Saved so rules can be tried offline.

    uv run --with rfdetr==1.14.0 python -m eval.detect_entries VIDEO_STEM ZOOM.json OUT.json
"""
import json
import sys
from pathlib import Path

import cv2

from pod.tracks import Detection, _iou, zoomed
from vs.store import Store

NAMES = {1: "person", 27: "backpack", 31: "handbag", 33: "suitcase", 62: "chair", 72: "tv"}  # COCO ids


def main(stem, zoom, out):
    from rfdetr import RFDETRLarge

    model = RFDETRLarge()

    def detect(image):
        found = model.predict(image, threshold=0.1)
        return [Detection(NAMES[int(c)], tuple(int(v) for v in box), float(score))
                for box, score, c in zip(found.xyxy, found.confidence, found.class_id) if int(c) in NAMES]

    store = Store(Path("data"))
    video = next(v for v in store.videos() if stem in v.path.name)
    wanted = {}
    for track in store.tracks([video.id]):
        if track.label == "person" and track.boxes:
            second = sorted(track.boxes)[len(track.boxes) // 2]
            wanted.setdefault(second, []).append(track)

    run, seen = zoomed(detect, json.loads(Path(zoom).read_text())), {}
    capture = cv2.VideoCapture(str(video.path))
    for number, (second, tracks) in enumerate(sorted(wanted.items()), 1):
        capture.set(cv2.CAP_PROP_POS_MSEC, (second + 0.5) * 1000)
        ok, frame = capture.read()
        if not ok:
            continue
        found = run(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        for track in tracks:
            high, wide = frame.shape[:2]  # stored boxes are x, y, w, h in percent of the frame
            x, y, w, h = (v * size / 100 for v, size in zip(track.boxes[second], (wide, high) * 2))
            best = {}
            for d in found:
                if _iou((x, y, x + w, y + h), d.box) >= 0.5:
                    best[d.label] = max(best.get(d.label, 0.0), round(d.score, 3))
            seen[track.id] = best
        if number % 20 == 0:
            print(f"{number}/{len(wanted)} frames", flush=True)
            Path(out).write_text(json.dumps(seen))
    Path(out).write_text(json.dumps(seen))
    print(f"DONE {len(seen)} entries")


if __name__ == "__main__":
    main(*sys.argv[1:])
