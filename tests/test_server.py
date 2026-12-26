from datetime import date, datetime

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from pod.server import Models, create_app
from pod.tracks import Detection, greedy
from vs.worker_api import HttpWorker, WorkerError


class FakeModels:
    def __init__(self):
        self.seen = None

    def frames(self, path):
        self.seen = path
        return [(0.0, np.zeros((100, 100, 3), dtype=np.uint8))]

    def detect(self, image):
        # one person, seen on the whole frame only (the zoomed tiles are smaller)
        return [Detection("person", (10, 10, 50, 90), 0.9)] if image.shape[0] == 100 else []

    def assigner(self):
        return greedy()

    def jpeg(self, image):
        return b"jpg"

    def embed_images(self, crops):
        return np.array([[3.0, 4.0]] * len(crops))

    def embed_text(self, text):
        return np.array([0.0, 2.0])

    def generate(self, prompt, images=()):
        if images:
            return "maybe"
        return 'Sure: {"kind": "every", "start": "2026-12-24T00:00:00", "subject": "person", "condition": "has no mask"}'


def worker(models):
    client = TestClient(create_app(models))

    def forward(request):
        response = client.request(request.method, request.url.path, content=request.read(), headers=request.headers)
        return httpx.Response(response.status_code, content=response.content)

    return HttpWorker(transport=httpx.MockTransport(forward))


def test_app_and_pod_agree_on_every_call_and_the_upload_is_deleted(video_file):
    models = FakeModels()
    pod = worker(models)
    [track] = pod.index(video_file)
    assert track.crops == [b"jpg"]
    assert np.allclose(track.image_vec, [0.6, 0.8])
    assert track.boxes == {0: (10.0, 10.0, 40.0, 80.0)}
    assert not models.seen.exists()
    assert pod.embed_text("red car") == [0.0, 1.0]
    plan = pod.parse("any unmasked?", date(2026, 12, 25), ["door"])
    assert (plan.kind, plan.start, plan.condition) == ("every", datetime(2026, 12, 24), "has no mask")
    assert pod.check([b"jpg"], "has no mask") == "cant_tell"


@pytest.mark.parametrize("start,end,expected_end", [
    ("2026-12-24", "2026-12-24", datetime(2026, 12, 24, 23, 59, 59)),
    ("2026-12-24T00:00:00Z", "2026-12-24T00:00:00Z", datetime(2026, 12, 24, 23, 59, 59)),
    ("2026-12-24T09:00:00+05:30", "2026-12-24T10:00:00+05:30", datetime(2026, 12, 24, 10)),
], ids=["bare_date", "midnight_to_midnight", "with_offset"])
def test_dates_from_the_model_become_a_usable_local_range(start, end, expected_end):
    models = FakeModels()
    models.generate = lambda prompt, images=(): f'{{"kind": "timeline", "start": "{start}", "end": "{end}"}}'
    plan = worker(models).parse("q", date(2026, 12, 25), [])
    assert plan.start.tzinfo is None and plan.end == expected_end


def test_question_the_model_cannot_parse_is_not_reported_as_pod_down():
    models = FakeModels()
    models.generate = lambda prompt, images=(): "no idea"
    with pytest.raises(WorkerError, match="Could not understand"):
        worker(models).parse("q", date(2026, 12, 25), [])


def test_video_the_pod_cannot_fully_decode_is_an_error(video_file):
    models = FakeModels()
    models.frames = lambda path: []
    with pytest.raises(WorkerError, match="decode"):
        worker(models).index(video_file)


def test_frame_times_come_from_the_video_itself(video_file):
    times = [at for at, _ in Models.frames(None, video_file)]
    assert times[:3] == pytest.approx([0.0, 0.3, 0.5], abs=0.06)
    assert times[-1] == pytest.approx(1.8, abs=0.15)


@pytest.mark.parametrize("reply", [
    '{"kind": "timeline", "negate": null}',
    '{"kind": "every", "condition": null, "negate": true}',
], ids=["null_negate", "negate_without_condition"])
def test_loose_replies_from_the_model_are_still_usable(reply):
    models = FakeModels()
    models.generate = lambda prompt, images=(): reply
    assert worker(models).parse("q", date(2026, 12, 25), []).negate is False
