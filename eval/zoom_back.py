"""Does zooming harder on the back of the room find more people? Draws old boxes green, new ones red.

    uv run --with rfdetr==1.14.0 python -m eval.zoom_back VIDEO OUT_DIR
"""
import sys
from pathlib import Path

import cv2

from pod.tracks import Detection, _duplicate, zoomed

BACK = (960, 0, 1920, 420)  # left, top, right, bottom of the far rows on the entrance camera
TILE_W, TILE_H = 480, 270


def steps(start, end, size):
    """Tile positions covering start..end with at least 15% overlap."""
    count = 1 + -(-(end - start - size) // int(size * 0.85))
    return [start + round(i * (end - start - size) / max(count - 1, 1)) for i in range(count)]


def main(video_path, out_dir):
    from rfdetr import RFDETRLarge

    model, out_dir = RFDETRLarge(), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def detect(image):
        found = model.predict(image.copy(), threshold=0.35)
        return [Detection("person", tuple(int(v) for v in box), float(score))
                for box, score, c in zip(found.xyxy, found.confidence, found.class_id) if int(c) == 1]

    def in_back(d):
        return (d.box[0] + d.box[2]) / 2 >= BACK[0] and (d.box[1] + d.box[3]) / 2 <= BACK[3]

    video = cv2.VideoCapture(video_path)
    for second in (0, 30, 60, 90, 118):
        video.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
        image = video.read()[1]
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        old = zoomed(detect)(rgb)
        new = []
        for left in steps(BACK[0], BACK[2], TILE_W):
            for top in steps(BACK[1], BACK[3], TILE_H):
                for d in detect(rgb[top:top + TILE_H, left:left + TILE_W]):
                    x1, y1, x2, y2 = d.box
                    cut = (x1 < 4 and left > 0) or (y1 < 4 and top > 0) or (
                        x2 > TILE_W - 4 and left + TILE_W < 1920) or (y2 > TILE_H - 4)
                    moved = Detection("person", (x1 + left, y1 + top, x2 + left, y2 + top), d.score)
                    if not cut and not any(_duplicate(moved, other) for other in old + new):
                        new.append(moved)
        print(f"{second:3}s: back rows {sum(map(in_back, old))} before, {sum(map(in_back, old)) + sum(map(in_back, new))} after")
        for found, colour in ((old, (0, 255, 0)), (new, (0, 0, 255))):
            for d in found:
                cv2.rectangle(image, d.box[:2], d.box[2:], colour, 2)
        back = image[BACK[1]:BACK[3], BACK[0]:BACK[2]]
        cv2.imwrite(str(out_dir / f"back{second}.png"), cv2.resize(back, None, fx=2, fy=2))


if __name__ == "__main__":
    main(*sys.argv[1:])
