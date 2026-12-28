import json

import httpx
import pytest

from tests.test_count import app, scan, zone  # noqa: F401  (app is a fixture)
from vs.form import NoModel
from vs.summary import local_write

TEXT = "A belt.\n\nSacks move on it.\n\nOne crossed.\n\nNothing else."


@pytest.fixture
def writing(app):
    asked = []

    def write(prompt, pictures):
        asked.append((prompt, pictures))
        return TEXT, "a model"

    app.app.state.summary_write, app.app.state.summary_run = write, lambda job: job()
    return app, asked


def summary(app):
    return app.get(f"/videos/{app.video}/summary").json()


def test_a_video_has_no_summary_until_asked(writing):
    app, asked = writing
    assert summary(app) == {"text": "", "by": "", "made": "", "working": False, "error": ""} and asked == []


def test_the_model_gets_pictures_across_the_video_and_the_measured_numbers(writing):
    app, asked = writing
    scan(app)
    zone(app, [[0.5, 0], [0.5, 1]])
    assert app.post(f"/videos/{app.video}/summary").status_code == 200
    [(prompt, pictures)] = asked
    assert len(pictures) == 8 and all(p[:2] == b"\xff\xd8" for p in pictures)
    assert "from 09:00 to 09:00" in prompt and "belt cam" in prompt and "crossed belt" in prompt and "4 to 5 paragraphs" in prompt
    assert "sack: at most 1 visible at one moment" in prompt and "lost and found" not in prompt
    assert summary(app)["text"] == TEXT and summary(app)["by"] == "a model"


def test_a_failed_summary_says_so(writing):
    app, _ = writing

    def fail(prompt, pictures):
        raise NoModel("connection refused")

    app.app.state.summary_write = fail
    app.post(f"/videos/{app.video}/summary")
    assert "model" in summary(app)["error"] and not summary(app)["working"]


def test_removing_a_video_removes_its_summary(writing):
    app, _ = writing
    app.post(f"/videos/{app.video}/summary")
    app.delete(f"/videos/{app.video}")
    assert app.app.state.store.summary(app.video) is None


def test_the_local_model_is_asked_for_plain_text_with_room_for_the_pictures():
    sent = []

    def answer(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": " Words. "}})

    client = httpx.Client(base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(answer))
    assert local_write("say", [b"x"], client) == "Words."
    assert "format" not in sent[0] and sent[0]["options"]["num_ctx"] >= 16000 and len(sent[0]["messages"][0]["images"]) == 1
