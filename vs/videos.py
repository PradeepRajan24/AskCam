"""Adding, listing, indexing and removing videos."""
import logging
import shutil
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, UploadFile
from pydantic import BaseModel

from vs.index import index_video
from vs.media import BadVideo
from vs.store import Store, Video
from vs.worker_api import Worker, WorkerError, WorkerUnavailable

INDEXING = "indexing"


class VideoIn(BaseModel):
    path: str
    camera: str
    started_at: datetime


def add_video_routes(app: FastAPI, store: Store, worker: Worker, watch: Callable, embed=None, run=None) -> None:
    # apart from the scans, so a long scan does not hold indexing back
    run = run or ThreadPoolExecutor(max_workers=1).submit
    notes: dict[str, str] = {}  # video id -> "indexing", or why it failed
    uploads = (store.data_dir / "uploads").resolve()

    def job(video_id: str):
        try:
            index_video(Store(store.data_dir), worker, video_id, embed=embed)
            notes.pop(video_id, None)
        except WorkerUnavailable as error:
            logging.warning("Video not indexed: %s", error)
            notes[video_id] = "People not indexed: the pod is not connected."
        except WorkerError as error:
            notes[video_id] = f"People not indexed: {error}"
        except Exception:
            logging.exception("Indexing %s failed", video_id)
            notes[video_id] = "People not indexed: something went wrong, see the terminal."

    def index(video_id: str):
        if notes.get(video_id) != INDEXING:
            notes[video_id] = INDEXING
            run(lambda: job(video_id))

    def known(video_id: str) -> Video:
        video = store.video(video_id)
        if not video:
            raise HTTPException(404, "Video not found")
        return video

    def added(path: Path, camera: str, started_at: datetime) -> dict:
        if not camera.strip():
            raise HTTPException(400, "Give the camera a name.")
        try:
            video = store.add_video(path, camera.strip(), started_at)
        except BadVideo as error:
            raise HTTPException(400, str(error)) from error
        watch(video.camera)
        if not video.indexed:
            index(video.id)
        return {"id": video.id, "people_and_vehicles": len(store.tracks([video.id]))}

    @app.get("/videos")
    async def videos():
        return {"videos": [{
            "id": v.id, "camera": v.camera, "name": v.path.name, "at": v.started_at.isoformat(timespec="seconds"),
            "seconds": v.duration_s, "indexed": v.indexed, "people": len(store.tracks([v.id])),
            "index_note": notes.get(v.id, ""), "indexing": notes.get(v.id) == INDEXING,
        } for v in store.videos()]}

    @app.post("/videos")
    async def add(body: VideoIn):
        return added(Path(body.path).expanduser(), body.camera, body.started_at)

    @app.post("/videos/upload")
    def upload(file: UploadFile, camera: str = Form(), started_at: datetime = Form()):
        uploads.mkdir(parents=True, exist_ok=True)
        copy = uploads / f"{uuid.uuid4().hex[:8]}-{Path(file.filename or 'video.mp4').name}"
        with copy.open("wb") as handle:
            shutil.copyfileobj(file.file, handle)
        kept = False
        try:
            result = added(copy, camera, started_at)
            kept = store.video(result["id"]).path == copy  # the same footage may already be here
            return result
        finally:
            if not kept:
                copy.unlink(missing_ok=True)

    @app.post("/videos/{video_id}/index")
    async def index_again(video_id: str):
        index(known(video_id).id)
        return {}

    def discard(video_id: str) -> None:
        video = known(video_id)
        if notes.get(video.id) == INDEXING:
            raise HTTPException(409, "This video is being indexed. Remove it when that has finished.")
        store.remove_video(video.id)
        notes.pop(video.id, None)
        for folder in ("clips", "frames"):
            for made in (store.data_dir / folder).glob(f"{video.id[:12]}-*"):
                made.unlink()
        shutil.rmtree(store.data_dir / "crops" / video.id, ignore_errors=True)
        if video.path.parent == uploads:  # only copies made here; a file added by path is the user's own
            video.path.unlink(missing_ok=True)

    @app.delete("/videos/{video_id}")
    async def remove(video_id: str):
        discard(video_id)
        return {}

    app.state.take_in, app.state.discard = added, discard
