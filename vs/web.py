from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from vs.index import index_video
from vs.media import BadVideo, cut_clip
from vs.query import Hit, ask, similar
from vs.reid import WEIGHTS, load_embedder
from vs.store import Store
from vs.worker_api import HttpWorker, Worker, WorkerError, WorkerUnavailable

LIKELY = 0.75  # seen on office footage: true matches 0.94+, other people 0.71 and below
PAGE = Path(__file__).with_name("page.html")


class VideoIn(BaseModel):
    path: str
    camera: str
    started_at: datetime


class QuestionIn(BaseModel):
    question: str


def _hit(hit: Hit) -> dict:
    return {
        "track_id": hit.track.id, "label": hit.track.label, "camera": hit.video.camera,
        "at": hit.at.isoformat(timespec="seconds"), "clip": f"/clips/{hit.track.id}",
    }


def create_app(store: Store, worker: Worker, embed=None) -> FastAPI:
    app = FastAPI()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(WorkerUnavailable)
    async def unavailable(request, error):
        return JSONResponse({"detail": f"The model service did not answer. Start the pod and tunnel. ({error})"}, 503)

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
        return {"text": answer.text, "hits": [_hit(h) for h in answer.hits],
                "unclear": [_hit(h) for h in answer.unclear]}

    @app.get("/similar/{track_id}")
    async def same(track_id: str):
        found = similar(store, known_track(track_id).id)
        return {"hits": [_hit(h) | {"match": "likely" if h.track.person_vec is not None and h.score >= LIKELY else "weak"}
                         for h in found]}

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
    uvicorn.run(create_app(Store(Path("data")), HttpWorker(), embed), host="127.0.0.1", port=8080)


if __name__ == "__main__":
    main()
