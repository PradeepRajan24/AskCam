import pickle
import sqlite3
from datetime import datetime

import numpy as np
import pytest
import torch

from tests.conftest import FakeWorker, worker_track
from tests.test_join import track
from vs.index import index_video
from vs.join import join_tracks
from vs.query import similar
from vs.reid import load_embedder, refresh
from vs.store import Store

AT = datetime(2026, 12, 24, 9)


def with_person(name, start, end, vec):
    return track(name, start, end).__class__(**{**track(name, start, end).__dict__, "person_vec": np.array(vec)})


def test_person_matching_decides_joining_when_both_have_it():
    assert len(join_tracks([with_person("a", 0, 3, (1, 0)), with_person("b", 5, 9, (0, 1))])) == 2
    assert len(join_tracks([with_person("a", 0, 3, (1, 0)), with_person("b", 5, 9, (1, 0.1))])) == 1


def by_first_letter(paths):
    looks = {b"a": (1.0, 0.0), b"b": (0.0, 1.0), b"c": (0.9, 0.1)}
    return [np.array(looks[p.read_bytes()]) for p in paths]


def test_indexing_stores_person_vectors_and_find_this_person_uses_them(store, video_file):
    video = store.add_video(video_file, "door", AT)
    # by the general vector "b" looks like "a"; by the person vector "c" does
    worker = FakeWorker([worker_track("a"), worker_track("b"), worker_track("c", vec=(0, 1)),
                         worker_track("v", label="car")])
    index_video(store, worker, video.id, embed=by_first_letter)
    tracks = {t.crops[0].read_bytes(): t for t in store.tracks([video.id])}
    assert tracks[b"v"].person_vec is None
    assert [h.track.crops[0].read_bytes() for h in similar(store, tracks[b"a"].id)] == [b"c", b"b"]


def test_index_made_before_person_matching_still_opens(tmp_path):
    db = sqlite3.connect(tmp_path / "index.db")
    db.execute("CREATE TABLE tracks(id TEXT PRIMARY KEY, video_id TEXT, label TEXT, start_s REAL, end_s REAL,"
               " crops TEXT, image_vec BLOB, boxes TEXT)")
    db.execute("INSERT INTO tracks VALUES('t','v','person',0,1,'[]',x'0000803f','{}')")
    db.commit()
    db.close()
    assert Store(tmp_path).track("t").person_vec is None


class RunsCode:
    def __reduce__(self):
        return (print, ("ran",))


def test_weights_that_would_run_code_are_refused(tmp_path, capsys):
    bad = tmp_path / "w.pth"
    torch.save({"x": RunsCode()}, bad)
    with pytest.raises(pickle.UnpicklingError):
        load_embedder(bad)
    assert "ran" not in capsys.readouterr().out


def test_weights_for_another_model_are_refused(tmp_path):
    other = tmp_path / "w.pth"
    torch.save({"image_encoder.positional_embedding": torch.zeros(129, 768)}, other)
    with pytest.raises(RuntimeError, match="Missing key"):
        load_embedder(other)


def test_recalculating_appearance_keeps_the_saved_answers(store, video_file):
    video = store.add_video(video_file, "door", AT)
    index_video(store, FakeWorker([worker_track("a"), worker_track("v", label="car")]), video.id, embed=by_first_letter)
    person = next(t for t in store.tracks([video.id]) if t.label == "person")
    store.save_verdict(person.id, "is wearing a cap", "yes")
    assert refresh(store, lambda paths: [np.array((0.0, 1.0)) for _ in paths]) == 1
    assert store.track(person.id).person_vec.tolist() == [0.0, 1.0]
    assert store.verdict(person.id, "is wearing a cap") == "yes"


def test_people_who_only_look_somewhat_alike_are_not_joined():
    assert len(join_tracks([with_person("a", 0, 3, (1, 0)), with_person("b", 5, 9, (1, 0.6))])) == 2


def test_a_very_strong_person_match_in_the_same_place_is_joined_despite_time():
    far_apart = [with_person("a", 0, 3, (1, 0)), with_person("b", 20, 24, (1, 0.1))]
    side_by_side = [with_person("a", 0, 9, (1, 0)), with_person("b", 2, 8, (1, 0.1))]
    side_by_side[1].boxes.update({s: (14, 10, 10, 20) for s in side_by_side[1].boxes})
    assert len(join_tracks(far_apart)) == 1 and len(join_tracks(side_by_side)) == 1
