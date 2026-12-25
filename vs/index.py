import shutil

from vs.store import Store, Track
from vs.worker_api import Worker


def index_video(store: Store, worker: Worker, video_id: str) -> int:
    found = worker.index(store.video(video_id).path)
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
            paths, item.image_vec, item.boxes,
        ))
    store.save_tracks(video_id, tracks)
    return len(tracks)
