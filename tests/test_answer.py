from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video
from tests.test_count import moving_sack
from vs.form import Form, NoModel
from vs.web import create_app
from vs.worker_api import Plan

LINE = [[0.5, 0], [0.5, 1]]
LEFT = [[0, 0], [0.45, 0], [0.45, 1], [0, 1]]


@pytest.fixture
def make(store, tmp_path):
    store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    store.add_zone("belt cam", "belt", LINE)
    store.add_zone("belt cam", "loading", LEFT)

    def build(form, worker=None, run=lambda job: job()):
        def reader(question, zones):
            if isinstance(form, Exception):
                raise form
            return form
        app = create_app(store, worker or FakeWorker(down=True), finder=moving_sack, run=run, reader=reader)
        return TestClient(app, base_url="http://127.0.0.1")
    return build


def ask(app, question="?"):
    return app.post("/ask", json={"question": question})


def test_a_typed_count_is_answered_without_the_pod(make):
    app = make(Form("crossed", "sack", "belt"))
    data = ask(app, "how many sacks crossed the belt?").json()
    assert data["text"].startswith("Read as: count sack crossing belt. About 1 sack crossed belt")
    [hit] = data["hits"]
    assert app.get(hit["clip"]).status_code == 200 and app.get(hit["poster"]).status_code == 200


@pytest.mark.parametrize("asked, question, answer", [
    ("missing", "was the loading area without sacks?", "longest 8s"),
    ("missing", "was it without sacks for 1 minute?", "No stretch of 1m"),
    ("there", "was a sack in loading?", "sack in loading: 2s of 10s"),
], ids=["longest_empty", "not_empty_that_long", "time_there"])
def test_time_in_a_drawn_area(make, asked, question, answer):
    assert answer in ask(make(Form(asked, "sack", "loading")), question).json()["text"]


def test_a_scan_still_running_says_so(make):
    text = ask(make(Form("crossed", "sack", "belt"), run=lambda job: None)).json()["text"]
    assert "Looking through 1 video for sack" in text and "still being looked through" in text


def test_a_plural_reuses_the_scan_already_done(make, store):
    ask(make(Form("seen", "sack")))
    ask(make(Form("seen", "sacks")))
    assert [s["word"] for s in store.searches()] == ["sack"]


@pytest.mark.parametrize("form, says", [
    (Form("crossed", "sack"), "Draw a line"),
    (Form("missing", "person"), "Draw an area"),
    (Form("there", "sack", "belt"), "Draw an area"),
    (Form("crossed", "sack", "loading"), "Draw a line"),
    (Form("cannot"), "Cannot tell"),
    (Form("crossed", "sack", "belt", "14:00"), "No footage"),
], ids=["no_line", "no_area", "line_given_for_area", "area_given_for_line", "unmeasurable", "outside_the_time"])
def test_what_cannot_be_worked_out_is_said(make, form, says):
    data = ask(make(form), "how many sacks crossed?").json()
    assert says in data["text"] and data["hits"] == []


@pytest.mark.parametrize("zone, question", [
    (None, "what is the count of sacks?"),
    (None, "how many sacks are there?"),
    ("loading", "count the sacks"),
], ids=["count_of", "how_many", "model_guessed_a_zone"])
def test_a_plain_count_needs_no_drawing_even_when_the_model_reads_it_as_crossing(make, zone, question):
    data = ask(make(Form("crossed", "sack", zone)), question).json()
    assert data["text"].startswith("Read as: find sack.") and "Draw" not in data["text"]


@pytest.mark.parametrize("form, question", [
    (Form("people"), "who had a cap?"),
    (Form("there", "person"), "was anyone here?"),
    (NoModel("off"), "who had a cap?"),
    (Form("cannot"), "was any seat empty for 8 seconds?"),
], ids=["about_people", "a_person_anywhere", "no_local_model", "seat_question"])
def test_other_questions_go_the_way_they_did_before(make, form, question):
    data = ask(make(form, worker=FakeWorker(plan=Plan("every"))), question).json()
    assert "Read as" not in data["text"] and "Cannot tell" not in data["text"]
