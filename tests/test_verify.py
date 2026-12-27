import json
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video
from tests.test_count import moving_sack
from tests.test_form import model
from vs.form import Form, NoModel, looks_like
from vs.web import create_app


@pytest.mark.parametrize("answer, ok", [("yes", True), ("no", False)])
def test_the_model_is_shown_the_picture_and_asked_yes_or_no(answer, ok):
    seen = []
    assert looks_like(b"jpg", "truck", model(json.dumps({"answer": answer}), seen)) is ok
    [message] = seen[0]["messages"]
    assert "truck" in message["content"] and message["images"] == ["anBn"]


def test_a_reply_that_says_neither_is_not_a_verdict():
    with pytest.raises(NoModel):
        looks_like(b"jpg", "truck", model("maybe"))


@pytest.fixture
def make(store, tmp_path):
    video = store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    store.add_zone("belt cam", "belt", [[0.5, 0], [0.5, 1]])

    def build(checker):
        app = TestClient(create_app(store, FakeWorker(down=True), finder=moving_sack, run=lambda job: job(),
                                    reader=lambda q, z: Form("crossed", "sack", "belt"), checker=checker),
                         base_url="http://127.0.0.1")
        app.search = app.post("/searches", json={"video_id": video.id, "word": "sack"}).json()["id"]
        return app
    return build


def every_way(app):
    zone = app.get("/zones").json()["zones"][0]["id"]
    return [app.get(f"/searches/{app.search}").json(), app.get(f"/searches/{app.search}?zone={zone}").json(),
            app.post("/ask", json={"question": "?"}).json()]


def test_a_rejected_find_is_listed_apart_and_not_counted(make):
    listed, crossed, asked = every_way(make(lambda picture, word: False))
    for data in (listed, crossed, asked):
        assert data["hits"] == [] and len(data["doubtful"]) == 1
    assert "About 0 sack" in crossed["text"] and "About 0 sack" in asked["text"]


def test_a_confirmed_find_is_kept_and_checked_only_once(make):
    calls = []
    results = every_way(make(lambda picture, word: calls.append(word) or True))
    assert [(len(d["hits"]), d["doubtful"]) for d in results] == [(1, [])] * 3
    assert len(calls) <= 2  # the listing and the crossing may show different pictures of it


def test_without_the_model_everything_is_shown_and_it_says_so(make):
    def off(picture, word):
        raise NoModel("off")
    for data in every_way(make(off)):
        assert len(data["hits"]) == 1 and "not double-checked" in data["text"]


def test_finds_past_the_checking_limit_still_count_and_it_says_so(make, monkeypatch):
    monkeypatch.setattr("vs.count.CHECKS", 0)
    for data in every_way(make(lambda picture, word: False)):
        assert len(data["hits"]) == 1 and "Only the first 0 were double-checked" in data["text"]


LEFT = [[0, 0], [0.45, 0], [0.45, 1], [0, 1]]


@pytest.fixture
def area(store, tmp_path):
    video = store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    zone = store.add_zone("belt cam", "loading", LEFT)

    def build(checker):
        jobs = []
        app = TestClient(create_app(store, FakeWorker(down=True), finder=moving_sack,
                                    run=lambda job: jobs.append(job) if app_holds else job(),
                                    reader=lambda q, z: Form("there", "sack", "loading"), checker=checker),
                         base_url="http://127.0.0.1")
        app_holds = False
        search = app.post("/searches", json={"video_id": video.id, "word": "sack"}).json()["id"]
        app.results = lambda: [app.get(f"/searches/{search}?zone={zone}").json(),
                               app.post("/ask", json={"question": "?"}).json()]
        app.alerts = lambda: (app.post("/monitors", json={"word": "sack", "zone_id": zone, "missing": True,
                                                          "minutes": 0.1}), app.get("/alerts").json())[1]

        def hold():
            nonlocal app_holds
            app_holds = True
        app.hold = hold
        return app
    return build


def test_a_rejected_thing_does_not_fill_an_area(area):
    app = area(lambda picture, word: False)
    for data in app.results():
        assert "0s of 10s" in data["text"] and len(data["doubtful"]) == 1
        assert not any(h["label"].startswith("sack in") for h in data["hits"])
    alerts = app.alerts()
    assert [h["label"] for h in alerts["hits"]] == ["sack missing from loading for 10s"]
    assert len(alerts["doubtful"]) == 1


def test_a_thing_is_only_left_out_when_a_second_picture_is_rejected_too(area):
    replies = iter([False, True])
    data = area(lambda picture, word: next(replies)).results()[0]
    assert "2s of 10s" in data["text"] and data["doubtful"] == []


def test_alerts_wait_for_the_second_look_instead_of_holding_up_the_page(area):
    calls = []
    app = area(lambda picture, word: calls.append(word) or True)
    app.hold()
    data = app.alerts()
    assert calls == [] and data["hits"] == []
    assert "double-checked" in data["monitors"][0]["note"]


def test_alerts_still_work_without_the_model(area):
    def off(picture, word):
        raise NoModel("off")
    data = area(off).alerts()
    assert [h["label"] for h in data["hits"]] == ["sack missing from loading for 8s"]
    assert "not double-checked" in data["monitors"][0]["note"]
