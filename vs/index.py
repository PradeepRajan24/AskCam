import json
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np

from vs.join import join_tracks
from vs.media import split
from vs.reid import add_person_vectors
from vs.store import Store, Track
from vs.worker_api import Worker


# ponytail: a person crossing a piece boundary becomes two tracks
def index_video(store: Store, worker: Worker, video_id: str, chunk_s: int = 600, embed=None) -> int:
    video = store.video(video_id)
    # far area of this camera's view to zoom into: [left, top, right, bottom] as fractions of the frame
    saved = store.data_dir / f"zoom-{Path(video.camera).name}.json"
    zoom = json.loads(saved.read_text()) if saved.exists() else None
    if video.duration_s <= chunk_s:
        found = worker.index(video.path, zoom)
    else:
        with tempfile.TemporaryDirectory(dir=store.data_dir) as folder:
            found = [
                replace(t, start_s=t.start_s + offset, end_s=t.end_s + offset,
                        boxes={int(second + offset): box for second, box in t.boxes.items()})
                for offset, piece in split(video.path, chunk_s, Path(folder))
                for t in worker.index(piece, zoom)
            ]
    for stale in (store.data_dir / "clips").glob(f"{video_id[:12]}-*"):
        stale.unlink()
    final = store.data_dir / "crops" / video_id
    shutil.rmtree(final, ignore_errors=True)
    final.mkdir(parents=True)
    tracks = []
    for number, item in enumerate(found):
        paths = []
        for i, crop in enumerate(item.crops):
            path = final / f"{number}-{i}.jpg"
            path.write_bytes(crop)
            paths.append(path)
        tracks.append(Track(
            f"{video_id[:12]}-{number}", video_id, item.label, item.start_s, item.end_s,
            paths, np.asarray(item.image_vec, dtype=np.float32), item.boxes,
        ))
    if embed:
        tracks = add_person_vectors(tracks, embed)
    tracks = join_tracks(tracks)
    store.save_tracks(video_id, tracks)
    return len(tracks)
