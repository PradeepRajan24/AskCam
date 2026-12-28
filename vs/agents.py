"""Saved agents and their runs: the routes, and the tools an agent may use. Tools only read and search."""
import logging
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from vs.agent import run_agent
from vs.count import SearchIn
from vs.find import FPS, frame
from vs.query import ask
from vs.store import Store

CARDS = 5  # pictures of proof one tool call offers


CLOCK = r"^([01]\d|2[0-3]):[0-5]\d$"


class ScheduleIn(BaseModel):
    daily: str | None = Field(None, pattern=CLOCK)  # this Mac's time
    on_new: bool = False


class AgentIn(ScheduleIn):
    name: str = Field(min_length=1, max_length=60)
    job: str = Field(min_length=3, max_length=2000)
    video_ids: list[str] = []  # none means every video


class Scoped(Store):
    """A store that only knows the videos an agent may use, so a question cannot reach the others."""

    def __init__(self, data_dir: Path, allowed: set[str]):
        super().__init__(data_dir)
        self.allowed = allowed

    def videos(self, *args, **kwargs):
        return [v for v in super().videos(*args, **kwargs) if v.id in self.allowed]


def _lasting(card: dict) -> dict:
    """A proof card whose picture survives the scan it came from: scan numbers are used again."""
    if not card.get("poster", "").startswith("/seen/"):
        return card
    number = int(card["poster"].split("?")[0].rsplit("/", 1)[1])
    return card | {"poster": f"/frame/{card['video_id']}?at={number / FPS}"}


def _catalog(store: Store, videos: dict) -> str:
    zones = store.zones()
    lines = []
    for key, video in videos.items():
        drawn = ", ".join(f"{z['name']} ({'line' if len(z['points']) == 2 else 'area'})"
                          for z in zones if z["camera"] == video.camera)
        lines.append(f"{key}: camera {video.camera}, starts {video.started_at:%Y-%m-%d %H:%M}, "
                     f"{int(video.duration_s)} seconds{', people indexed' if video.indexed else ''}. "
                     f"Zones: {drawn or 'none'}")
    return "\n".join(lines) or "no videos"


def _tools(db: Store, videos: dict, worker, scan_now, measure, card_of, stopped) -> dict:
    def chosen(args: dict):
        if args.get("video") not in videos:
            raise ValueError(f"no video called {args.get('video')}")
        return videos[args["video"]]

    def find(args: dict):
        video = chosen(args)
        word = SearchIn(video_id=video.id, word=str(args.get("thing", ""))).word
        word, zone = " ".join(word.lower().split()), None
        if args.get("zone"):
            zone = next((z["id"] for z in db.zones()
                         if z["camera"] == video.camera and z["name"].lower() == str(args["zone"]).lower()), None)
            if zone is None:
                raise ValueError(f"{video.camera} has no zone called {args['zone']}")
        search = scan_now(video, word, db, stopped)
        if search["status"] != "done":
            raise ValueError("the scan did not finish")
        found = measure(video, search["id"], word, zone, db)
        text = found["text"]
        if zone is None:
            text += f" At most {found['most']} seen at one moment."
        return text, [_lasting(card) for card in found["hits"][:CARDS]], []

    def look(args: dict):
        video = chosen(args)
        at = min(max(int(float(args.get("at", 0))), 0), max(int(video.duration_s) - 1, 0))
        path = frame(video.path, at, db.data_dir / "frames" / f"{video.id[:12]}-{float(at):.1f}.jpg")
        card = {"label": f"picture at {at}s", "camera": video.camera, "video_id": video.id, "start": at,
                "at": video.started_at.isoformat(timespec="seconds"), "poster": f"/frame/{video.id}?at={at}",
                "clip": f"/moment/{video.id}/{at}/{at + 1}"}
        return f"The picture of {video.camera} at {at} seconds is attached.", [card], [path.read_bytes()]

    def people(args: dict):
        scoped = Scoped(db.data_dir, {video.id for video in videos.values()})
        found = ask(scoped, worker, str(args.get("question", "")), date.today())
        return found.text, [card_of(hit) for hit in found.hits[:CARDS]], []

    return {"find": find, "look": look, "people": people}


def add_agent_routes(app: FastAPI, store: Store, worker, run, scan_now, measure, card_of):
    """Adds the routes and returns how to start a saved agent."""
    for old in store.runs():
        if old["status"] in ("queued", "running"):
            store.save_run(old["id"], status="stopped", report="The app was restarted during this run.")

    def job(run_id: int) -> None:
        db = Store(store.data_dir)  # its own connection: this runs beside the web requests
        record = db.run(run_id)
        if not record or record["status"] != "queued":
            return
        db.save_run(run_id, only_if="queued", status="running")
        steps = []

        def on_step(step: dict) -> None:
            steps.append(step)
            db.save_run(run_id, steps=steps)

        def stopped() -> bool:
            now = db.run(run_id)
            return not now or now["status"] == "stopped"

        try:
            wanted = record["video_ids"]
            chosen = [v for v in db.videos() if not wanted or v.id in wanted]
            videos = {f"v{n}": v for n, v in enumerate(chosen, 1)}
            report = run_agent(record["job"], _catalog(db, videos), _tools(db, videos, worker, scan_now, measure, card_of, stopped),
                               worker.agent, on_step, stopped)
            if report:
                db.save_run(run_id, only_if="running", status="done", report=report["text"], proof=report["proof"])
            elif not stopped():
                db.save_run(run_id, only_if="running", status="failed", report="It ran out of steps before it could report.")
        except Exception as error:
            logging.exception("Agent run %s failed", run_id)
            db.save_run(run_id, only_if="running", status="failed", report=str(error) or type(error).__name__)

    @app.get("/agents")
    async def agents():
        # off the event loop: a hanging pod must not freeze the other pages
        return {"ready": await run_in_threadpool(worker.ready), "agents": store.agents(), "runs": store.runs()[:20]}

    def schedule(agent_id: int, when: ScheduleIn) -> None:
        now = datetime.now()
        passed = when.daily and f"{now:%H:%M}" >= when.daily  # today's time has gone: start tomorrow
        store.set_schedule(agent_id, daily=when.daily, on_new=when.on_new, last=f"{now:%Y-%m-%d}" if passed else None,
                           known=[v.id for v in store.videos()])

    @app.post("/agents")
    async def add(body: AgentIn):
        agent_id = store.add_agent(body.name.strip(), body.job.strip(), body.video_ids)
        schedule(agent_id, body)
        return {"id": agent_id}

    @app.put("/agents/{agent_id}/schedule")
    async def reschedule(agent_id: int, body: ScheduleIn):
        if not any(a["id"] == agent_id for a in store.agents()):
            raise HTTPException(404, "Agent not found")
        schedule(agent_id, body)
        return {}

    async def launch(agent: dict) -> int:
        """Start a run nobody is watching for; without a pod it is recorded as not having happened."""
        run_id = store.add_run(agent)
        if await run_in_threadpool(worker.ready):
            run(lambda: job(run_id))
        else:
            store.save_run(run_id, status="failed", report="No GPU pod was connected, so this scheduled run did not happen.")
        return run_id

    @app.delete("/agents/{agent_id}")
    async def remove(agent_id: int):
        store.remove_agent(agent_id)
        return {}

    @app.post("/agents/{agent_id}/run")
    async def start(agent_id: int):
        agent = next((a for a in store.agents() if a["id"] == agent_id), None)
        if not agent:
            raise HTTPException(404, "Agent not found")
        if not await run_in_threadpool(worker.ready):
            raise HTTPException(409, "Agents need the GPU pod. Start the pod and tunnel, then run it.")
        run_id = store.add_run(agent)
        run(lambda: job(run_id))  # shares the scan queue, so an agent and a scan never run at once
        return {"id": run_id}

    @app.post("/runs/{run_id}/stop")
    async def stop(run_id: int):
        now = store.run(run_id)
        if now and now["status"] in ("queued", "running"):
            store.save_run(run_id, status="stopped", report="Stopped.")
        return {}

    @app.delete("/runs/{run_id}")
    async def forget(run_id: int):
        store.remove_run(run_id)
        return {}

    return launch
