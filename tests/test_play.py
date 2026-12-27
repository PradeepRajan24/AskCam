from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video
from tests.test_count import moving_sack
from vs.web import create_app


@pytest.fixture
def make(store, tmp_path):
    video = store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    store.add_zone("belt cam", "belt", [[0.5, 0], [0.5, 1]])
    store.add_zone("belt cam", "loading", [[0, 0], [0.45, 0], [0.45, 1], [0, 1]])

    def build(checker=None, hold=False):
        jobs = []
        app = TestClient(create_app(store, FakeWorker(down=True), finder=moving_sack, checker=checker,
                                    run=lambda job: jobs.append(job) if hold and jobs == ["scanned"] else job()),
                         base_url="http://127.0.0.1")
        search = app.post("/searches", json={"video_id": video.id, "word": "sack"}).json()["id"]
        jobs.append("scanned")
        app.video, app.play = video.id, lambda: app.get(f"/searches/{search}/play").json()
        return app
    return build


def test_the_whole_video_can_be_played_and_skipped_through(make):
    app = make()
    whole = app.get(f"/video/{app.video}")
    part = app.get(f"/video/{app.video}", headers={"Range": "bytes=0-99"})
    assert (whole.status_code, whole.headers["content-type"], part.status_code, len(part.content)) == (200, "video/mp4", 206, 100)
    assert app.get("/video/nope").status_code == 404


def test_boxes_over_time_and_what_each_zone_saw_come_together(make):
    data = make().play()
    [track] = data["tracks"]
    assert data["fps"] == 2 and len(track) == 8 and track[0] == pytest.approx([0, 0.2, 0.4, 0.2, 0.2])
    belt, loading = data["zones"]
    assert belt["text"] == "1 crossed belt" and len(belt["marks"]) == 1
    assert loading["text"] == "in loading 2s of 10s" and loading["marks"] == [0]


def test_what_the_second_look_rejects_is_neither_drawn_nor_counted(make):
    data = make(checker=lambda picture, word: False).play()
    assert data["tracks"] == [] and data["zones"][0]["text"] == "0 crossed belt"


def test_boxes_show_at_once_while_the_second_look_is_still_to_come(make):
    calls = []
    data = make(checker=lambda picture, word: calls.append(word) or True, hold=True).play()
    assert calls == [] and len(data["tracks"]) == 1 and "double-checked" in data["note"]
