from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video
from vs.media import probe
from vs.web import create_app


def moving_sack(path, word):
    """A thing that moves left to right, one step per picture."""
    n = int(path.stem) - 1
    return [[0.3 + 0.05 * n - 0.1, 0.4, 0.2, 0.2, 0.8]] if word == "sack" and n < 8 else []


@pytest.fixture
def app(store, tmp_path):
    video = store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    client = TestClient(create_app(store, FakeWorker(down=True), finder=moving_sack, run=lambda job: job()),
                        base_url="http://127.0.0.1")
    client.video = video.id
    return client


def scan(app, word="sack"):
    return app.post("/searches", json={"video_id": app.video, "word": word}).json()["id"]


def zone(app, points, name="belt", camera="belt cam"):
    return app.post("/zones", json={"camera": camera, "name": name, "points": points})


def test_a_scan_runs_without_the_pod_and_reports_progress(app):
    scan(app)
    [search] = app.get("/searches").json()["searches"]
    assert (search["word"], search["status"], search["done"]) == ("sack", "done", search["total"])


def test_things_crossing_a_line_are_counted_with_proof(app):
    search, line = scan(app), zone(app, [[0.5, 0], [0.5, 1]]).json()["id"]
    result = app.get(f"/searches/{search}?zone={line}").json()
    assert result["text"].startswith("About 1 sack crossed belt")
    [hit] = result["hits"]
    assert app.get(hit["poster"]).headers["content-type"] == "image/jpeg"
    assert app.get(hit["clip"]).headers["content-type"] == "video/mp4"


def test_time_in_an_area_and_the_longest_empty_stretch(app):
    search = scan(app)
    area = zone(app, [[0, 0], [0.45, 0], [0.45, 1], [0, 1]], name="loading").json()["id"]
    result = app.get(f"/searches/{search}?zone={area}").json()
    assert "loading" in result["text"] and "longest empty" in result["text"]
    assert any(h["label"].startswith("empty") for h in result["hits"])


def test_without_a_zone_each_followed_thing_is_listed_once(app):
    assert len(app.get(f"/searches/{scan(app)}").json()["hits"]) == 1


def test_scanning_the_same_thing_again_reuses_the_result(app):
    assert scan(app) == scan(app, " Sack ")


def test_a_failed_scan_says_so_and_can_be_run_again(app, store):
    app.app.state.finder = lambda path, word: 1 / 0
    first = scan(app)
    assert app.get("/searches").json()["searches"][0]["status"] == "failed"
    app.app.state.finder = moving_sack
    assert scan(app) == first and app.get("/searches").json()["searches"][0]["status"] == "done"


def test_a_scan_cut_off_by_a_restart_is_not_shown_as_running(app, store):
    store.add_search(app.video, "box")
    create_app(store, FakeWorker())
    assert [s["status"] for s in app.get("/searches").json()["searches"]] == ["failed"]


@pytest.mark.parametrize("points", [[[0.1, 0.1]], [[0.1, 0.1], [2, 0.5]], [[0.1, 0.1]] * 21],
                         ids=["one_point", "outside_the_picture", "too_many"])
def test_a_bad_zone_is_refused(app, points):
    assert zone(app, points).status_code == 422


def test_zones_can_be_listed_and_removed(app):
    first = zone(app, [[0, 0], [1, 1]]).json()["id"]
    assert [z["name"] for z in app.get("/zones").json()["zones"]] == ["belt"]
    app.delete(f"/zones/{first}")
    assert app.get("/zones").json()["zones"] == []


def test_a_zone_from_another_camera_cannot_be_used(app):
    search, other = scan(app), zone(app, [[0, 0], [1, 1]], camera="gate").json()["id"]
    assert app.get(f"/searches/{search}?zone={other}").status_code == 404


def test_a_picture_to_draw_on(app):
    assert app.get(f"/frame/{app.video}?at=1").headers["content-type"] == "image/jpeg"
    assert app.get("/frame/nope").status_code == 404
    assert [v["camera"] for v in app.get("/videos").json()["videos"]] == ["belt cam"]
