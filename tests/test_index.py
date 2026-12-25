from datetime import datetime

import httpx
import pytest

from tests.conftest import FakeWorker, worker_track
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
