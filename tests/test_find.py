from datetime import datetime

import numpy as np

from tests.conftest import make_video
from vs.query import similar
from vs.store import Track

TALL, TALL_ELSEWHERE, TINY = (10, 10, 10, 30), (70, 10, 10, 30), (40, 10, 2, 5)


def saved(store, tmp_path, *entries):
    video = store.add_video(make_video(tmp_path / "v.mp4", seconds=2), "door", datetime(2026, 12, 24, 9))
    store.save_tracks(video.id, [
        Track(name, video.id, "person", first, last, [], np.ones(2), {s: box for s in range(first, last + 1)},
              np.array(vec))
        for name, first, last, box, vec in entries])


def marks(store, chosen):
    return {h.track.id: h.likely for h in similar(store, chosen)}


def test_someone_on_screen_at_the_same_time_elsewhere_is_not_the_same_person(store, tmp_path):
    saved(store, tmp_path, ("me", 0, 9, TALL, (1, 0)), ("beside", 0, 9, TALL_ELSEWHERE, (1, 0)),
          ("later", 20, 29, TALL_ELSEWHERE, (1, 0)))
    assert marks(store, "me") == {"later": True, "beside": False}


def test_two_likely_matches_cannot_both_be_on_screen_at_once(store, tmp_path):
    saved(store, tmp_path, ("me", 0, 9, TALL, (1, 0)), ("best", 20, 29, TALL, (1, 0.1)),
          ("rival", 20, 29, TALL_ELSEWHERE, (1, 0.3)))
    assert marks(store, "me") == {"best": True, "rival": False}


def test_figures_too_small_to_compare_are_never_likely(store, tmp_path):
    saved(store, tmp_path, ("me", 0, 9, TALL, (1, 0)), ("speck", 20, 29, TINY, (1, 0)))
    assert marks(store, "me") == {"speck": False}


def test_a_match_that_is_only_somewhat_alike_is_not_likely(store, tmp_path):
    saved(store, tmp_path, ("me", 0, 9, TALL, (1, 0)), ("alike", 20, 29, TALL, (1, 0.6)))
    assert marks(store, "me") == {"alike": False}


def test_clothes_are_only_trusted_on_the_same_day(store, tmp_path):
    saved(store, tmp_path, ("me", 0, 9, TALL, (1, 0)))
    later = store.add_video(make_video(tmp_path / "w.mp4", seconds=2, pattern="testsrc2"), "door", datetime(2026, 12, 25, 9))
    store.save_tracks(later.id, [Track("next-day", later.id, "person", 0, 9, [], np.ones(2),
                                       {s: TALL for s in range(10)}, np.array((1, 0)))])
    assert marks(store, "me") == {"next-day": False}


def crowd(store, tmp_path, alike, others):
    """"me", then entries one after another: some dressed like me, the rest nothing like me."""
    looks = [(1, 0)] * alike + [(0, 1)] * others
    saved(store, tmp_path, ("me", 0, 9, TALL, (1, 0)),
          *[(f"p{i}", 20 * i + 20, 20 * i + 29, TALL, vec) for i, vec in enumerate(looks)])
    return {h.unsure for h in similar(store, "me") if h.likely}


def test_matches_are_unsure_when_many_sightings_look_like_the_chosen_one(store, tmp_path):
    assert crowd(store, tmp_path, alike=5, others=25) == {True}


def test_matches_are_not_unsure_when_the_look_stands_out(store, tmp_path):
    assert crowd(store, tmp_path, alike=2, others=28) == {False}
