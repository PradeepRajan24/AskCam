import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from vs.media import probe

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(
  id TEXT PRIMARY KEY, camera TEXT NOT NULL, path TEXT NOT NULL,
  started_at TEXT NOT NULL, duration_s REAL NOT NULL, indexed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tracks(
  id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id), label TEXT NOT NULL,
  start_s REAL NOT NULL, end_s REAL NOT NULL, crops TEXT NOT NULL, image_vec BLOB NOT NULL,
  boxes TEXT NOT NULL);
"""


@dataclass(frozen=True)
class Video:
    id: str
    camera: str
    path: Path
    started_at: datetime
    duration_s: float
    indexed: bool


@dataclass(frozen=True)
class Track:
    id: str
    video_id: str
    label: str
    start_s: float
    end_s: float
    crops: list[Path]
    image_vec: np.ndarray
    boxes: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)


def _video(row) -> Video:
    return Video(row[0], row[1], Path(row[2]), datetime.fromisoformat(row[3]), row[4], bool(row[5]))


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.data_dir / "index.db", check_same_thread=False)
        self.db.executescript(SCHEMA)

    def add_video(self, path: Path, camera: str, started_at: datetime) -> Video:
        path = Path(path).resolve()
        duration = probe(path)
        with path.open("rb") as handle:
            video_id = hashlib.file_digest(handle, "sha256").hexdigest()
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO videos(id, camera, path, started_at, duration_s) VALUES(?,?,?,?,?)",
                (video_id, camera, str(path), started_at.isoformat(), duration),
            )
        return self.video(video_id)

    def video(self, video_id: str) -> Video | None:
        row = self.db.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
        return _video(row) if row else None

    def videos(self, camera=None, start=None, end=None, indexed=None) -> list[Video]:
        found = [_video(r) for r in self.db.execute("SELECT * FROM videos ORDER BY started_at")]
        return [
            v for v in found
            if (camera is None or v.camera == camera)
            and (start is None or v.started_at + timedelta(seconds=v.duration_s) >= start)
            and (end is None or v.started_at <= end)
            and (indexed is None or v.indexed == indexed)
        ]

    def save_tracks(self, video_id: str, tracks: list[Track]) -> None:
        with self.db:
            self.db.execute("DELETE FROM tracks WHERE video_id = ?", (video_id,))
            self.db.executemany(
                "INSERT INTO tracks VALUES(?,?,?,?,?,?,?,?)",
                [(t.id, t.video_id, t.label, t.start_s, t.end_s,
                  json.dumps([str(c) for c in t.crops]),
                  np.asarray(t.image_vec, dtype=np.float32).tobytes(),
                  json.dumps(t.boxes)) for t in tracks],
            )
            self.db.execute("UPDATE videos SET indexed = 1 WHERE id = ?", (video_id,))

    def tracks(self, video_ids: list[str], label: str | None = None) -> list[Track]:
        marks = ",".join("?" * len(video_ids))
        sql = f"SELECT * FROM tracks WHERE video_id IN ({marks})"
        args = list(video_ids)
        if label:
            sql += " AND label = ?"
            args.append(label)
        return [self._track(r) for r in self.db.execute(sql + " ORDER BY video_id, start_s", args)]

    def track(self, track_id: str) -> Track | None:
        row = self.db.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
        return self._track(row) if row else None

    def _track(self, row) -> Track:
        return Track(
            row[0], row[1], row[2], row[3], row[4],
            [Path(c) for c in json.loads(row[5])],
            np.frombuffer(row[6], dtype=np.float32),
            {int(k): tuple(v) for k, v in json.loads(row[7]).items()},
        )
