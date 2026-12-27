from datetime import datetime

import numpy as np
import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, worker_track
from vs.media import cut_clip, probe
from vs.query import similar
from vs.web import create_app
from vs.worker_api import Plan

AT = datetime(2026, 12, 24, 9)
TRACKS = [worker_track("a", vec=(1, 0)), worker_track("close", vec=(1, 0.1)), worker_track("far", vec=(0, 1)),
          worker_track("van", label="truck", vec=(1, 0))]


def client(store, worker):
    return TestClient(create_app(store, worker, run=lambda job: job()), base_url="http://127.0.0.1")


def add(app, video_file):
    return app.post("/videos", json={"path": str(video_file), "camera": "door", "started_at": AT.isoformat()})


def test_similar_excludes_the_chosen_track_and_ranks_by_appearance(store, video_file):
    add(client(store, FakeWorker(TRACKS)), video_file)
    chosen = store.tracks([store.videos()[0].id])
    chosen = next(t for t in chosen if t.crops[0].read_bytes() == b"a")
    found = similar(store, chosen.id)
    assert [h.track.crops[0].read_bytes() for h in found] == [b"close", b"far"]


def test_clip_is_clamped_to_video_bounds(store, video_file, tmp_path):
    video = store.add_video(video_file, "door", AT)
    clip = cut_clip(video, 0.5, 30.0, tmp_path / "clips", "x")
    assert probe(clip) == pytest.approx(2.0, abs=0.2)


def test_ask_returns_clip_links_with_camera_and_time(store, video_file):
    app = client(store, FakeWorker(TRACKS[:1], plan=Plan("timeline")))
    add(app, video_file)
    [hit] = app.post("/ask", json={"question": "what happened?"}).json()["hits"]
    assert (hit["camera"], hit["at"]) == ("door", "2026-12-24T09:00:00")
    assert app.get(hit["clip"]).headers["content-type"] == "video/mp4"


def test_a_question_that_needs_the_pod_returns_a_readable_message(store, video_file):
    app = client(store, FakeWorker(down=True))
    add(app, video_file)
    response = app.post("/ask", json={"question": "who wore white?"})
    assert response.status_code == 503 and "Start the pod" in response.json()["detail"]
    assert [v.indexed for v in store.videos()] == [False]


def test_adding_an_indexed_video_again_does_not_use_the_pod(store, video_file):
    add(client(store, FakeWorker(TRACKS)), video_file)
    assert add(client(store, FakeWorker(down=True)), video_file).status_code == 200


@pytest.mark.parametrize("url", ["/clips/nope", "/clips/..%2F..%2Findex.db", "/similar/nope"])
def test_unknown_track_id_is_404(store, url):
    assert client(store, FakeWorker()).get(url).status_code == 404


def test_requests_for_another_host_name_are_refused(store):
    app = TestClient(create_app(store, FakeWorker()), base_url="http://evil.example")
    assert app.get("/").status_code == 400


def test_find_this_person_says_which_matches_are_weak(store, video_file):
    worker = FakeWorker([worker_track("a"), worker_track("b"), worker_track("c")])
    looks = {b"a": (1.0, 0.0), b"b": (0.0, 1.0), b"c": (0.9, 0.1)}
    app = TestClient(create_app(store, worker, lambda paths: [np.array(looks[p.read_bytes()]) for p in paths], run=lambda job: job()),
                     base_url="http://127.0.0.1")
    add(app, video_file)
    chosen = next(t for t in store.tracks([store.videos()[0].id]) if t.crops[0].read_bytes() == b"a")
    assert [h["match"] for h in app.get(f"/similar/{chosen.id}").json()["hits"]] == ["likely", "weak"]
