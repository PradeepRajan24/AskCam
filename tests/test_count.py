import asyncio
import io
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from PIL import Image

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


LEFT = [[0, 0], [0.45, 0], [0.45, 1], [0, 1]]


def monitor(app, minutes, missing, word="sack", points=LEFT, camera="belt cam", name="loading"):
    area = zone(app, points, name=name, camera=camera).json()["id"]
    return app.post("/monitors", json={"word": word, "zone_id": area, "missing": missing, "minutes": minutes})


@pytest.mark.parametrize("missing, minutes, labels", [
    (True, 0.1, ["sack missing from loading for 8s"]),
    (True, 0.5, []),
    (False, 0.02, ["sack in loading for 2s"]),
    (False, 0.05, []),
    (False, 0, ["sack in loading for 2s"]),
], ids=["missing_long_enough", "missing_too_short", "there_long_enough", "there_too_short", "zero_means_any_time_at_all"])
def test_a_monitor_on_any_thing_alerts_on_time_in_or_missing_from_an_area(app, missing, minutes, labels):
    monitor(app, minutes, missing)
    hits = app.get("/alerts").json()["hits"]
    assert [h["label"] for h in hits] == labels
    assert all(app.get(h["clip"]).headers["content-type"] == "video/mp4" for h in hits)


def test_a_new_monitor_looks_through_the_cameras_videos_by_itself(app):
    monitor(app, 0.1, True, word=" Sack ")
    [search] = app.get("/searches").json()["searches"]
    [watching] = app.get("/alerts").json()["monitors"]
    assert (search["word"], search["status"]) == ("sack", "done")
    assert (watching["word"], watching["zone"], watching["camera"], watching["note"]) == ("sack", "loading", "belt cam", "")


def test_a_video_added_later_is_looked_through_without_the_pod(app, tmp_path):
    monitor(app, 0.1, True)
    later = make_video(tmp_path / "later.mp4", seconds=11)
    app.post("/videos", json={"path": str(later), "camera": "belt cam", "started_at": "2026-12-25T09:00:00"})
    assert len(app.get("/alerts").json()["hits"]) == 2


def test_a_monitor_says_when_it_could_not_look(app):
    app.app.state.finder = lambda path, word: 1 / 0
    monitor(app, 0.1, True)
    data = app.get("/alerts").json()
    assert data["hits"] == [] and "failed" in data["monitors"][0]["note"]


def test_removing_a_monitor_or_its_zone_stops_the_alerts(app):
    first = monitor(app, 0.1, True).json()["id"]
    app.delete(f"/monitors/{first}")
    monitor(app, 0.1, True, name="bay")
    app.delete(f"/zones/{app.get('/zones').json()['zones'][-1]['id']}")
    assert app.get("/alerts").json() == {"monitors": [], "hits": [], "doubtful": []}


def test_a_monitor_needs_an_area_not_a_line(app):
    assert monitor(app, 1, True, points=[[0.5, 0], [0.5, 1]]).status_code == 400
    assert app.post("/monitors", json={"word": "sack", "zone_id": 99, "missing": True, "minutes": 1}).status_code == 404


@pytest.mark.parametrize("box, status", [
    ("x=0.2&y=-0.0002&w=0.3&h=0.25", 200), ("x=0.0001&y=-0.0001&w=1.0001&h=1.0", 200), ("x=0.2&y=-0.5&w=0.3&h=0.3", 404),
], ids=["a_hair_above_the_frame", "a_hair_wider_than_the_frame", "far_outside"])
def test_a_thing_at_the_edge_of_the_frame_still_has_a_picture(app, box, status):
    assert app.get(f"/seen/{scan(app)}/0?{box}").status_code == status


def test_a_finds_picture_is_the_whole_frame_so_it_can_be_recognised(app):
    search, line = scan(app), zone(app, [[0.5, 0], [0.5, 1]]).json()["id"]
    [hit] = app.get(f"/searches/{search}?zone={line}").json()["hits"]
    picture = Image.open(io.BytesIO(app.get(hit["poster"]).content))
    assert picture.size == (320, 240)


def test_cutting_a_picture_does_not_hold_up_everything_else(app, monkeypatch):
    held = []

    def cut(path, at, out, **kwargs):
        try:
            asyncio.get_running_loop()
            held.append(at)
        except RuntimeError:
            pass
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"jpg")
        return out

    monkeypatch.setattr("vs.count.frame", cut)
    assert app.get(f"/frame/{app.video}?at=2").content == b"jpg" and held == []


def test_a_picture_is_cut_once(app, monkeypatch):
    first = app.get(f"/frame/{app.video}?at=3").content
    monkeypatch.setattr("vs.count.frame", lambda *a, **k: pytest.fail("cut again"))
    assert app.get(f"/frame/{app.video}?at=3").content == first
