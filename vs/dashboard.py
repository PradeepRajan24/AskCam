"""One screen of numbers worked out from the scans already done."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta

from fastapi import FastAPI

from vs.count import BRIDGE
from vs.find import FPS
from vs.store import Store
from vs.zones import follow, occupied

EVERYWHERE = {"name": "the picture", "points": [[0, 0], [1, 0], [1, 1], [0, 1]]}


def by_hour(scans: list[tuple[datetime, str, list]]) -> list[dict]:
    """For each clock hour: how long was watched, and how many of each thing were visible on average."""
    pictures, boxes = defaultdict(lambda: defaultdict(set)), defaultdict(Counter)
    for started, word, frames in scans:
        for number, found in enumerate(frames):
            at = started + timedelta(seconds=number / FPS)
            pictures[at.hour][word].add((started, number))
            boxes[at.hour][word] += len(found)
    return [{"hour": hour,
             "watched": round(len(set().union(*words.values())) / FPS),
             "average": {word: round(boxes[hour][word] / len(seen), 2) for word, seen in words.items()}}
            for hour, words in sorted(pictures.items())]


def add_dashboard_route(app: FastAPI, store: Store, screen, over_line) -> None:
    @app.get("/dashboard")
    async def dashboard(day: str | None = None):
        all_videos = store.videos()
        videos = {v.id: v for v in all_videos if day in (None, f"{v.started_at:%Y-%m-%d}")}
        zones = store.zones()
        seen, lines, areas, scans = [], Counter(), {}, []
        for search in store.searches():
            video = videos.get(search["video_id"])
            if not video or search["status"] != "done":
                continue
            word = search["word"]
            # what the second look already rejected is left out; nothing new is asked here
            frames, _, _ = screen(video, search["id"], word, store.search_frames(search["id"]), EVERYWHERE, ask=False)
            tracks = [t for t in follow(frames) if len(t) > 1]
            scans.append((video.started_at, word, frames))
            seen.append({"video_id": video.id, "camera": video.camera, "word": word,
                         "at": video.started_at.isoformat(timespec="seconds"),
                         "most": max(Counter(number for track in tracks for number, _ in track).values(), default=0)})
            for drawn in (z for z in zones if z["camera"] == video.camera):
                points, key = [tuple(p) for p in drawn["points"]], (video.camera, drawn["name"], word)
                if len(points) == 2:
                    lines[key] += len(over_line(video, search["id"], word, tracks, points))
                else:
                    there, of = areas.get(key, (0, 0))
                    areas[key] = (there + sum(b - a for a, b in occupied(frames, points, BRIDGE)), of + len(frames))
        return {
            "days": sorted({f"{v.started_at:%Y-%m-%d}" for v in all_videos}),
            "totals": {"videos": len(videos), "seconds": round(sum(v.duration_s for v in videos.values()))},
            "things": sorted({row["word"] for row in seen}),
            "seen": seen,
            "lines": [{"camera": c, "zone": z, "word": w, "crossed": n} for (c, z, w), n in sorted(lines.items())],
            "areas": [{"camera": c, "zone": z, "word": w, "seconds": round(a / FPS), "of": round(b / FPS)}
                      for (c, z, w), (a, b) in sorted(areas.items())],
            "hours": by_hour(scans),
        }
