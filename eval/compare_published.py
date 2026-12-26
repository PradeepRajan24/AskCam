"""Run published trackers on saved detections. Needs its own environment with `boxmot` (26.0.0).

    python eval/compare_published.py VIDEO DETS.json REID_WEIGHTS.pt OUT.json
"""
import json
import os
import sys
import time

import cv2
import numpy as np
from boxmot import BotSort, BotSortConfig, OccluBoost, OccluBoostConfig, ReIDConfig

video_path, dets_path, weights, out = sys.argv[1:]
frames = json.load(open(dets_path))
results = json.load(open(out)) if os.path.exists(out) else {}  # finished runs are kept
for name, cls, config in [
    ("BoT-SORT", BotSort, BotSortConfig(use_cmc=False)),
    ("BoT-SORT, 30 s memory", BotSort, BotSortConfig(use_cmc=False, max_age=120, max_lost_frames=120)),
    ("OccluBoost", OccluBoost, OccluBoostConfig(use_cmc=False)),
    # defaults drop faint, far-away people
    ("OccluBoost, low thresholds", OccluBoost, OccluBoostConfig(
        use_cmc=False, det_thresh=0.35, new_track_thresh=0.4, instant_confirm_thresh=0.4)),
]:
    if name in results:
        continue
    # fixed camera, so no camera-motion compensation
    tracker = cls(config, reid=ReIDConfig(model=weights, device="cpu"))
    video, tracks, wanted, index, began = cv2.VideoCapture(video_path), {}, 0.0, 0, time.time()
    while index < len(frames) and video.grab():
        at = video.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if at < wanted:
            continue
        wanted += 0.25
        image = video.retrieve()[1]
        dets = np.array([[*b, 0] for b in frames[index]["boxes"]], dtype=np.float32).reshape(-1, 6)
        for row in np.asarray(tracker.update(dets, image)):
            tracks.setdefault(str(int(row[4])), []).append([frames[index]["at"], *map(float, row[:4])])
        index += 1
    results[name] = tracks
    print(f"{name}: {len(tracks)} tracks in {time.time() - began:.0f}s", flush=True)
    json.dump(results, open(out, "w"))
