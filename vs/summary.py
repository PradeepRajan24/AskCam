"""A few paragraphs about one video, written by a model from pictures of it and the numbers already measured."""
import base64
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import httpx
from fastapi import FastAPI, HTTPException

from vs.form import MODEL, NoModel
from vs.find import frame
from vs.store import Store

PICTURES = 8
PROMPT = """These {count} pictures are from one video, camera "{camera}", recorded on {day} from {start} to {end}, {length} long.
They were taken at these seconds: {seconds}.

What the app has measured:
{facts}

Write 4 to 5 paragraphs in plain English for someone who has not watched it: what the place is, what happens from
start to end, what the numbers show (quote them), anything that stands out, and what cannot be told from this.
Say only what the pictures and numbers show. The pictures are moments, so do not invent what happens between them.
"Most at one moment" is not a total. Do not guess who anyone is. Quote signs or labels in the picture as written, without translating them. No headings or lists."""


def local_write(prompt: str, pictures: list[bytes], client: httpx.Client | None = None) -> str:
    client = client or httpx.Client(base_url="http://127.0.0.1:11434", timeout=600)
    message = {"role": "user", "content": prompt, "images": [base64.b64encode(p).decode() for p in pictures]}
    try:
        response = client.post("/api/chat", json={"model": MODEL, "messages": [message], "stream": False,
                                                  "think": False, "options": {"temperature": 0.2, "num_ctx": 16384}})
        response.raise_for_status()
        text = response.json()["message"]["content"].strip()
    except (httpx.HTTPError, KeyError, ValueError) as error:
        raise NoModel(str(error)) from error
    if not text:
        raise NoModel("the model wrote nothing")
    return text


def facts(db: Store, video, measure) -> str:
    lines = []
    for search in db.searches():
        if search["video_id"] != video.id or search["status"] != "done":
            continue
        word = search["word"]
        whole = measure(video, search["id"], word, None, db)
        sightings = whole["text"].split(". ")[0]  # the rest is advice for the person at the screen
        lines.append(f"- {word}: at most {whole.get('most', 0)} visible at one moment. {sightings}.")
        for drawn in (z for z in db.zones() if z["camera"] == video.camera):
            lines.append(f"- {measure(video, search['id'], word, drawn['id'], db)['text']}")
    return "\n".join(lines) or "Nothing has been counted in this video, so go by the pictures alone."


def add_summary_routes(app: FastAPI, store: Store, worker, measure) -> None:
    def write(prompt: str, pictures: list[bytes]) -> tuple[str, str]:
        if worker.ready():
            return worker.agent(prompt, pictures), "the model on the GPU pod"
        return local_write(prompt, pictures), f"{MODEL} on this Mac, which is small: check what it says"

    app.state.summary_write = write
    app.state.summary_run = ThreadPoolExecutor(max_workers=1).submit
    working: set[str] = set()
    errors: dict[str, str] = {}

    def job(video_id: str) -> None:
        try:
            db = Store(store.data_dir)
            video = db.video(video_id)
            seconds = [round(video.duration_s * (i + 0.5) / PICTURES, 1) for i in range(PICTURES)]
            pictures = [frame(video.path, s, db.data_dir / "frames" / f"{video.id[:12]}-{s:.1f}.jpg").read_bytes()
                        for s in seconds]
            prompt = PROMPT.format(count=PICTURES, camera=video.camera, day=video.started_at.strftime("%d %B %Y"), start=f"{video.started_at:%H:%M}",
                                   end=f"{video.started_at + timedelta(seconds=video.duration_s):%H:%M}",
                                   length=f"{int(video.duration_s // 60)} minutes {round(video.duration_s % 60)} seconds",
                                   facts=facts(db, video, measure),
                                   seconds=", ".join(str(round(s)) for s in seconds))
            text, by = app.state.summary_write(prompt, pictures)
            if db.video(video_id):
                db.save_summary(video_id, text, by, datetime.now())
        except NoModel as error:
            logging.warning("No model to write a summary: %s", error)
            errors[video_id] = "No model answered. Start Ollama on this Mac, or the GPU pod."
        except Exception:
            logging.exception("Summary of %s failed", video_id)
            errors[video_id] = "The summary could not be written. See the terminal."
        finally:
            working.discard(video_id)

    def known(video_id: str) -> str:
        if not store.video(video_id):
            raise HTTPException(404, "Video not found")
        return video_id

    @app.get("/videos/{video_id}/summary")
    async def read(video_id: str):
        saved = store.summary(known(video_id)) or {"text": "", "by": "", "made": ""}
        return saved | {"working": video_id in working, "error": errors.get(video_id, "")}

    @app.post("/videos/{video_id}/summary")
    async def start(video_id: str):
        if known(video_id) not in working:
            working.add(video_id)
            errors.pop(video_id, None)
            app.state.summary_run(lambda: job(video_id))
        return {}
