from dataclasses import replace
from datetime import datetime

import httpx
import pytest

from tests.conftest import FakeWorker, make_video, worker_track
from vs.index import index_video
from vs.worker_api import HttpWorker, WorkerUnavailable

AT = datetime(2026, 12, 24, 9)


def test_indexing_saves_tracks_and_crops(store, video_file):
    video = store.add_video(video_file, "door", AT)
    assert index_video(store, FakeWorker([worker_track("a"), worker_track("b")]), video.id) == 2
    crops = [t.crops[0] for t in store.tracks([video.id])]
    assert sorted(c.read_bytes() for c in crops) == [b"a", b"b"]
    assert all(c.is_relative_to(store.data_dir / "crops" / video.id) for c in crops)
    assert store.video(video.id).indexed


def test_worker_failure_leaves_video_unindexed_and_retryable(store, video_file):
    video = store.add_video(video_file, "door", AT)
    with pytest.raises(WorkerUnavailable):
        index_video(store, FakeWorker(down=True), video.id)
    assert store.tracks([video.id]) == []
    assert not store.video(video.id).indexed
    assert index_video(store, FakeWorker([worker_track("a")]), video.id) == 1


def test_video_with_nobody_is_indexed_with_zero_tracks(store, video_file):
    video = store.add_video(video_file, "door", AT)
    assert index_video(store, FakeWorker(), video.id) == 0
    assert store.video(video.id).indexed


def test_unreachable_pod_raises_worker_unavailable(video_file):
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    worker = HttpWorker(transport=httpx.MockTransport(refuse))
    with pytest.raises(WorkerUnavailable):
        worker.index(video_file)


def test_long_video_is_sent_in_pieces_with_times_kept(store, tmp_path):
    video = store.add_video(make_video(tmp_path / "long.mp4", seconds=6, keyframe_every=10), "door", AT)
    worker = FakeWorker([worker_track("a", start=0.5, end=1.0)])
    assert index_video(store, worker, video.id, chunk_s=2) == 3
    assert [t.start_s for t in store.tracks([video.id])] == pytest.approx([0.5, 2.5, 4.5], abs=0.2)


def test_reindexing_drops_old_clips(store, video_file):
    video = store.add_video(video_file, "door", AT)
    stale = store.data_dir / "clips" / f"{video.id[:12]}-0.mp4"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"old")
    index_video(store, FakeWorker([worker_track("a")]), video.id)
    assert not stale.exists()


def test_freshly_indexed_sightings_of_one_person_are_joined(store, video_file):
    video = store.add_video(video_file, "door", AT)
    box = {0: (10.0, 10.0, 10.0, 20.0)}
    pieces = [replace(worker_track("a", start=0, end=0.5), boxes=box),
              replace(worker_track("b", start=1, end=1.5), boxes={1: box[0]})]
    assert index_video(store, FakeWorker(pieces), video.id) == 1


@pytest.mark.parametrize("saved,expected", [("[0.5, 0, 1, 0.4]", [0.5, 0, 1, 0.4]), (None, None)])
def test_a_camera_with_a_saved_back_area_is_indexed_with_it(store, video_file, saved, expected):
    if saved:
        (store.data_dir / "zoom-door.json").write_text(saved)
    worker = FakeWorker()
    index_video(store, worker, store.add_video(video_file, "door", AT).id)
    assert worker.zoom == expected
