from datetime import date, datetime

import httpx
import numpy as np
from fastapi.testclient import TestClient

from pod.server import create_app
from pod.tracks import Detection
from vs.worker_api import HttpWorker


class FakeModels:
    def __init__(self):
        self.seen = None

    def frames(self, path):
        self.seen = path
        return [(0.0, np.zeros((100, 100, 3), dtype=np.uint8))]

    def detect(self, image):
        return [Detection("person", (10, 10, 50, 90), 0.9)]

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
