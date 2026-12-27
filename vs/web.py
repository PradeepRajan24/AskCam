from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from vs.count import add_routes
from vs.index import index_video
from vs.media import BadVideo, cut_clip
from vs.query import Hit, ask, empty_seats, similar
from vs.seats import Empty, seats_for
from vs.reid import WEIGHTS, load_embedder
from vs.store import Store
from vs.worker_api import HttpWorker, Worker, WorkerError, WorkerUnavailable

PAGE = Path(__file__).with_name("page.html")


class VideoIn(BaseModel):
    path: str
    camera: str
    started_at: datetime


class QuestionIn(BaseModel):
    question: str


class MonitorIn(BaseModel):
    camera: str
    minutes: float = Field(gt=0, le=24 * 60)


def _span(span: Empty) -> dict:
    x, y, w, h = span.box
    at = span.video.started_at + timedelta(seconds=span.start)
    length = span.end - span.start
    return {
        "label": f"{span.seat.replace('-', ' ')} empty for {f'{length // 60}m{length % 60:02d}s' if length >= 60 else f'{length}s'}",
        "camera": span.video.camera, "at": at.isoformat(timespec="seconds"),
        "clip": f"/footage/{span.video.id}/{span.start}/{span.end}/{span.seat.split('-')[-1]}",
    }


def _hit(hit: Hit) -> dict:
    return {
        "track_id": hit.track.id, "label": hit.track.label, "camera": hit.video.camera,
        "at": hit.at.isoformat(timespec="seconds"), "clip": f"/clips/{hit.track.id}",
    }


def create_app(store: Store, worker: Worker, embed=None, finder=None, run=None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(WorkerUnavailable)
    async def unavailable(request, error):
        return JSONResponse({"detail": f"The model service did not answer. Start the pod and tunnel. A video you added is saved, and Find and count works without them. ({error})"}, 503)

    @app.exception_handler(WorkerError)
    async def failed(request, error):
        return JSONResponse({"detail": str(error)}, 502)

    def known_track(track_id: str):
        track = store.track(track_id)
        if not track:
            raise HTTPException(404, "Track not found")
        return track

    # ponytail: async handlers run one at a time, which keeps one SQLite connection safe for a single user
    @app.get("/")
    async def page():
        return HTMLResponse(PAGE.read_text())

    @app.post("/videos")
    async def add_video(body: VideoIn):
        try:
            video = store.add_video(Path(body.path).expanduser(), body.camera.strip(), body.started_at)
        except BadVideo as error:
            raise HTTPException(400, str(error)) from error
        if not video.indexed:
            index_video(store, worker, video.id, embed=embed)
        return {"people_and_vehicles": len(store.tracks([video.id]))}

    @app.post("/ask")
    async def question(body: QuestionIn):
        answer = ask(store, worker, body.question, date.today())
        return {"text": answer.text, "hits": [_hit(h) for h in answer.hits] + [_span(s) for s in answer.spans],
                "unclear": [_hit(h) for h in answer.unclear]}

    @app.get("/similar/{track_id}")
    async def same(track_id: str):
        found = similar(store, known_track(track_id).id)
        return {"hits": [_hit(h) | {"match": "unsure" if h.unsure else "likely" if h.likely else "weak"} for h in found]}

    @app.get("/footage/{video_id}/{start}/{end}/{seat}")
    async def footage(video_id: str, start: int, end: int, seat: int):
        video = store.video(video_id)
        if not video or not 0 <= start < end <= video.duration_s + 1:
            raise HTTPException(404, "Footage not found")
        box = seats_for(store, video.camera).get(f"seat-{seat}")
        path = cut_clip(video, start, end, store.data_dir / "clips", f"{video.id[:12]}-{seat}-{start}-{end}", box)
        return FileResponse(path, media_type="video/mp4")

    @app.post("/monitors")
    async def add_monitor(body: MonitorIn):
        return {"id": store.add_monitor(body.camera.strip(), body.minutes)}

    @app.delete("/monitors/{monitor_id}")
    async def remove_monitor(monitor_id: int):
        store.remove_monitor(monitor_id)
        return {}

    # ponytail: alerts are worked out from the stored tracks on every read; keep a table once something sends them
    @app.get("/alerts")
    async def alerts():
        monitors = store.monitors()
        spans = [s for _, camera, minutes in monitors
                 for s in empty_seats(store, store.videos(camera, indexed=True), minutes * 60)[0]]
        return {"monitors": [{"id": i, "camera": c, "minutes": m} for i, c, m in monitors],
                "hits": [_span(s) for s in spans]}

    @app.get("/clips/{track_id}")
    async def clip(track_id: str):
        track = known_track(track_id)
        path = cut_clip(store.video(track.video_id), track.start_s, track.end_s, store.data_dir / "clips", track.id)
        return FileResponse(path, media_type="video/mp4")

    add_routes(app, store, finder, run)
    return app


def main():
    import uvicorn

    embed = load_embedder() if WEIGHTS.exists() else None
    if embed is None:
        print(f"No {WEIGHTS}: person matching is off")
    uvicorn.run(create_app(Store(Path("data")), HttpWorker(), embed), host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
