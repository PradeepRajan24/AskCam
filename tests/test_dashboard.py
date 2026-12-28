from datetime import datetime

from tests.conftest import make_video
from tests.test_count import app, scan, zone  # noqa: F401  (app is a fixture)


def board(app, **params):
    return app.get("/dashboard", params=params).json()


def test_an_empty_dashboard_has_nothing_to_show(app):
    data = board(app)
    assert data["totals"] == {"videos": 1, "seconds": 10} and data["things"] == data["seen"] == []


def test_a_finished_scan_shows_what_was_seen_crossed_and_timed(app):
    scan(app)
    zone(app, [[0.5, 0], [0.5, 1]])
    zone(app, [[0, 0], [0.45, 0], [0.45, 1], [0, 1]], name="loading")
    data = board(app)
    assert data["things"] == ["sack"]
    [seen] = data["seen"]
    assert (seen["camera"], seen["word"], seen["most"]) == ("belt cam", "sack", 1)
    assert data["lines"] == [{"camera": "belt cam", "zone": "belt", "word": "sack", "crossed": 1}]
    assert data["areas"] == [{"camera": "belt cam", "zone": "loading", "word": "sack", "seconds": 2, "of": 10}]


def test_busy_hours_average_what_was_visible_while_recording(app):
    scan(app)
    [hour] = board(app)["hours"]
    assert hour["hour"] == 9 and hour["watched"] == 10
    assert hour["average"]["sack"] == 0.4  # in 8 of 20 pictures


def test_a_day_can_be_picked(app, tmp_path):
    app.post("/videos", json={"path": str(make_video(tmp_path / "later.mp4", seconds=11)), "camera": "belt cam",
                              "started_at": "2026-12-25T14:00:00"})
    assert board(app)["days"] == ["2026-12-24", "2026-12-25"]
    data = board(app, day="2026-12-25")
    assert data["totals"]["videos"] == 1 and data["hours"] == []


def test_a_video_over_two_hours_of_the_clock_is_split_between_them(store):
    from vs.dashboard import by_hour

    frames = [[[0, 0, 1, 1, 0.9]]] * 8
    assert by_hour([(datetime(2026, 12, 24, 9, 59, 58), "box", frames)]) == [
        {"hour": 9, "watched": 2, "average": {"box": 1.0}}, {"hour": 10, "watched": 2, "average": {"box": 1.0}}]
