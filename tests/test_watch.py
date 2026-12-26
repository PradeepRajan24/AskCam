from datetime import datetime

import numpy as np
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video
from vs.media import probe
from vs.query import ask
from vs.store import Track
from vs.web import create_app
from vs.worker_api import Plan

AT = datetime(2026, 12, 24, 9)
SEAT = (10, 10, 10, 30)
QUESTION = "is anyone not in their seat for 8 seconds?"


def office(store, tmp_path, seconds=30, leaves_at=20):
    video = store.add_video(make_video(tmp_path / "v.mp4", seconds=seconds), "door", AT)
    crop = tmp_path / "sitter.jpg"
    crop.write_bytes(b"sitter")
    store.save_tracks(video.id, [Track("sitter", video.id, "person", 0, leaves_at - 1, [crop], np.ones(2),
                                       {s: SEAT for s in range(leaves_at)})])
    return video


def client(store, worker=None):
    return TestClient(create_app(store, worker or FakeWorker(down=True)), base_url="http://127.0.0.1")


def test_empty_seat_question_is_answered_without_the_pod(store, tmp_path):
    office(store, tmp_path)
    answer = ask(store, FakeWorker(down=True), QUESTION, AT.date())
    assert answer.text.startswith("1 seat was empty for 8s or more.")
    [span] = answer.spans
    assert (span.start, span.end) == (20, 30)


def test_a_seat_never_empty_that_long_says_so_and_gives_the_longest(store, tmp_path):
    office(store, tmp_path)
    answer = ask(store, FakeWorker(plan=Plan("every")), "was any chair empty for 20 seconds?", AT.date())
    assert answer.text.startswith("No seat was empty for 20s or more. Longest: 10s.")
    assert answer.spans == []


def test_footage_shorter_than_the_limit_cannot_answer(store, tmp_path):
    office(store, tmp_path)
    answer = ask(store, FakeWorker(plan=Plan("every")), "is anyone away from their desk for 10 minutes?", AT.date())
    assert "shorter than 10m" in answer.text


def test_a_question_that_only_mentions_a_desk_still_checks_people(store, tmp_path):
    office(store, tmp_path)
    answer = ask(store, FakeWorker(plan=Plan("every")), "is anyone wearing a cap at their desk?", AT.date())
    assert answer.checked == 1 and answer.spans == []


def test_empty_seat_clip_plays_the_empty_stretch(store, tmp_path):
    office(store, tmp_path)
    app = client(store)
    [hit] = app.post("/ask", json={"question": QUESTION}).json()["hits"]
    assert (hit["at"], hit["label"]) == ("2026-12-24T09:00:20", "seat 1 empty for 10s")
    clip = app.get(hit["clip"])
    assert clip.headers["content-type"] == "video/mp4"
    out = tmp_path / "out.mp4"
    out.write_bytes(clip.content)
    assert probe(out) > 9


def test_unknown_footage_is_404(store):
    assert client(store).get("/footage/nope/0/5/1").status_code == 404


def test_a_monitor_raises_an_alert_until_it_is_deleted(store, tmp_path):
    office(store, tmp_path)
    app = client(store)
    monitor = app.post("/monitors", json={"camera": "door", "minutes": 8 / 60}).json()["id"]
    [alert] = app.get("/alerts").json()["hits"]
    assert alert["label"] == "seat 1 empty for 10s"
    app.delete(f"/monitors/{monitor}")
    assert app.get("/alerts").json() == {"monitors": [], "hits": []}


def test_a_monitor_only_watches_its_camera(store, tmp_path):
    office(store, tmp_path)
    app = client(store)
    app.post("/monitors", json={"camera": "yard", "minutes": 8 / 60})
    assert app.get("/alerts").json()["hits"] == []
