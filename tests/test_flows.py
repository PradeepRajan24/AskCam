"""The places a person could get stuck: adding, removing, stopping, restarting, and following a result."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video, worker_track
from tests.test_count import moving_sack
from vs.form import Form
from vs.web import create_app

AT = "2026-12-24T09:00:00"


def client(store, worker=None, finder=moving_sack, run=lambda job: job(), **more):
    return TestClient(create_app(store, worker or FakeWorker(down=True), finder=finder, run=run, **more),
                      base_url="http://127.0.0.1")


@pytest.fixture
def belt(store, tmp_path):
    return store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))


def videos(app):
    return app.get("/videos").json()["videos"]


def add(app, path):
    return app.post("/videos", json={"path": str(path), "camera": "door", "started_at": AT})


def upload(app, path, name="v.mp4"):
    return app.post("/videos/upload", data={"camera": "door", "started_at": AT},
                    files={"file": (name, path.read_bytes(), "video/mp4")})


def test_a_video_is_added_without_the_pod_and_says_why_people_are_not_indexed(store, video_file):
    app = client(store)
    assert add(app, video_file).status_code == 200
    [video] = videos(app)
    assert not video["indexed"] and "pod" in video["index_note"]


def test_people_can_be_indexed_later_once_the_pod_is_there(store, video_file):
    worker = FakeWorker([worker_track("a")], down=True)
    app = client(store, worker)
    video_id = add(app, video_file).json()["id"]
    worker.down = False
    app.post(f"/videos/{video_id}/index")
    [video] = videos(app)
    assert (video["indexed"], video["index_note"], video["people"]) == (True, "", 1)


@pytest.mark.parametrize("name", ["v.mp4", "../../escape.mp4"], ids=["plain", "a_name_with_a_path_in_it"])
def test_a_chosen_file_is_copied_in_and_removing_the_video_deletes_the_copy(store, video_file, name):
    app = client(store)
    video_id = upload(app, video_file, name).json()["id"]
    [copy] = (store.data_dir / "uploads").iterdir()
    assert videos(app)[0]["id"] == video_id
    assert app.delete(f"/videos/{video_id}").status_code == 200
    assert videos(app) == [] and not copy.exists() and video_file.exists()


def test_a_chosen_file_that_is_not_a_video_is_refused_and_not_kept(store, tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_text("no")
    assert upload(client(store), junk).status_code == 400
    assert list((store.data_dir / "uploads").iterdir()) == []


def test_removing_a_video_added_by_path_keeps_the_file_and_forgets_its_scans(store, video_file):
    app = client(store)
    video_id = add(app, video_file).json()["id"]
    app.post("/searches", json={"video_id": video_id, "word": "sack"})
    app.delete(f"/videos/{video_id}")
    assert video_file.exists() and app.get("/searches").json()["searches"] == []


def test_a_removed_scan_stops_looking(store, belt):
    looked = []

    def finder(path, word):
        looked.append(path)
        app.delete(f"/searches/{app.get('/searches').json()['searches'][0]['id']}")
        return []

    app = client(store, finder=finder)
    app.post("/searches", json={"video_id": belt.id, "word": "sack"})
    assert app.get("/searches").json()["searches"] == [] and len(looked) <= 8


def test_a_scan_cut_off_by_a_restart_carries_on_from_where_it_stopped(store, belt):
    search = store.add_search(belt.id, "sack")
    store.save_search(search["id"], "running", 20, [[]] * 8)
    looked = []
    app = client(store, finder=lambda path, word: looked.append(path) or [])
    [now] = app.get("/searches").json()["searches"]
    assert (now["status"], now["done"], len(looked)) == ("done", 20, 12)


def test_two_zones_on_one_camera_cannot_share_a_name(store, belt):
    app = client(store)
    body = {"camera": "belt cam", "name": "Belt", "points": [[0, 0], [1, 1]]}
    assert app.post("/zones", json=body).status_code == 200
    assert app.post("/zones", json=body | {"name": " belt "}).status_code == 400
    assert app.post("/zones", json=body | {"camera": "gate"}).status_code == 200


def test_a_find_says_which_video_and_second_to_play(store, belt):
    app = client(store)
    search = app.post("/searches", json={"video_id": belt.id, "word": "sack"}).json()["id"]
    [hit] = app.get(f"/searches/{search}").json()["hits"]
    assert (hit["video_id"], hit["start"]) == (belt.id, 0)


def ask(app, **more):
    return app.post("/ask", json={"question": "find the sack"} | more).json()


def reads_as_find(question, zones):
    return Form("seen", "sack", None, None, None)


def test_a_question_can_be_kept_to_one_video(store, belt, tmp_path):
    store.add_video(make_video(tmp_path / "other.mp4", seconds=4), "gate", datetime(2026, 12, 24, 9))
    app = client(store, reader=reads_as_find)
    ask(app, video_id=belt.id)
    assert [s["video_id"] for s in app.get("/searches").json()["searches"]] == [belt.id]


def test_an_unfinished_answer_says_more_is_coming_and_asking_again_does_not_restart_a_failure(store, belt):
    queued = []
    app = client(store, reader=reads_as_find, run=queued.append, finder=lambda path, word: 1 / 0)
    assert ask(app)["pending"] is True
    queued.pop()()
    assert ask(app, again=True)["pending"] is False and queued == []


def test_a_thing_that_never_left_is_said_in_plain_words(store, belt):
    store.add_zone("belt cam", "bay", [[0, 0], [1, 0], [1, 1], [0, 1]])
    app = client(store, finder=lambda path, word: [[0.4, 0.4, 0.2, 0.2, 0.9]],
                 reader=lambda question, zones: Form("missing", "sack", "bay", None, None))
    assert "bay was never without a sack on belt cam" in ask(app)["text"]
