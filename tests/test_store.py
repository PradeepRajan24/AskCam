from datetime import datetime

import pytest

from vs.media import BadVideo
from vs.store import Store


def test_adding_the_same_file_twice_returns_one_video(store, video_file):
    first = store.add_video(video_file, "door", datetime(2026, 12, 24, 9))
    second = store.add_video(video_file, "door", datetime(2026, 12, 24, 9))
    assert first.id == second.id
    assert len(store.videos()) == 1


def test_unreadable_file_is_rejected(store, tmp_path):
    bad = tmp_path / "notes.mp4"
    bad.write_text("not a video")
    with pytest.raises(BadVideo):
        store.add_video(bad, "door", datetime(2026, 12, 24, 9))
    assert store.videos() == []


def test_videos_filtered_by_camera_and_time_overlap(store, video_file):
    store.add_video(video_file, "door", datetime(2026, 12, 24, 23, 59, 59))
    next_day = dict(start=datetime(2026, 12, 25), end=datetime(2026, 12, 25, 23, 59))
    assert len(store.videos(**next_day)) == 1
    assert store.videos(camera="yard") == []
    assert store.videos(start=datetime(2026, 12, 26)) == []


def test_answers_cached_from_the_previous_checking_model_are_not_reused(tmp_path):
    store = Store(tmp_path / "data")
    with store.db:
        store.db.execute("CREATE TABLE IF NOT EXISTS checks(track_id TEXT, condition TEXT, verdict TEXT)")
        store.db.execute("INSERT INTO checks VALUES('t', 'is wearing a cap', 'yes')")
    assert Store(tmp_path / "data").verdict("t", "is wearing a cap") is None
