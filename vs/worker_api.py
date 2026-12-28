import base64
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Protocol

import httpx

from vs.media import probe

Verdict = Literal["yes", "no", "cant_tell"]
VEHICLES = ("bicycle", "car", "motorcycle", "bus", "truck")
LABELS = ("person", *VEHICLES)


class WorkerUnavailable(Exception):
    """The pod or tunnel is not reachable."""


class WorkerError(Exception):
    """The pod answered, but could not do what was asked."""


@dataclass(frozen=True)
class WorkerTrack:
    label: str
    start_s: float
    end_s: float
    crops: list[bytes]
    image_vec: list[float]
    boxes: dict[int, tuple[float, float, float, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class Plan:
    kind: Literal["examples", "every", "timeline"]
    camera: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    subject: str | None = None
    condition: str | None = None
    negate: bool = False  # the match is where the condition is false ("not wearing a mask")


class Worker(Protocol):
    def index(self, video: Path, zoom: list[float] | None = None) -> list[WorkerTrack]: ...
    def embed_text(self, text: str) -> list[float]: ...
    def parse(self, question: str, today: date, cameras: list[str]) -> Plan: ...
    def check(self, crop_sets: list[list[bytes]], condition: str) -> list[Verdict]: ...


class HttpWorker:
    def __init__(self, url: str = "http://127.0.0.1:8765", transport: httpx.BaseTransport | None = None):
        self.client = httpx.Client(base_url=url, timeout=3600, transport=transport)
        self.retry_wait = 2.0

    def _send(self, path: str, **kwargs) -> httpx.Response:
        tries = 1 if path in ("/index", "/find") else 3  # never repeat a video upload; /find has the Mac to fall back on
        for attempt in range(1, tries + 1):
            try:
                return self.client.post(path, **kwargs)
            except httpx.TransportError as error:
                if attempt == tries or isinstance(error, httpx.TimeoutException):
                    raise
                logging.warning("Worker request %s dropped, trying again: %s", path, error)
                time.sleep(self.retry_wait)

    def _post(self, path: str, **kwargs):
        try:
            response = self._send(path, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            try:
                detail = error.response.json()["detail"]
            except (ValueError, KeyError, TypeError):
                detail = f"The model service failed on {path} ({error.response.status_code}). See the pod log."
            raise WorkerError(str(detail)) from error
        except (httpx.HTTPError, ValueError) as error:
            raise WorkerUnavailable(f"Worker request {path} failed: {error}") from error

    def index(self, video: Path, zoom: list[float] | None = None) -> list[WorkerTrack]:
        duration = probe(video)
        with video.open("rb") as handle:
            rows = self._post("/index", files={"video": (video.name, handle)}, data={"duration_s": duration, "zoom": json.dumps(zoom)})
        return [
            WorkerTrack(
                r["label"], r["start_s"], r["end_s"],
                [base64.b64decode(c) for c in r["crops"]], r["image_vec"],
                {int(k): tuple(v) for k, v in r.get("boxes", {}).items()},
            )
            for r in rows
        ]

    def embed_text(self, text: str) -> list[float]:
        return self._post("/embed_text", json={"text": text})["vector"]

    def parse(self, question: str, today: date, cameras: list[str]) -> Plan:
        row = self._post("/parse", json={"question": question, "today": today.isoformat(), "cameras": cameras})
        for key in ("start", "end"):
            row[key] = datetime.fromisoformat(row[key]) if row.get(key) else None
        return Plan(**row)

    def find(self, pictures: list[bytes], word: str) -> list:
        files = [("pictures", (f"{n}.jpg", picture, "image/jpeg")) for n, picture in enumerate(pictures)]
        return self._post("/find", files=files, data={"word": word})["boxes"]

    def ready(self) -> bool:
        """Is a pod with the agent's model connected?"""
        try:
            return bool(self.client.get("/health", timeout=2).json()["agent"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return False

    def agent(self, prompt: str, pictures: list[bytes]) -> str:
        sent = [base64.b64encode(p).decode() for p in pictures]
        return self._post("/agent", json={"prompt": prompt, "pictures": sent})["reply"]

    def check(self, crop_sets: list[list[bytes]], condition: str) -> list[Verdict]:
        items = [[base64.b64encode(c).decode() for c in crops] for crops in crop_sets]
        return self._post("/check", json={"items": items, "condition": condition})["verdicts"]
