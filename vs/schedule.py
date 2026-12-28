"""What happens by itself while the app is open: agents at their times, and messages about what is new."""
import logging
from datetime import datetime

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool

from vs.notify import why
from vs.store import Store

LINES = 10  # alerts listed in one message


def add_schedule(app: FastAPI, store: Store, launch, current_alerts) -> None:
    def news() -> list[tuple[list[str], str]]:
        """Messages not sent yet, each with the marks that say it has been."""
        messages = []
        hits = {f"alert:{h['camera']}:{h['label']}:{h['clip']}": h for h in current_alerts()["hits"]}
        if fresh := {key: hit for key, hit in hits.items() if not store.sent(key)}:
            lines = [f"- {h['label']}, {h['camera']}, {h['at'].replace('T', ' ')}" for h in list(fresh.values())[:LINES]]
            if len(fresh) > LINES:
                lines.append(f"- and {len(fresh) - LINES} more in the app")
            messages.append((list(fresh), "\n".join([f"Video search: {len(fresh)} new alert(s)", *lines])))
        for run in reversed(store.runs()):
            if run["status"] in ("done", "failed") and not store.sent(f"run:{run['id']}"):
                result = "report" if run["status"] == "done" else "did not finish"
                messages.append(([f"run:{run['id']}"], f"Video search, {run['name']}: {result}\n{run['report']}"))
        return messages

    async def agents(now: datetime) -> None:
        videos = {v.id: v for v in store.videos()}
        for agent in store.agents():
            today = f"{now:%Y-%m-%d}"
            if agent["daily"] and f"{now:%H:%M}" >= agent["daily"] and agent["last"] != today:
                store.set_schedule(agent["id"], last=today)
                await launch(agent)
            if agent["on_new"] and (new := [i for i in videos if i not in agent["known"]]):
                store.set_schedule(agent["id"], known=[*agent["known"], *new])
                cameras = {videos[i].camera for i in agent["video_ids"] if i in videos}
                for video_id in new:
                    if not cameras or videos[video_id].camera in cameras:
                        await launch(agent | {"video_ids": [video_id]})

    async def messages() -> None:
        channels = store.setting("notify") or {}
        if not channels:
            return
        for marks, text in news():
            delivered, failures = False, []
            for channel, config in channels.items():
                try:
                    await run_in_threadpool(app.state.send, channel, config, text)
                    delivered = True
                except Exception as error:
                    failures.append(f"{channel}: {why(error)}")
            app.state.send_error = f"Not sent to {'; '.join(failures)}." if failures else ""
            if delivered:
                store.mark_sent(marks)

    async def tick(now: datetime) -> None:
        for part in (agents(now), messages()):
            try:
                await part
            except Exception:
                logging.exception("A scheduled task failed")

    async def mark_all_sent() -> None:
        store.mark_sent([mark for marks, _ in news() for mark in marks])

    app.state.tick, app.state.mark_all_sent = tick, mark_all_sent
