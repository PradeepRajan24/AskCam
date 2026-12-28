"""Live cameras. ffmpeg saves each feed in short pieces, and each finished piece becomes an ordinary video."""
import logging
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from vs.store import Store

SCHEMES = ("rtsp", "rtsps", "http", "https")
PROTOCOLS = "tcp,tls,udp,rtp,rtsp,http,https,crypto"  # no "file": a feed must not read this Mac's files
ENOUGH_FREE = 5 * 1024**3
STAMP = "%Y%m%d-%H%M%S"
QUIET = 15  # seconds without a new picture before the camera counts as not sending


def free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def address(url: str) -> str:
    """The address without the name, password or query, which can all be secret."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path}"


class CameraIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(max_length=500)
    minutes: int = Field(5, ge=1, le=30)
    keep_hours: int = Field(24, ge=1, le=24 * 30)


class Switch(BaseModel):
    on: bool


def command(url: str, minutes: int, folder: Path) -> list[str]:
    seconds = minutes * 60
    network = ["-rtsp_transport", "tcp", "-timeout", "10000000"] if url.startswith("rtsp") else ["-rw_timeout", "10000000"]
    return ["ffmpeg", "-nostdin", "-loglevel", "error", *network, "-protocol_whitelist", PROTOCOLS, "-i", url,
            "-map", "0:v:0", "-vf", "scale='min(1280,iw)':-2", "-c:v", "libx264", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-force_key_frames", f"expr:gte(t,n_forced*{seconds})",
            "-f", "segment", "-segment_time", str(seconds), "-reset_timestamps", "1", "-strftime", "1",
            str(folder / f"{STAMP}.mp4"),
            "-map", "0:v:0", "-vf", "fps=1,scale='min(640,iw)':-2", "-f", "image2", "-update", "1",
            "-atomic_writing", "1", "-y", str(folder / "latest.jpg")]


class Cameras:
    def __init__(self, store: Store, take_in, discard):
        self.store, self.take_in, self.discard = store, take_in, discard
        self.popen = subprocess.Popen
        self.running, self.notes = {}, {}

    def folder(self, camera_id: int) -> Path:
        return (self.store.data_dir / "live" / str(camera_id)).resolve()

    def alive(self, camera_id: int) -> bool:
        return camera_id in self.running and self.running[camera_id].poll() is None

    def start(self, camera: dict) -> None:
        folder = self.folder(camera["id"])
        folder.mkdir(parents=True, exist_ok=True)
        if free_bytes(folder) < ENOUGH_FREE:
            self.notes[camera["id"]] = "Recording paused: less than 5 GB free on this Mac."
            return
        with (folder / "ffmpeg.log").open("w") as log:
            self.running[camera["id"]] = self.popen(command(camera["url"], camera["minutes"], folder),
                                                    stdout=subprocess.DEVNULL, stderr=log)

    def stop(self, camera_id: int) -> None:
        process = self.running.pop(camera_id, None)
        if process and process.poll() is None:
            process.terminate()  # lets ffmpeg finish the file it is writing
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        (self.folder(camera_id) / "latest.jpg").unlink(missing_ok=True)

    def stop_all(self) -> None:
        for camera_id in list(self.running):
            self.stop(camera_id)

    def collect(self, camera: dict) -> None:
        pieces = sorted(self.folder(camera["id"]).glob("*.mp4"))
        if self.alive(camera["id"]):
            pieces = pieces[:-1]  # the newest is still being written
        uploads = (self.store.data_dir / "uploads").resolve()  # where the app's own copies live
        uploads.mkdir(parents=True, exist_ok=True)
        for piece in pieces:
            kept = uploads / f"live{camera['id']}-{piece.name}"
            piece.rename(kept)
            try:
                video_id = self.take_in(kept, camera["name"], datetime.strptime(piece.stem, STAMP))["id"]
                if self.store.video(video_id).path != kept:  # the very same pictures are already here
                    kept.unlink()
            except Exception as error:
                logging.warning("A piece from %s was thrown away: %s", camera["name"], type(error).__name__)
                kept.unlink(missing_ok=True)

    def expire(self, camera: dict, now: datetime) -> None:
        oldest = now - timedelta(hours=camera["keep_hours"])
        for video in self.store.videos(camera["name"]):
            if video.path.name.startswith(f"live{camera['id']}-") and video.started_at < oldest:
                try:
                    self.discard(video.id)
                except HTTPException:
                    pass  # still being indexed; next time

    def why_it_stopped(self, camera: dict) -> str:
        log = self.folder(camera["id"]) / "ffmpeg.log"
        lines = log.read_text(errors="replace").strip().splitlines() if log.exists() else []
        said = lines[-1].replace(camera["url"], address(camera["url"])) if lines else "the feed ended"
        secret = urlsplit(camera["url"]).password
        return f"Not connected: {said.replace(secret, '***') if secret else said}"[:200]

    def tick(self, now: datetime) -> None:
        for camera in self.store.cameras():
            try:
                self.collect(camera)
                self.expire(camera, now)
                if not camera["on"] or self.alive(camera["id"]):
                    continue
                if camera["id"] in self.running:
                    self.notes[camera["id"]] = self.why_it_stopped(camera)
                self.start(camera)
            except Exception:
                logging.exception("Looking after camera %s failed", camera["name"])

    def card(self, camera: dict) -> dict:
        picture = self.folder(camera["id"]) / "latest.jpg"
        sending = self.alive(camera["id"]) and picture.exists() and datetime.now().timestamp() - picture.stat().st_mtime < QUIET
        mine = {v.id for v in self.store.videos(camera["name"]) if v.path.name.startswith(f"live{camera['id']}-")}
        return {"id": camera["id"], "name": camera["name"], "address": address(camera["url"]), "on": camera["on"],
                "minutes": camera["minutes"], "keep_hours": camera["keep_hours"], "sending": sending,
                "note": "" if sending or not camera["on"] else self.notes.get(camera["id"], ""),
                "recorded": len(mine),
                "waiting": sum(s["video_id"] in mine and s["status"] in ("new", "running") for s in self.store.searches())}


def add_camera_routes(app: FastAPI, store: Store, take_in, discard) -> Cameras:
    cameras = Cameras(store, take_in, discard)
    app.state.cameras = cameras

    def known(camera_id: int) -> dict:
        for camera in store.cameras():
            if camera["id"] == camera_id:
                return camera
        raise HTTPException(404, "Camera not found")

    @app.get("/cameras")
    async def all_cameras():
        return {"cameras": [cameras.card(c) for c in store.cameras()]}

    @app.post("/cameras")
    async def add(body: CameraIn):
        name, url = body.name.strip(), body.url.strip()
        parts = urlsplit(url)
        if not name or parts.scheme not in SCHEMES or not parts.hostname:
            raise HTTPException(400, "Give a name, and an address starting with rtsp:// or http://")
        if any(c["name"] == name for c in store.cameras()):
            raise HTTPException(409, "There is already a camera with that name.")
        camera_id = store.add_camera(name, url, body.minutes, body.keep_hours)
        cameras.start(known(camera_id))
        return {"id": camera_id}

    @app.put("/cameras/{camera_id}")
    async def switch(camera_id: int, body: Switch):
        camera = known(camera_id)
        store.switch_camera(camera_id, body.on)
        cameras.notes.pop(camera_id, None)
        if not body.on:
            cameras.stop(camera_id)
            cameras.collect(camera)
        elif not cameras.alive(camera_id):
            cameras.start(camera)
        return {}

    @app.delete("/cameras/{camera_id}")
    async def remove(camera_id: int):
        camera = known(camera_id)
        cameras.stop(camera_id)
        cameras.collect(camera)
        store.remove_camera(camera_id)
        shutil.rmtree(cameras.folder(camera_id), ignore_errors=True)
        return {}

    @app.get("/cameras/{camera_id}/picture")
    async def picture(camera_id: int):
        path = cameras.folder(known(camera_id)["id"]) / "latest.jpg"
        if not path.exists():
            raise HTTPException(404, "No picture yet")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    return cameras
