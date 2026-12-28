"""A filled question form, worked out from what scans found and the drawn zones."""
import re
from datetime import datetime, time

from vs.count import BRIDGE, _apart, _hit, _length, _note, _thing
from vs.find import FPS
from vs.form import Form
from vs.query import DURATION
from vs.store import Store, Video
from vs.zones import crossings, empty, follow, occupied

SHOW = 50
MOVED = re.compile(r"cross|pass|went|go(es|ing)?\b|gone|through|enter|left|leav|came|come|mov|roll|exit", re.I)


def _say(form: Form) -> str:
    what = {"crossed": f"count {form.thing} crossing {form.zone or 'a line'}",
            "there": f"time with {form.thing} in {form.zone or 'an area'}",
            "missing": f"time with no {form.thing} in {form.zone or 'an area'}",
            "seen": f"find {form.thing}"}[form.ask]
    clock = f" from {form.start}" if form.start else ""
    return f"Read as: {what}{clock}{f' until {form.end}' if form.end else ''}."


def _window(video: Video, form: Form, count: int) -> tuple[int, int]:
    """The pictures inside the asked time of day. ponytail: a video running past midnight is cut at midnight."""
    def number(clock: str) -> int:
        at = datetime.combine(video.started_at.date(), time.fromisoformat(clock))
        return int((at - video.started_at).total_seconds() * FPS)
    first = max(number(form.start), 0) if form.start else 0
    return first, min(number(form.end), count) if form.end else count


def _word(thing: str, known: set[str]) -> str:
    if thing in ("people", "persons"):
        return "person"
    return next((w for w in (thing, thing.removesuffix("s"), thing.removesuffix("es")) if w in known), thing)


def answer(store: Store, look, sift, screen, form: Form, question: str,
           video_id: str | None = None, retry: bool = True) -> dict | None:
    """None hands the question to the people pipeline."""
    if form.ask == "cannot":
        return {"text": "Cannot tell. I can count things crossing a line, time how long something is in an area "
                        "or missing from it, and find things by name.", "hits": []}
    if form.ask == "people":
        return None
    if form.ask == "crossed" and not MOVED.search(question):  # the small model reads every count as a crossing
        form = Form("seen", form.thing, None, form.start, form.end)
    if form.ask == "there" and not form.zone:
        form = Form("seen", form.thing, None, form.start, form.end)
    thing = _word(form.thing, {s["word"] for s in store.searches()})
    if thing == "person" and not form.zone and form.ask != "missing":
        return None  # people are already followed
    form = Form(form.ask, thing, form.zone, form.start, form.end)
    read = _say(form) if thing else ""

    def reply(text: str, hits=()) -> dict:
        return {"text": f"{read} {text}".strip(), "hits": list(hits)[:SHOW]}

    if len(thing) < 2:
        return reply("Cannot tell which thing you mean.")
    zones = [z for z in store.zones() if z["name"] == form.zone]
    if form.ask == "crossed":
        zones = [z for z in zones if len(z["points"]) == 2]
        if not zones:
            return reply("Draw a line in the Zones tab and name it, then ask using that name.")
    elif form.ask != "seen":
        zones = [z for z in zones if len(z["points"]) > 2]
        if not zones:
            return reply("Draw an area in the Zones tab and name it, then ask using that name.")

    places = ([(video, None) for video in store.videos()] if form.ask == "seen"
              else [(video, z) for z in zones for video in store.videos(z["camera"])])
    places = [(v, z) for v, z in places if (w := _window(v, form, int(v.duration_s * FPS)))[0] < w[1]]
    if not places:
        return reply("No footage for that time.")
    places = [(v, z) for v, z in places if video_id in (None, v.id)]
    if not places:
        return reply("That zone is on another camera. Choose all videos, or pick a video from that camera.")
    searches = [look(video, thing, retry) for video, _ in places]
    found = {s["id"]: s for s in store.searches()}
    waiting = [found[i] for i in searches if found[i]["status"] != "done"]
    pending = any(s["status"] in ("new", "running") for s in waiting)
    if len(waiting) == len(places):
        start = f"Looking through {len(places)} video{'s' if len(places) > 1 else ''} for {thing}. " if pending else ""
        return reply(f"{start}{_note(waiting)}.") | {"pending": pending}

    texts, hits, doubtful, warnings = [], [], [], set()
    asked = DURATION.search(question)
    at_least = float(asked[1]) * {"h": 3600, "m": 60, "s": 1}[asked[2].lower()] if asked else 0
    for (video, zone), search_id in zip(places, searches):
        if found[search_id]["status"] != "done":
            continue
        frames = store.search_frames(search_id)
        first, last = _window(video, form, len(frames))
        frames = frames[first:last]
        when = f"{video.camera} {video.started_at:%d %b %H:%M}"
        if form.ask in ("crossed", "seen"):
            tracks = follow(frames)
            if form.ask == "crossed":
                over = crossings(tracks, [tuple(p) for p in zone["points"]])
                cards = [_thing(video, search_id, tracks[n], f"{thing} crossing {form.zone}", at, first)
                         for at, _, n in over]
                kept, warning = sift(video, thing, cards)
                over = [o for o, ok in zip(over, kept) if ok]
                ways = sum(way > 0 for _, way, _ in over), sum(way < 0 for _, way, _ in over)
                texts.append(f"About {len(over)} {thing} crossed {form.zone} "
                             f"({max(ways)} one way, {min(ways)} the other) on {when}.")
            else:
                cards = [_thing(video, search_id, t, thing, None, first) for t in tracks if len(t) >= 4]
                kept, warning = sift(video, thing, cards)
                texts.append(f"About {sum(kept)} {thing} sightings on {when}.")
            right, wrong = _apart(cards, kept)
            hits += right
            doubtful += wrong
            warnings.add(warning)
            continue
        frames, wrong, warning = screen(video, search_id, thing, frames, zone, first)
        doubtful += wrong
        warnings.add(warning)
        there = occupied(frames, [tuple(p) for p in zone["points"]], BRIDGE)
        spans = empty(there, len(frames)) if form.ask == "missing" else there
        long = [(a, b) for a, b in spans if (b - a) / FPS >= at_least]
        longest = _length(max((b - a for a, b in spans), default=0) / FPS)
        if form.ask == "missing" and not spans:
            texts.append(f"{form.zone} was never without a {thing} on {when}.")
        elif at_least and not long:
            texts.append(f"No stretch of {_length(at_least)} or more on {when}; longest {longest}.")
        elif form.ask == "missing":
            texts.append(f"{form.zone} had no {thing}: longest {longest}, {len(long)} such stretch(es), on {when}.")
        else:
            total = _length(sum(b - a for a, b in there) / FPS)
            texts.append(f"{thing} in {form.zone}: {total} of {_length(len(frames) / FPS)} on {when}.")
        state = f"missing from {form.zone}" if form.ask == "missing" else f"in {form.zone}"
        hits += [_hit(video, f"{thing} {state} for {_length((b - a) / FPS)}", first + a, first + b)
                 for a, b in long]
    if waiting:
        texts.append(f"{_note(waiting)}.")
    if doubtful:
        texts.append(f"{len(doubtful)} more looked like something else and are listed apart.")
    texts += sorted(w for w in warnings if w)
    return reply(" ".join(texts), hits) | {"doubtful": doubtful[:SHOW], "pending": pending}
