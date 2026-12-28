import base64
import io
from datetime import date, datetime

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from vs.summary import PICTURES
from pod.server import AgentIn, Models, create_app
from pod.tracks import Detection, greedy
from vs.worker_api import HttpWorker, WorkerError, WorkerUnavailable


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

    def generate_many(self, prompt, image_sets):
        return ["maybe" if i == 0 else "Yes." for i in range(len(image_sets))]

    def generate(self, prompt, images=()):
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
    assert pod.check([[b"jpg"], [b"jpg", b"jpg"]], "has no mask") == ["cant_tell", "yes"]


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


def test_checking_model_is_asked_without_thinking_and_only_its_answer_is_kept():
    import torch

    class Processor:
        def apply_chat_template(self, messages, **options):
            self.options = options
            return "prompt"

        def __call__(self, **inputs):
            self.inputs = inputs
            return Batch(input_ids=torch.zeros((len(inputs["text"]), 2), dtype=torch.long))

        def batch_decode(self, out, **options):
            return ["<think>hmm, no</think>yes", "no"]

    class Batch(dict):
        def __init__(self, **items):
            super().__init__(items)
            self.input_ids = items["input_ids"]

        def to(self, device):
            return self

    models = Models.__new__(Models)
    models.torch, models.vlm_processor = torch, Processor()
    models.vlm = type("Model", (), {"generate": lambda self, **kwargs: torch.zeros((2, 3), dtype=torch.long)})()
    picture = io.BytesIO()
    Image.new("RGB", (4, 4)).save(picture, format="JPEG")
    jpg = picture.getvalue()
    assert models.generate_many("q", [[jpg], [jpg, jpg]]) == ["yes", "no"]
    assert models.vlm_processor.options["enable_thinking"] is False
    sent = models.vlm_processor.inputs
    assert (len(sent["text"]), len(sent["images"]), sent["padding"]) == (2, 3, True)


@pytest.mark.parametrize("wrapped", [False, True], ids=["transformers_4_array", "transformers_5_output"])
def test_appearance_vectors_are_read_from_either_transformers_version(wrapped):
    import torch

    features = torch.ones((1, 2))
    models = Models.__new__(Models)
    models.torch = torch
    models.clip_processor = lambda images, return_tensors: type("Batch", (dict,), {"to": lambda self, d: self})()
    out = type("Output", (), {"pooler_output": features})() if wrapped else features
    models.clip = type("Clip", (), {"get_image_features": lambda self: out})()
    assert np.allclose(models.embed_images([None]), [[1.0, 1.0]])


def flaky(failures, seen):
    def handle(request):
        seen.append(request.url.path)
        if len(seen) <= failures:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return httpx.Response(200, json={"vector": [1.0]})

    client = HttpWorker(transport=httpx.MockTransport(handle))
    client.retry_wait = 0
    return client


def test_a_dropped_connection_is_retried():
    seen = []
    assert flaky(2, seen).embed_text("red car") == [1.0]
    assert len(seen) == 3


def test_a_pod_that_stays_unreachable_is_given_up_on_after_three_tries():
    seen = []
    with pytest.raises(WorkerUnavailable):
        flaky(9, seen).embed_text("red car")
    assert len(seen) == 3


def test_a_dropped_video_upload_is_not_sent_again(video_file):
    seen = []
    with pytest.raises(WorkerUnavailable):
        flaky(9, seen).index(video_file)
    assert seen == ["/index"]


def test_the_pod_finds_a_named_thing_in_several_pictures_at_once(tmp_path):
    models = FakeModels()
    models.find = lambda images, word: [[[0.1, 0.2, 0.3, 0.4, 0.9]] if word == "box" else [] for _ in images]
    picture = io.BytesIO()
    Image.new("RGB", (8, 8)).save(picture, format="JPEG")
    assert worker(models).find([picture.getvalue()] * 2, "box") == [[[0.1, 0.2, 0.3, 0.4, 0.9]]] * 2


def test_a_find_only_pod_loads_the_detector_before_the_first_request(monkeypatch):
    loaded = []
    monkeypatch.setenv("FIND_ONLY", "1")
    monkeypatch.setattr("pod.server.load_detector", lambda: loaded.append(1) or (lambda images, word: [[]] * len(images)))
    models = Models()
    assert loaded == [1]
    models.find([1, 2], "box")
    assert loaded == [1]


def test_the_pod_answers_an_agent_step_with_the_checking_model():
    class Thinker:
        vlm = object()

        def generate(self, prompt, images=(), tokens=200):
            return f"{prompt}:{[bytes(i) for i in images]}:{tokens}"

    client = TestClient(create_app(Thinker()))
    reply = client.post("/agent", json={"prompt": "go", "pictures": [base64.b64encode(b"x").decode()]}).json()
    assert reply == {"reply": "go:[b'x']:1000"}
    assert client.get("/health").json() == {"agent": True}


def test_a_pod_without_the_checking_model_says_it_cannot_run_agents():
    client = TestClient(create_app(object()))
    assert client.get("/health").json() == {"agent": False}
    assert client.post("/agent", json={"prompt": "go"}).status_code == 503


def test_a_pod_started_for_agents_says_it_cannot_index():
    class Thinker:
        can_index = False

    client = TestClient(create_app(Thinker()))
    response = client.post("/index", files={"video": ("a.mp4", b"x")}, data={"duration_s": 1})
    assert response.status_code == 503 and "indexing" in response.json()["detail"]


def test_the_pod_takes_all_the_pictures_a_summary_sends():
    AgentIn(prompt="Summarise", pictures=["aGk="] * PICTURES)
