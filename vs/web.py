import asyncio
import os
import contextlib
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
import httpx
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from vs.find import pod_first
from vs.agents import add_agent_routes
from vs.answer import answer
from vs.cameras import add_camera_routes
from vs.connect import add_connect_routes
from vs.count import add_routes
from vs.dashboard import add_dashboard_route
from vs.form import NoModel, looks_like, read_question
from vs.media import cut_clip
from vs.notify import add_notify_routes
from vs.schedule import add_schedule
from vs.query import Hit, _about_seats, ask, similar
from vs.seats import Empty, seats_for
from vs.reid import WEIGHTS, load_embedder
from vs.summary import add_summary_routes
from vs.store import Store
from vs.videos import add_video_routes
from vs.worker_api import HttpWorker, Worker, WorkerError, WorkerUnavailable

SITE = Path(__file__).parents[1] / "web" / "dist"


class QuestionIn(BaseModel):
    question: str
    video_id: str | None = None
    again: bool = False  # asked again while scans run: do not restart one that failed


def _span(span: Empty) -> dict:
    x, y, w, h = span.box
    at = span.video.started_at + timedelta(seconds=span.start)
    length = span.end - span.start
    return {
        "label": f"{span.seat.replace('-', ' ')} empty for {f'{length // 60}m{length % 60:02d}s' if length >= 60 else f'{length}s'}",
        "camera": span.video.camera, "at": at.isoformat(timespec="seconds"),
        "video_id": span.video.id, "start": span.start,
        "clip": f"/footage/{span.video.id}/{span.start}/{span.end}/{span.seat.split('-')[-1]}",
    }


def _hit(hit: Hit) -> dict:
    return {
        "track_id": hit.track.id, "label": hit.track.label, "camera": hit.video.camera,
        "at": hit.at.isoformat(timespec="seconds"), "clip": f"/clips/{hit.track.id}",
        "video_id": hit.video.id, "start": int(hit.track.start_s),
    }


def create_app(store: Store, worker: Worker, embed=None, finder=None, run=None, reader=None, checker=None,
               own: httpx.Client | None = None) -> FastAPI:
    """own is how the MCP tools reach this app."""
    @contextlib.asynccontextmanager
    async def lifespan(app):
        async def clock():
            while True:
                cameras.tick(datetime.now())
                await app.state.tick(datetime.now())
                await asyncio.sleep(30)

        async with serving:
            ticking = asyncio.create_task(clock())
            try:
                yield
            finally:
                ticking.cancel()
                cameras.stop_all()

    app = FastAPI(lifespan=lifespan)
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

    look, watch, sift, screen = add_routes(app, store, finder, run, checker)

    add_video_routes(app, store, worker, watch, embed, run)
    cameras = add_camera_routes(app, store, app.state.take_in, app.state.discard)
    add_dashboard_route(app, store, screen, app.state.over_line)
    add_summary_routes(app, store, worker, app.state.agent_tools[2])
    executor, scan_now, measure = app.state.agent_tools
    launch = add_agent_routes(app, store, worker, executor, scan_now, measure, _hit)
    add_schedule(app, store, launch, app.state.current_alerts)
    add_notify_routes(app, store, lambda: app.state.mark_all_sent())
    app.state.store = store

    # ponytail: async handlers run one at a time, which keeps one SQLite connection safe for a single user
    @app.get("/")
    async def page():
        built = SITE / "index.html"
        return HTMLResponse(built.read_text() if built.exists() else "Build the page first: cd web && npm install && npm run build")

    app.mount("/assets", StaticFiles(directory=SITE / "assets", check_dir=False), name="assets")

    serving = add_connect_routes(app, store, own or httpx.Client(base_url="http://127.0.0.1:8080", timeout=60))

    @app.post("/ask")
    async def question(body: QuestionIn):
        if reader and not _about_seats(body.question):
            try:
                form = reader(body.question, sorted({z["name"] for z in store.zones()}))
                measured = answer(store, look, sift, screen, form, body.question, body.video_id, not body.again)
                if measured:
                    return measured | {"unclear": []}
            except NoModel as error:
                logging.warning("No local model to read questions: %s", error)
        found = ask(store, worker, body.question, date.today())
        return {"text": found.text, "hits": [_hit(h) for h in found.hits] + [_span(s) for s in found.spans],
                "unclear": [_hit(h) for h in found.unclear]}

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

    @app.get("/clips/{track_id}")
    async def clip(track_id: str):
        track = known_track(track_id)
        path = cut_clip(store.video(track.video_id), track.start_s, track.end_s, store.data_dir / "clips", track.id)
        return FileResponse(path, media_type="video/mp4")

    return app


def main():
    import uvicorn

    embed = load_embedder() if WEIGHTS.exists() else None
    if embed is None:
        print(f"No {WEIGHTS}: person matching is off")
    worker = HttpWorker()
    app = create_app(Store(Path(os.environ.get("VS_DATA", "data"))), worker, embed, finder=pod_first(worker), reader=read_question, checker=looks_like)
    uvicorn.run(app, host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
