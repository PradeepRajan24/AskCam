import re
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

import numpy as np

from vs.join import doubtful, same_people
from vs.store import Store, Track, Video
from vs.worker_api import LABELS, VEHICLES, Verdict, Worker

CHECK_TOP, SHOW_TOP = 20, 5
CHECK_BATCH = 8  # entries the pod answers in one go
# these need everyone checked; the parser sometimes treats them as "show me a few"
EVERYONE = re.compile(r"\b(how many|any ?one|any ?body|every ?one|no ?body|no one)\b|^\s*who\b", re.IGNORECASE)


@dataclass(frozen=True)
class Hit:
    track: Track
    video: Video
    at: datetime
    verdict: Verdict | None = None
    score: float = 0.0


@dataclass(frozen=True)
class Answer:
    text: str
    hits: list[Hit] = field(default_factory=list)
    checked: int = 0
    unclear: list[Hit] = field(default_factory=list)
    query_id: str = ""


def ask(store: Store, worker: Worker, question: str, today: date) -> Answer:
    plan = worker.parse(question, today, sorted({v.camera for v in store.videos()}))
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


def _people(hits: list[Hit], weak: set[str]) -> str:
    solid = [h.track for h in hits if h.track.id not in weak and h.track.label == "person"]
    groups = len(same_people(solid))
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
    chosen = store.track(track_id)
    by_id = {v.id: v for v in store.videos(indexed=True)}
    vector = "image_vec" if chosen.person_vec is None else "person_vec"  # never mix the two kinds of score
    hits = [
        Hit(t, by_id[t.video_id], by_id[t.video_id].started_at + timedelta(seconds=t.start_s),
            score=_cosine(getattr(chosen, vector), getattr(t, vector)))
        for t in store.tracks(list(by_id), chosen.label) if t.id != chosen.id and getattr(t, vector) is not None
    ]
    return sorted(hits, key=lambda h: -h.score)[:limit]
