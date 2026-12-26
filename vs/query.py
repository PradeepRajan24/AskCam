import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

import numpy as np

from vs.join import doubtful, same_people, together
from vs.seats import Empty, longest_gaps
from vs.store import Store, Track, Video
from vs.worker_api import LABELS, VEHICLES, Plan, Verdict, Worker, WorkerUnavailable

CHECK_TOP, SHOW_TOP = 20, 5
CHECK_BATCH = 8  # entries the pod answers in one go
# these need everyone checked; the parser sometimes treats them as "show me a few"
EVERYONE = re.compile(r"\b(how many|any ?one|any ?body|every ?one|no ?body|no one)\b|^\s*who\b", re.IGNORECASE)
SEAT = re.compile(r"\b(seats?|chairs?|desks?)\b", re.IGNORECASE)
AWAY = re.compile(r"\b(empty|vacant|unoccupied|away|left|not (in|at|on)|(is|was|are|were)n'?t (in|at|on))\b", re.IGNORECASE)
DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*(h|m|s)(?:ours?|rs?|inutes?|ins?|econds?|ecs?)?\b", re.IGNORECASE)
DEFAULT_EMPTY_S = 300
LIKELY = 0.94  # CLIP-ReID score; under 1 different pair in 100 on office crops passes it
# ponytail: fitted on one office camera (mixed searches 11-16%, clean 3-10%); gives false alarms and misses
ALIKE, CROWDED, ENOUGH = 0.92, 0.10, 20  # score, share of the day's clear sightings, fewest to judge by
MIN_TALL = 15  # percent of frame height; smaller figures matched at random


@dataclass(frozen=True)
class Hit:
    track: Track
    video: Video
    at: datetime
    verdict: Verdict | None = None
    score: float = 0.0
    likely: bool = False
    unsure: bool = False  # likely, but so are too many others to trust it


@dataclass(frozen=True)
class Answer:
    text: str
    hits: list[Hit] = field(default_factory=list)
    checked: int = 0
    unclear: list[Hit] = field(default_factory=list)
    query_id: str = ""
    spans: list[Empty] = field(default_factory=list)


def ask(store: Store, worker: Worker, question: str, today: date) -> Answer:
    try:
        plan = worker.parse(question, today, sorted({v.camera for v in store.videos()}))
    except WorkerUnavailable:
        if not _about_seats(question):
            raise
        plan = Plan("every")  # seats need no pod; without it the whole footage is searched
    if plan.kind == "examples" and EVERYONE.search(question):
        plan = replace(plan, kind="every")
    query_id = store.save_query(question, plan)
    return rerun(store, worker, query_id)


def rerun(store: Store, worker: Worker, query_id: str) -> Answer:
    question, plan = store.query(query_id)
    videos = store.videos(plan.camera, plan.start, plan.end)
    if not videos:
        return Answer("No footage for that time or camera.", query_id=query_id)
    by_id = {v.id: v for v in videos if v.indexed}
    if _about_seats(question):
        return _seats(store, question, plan, list(by_id.values()), query_id)
    hits = []
    if plan.subject == "vehicle":
        labels = VEHICLES
    elif plan.subject in LABELS:
        labels = (plan.subject,)
    else:  # an "every" question must never skip people or judge cars because of the parser's wording
        labels = ("person",) if plan.kind == "every" else LABELS
    for track in (t for t in store.tracks(list(by_id)) if t.label in labels):
        video = by_id[track.video_id]
        at = video.started_at + timedelta(seconds=track.start_s)
        until = video.started_at + timedelta(seconds=track.end_s)
        if (plan.start is None or until >= plan.start) and (plan.end is None or at <= plan.end):
            hits.append(Hit(track, video, at))
    hits.sort(key=lambda h: h.at)
    weak = doubtful([h.track for h in hits])

    checked, unclear = 0, []
    if plan.kind == "timeline":
        counts = Counter(h.track.label for h in hits if h.track.id not in weak)
        summary = ", ".join(f"{n} {label}" for label, n in counts.most_common()) or "0"
        text = f"Activity: {summary} appearances{_brief(hits, weak)}." if hits else "Not found in the indexed footage."
    else:
        condition = plan.condition or question
        if plan.kind == "examples":
            query = np.asarray(worker.embed_text(f"{plan.subject or ''} {'not ' if plan.negate else ''}{condition}".strip()))
            hits = sorted(
                (Hit(h.track, h.video, h.at, score=_cosine(query, h.track.image_vec)) for h in hits),
                key=lambda h: -h.score,
            )[:CHECK_TOP]
        judged = _judge(store, worker, hits, condition, plan.negate)
        checked = len(judged)
        unclear = [h for h in judged if h.verdict == "cant_tell"]
        hits = [h for h in judged if h.verdict == "yes"]
        hits.sort(key=lambda h: h.track.id in weak)  # solid sightings first
        matched = sum(h.track.id not in weak for h in hits)
        brief = _people(hits, weak) + _brief(hits, weak)
        if plan.kind == "examples":
            hits = hits[:SHOW_TOP]
        lead = f"{matched} match{brief}." if hits else "Not found in the indexed footage."
        if not checked:
            who = "vehicle" if labels == VEHICLES else labels[0] if len(labels) == 1 else "person or vehicle"
            lead = f"No {who} appearances in the footage searched."
        text = f"{lead} Checked {checked} appearances; {len(unclear)} could not be judged."
        if plan.kind == "every":
            text += " Anyone the detector missed is not counted."
    text += _searched([v for v in videos if v.indexed], plan.start, plan.end)
    waiting = [v.path.name for v in videos if not v.indexed]
    if waiting:
        text += f" Not indexed yet: {', '.join(waiting)}."
    return Answer(text, hits, checked, unclear, query_id)


def _about_seats(question: str) -> bool:
    return bool(SEAT.search(question) and AWAY.search(question))


def _length(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}m{seconds:02d}s" if minutes and seconds else f"{minutes}m" if minutes else f"{seconds}s"


def empty_seats(store: Store, videos: list[Video], min_s: float, start=None, end=None) -> tuple[list[Empty], float]:
    """Stretches of at least min_s inside the time window, and the longest stretch seen at all."""
    gaps = [
        g for video in videos for g in longest_gaps(store, video)
        if (start is None or video.started_at + timedelta(seconds=g.end) >= start)
        and (end is None or video.started_at + timedelta(seconds=g.start) <= end)
    ]
    return [g for g in gaps if g.end - g.start >= min_s], max((g.end - g.start for g in gaps), default=0)


def _seats(store: Store, question: str, plan: Plan, videos: list[Video], query_id: str) -> Answer:
    asked = DURATION.search(question)
    min_s = float(asked[1]) * {"h": 3600, "m": 60, "s": 1}[asked[2].lower()] if asked else DEFAULT_EMPTY_S
    spans, longest = empty_seats(store, videos, min_s, plan.start, plan.end)
    if spans:
        text = f"{len(spans)} seat{' was' if len(spans) == 1 else 's were'} empty for {_length(min_s)} or more."
    elif videos and all(v.duration_s < min_s for v in videos):
        text = f"The footage searched is shorter than {_length(min_s)}, so it cannot show that."
    else:
        text = f"No seat was empty for {_length(min_s)} or more. Longest: {_length(longest)}."
    text += " This is about seats, not who sits in them." + _searched(videos, plan.start, plan.end)
    return Answer(text, query_id=query_id, spans=spans)


def _people(hits: list[Hit], weak: set[str]) -> str:
    days: dict[date, list[Track]] = {}  # clothes mean nothing on another day
    for h in hits:
        if h.track.id not in weak and h.track.label == "person":
            days.setdefault(h.at.date(), []).append(h.track)
    solid = [t for tracks in days.values() for t in tracks]
    groups = sum(len(same_people(tracks)) for tracks in days.values())
    if groups == len(solid):
        return ""
    return f", which look like about {groups} different {'person' if groups == 1 else 'people'}"


def _brief(hits: list[Hit], weak: set[str]) -> str:
    count = sum(h.track.id in weak for h in hits)
    return f", plus {count} brief or partial sighting{'s' if count > 1 else ''}" if count else ""


def _searched(videos: list[Video], start: datetime | None, end: datetime | None) -> str:
    spans = []
    for video in videos:
        first = video.started_at
        last = first + timedelta(seconds=video.duration_s)
        first, last = max(first, start or first), min(last, end or last)
        spans.append(f"{video.camera} {first:%Y-%m-%d %H:%M:%S} to {last:%H:%M:%S}")
    more = f" and {len(spans) - 3} more" if len(spans) > 3 else ""
    return f" Searched: {', '.join(spans[:3])}{more}." if spans else ""


def _judge(store: Store, worker: Worker, hits: list[Hit], condition: str, negate: bool) -> list[Hit]:
    verdicts = {h.track.id: store.verdict(h.track.id, condition) for h in hits}
    waiting = [h for h in hits if verdicts[h.track.id] is None]
    for start in range(0, len(waiting), CHECK_BATCH):
        batch = waiting[start:start + CHECK_BATCH]
        answered = worker.check([[c.read_bytes() for c in h.track.crops] for h in batch], condition)
        for hit, verdict in zip(batch, answered, strict=True):
            store.save_verdict(hit.track.id, condition, verdict)  # saved per batch, so a retry resumes here
            verdicts[hit.track.id] = verdict
    flipped = {"yes": "no", "no": "yes"}
    return [
        Hit(h.track, h.video, h.at,
            flipped.get(verdicts[h.track.id], "cant_tell") if negate else verdicts[h.track.id], h.score)
        for h in hits
    ]


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(a @ b / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1.0))


def similar(store: Store, track_id: str, limit: int = 10) -> list[Hit]:
    """Entries that look like the chosen one; the likely ones first, then the next best."""
    chosen = store.track(track_id)
    by_id = {v.id: v for v in store.videos(indexed=True)}
    vector = "image_vec" if chosen.person_vec is None else "person_vec"  # never mix the two kinds of score
    hits = sorted(
        (Hit(t, by_id[t.video_id], by_id[t.video_id].started_at + timedelta(seconds=t.start_s),
             score=_cosine(getattr(chosen, vector), getattr(t, vector)))
         for t in store.tracks(list(by_id), chosen.label) if t.id != chosen.id and getattr(t, vector) is not None),
        key=lambda h: -h.score)
    day = by_id[chosen.video_id].started_at.date()  # clothes mean nothing on another day
    same = [chosen]  # best first, so a better match blocks a worse one that was on screen with it
    if vector == "person_vec" and _tall(chosen):
        for i, hit in enumerate(hits):
            if hit.score >= LIKELY and hit.at.date() == day and _tall(hit.track) and not any(together(hit.track, t) for t in same):
                same.append(hit.track)
                hits[i] = replace(hit, likely=True)
        clear = [h for h in hits if h.at.date() == day and _tall(h.track)]
        if len(clear) >= ENOUGH and sum(h.score >= ALIKE for h in clear) > CROWDED * len(clear):
            hits = [replace(h, unsure=h.likely) for h in hits]
    likely = [h for h in hits if h.likely]
    return likely + [h for h in hits if not h.likely][:max(limit - len(likely), 0)]


def _tall(track: Track) -> bool:
    return not track.boxes or float(np.median([box[3] for box in track.boxes.values()])) >= MIN_TALL
