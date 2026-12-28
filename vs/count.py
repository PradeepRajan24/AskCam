"""Scan routes and zone answers for the web app."""
import logging
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, confloat, conint, model_validator

from vs.find import FPS, frame, load_finder, scan
from vs.form import NoModel
from vs.hours import within
from vs.media import cut_clip
from vs.store import Store
from vs.zones import centre, crossings, empty, follow, inside, occupied

BRIDGE = 3 * FPS  # pictures a thing may be missed for and still count as there
SHOW = 200
CHECKS = 200  # new second looks in one answer, about a second each
PENDING = "still being double-checked"
RETRY = 60  # seconds before asking a model that did not answer again


class ZoneIn(BaseModel):
    camera: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=40)
    points: list[tuple[confloat(ge=0, le=1), confloat(ge=0, le=1)]] = Field(min_length=2, max_length=20)


WORD = Field(min_length=2, max_length=40, pattern=r"^[\w \-']+$")


class SearchIn(BaseModel):
    video_id: str
    word: str = WORD


class MonitorIn(BaseModel):
    word: str = WORD
    zone_id: int
    missing: bool
    minutes: float = Field(ge=0, le=24 * 60)
    from_time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    to_time: str | None = Field(None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[conint(ge=0, le=6)] = Field([], max_length=7)  # 0 is Monday

    @model_validator(mode="after")
    def both_ends(self):
        if bool(self.from_time) != bool(self.to_time):
            raise ValueError("Give both a start and an end time, or neither.")
        return self


def _plain(word: str) -> str:
    return " ".join(word.lower().split())


def _length(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m{seconds:02d}s" if minutes else f"{seconds}s"


class Cancelled(Exception):
    """The scan was removed while it ran."""


def _hit(video, label: str, first: int, last: int, poster: str = "") -> dict:
    """Pictures first to last of a video, as a card with a clip."""
    start, end = first // FPS, max(last // FPS, first // FPS + 1)
    return {"label": label, "camera": video.camera, "clip": f"/moment/{video.id}/{start}/{end}", "poster": poster,
            "video_id": video.id, "start": start,
            "at": (video.started_at + timedelta(seconds=start)).isoformat(timespec="seconds")}


def _thing(video, search_id: int, track: list, label: str, at: int | None = None, offset: int = 0) -> dict:
    """A followed thing as a card; offset is where the track's picture 0 sits in the video.

    "at_box" is the picture it was cut from, taken off again by sift()."""
    number, box = next((p for p in track if at is None or p[0] >= at), track[-1])
    middle = (number if at is None else at) + offset
    poster = f"/seen/{search_id}/{number + offset}?x={box[0]}&y={box[1]}&w={box[2]}&h={box[3]}"
    return _hit(video, label, max(middle - 4, 0), middle + 4, poster) | {"at_box": (number + offset, box[:4])}


def _note(waiting: list[dict | None]) -> str:
    """What a monitor has not been able to check."""
    if not waiting:
        return ""
    count = f"{len(waiting)} video{'s' if len(waiting) > 1 else ''}"
    if any(s is None or s["status"] == "failed" for s in waiting):
        return f"{count} not checked: a scan failed or stopped, press Look to retry"
    total, done = sum(s["total"] for s in waiting), sum(s["done"] for s in waiting)
    return f"{count} still being looked through{f' ({round(100 * done / total)}%)' if total else ''}"


def _apart(cards: list[dict], kept: list[bool]) -> tuple[list[dict], list[dict]]:
    return [c for c, ok in zip(cards, kept) if ok], [c for c, ok in zip(cards, kept) if not ok]


def add_routes(app: FastAPI, store: Store, finder=None, run=None, checker=None) -> tuple[Callable, ...]:
    """Adds the routes; returns what the Ask box needs too: scan, new-video hook, and the second look at finds and at areas."""
    app.state.finder = finder
    # one scan at a time: the model needs the whole machine
    run = run or ThreadPoolExecutor(max_workers=1).submit
    busy, failed = set(), {}  # double-checks queued, and when one last could not run

    def job(search_id: int, video, word: str, stopped=lambda: False):
        writer = Store(store.data_dir)  # its own connection: this runs beside the web requests
        def wanted():
            now = writer.search(search_id)  # ids are reused, so the word and video must still match
            return now if now and (now["video_id"], now["word"]) == (video.id, word) else None

        def progress(frames, total):
            if not wanted():
                raise Cancelled
            if stopped():
                writer.finish_search(search_id, "failed")  # shows as stopped, and Retry carries on
                raise Cancelled
            writer.save_search(search_id, "running", total, frames)

        try:
            if not (now := wanted()) or now["status"] == "done":
                return
            app.state.finder = app.state.finder or load_finder()
            scan(video, word, app.state.finder, progress, writer.search_frames(search_id))
            writer.finish_search(search_id, "done")
        except Cancelled:
            logging.info("Scan %s was removed", search_id)
        except Exception:
            logging.exception("Scan %s failed", search_id)
            writer.finish_search(search_id, "failed")

    def queue(search_id: int, video, word: str) -> None:
        store.finish_search(search_id, "running")
        run(lambda: job(search_id, video, word))

    def look(video, word: str, retry: bool = True) -> int:
        """Start scanning, unless this video was or is being looked through for this word."""
        old = None if retry else next(
            (s for s in store.searches() if s["video_id"] == video.id and s["word"] == word), None)
        if old:
            return old["id"]
        search = store.add_search(video.id, word)
        if search["status"] == "new":
            queue(search["id"], video, word)
        return search["id"]

    def scan_now(video, word: str, db: Store, stopped=lambda: False) -> dict:
        """Scan on the caller's thread, which is already the one that does scans."""
        search = db.add_search(video.id, word)
        if search["status"] != "done":
            db.finish_search(search["id"], "running")
            job(search["id"], video, word, stopped)
        return db.search(search["id"])

    def watch(camera: str) -> None:
        zones = {z["id"] for z in store.zones() if z["camera"] == camera}
        for word in {m["word"] for m in store.monitors() if m["zone_id"] in zones}:
            for video in store.videos(camera):
                look(video, word)

    def cut(video, number: int, box) -> Path:
        x, y, w, h = box
        out = store.data_dir / "frames" / f"{video.id[:12]}-{number}-{x}-{y}-{w}-{h}.jpg"
        return out if out.exists() else frame(video.path, number / FPS, out, box)

    def sift(video, word: str, cards: list[dict], ask: bool = True, db: Store = store) -> tuple[list[bool], str]:
        """Which cards really show the word, and a warning if that could not be asked."""
        kept, warning, asked = [], "", 0
        for card in cards:
            number, box = card.pop("at_box")
            key = f"{video.id}-{number}-{box}"
            ok = db.seen_check(key, word) if checker else True
            if ok is None and not ask:
                warning = PENDING
            elif ok is None and asked >= CHECKS:
                warning = warning or f"Only the first {CHECKS} were double-checked; ask again to check more."
            elif ok is None and not warning:
                asked += 1
                try:
                    ok = checker(cut(video, number, box).read_bytes(), word)
                    db.save_seen_check(key, word, ok)
                except NoModel as error:
                    logging.warning("Finds not double-checked: %s", error)
                    warning = "These are not double-checked: the model on this Mac did not answer."
            kept.append(ok is not False)
        return kept, warning

    def screen(video, search_id: int, word: str, frames: list, area: dict, offset: int = 0, ask: bool = True,
               db: Store = store) -> tuple[list, list[dict], str]:
        """The pictures without what the second look says is something else; offset is where frames[0] sits."""
        if not checker:
            return frames, [], ""
        points = [tuple(p) for p in area["points"]]
        things = [(t, there) for t in follow(frames) if (there := [p for p in t if inside(centre(p[1]), points)])]
        warnings = []

        def rejected(pictures):
            cards = [{"at_box": (number + offset, box[:4])} for number, box in pictures]
            kept, warning = sift(video, word, cards, ask, db)
            warnings.append(warning)
            return [not ok for ok in kept]

        best = [max(there, key=lambda p: p[1][4]) for _, there in things]
        doubted = [i for i, no in enumerate(rejected(best)) if no]
        # one bad picture must not remove a real thing: that would raise a false "missing"
        second = rejected([things[i][1][len(things[i][1]) // 2] for i in doubted])
        gone = [i for i, no in zip(doubted, second) if no]
        boxes = {(number, id(box)) for i in gone for number, box in things[i][0]}
        left = [[box for box in found if (number, id(box)) not in boxes] for number, found in enumerate(frames)]
        cards = [_thing(video, search_id, things[i][0], f"not counted as {word} in {area['name']}", best[i][0], offset)
                 for i in gone if len(things[i][1]) > 1]
        for card in cards:
            card.pop("at_box")
        return left, cards, next((w for w in warnings if w), "")

    def over_line(video, search_id: int, word: str, tracks: list, line: list, db: Store = store) -> list:
        """The crossings of a line, without those the second look has already rejected."""
        over = crossings(tracks, line)
        cards = [_thing(video, search_id, tracks[n], word, at) for at, _, n in over]
        kept, _ = sift(video, word, cards, ask=False, db=db)
        return [o for o, ok in zip(over, kept) if ok]

    app.state.over_line = over_line

    def recheck(video, search_id: int, word: str, area: dict) -> None:
        key = (search_id, area["id"])

        def job():
            writer = Store(store.data_dir)
            try:
                _, _, warning = screen(video, search_id, word, writer.search_frames(search_id), area, db=writer)
                if warning:
                    failed[key] = monotonic()
            except Exception:
                logging.exception("Double-check of search %s failed", search_id)
                failed[key] = monotonic()
            finally:
                busy.discard(key)

        if key not in busy:
            busy.add(key)
            run(job)

    def known_video(video_id: str):
        video = store.video(video_id)
        if not video:
            raise HTTPException(404, "Video not found")
        return video

    def known_search(search_id: int):
        search = store.search(search_id)
        if not search:
            raise HTTPException(404, "Search not found")
        return search

    @app.get("/frame/{video_id}")
    async def picture(video_id: str, at: float = 0):
        video = known_video(video_id)
        at = min(max(at, 0), max(video.duration_s - 1, 0))
        out = store.data_dir / "frames" / f"{video.id[:12]}-{at:.1f}.jpg"
        if not out.exists():
            part = out.with_name(f"{uuid4().hex}.jpg")  # two askers must not write the same file
            await run_in_threadpool(frame, video.path, at, part)
            part.replace(out)
        return FileResponse(out)

    @app.get("/zones")
    async def zones():
        return {"zones": store.zones()}

    @app.post("/zones")
    async def add_zone(body: ZoneIn):
        camera, name = body.camera.strip(), body.name.strip()
        if any(z["camera"] == camera and z["name"].lower() == name.lower() for z in store.zones()):
            raise HTTPException(400, f"{camera} already has a zone called {name}.")
        return {"id": store.add_zone(body.camera.strip(), body.name.strip(), body.points)}

    @app.post("/monitors")
    async def add_monitor(body: MonitorIn):
        area = next((z for z in store.zones() if z["id"] == body.zone_id), None)
        if not area:
            raise HTTPException(404, "Zone not found")
        if len(area["points"]) < 3:
            raise HTTPException(400, "Draw an area (3 or more points); a line has no inside.")
        monitor = store.add_monitor(_plain(body.word), area["id"], body.missing, body.minutes,
                                    body.from_time, body.to_time, body.days)
        watch(area["camera"])
        return {"id": monitor}

    @app.delete("/monitors/{monitor_id}")
    async def remove_monitor(monitor_id: int):
        store.remove_monitor(monitor_id)
        return {}

    # ponytail: alerts are worked out from the stored scans on every read; keep a table once something sends them
    def current_alerts() -> dict:
        zones = {z["id"]: z for z in store.zones()}
        searches = {(s["video_id"], s["word"]): s for s in store.searches()}
        monitors, hits, doubtful = [], [], []
        for monitor in store.monitors():
            area, word = zones[monitor["zone_id"]], monitor["word"]
            state = f"missing from {area['name']}" if monitor["missing"] else f"in {area['name']}"
            waiting, pending, unchecked = [], 0, False
            for video in store.videos(area["camera"]):
                search = searches.get((video.id, word))
                if not search or search["status"] != "done":
                    waiting.append(search)
                    continue
                stored = store.search_frames(search["id"])
                frames, left_out, warning = screen(video, search["id"], word, stored, area, ask=False)
                key = (search["id"], area["id"])
                if warning == PENDING and monotonic() - failed.get(key, -RETRY) >= RETRY:
                    recheck(video, search["id"], word, area)
                    frames, left_out, warning = screen(video, search["id"], word, stored, area, ask=False)
                    if warning == PENDING and key not in failed:
                        pending += 1
                        continue
                unchecked |= bool(warning)
                doubtful += left_out
                spans = occupied(frames, [tuple(p) for p in area["points"]], BRIDGE)
                if monitor["missing"]:
                    spans = empty(spans, len(frames))
                spans = within(video.started_at, spans, monitor, FPS)
                hits += [_hit(video, f"{word} {state} for {_length((b - a) / FPS)}", a, b)
                         for a, b in spans if (b - a) / FPS >= monitor["minutes"] * 60]
            notes = [_note(waiting), f"{pending} video(s) {PENDING}" if pending else "",
                     "not double-checked: the model on this Mac did not answer" if unchecked else ""]
            monitors.append(monitor | {"zone": area["name"], "camera": area["camera"],
                                       "note": "; ".join(n for n in notes if n)})
        return {"monitors": monitors, "hits": hits[:SHOW], "doubtful": doubtful[:SHOW]}

    @app.get("/alerts")
    async def alerts():
        return current_alerts()

    @app.delete("/zones/{zone_id}")
    async def remove_zone(zone_id: int):
        store.remove_zone(zone_id)
        return {}

    @app.post("/searches")
    async def start(body: SearchIn):
        return {"id": look(known_video(body.video_id), _plain(body.word))}

    @app.get("/searches")
    async def searches():
        return {"searches": store.searches()}

    @app.delete("/searches/{search_id}")
    async def remove_search(search_id: int):
        store.remove_search(search_id)
        return {}

    def measure(video, search_id: int, word: str, zone: int | None, db: Store = store) -> dict:
        """What a scan found, over the whole picture or against one zone."""
        frames = db.search_frames(search_id)
        tracks = follow(frames)
        doubtful, warning, most = [], "", {}

        if zone is None:
            seen = [n for n, t in enumerate(tracks) if len(t) >= 4]
            cards = [_thing(video, search_id, tracks[n], word) for n in seen]
            kept, warning = sift(video, word, cards, db=db)
            hits, doubtful = _apart(cards, kept)
            at_once = Counter(number for n, ok in zip(seen, kept) if ok for number, _ in tracks[n])
            most = {"most": max(at_once.values(), default=0)}
            text = f"About {len(hits)} separate {word} sightings. One thing lost and found again counts twice."
        else:
            drawn = next((z for z in db.zones() if z["id"] == zone and z["camera"] == video.camera), None)
            if not drawn:
                raise HTTPException(404, "No such zone on this camera")
            points, name = [tuple(p) for p in drawn["points"]], drawn["name"]
            if len(points) == 2:
                over = crossings(tracks, points)
                cards = [_thing(video, search_id, tracks[n], f"{word} crossing {name}", at) for at, _, n in over]
                kept, warning = sift(video, word, cards, db=db)
                hits, doubtful = _apart(cards, kept)
                over = [o for o, ok in zip(over, kept) if ok]
                ways = sum(way > 0 for _, way, _ in over), sum(way < 0 for _, way, _ in over)
                text = (f"About {len(over)} {word} crossed {name} ({max(ways)} one way, {min(ways)} the other). "
                        "Check the pictures: other things can be taken for it.")
            else:
                frames, doubtful, warning = screen(video, search_id, word, frames, drawn, db=db)
                there = occupied(frames, points, BRIDGE)
                gaps = empty(there, len(frames))
                longest = max(gaps, key=lambda g: g[1] - g[0], default=(0, 0))
                text = (f"{word} in {name}: {_length(sum(b - a for a, b in there) / FPS)} of "
                        f"{_length(len(frames) / FPS)}; longest empty stretch {_length((longest[1] - longest[0]) / FPS)}.")
                hits = [_hit(video, f"{word} in {name} for {_length((b - a) / FPS)}", a, b) for a, b in there]
                if gaps:
                    hits.insert(0, _hit(video, f"empty for {_length((longest[1] - longest[0]) / FPS)}", *longest))
        if doubtful:
            text += f" {len(doubtful)} more looked like something else and are listed apart."
        return {"text": f"{text} {warning}".strip(), "hits": hits[:SHOW], "doubtful": doubtful[:SHOW]} | (most or {})

    @app.get("/searches/{search_id}")
    async def result(search_id: int, zone: int | None = None):
        search = known_search(search_id)
        found = measure(known_video(search["video_id"]), search_id, search["word"], zone)
        if search["status"] != "done":
            found["text"] = (f"Not finished ({search['done']} of {search['total']} pictures), "
                             f"so this covers only the start. {found['text']}")
        return found


    @app.get("/video/{video_id}")
    async def whole(video_id: str):
        return FileResponse(known_video(video_id).path, media_type="video/mp4")

    @app.get("/searches/{search_id}/play")
    async def play(search_id: int):
        """What to draw over the video: each thing's boxes over time, and what every zone saw of them."""
        search = known_search(search_id)
        video, word = known_video(search["video_id"]), search["word"]
        frames = store.search_frames(search_id)
        note = ""
        if search["status"] == "done":
            everywhere = {"id": 0, "name": "the picture", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}
            stored = frames
            frames, _, warning = screen(video, search_id, word, stored, everywhere, ask=False)
            key = (search_id, 0)
            if warning == PENDING and monotonic() - failed.get(key, -RETRY) >= RETRY:
                recheck(video, search_id, word, everywhere)
                frames, _, warning = screen(video, search_id, word, stored, everywhere, ask=False)
            if warning:
                note = warning if key not in failed else "not double-checked: the model on this Mac did not answer"
        tracks = [t for t in follow(frames) if len(t) > 1]  # one picture alone is likely wrong
        zones = []
        for drawn in (z for z in store.zones() if z["camera"] == video.camera):
            points, name = [tuple(p) for p in drawn["points"]], drawn["name"]
            if len(points) == 2:
                over = over_line(video, search_id, word, tracks, points)
                text, marks = f"{len(over)} crossed {name}", [at / FPS for at, _, _ in over]
            else:
                there = occupied(frames, points, BRIDGE)
                text = f"in {name} {_length(sum(b - a for a, b in there) / FPS)} of {_length(len(frames) / FPS)}"
                marks = [a / FPS for a, _ in there]
            zones.append({"name": name, "text": text, "marks": marks})
        return {"word": word, "fps": FPS, "note": note, "zones": zones,
                "tracks": [[[number, *box[:4]] for number, box in track] for track in tracks]}

    @app.get("/seen/{search_id}/{number}")
    async def seen(search_id: int, number: int, x: float, y: float, w: float, h: float):
        video = known_video(known_search(search_id)["video_id"])
        if not (0 <= number <= video.duration_s * FPS and all(-0.01 <= v <= 1.01 for v in (x, y, w, h))):
            raise HTTPException(404, "Picture not found")
        out = store.data_dir / "frames" / f"{video.id[:12]}-{number}-{x}-{y}-{w}-{h}-marked.jpg"
        if not out.exists():
            part = out.with_name(f"{uuid4().hex}.jpg")
            await run_in_threadpool(frame, video.path, number / FPS, part, mark=(x, y, w, h))
            part.replace(out)
        return FileResponse(out)

    @app.get("/moment/{video_id}/{start}/{end}")
    async def moment(video_id: str, start: int, end: int):
        video = known_video(video_id)
        if not 0 <= start < end <= video.duration_s + 5:
            raise HTTPException(404, "Footage not found")
        path = cut_clip(video, start, end, store.data_dir / "clips", f"{video.id[:12]}-t{start}-{end}")
        return FileResponse(path, media_type="video/mp4")

    for search in store.searches():  # scans a restart cut off carry on
        if search["status"] in ("new", "running") and (video := store.video(search["video_id"])):
            queue(search["id"], video, search["word"])

    app.state.agent_tools = (run, scan_now, measure)
    app.state.current_alerts = current_alerts
    return look, watch, sift, screen
