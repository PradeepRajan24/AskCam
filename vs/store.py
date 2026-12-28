import hashlib
import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from vs.media import probe
from vs.worker_api import Plan, Verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(
  id TEXT PRIMARY KEY, camera TEXT NOT NULL, path TEXT NOT NULL,
  started_at TEXT NOT NULL, duration_s REAL NOT NULL, indexed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS tracks(
  id TEXT PRIMARY KEY, video_id TEXT NOT NULL REFERENCES videos(id), label TEXT NOT NULL,
  start_s REAL NOT NULL, end_s REAL NOT NULL, crops TEXT NOT NULL, image_vec BLOB NOT NULL,
  boxes TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS zone_monitors(
  id INTEGER PRIMARY KEY, word TEXT NOT NULL, zone_id INTEGER NOT NULL, missing INTEGER NOT NULL, minutes REAL NOT NULL);
CREATE TABLE IF NOT EXISTS zones(id INTEGER PRIMARY KEY, camera TEXT NOT NULL, name TEXT NOT NULL, points TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS searches(
  id INTEGER PRIMARY KEY, video_id TEXT NOT NULL, word TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
  total INTEGER NOT NULL DEFAULT 0, frames TEXT NOT NULL DEFAULT '[]', UNIQUE(video_id, word));
CREATE TABLE IF NOT EXISTS seen_checks(
  picture TEXT NOT NULL, word TEXT NOT NULL, ok INTEGER NOT NULL, PRIMARY KEY(picture, word));
CREATE TABLE IF NOT EXISTS agents(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, job TEXT NOT NULL, video_ids TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id INTEGER NOT NULL, name TEXT NOT NULL, job TEXT NOT NULL, video_ids TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', steps TEXT NOT NULL DEFAULT '[]', report TEXT NOT NULL DEFAULT '',
  proof TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS api_keys(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, starts TEXT NOT NULL,
  made TEXT NOT NULL, used TEXT);
CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sent(mark TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS cameras(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, url TEXT NOT NULL,
  minutes INTEGER NOT NULL, keep_hours INTEGER NOT NULL, is_on INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS summaries(video_id TEXT PRIMARY KEY, text TEXT NOT NULL, by TEXT NOT NULL, made TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS queries(id TEXT PRIMARY KEY, question TEXT NOT NULL, plan TEXT NOT NULL);
-- ponytail: the table is named for the checking model; rename it when the model changes
CREATE TABLE IF NOT EXISTS checks_qwen38(
  track_id TEXT NOT NULL, condition TEXT NOT NULL, verdict TEXT NOT NULL, PRIMARY KEY(track_id, condition));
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
    person_vec: np.ndarray | None = None


def _video(row) -> Video:
    return Video(row[0], row[1], Path(row[2]), datetime.fromisoformat(row[3]), row[4], bool(row[5]))


class Store:
    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.data_dir / "index.db", check_same_thread=False)
        self.db.executescript(SCHEMA)
        if "person_vec" not in [row[1] for row in self.db.execute("PRAGMA table_info(tracks)")]:
            self.db.execute("ALTER TABLE tracks ADD COLUMN person_vec BLOB")
        for table, column in (("zone_monitors", "from_time TEXT"), ("zone_monitors", "to_time TEXT"),
                              ("zone_monitors", "days TEXT NOT NULL DEFAULT '[]'"), ("agents", "daily TEXT"),
                              ("agents", "on_new INTEGER NOT NULL DEFAULT 0"), ("agents", "last TEXT"),
                              ("agents", "known TEXT NOT NULL DEFAULT '[]'")):
            if column.split()[0] not in [row[1] for row in self.db.execute(f"PRAGMA table_info({table})")]:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")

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
            self.db.execute(
                "DELETE FROM checks_qwen38 WHERE track_id IN (SELECT id FROM tracks WHERE video_id = ?)", (video_id,))
            self.db.execute("DELETE FROM tracks WHERE video_id = ?", (video_id,))
            self.db.executemany(
                "INSERT INTO tracks VALUES(?,?,?,?,?,?,?,?,?)",
                [(t.id, t.video_id, t.label, t.start_s, t.end_s,
                  json.dumps([str(c) for c in t.crops]),
                  np.asarray(t.image_vec, dtype=np.float32).tobytes(),
                  json.dumps(t.boxes),
                  None if t.person_vec is None else np.asarray(t.person_vec, dtype=np.float32).tobytes())
                 for t in tracks],
            )
            self.db.execute("UPDATE videos SET indexed = 1 WHERE id = ?", (video_id,))

    def save_person_vec(self, track_id: str, vector: np.ndarray) -> None:
        with self.db:
            self.db.execute("UPDATE tracks SET person_vec = ? WHERE id = ?",
                            (np.asarray(vector, dtype=np.float32).tobytes(), track_id))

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

    def add_monitor(self, word: str, zone_id: int, missing: bool, minutes: float,
                    from_time: str | None = None, to_time: str | None = None, days: list[int] = ()) -> int:
        with self.db:
            return self.db.execute(
                "INSERT INTO zone_monitors(word, zone_id, missing, minutes, from_time, to_time, days) VALUES(?,?,?,?,?,?,?)",
                (word, zone_id, missing, minutes, from_time, to_time, json.dumps(list(days)))).lastrowid

    def monitors(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT id, word, zone_id, missing, minutes, from_time, to_time, days FROM zone_monitors ORDER BY id")
        return [{"id": i, "word": w, "zone_id": z, "missing": bool(m), "minutes": n,
                 "from": a, "to": b, "days": json.loads(d)} for i, w, z, m, n, a, b, d in rows]

    def remove_monitor(self, monitor_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM zone_monitors WHERE id = ?", (monitor_id,))

    def save_query(self, question: str, plan: Plan) -> str:
        query_id = uuid.uuid4().hex
        values = asdict(plan)
        for key in ("start", "end"):
            values[key] = values[key].isoformat() if values[key] else None
        with self.db:
            self.db.execute("INSERT INTO queries VALUES(?,?,?)", (query_id, question, json.dumps(values)))
        return query_id

    def query(self, query_id: str) -> tuple[str, Plan]:
        question, raw = self.db.execute("SELECT question, plan FROM queries WHERE id = ?", (query_id,)).fetchone()
        values = json.loads(raw)
        for key in ("start", "end"):
            values[key] = datetime.fromisoformat(values[key]) if values[key] else None
        return question, Plan(**values)

    def verdict(self, track_id: str, condition: str) -> Verdict | None:
        row = self.db.execute(
            "SELECT verdict FROM checks_qwen38 WHERE track_id = ? AND condition = ?", (track_id, condition)).fetchone()
        return row[0] if row else None

    def save_verdict(self, track_id: str, condition: str, verdict: Verdict) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO checks_qwen38 VALUES(?,?,?)", (track_id, condition, verdict))

    def _track(self, row) -> Track:
        return Track(
            row[0], row[1], row[2], row[3], row[4],
            [Path(c) for c in json.loads(row[5])],
            np.frombuffer(row[6], dtype=np.float32),
            {int(k): tuple(v) for k, v in json.loads(row[7]).items()},
            None if row[8] is None else np.frombuffer(row[8], dtype=np.float32),
        )

    def add_zone(self, camera: str, name: str, points: list) -> int:
        with self.db:
            return self.db.execute("INSERT INTO zones(camera, name, points) VALUES(?,?,?)",
                                   (camera, name, json.dumps(points))).lastrowid

    def zones(self) -> list[dict]:
        rows = self.db.execute("SELECT id, camera, name, points FROM zones ORDER BY id")
        return [{"id": i, "camera": c, "name": n, "points": json.loads(p)} for i, c, n, p in rows]

    def remove_zone(self, zone_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM zones WHERE id = ?", (zone_id,))
            self.db.execute("DELETE FROM zone_monitors WHERE zone_id = ?", (zone_id,))

    def add_search(self, video_id: str, word: str) -> dict:
        """The search for this word in this video; a failed one starts over."""
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO searches(video_id, word) VALUES(?,?)", (video_id, word))
            self.db.execute("UPDATE searches SET status = 'new', frames = '[]' "
                            "WHERE video_id = ? AND word = ? AND status = 'failed'", (video_id, word))
        return next(s for s in self.searches() if s["video_id"] == video_id and s["word"] == word)

    def searches(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT id, video_id, word, status, total, json_array_length(frames) FROM searches ORDER BY id")
        return [dict(zip(("id", "video_id", "word", "status", "total", "done"), row)) for row in rows]

    def search(self, search_id: int) -> dict | None:
        return next((s for s in self.searches() if s["id"] == search_id), None)

    def search_frames(self, search_id: int) -> list:
        return json.loads(self.db.execute("SELECT frames FROM searches WHERE id = ?", (search_id,)).fetchone()[0])

    def save_search(self, search_id: int, status: str, total: int, frames: list) -> None:
        with self.db:
            self.db.execute("UPDATE searches SET status = ?, total = ?, frames = ? WHERE id = ?",
                            (status, total, json.dumps(frames), search_id))

    def finish_search(self, search_id: int, status: str) -> None:
        with self.db:
            self.db.execute("UPDATE searches SET status = ? WHERE id = ?", (status, search_id))

    def seen_check(self, picture: str, word: str) -> bool | None:
        row = self.db.execute("SELECT ok FROM seen_checks WHERE picture = ? AND word = ?", (picture, word)).fetchone()
        return bool(row[0]) if row else None

    def save_seen_check(self, picture: str, word: str, ok: bool) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO seen_checks VALUES(?,?,?)", (picture, word, ok))

    def remove_search(self, search_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM searches WHERE id = ?", (search_id,))

    def remove_video(self, video_id: str) -> None:
        """Forget a video and everything worked out from it. Files are the caller's business."""
        with self.db:
            self.db.execute(
                "DELETE FROM checks_qwen38 WHERE track_id IN (SELECT id FROM tracks WHERE video_id = ?)", (video_id,))
            self.db.execute("DELETE FROM seen_checks WHERE picture LIKE ?", (f"{video_id}-%",))
            for table, column in (("tracks", "video_id"), ("searches", "video_id"), ("summaries", "video_id"), ("videos", "id")):
                self.db.execute(f"DELETE FROM {table} WHERE {column} = ?", (video_id,))

    def add_agent(self, name: str, job: str, video_ids: list[str]) -> int:
        with self.db:
            return self.db.execute("INSERT INTO agents(name, job, video_ids) VALUES(?,?,?)",
                                   (name, job, json.dumps(video_ids))).lastrowid

    def agents(self) -> list[dict]:
        rows = self.db.execute("SELECT id, name, job, video_ids, daily, on_new, last, known FROM agents ORDER BY id")
        return [{"id": i, "name": n, "job": j, "video_ids": json.loads(v), "daily": d, "on_new": bool(o),
                 "last": at, "known": json.loads(k)} for i, n, j, v, d, o, at, k in rows]

    def set_schedule(self, agent_id: int, **values) -> None:
        """Change daily, on_new, last or known."""
        if unknown := values.keys() - {"daily", "on_new", "last", "known"}:
            raise ValueError(f"not a schedule field: {unknown}")
        sets = ", ".join(f"{key} = ?" for key in values)
        with self.db:
            self.db.execute(f"UPDATE agents SET {sets} WHERE id = ?",
                            (*(json.dumps(v) if k == "known" else v for k, v in values.items()), agent_id))

    def remove_agent(self, agent_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM agents WHERE id = ?", (agent_id,))
            self.db.execute("DELETE FROM agent_runs WHERE agent_id = ?", (agent_id,))

    def add_run(self, agent: dict) -> int:
        with self.db:
            return self.db.execute("INSERT INTO agent_runs(agent_id, name, job, video_ids) VALUES(?,?,?,?)",
                                   (agent["id"], agent["name"], agent["job"], json.dumps(agent["video_ids"]))).lastrowid

    def runs(self, run_id: int | None = None) -> list[dict]:
        keys = ("id", "agent_id", "name", "job", "video_ids", "status", "steps", "report", "proof")
        where, args = ("WHERE id = ? ", (run_id,)) if run_id is not None else ("", ())
        rows = self.db.execute(f"SELECT {', '.join(keys)} FROM agent_runs {where}ORDER BY id DESC", args)
        return [{k: json.loads(v) if k in ("video_ids", "steps", "proof") else v for k, v in zip(keys, row)}
                for row in rows]

    def run(self, run_id: int) -> dict | None:
        return next(iter(self.runs(run_id)), None)

    def save_run(self, run_id: int, only_if: str | None = None, **values) -> None:
        """Change status, steps, report or proof; only_if keeps a run that was stopped meanwhile as it is."""
        if unknown := values.keys() - {"status", "steps", "report", "proof"}:
            raise ValueError(f"not a run field: {unknown}")
        sets = ", ".join(f"{key} = ?" for key in values)
        with self.db:
            self.db.execute(f"UPDATE agent_runs SET {sets} WHERE id = ?{' AND status = ?' if only_if else ''}",
                            (*(json.dumps(v) if k in ("steps", "proof") else v for k, v in values.items()), run_id,
                             *([only_if] if only_if else [])))

    def remove_run(self, run_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM agent_runs WHERE id = ?", (run_id,))

    def add_key(self, name: str, digest: str, starts: str, now: datetime) -> int:
        with self.db:
            return self.db.execute("INSERT INTO api_keys(name, hash, starts, made) VALUES(?,?,?,?)",
                                   (name, digest, starts, now.isoformat(timespec="seconds"))).lastrowid

    def keys(self) -> list[dict]:
        rows = self.db.execute("SELECT id, name, starts, made, used FROM api_keys ORDER BY id")
        return [dict(zip(("id", "name", "starts", "made", "used"), row)) for row in rows]

    def use_key(self, digest: str, now: datetime) -> bool:
        """Is this a live key? If so, note that it was used."""
        with self.db:
            return self.db.execute("UPDATE api_keys SET used = ? WHERE hash = ?",
                                   (now.isoformat(timespec="seconds"), digest)).rowcount == 1

    def remove_key(self, key_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))

    def setting(self, name: str):
        row = self.db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_setting(self, name: str, value) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (name, json.dumps(value)))

    def sent(self, mark: str) -> bool:
        return bool(self.db.execute("SELECT 1 FROM sent WHERE mark = ?", (mark,)).fetchone())

    def mark_sent(self, marks: list[str]) -> None:
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO sent VALUES(?)", [(m,) for m in marks])

    def add_camera(self, name: str, url: str, minutes: int, keep_hours: int) -> int:
        with self.db:
            return self.db.execute("INSERT INTO cameras(name, url, minutes, keep_hours) VALUES(?,?,?,?)",
                                   (name, url, minutes, keep_hours)).lastrowid

    def cameras(self) -> list[dict]:
        rows = self.db.execute("SELECT id, name, url, minutes, keep_hours, is_on FROM cameras ORDER BY id")
        return [{"id": i, "name": n, "url": u, "minutes": m, "keep_hours": k, "on": bool(o)} for i, n, u, m, k, o in rows]

    def switch_camera(self, camera_id: int, on: bool) -> None:
        with self.db:
            self.db.execute("UPDATE cameras SET is_on = ? WHERE id = ?", (on, camera_id))

    def remove_camera(self, camera_id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))

    def summary(self, video_id: str) -> dict | None:
        row = self.db.execute("SELECT text, by, made FROM summaries WHERE video_id = ?", (video_id,)).fetchone()
        return dict(zip(("text", "by", "made"), row)) if row else None

    def save_summary(self, video_id: str, text: str, by: str, made: datetime) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO summaries VALUES(?,?,?,?)",
                            (video_id, text, by, made.isoformat(timespec="seconds")))
