from datetime import datetime

import pytest

from tests.conftest import make_video
from tests.test_count import app, zone  # noqa: F401  (app is a fixture)

URL = "rtsp://admin:hunter2@192.168.1.20:554/stream1"


class Recorder:
    """Stands in for ffmpeg."""
    made = []

    def __init__(self, command, **kwargs):
        self.command, self.code = command, None
        Recorder.made.append(self)

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 0

    def wait(self, timeout=None):
        return self.code


@pytest.fixture
def live(app):
    Recorder.made = []
    app.app.state.cameras.popen = Recorder
    return app


def add(live, **extra):
    return live.post("/cameras", json={"name": "gate", "url": URL} | extra)


def tick(live, now=datetime(2026, 12, 28, 12)):
    live.app.state.cameras.tick(now)


def piece(live, name, seconds=3):
    folder = live.app.state.store.data_dir / "live" / "1"
    folder.mkdir(parents=True, exist_ok=True)
    return make_video(folder / f"{name}.mp4", seconds=seconds)


def gate_videos(live):
    return [v for v in live.get("/videos").json()["videos"] if v["camera"] == "gate"]


def test_adding_a_camera_starts_recording_it(live):
    assert add(live).status_code == 200
    [recorder] = Recorder.made
    assert URL in recorder.command and "segment" in recorder.command


def test_the_password_is_never_sent_back(live):
    add(live)
    [camera] = live.get("/cameras").json()["cameras"]
    assert camera["address"] == "rtsp://192.168.1.20:554/stream1" and "hunter2" not in live.get("/cameras").text


@pytest.mark.parametrize("url", ["file:///etc/passwd", "/etc/passwd", "-i x", "rtsp://"],
                         ids=["file", "path", "option", "no_host"])
def test_only_a_network_camera_address_is_taken(live, url):
    assert add(live, url=url).status_code == 400 and Recorder.made == []


def test_two_cameras_cannot_share_a_name(live):
    add(live)
    assert add(live).status_code == 409


def test_a_finished_piece_becomes_a_video_and_the_one_being_written_waits(live):
    add(live)
    piece(live, "20261228-115000", 3)
    piece(live, "20261228-115500", 4)
    tick(live)
    [video] = gate_videos(live)
    assert video["at"] == "2026-12-28T11:50:00"


def test_stopping_takes_in_the_last_piece(live):
    add(live)
    piece(live, "20261228-115000")
    live.put("/cameras/1", json={"on": False})
    assert Recorder.made[0].code == 0 and len(gate_videos(live)) == 1
    tick(live)
    assert len(Recorder.made) == 1


def test_a_recorder_that_died_is_started_again_and_says_why(live):
    add(live)
    Recorder.made[0].code = 1
    (live.app.state.store.data_dir / "live" / "1" / "ffmpeg.log").write_text(f"{URL}: Connection refused\n")
    tick(live)
    [camera] = live.get("/cameras").json()["cameras"]
    assert len(Recorder.made) == 2 and "Connection refused" in camera["note"] and "hunter2" not in camera["note"]


def test_a_half_written_piece_is_thrown_away(live):
    add(live)
    broken = piece(live, "20261228-115000")
    broken.write_bytes(b"not a video")
    live.put("/cameras/1", json={"on": False})
    assert gate_videos(live) == [] and not broken.exists()


def test_old_recordings_are_removed_and_other_videos_are_not(live, tmp_path):
    live.post("/videos", json={"path": str(make_video(tmp_path / "own.mp4", seconds=5)), "camera": "gate",
                               "started_at": "2026-12-01T09:00:00"})
    add(live, keep_hours=1)
    piece(live, "20261228-090000", 3)
    piece(live, "20261228-113000", 4)
    live.put("/cameras/1", json={"on": False})
    tick(live)
    assert sorted(v["at"] for v in gate_videos(live)) == ["2026-12-01T09:00:00", "2026-12-28T11:30:00"]


def test_a_full_disk_pauses_recording(live, monkeypatch):
    monkeypatch.setattr("vs.cameras.free_bytes", lambda path: 0)
    add(live)
    [camera] = live.get("/cameras").json()["cameras"]
    assert Recorder.made == [] and "free" in camera["note"]


def test_a_recorded_piece_is_checked_for_alerts(live):
    area = live.post("/zones", json={"camera": "gate", "name": "door", "points": [[0, 0], [0.45, 0], [0.45, 1], [0, 1]]}).json()["id"]
    live.post("/monitors", json={"word": "sack", "zone_id": area, "missing": False, "minutes": 0})
    add(live)
    piece(live, "20261228-115000", 11)
    live.put("/cameras/1", json={"on": False})
    [hit] = live.get("/alerts").json()["hits"]
    assert hit["camera"] == "gate"


def test_removing_a_camera_stops_it_and_keeps_what_it_recorded(live):
    add(live)
    piece(live, "20261228-115000")
    assert live.delete("/cameras/1").status_code == 200
    assert Recorder.made[0].code == 0 and len(gate_videos(live)) == 1 and live.get("/cameras").json()["cameras"] == []
