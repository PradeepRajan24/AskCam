"""Detect people on the Mac the way the pod does, and save the boxes so trackers share them.

    uv run --with rfdetr==1.14.0 python -m eval.detect_local VIDEO SECONDS OUT.json
"""
import json
import sys
import time

import cv2

from pod.tracks import Detection, zoomed


def main(path, seconds, out):
    from rfdetr import RFDETRLarge

    model = RFDETRLarge()

    def detect(image):
        found = model.predict(image, threshold=0.1)  # low, so trackers can use faint boxes
        return [Detection("person", tuple(int(v) for v in box), float(score))
                for box, score, c in zip(found.xyxy, found.confidence, found.class_id) if int(c) == 1]

    video, frames, wanted, began = cv2.VideoCapture(path), [], 0.0, time.time()
    while video.grab():
        at = video.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if at >= float(seconds):
            break
        if at < wanted:
            continue
        wanted += 0.25
        image = cv2.cvtColor(video.retrieve()[1], cv2.COLOR_BGR2RGB)
        frames.append({"at": at, "boxes": [[*d.box, d.score] for d in zoomed(detect)(image)]})
        if len(frames) % 20 == 0:
            print(f"{len(frames)} frames, {(time.time() - began) / len(frames):.1f}s each", flush=True)
            json.dump(frames, open(out, "w"))
    json.dump(frames, open(out, "w"))
    print("DONE", len(frames))


if __name__ == "__main__":
    main(*sys.argv[1:])
