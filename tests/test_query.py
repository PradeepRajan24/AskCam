from datetime import date, datetime

import numpy as np
import pytest

from tests.conftest import FakeWorker, worker_track
from vs.index import index_video
from vs.query import ask, rerun
from vs.worker_api import WorkerTrack, WorkerUnavailable
from vs.worker_api import Plan

TODAY = date(2026, 12, 25)
EVERY = Plan("every", subject="person", condition="is not wearing a mask")
EXAMPLES = Plan("examples", subject="person", condition="is carrying a box")


@pytest.fixture
def indexed(store, video_file):
    def build(tracks):
        video = store.add_video(video_file, "door", datetime(2026, 12, 24, 9))
        index_video(store, FakeWorker(tracks), video.id)
        return video

    return build


def people(count):
    return [worker_track(f"p{i}", vec=(1.0, i / count)) for i in range(count)]


def test_every_question_checks_all_person_tracks_not_only_top_matches(store, indexed):
    indexed(people(30) + [worker_track("van", label="truck")])
    answer = ask(store, FakeWorker(plan=EVERY, verdicts={b"p29": "yes"}), "q", TODAY)
    assert answer.checked == 30
    assert [h.track.crops[0].read_bytes() for h in answer.hits] == [b"p29"]
    assert "Checked 30" in answer.text


def test_cant_tell_is_listed_separately_and_never_counted_compliant(store, indexed):
    indexed(people(2))
    answer = ask(store, FakeWorker(plan=EVERY, verdicts={b"p0": "cant_tell"}), "q", TODAY)
    assert answer.hits == [] and len(answer.unclear) == 1
    assert "1 could not be judged" in answer.text


def test_saved_verdicts_are_not_checked_again(store, indexed):
    indexed(people(3))
    ask(store, FakeWorker(plan=EVERY), "q", TODAY)
    second = FakeWorker(plan=EVERY)
    assert ask(store, second, "q", TODAY).checked == 3
    assert second.checked == []


def test_reindexing_forgets_old_verdicts(store, indexed):
    indexed(people(1))
    ask(store, FakeWorker(plan=EVERY, verdicts={b"p0": "yes"}), "q", TODAY)
    indexed([worker_track("new")])
    assert ask(store, FakeWorker(plan=EVERY), "q", TODAY).hits == []


@pytest.mark.parametrize("plan", [
    Plan("every", camera="yard", condition="x"),
    Plan("every", start=datetime(2026, 12, 20), end=datetime(2026, 12, 20, 23), condition="x"),
], ids=["unknown_camera", "date_without_footage"])
def test_no_footage_for_that_date_or_camera_says_so(store, indexed, plan):
    indexed(people(1))
    assert ask(store, FakeWorker(plan=plan), "q", TODAY).text == "No footage for that time or camera."


def test_tracks_outside_the_asked_hours_are_not_checked(store, indexed):
    indexed([worker_track("early", start=0, end=0.2), worker_track("late", start=1.5, end=1.9)])
    plan = Plan("every", start=datetime(2026, 12, 24, 9, 0, 1), condition="x")
    assert ask(store, FakeWorker(plan=plan), "q", TODAY).checked == 1


def test_unindexed_footage_is_named(store, video_file):
    store.add_video(video_file, "door", datetime(2026, 12, 24, 9))
    answer = ask(store, FakeWorker(plan=EVERY), "q", TODAY)
    assert "Not indexed yet: cam.mp4" in answer.text


def test_no_match_says_not_found(store, indexed):
    indexed(people(2))
    assert ask(store, FakeWorker(plan=EXAMPLES), "q", TODAY).text.startswith("Not found in the indexed footage")


def test_examples_question_returns_top_five_by_similarity(store, indexed):
    indexed(people(30))
    worker = FakeWorker(plan=EXAMPLES, verdicts={f"p{i}".encode(): "yes" for i in range(30)})
    answer = ask(store, worker, "q", TODAY)
    assert [h.track.crops[0].read_bytes() for h in answer.hits] == [b"p0", b"p1", b"p2", b"p3", b"p4"]
    assert len(worker.checked) == 20 and "Checked 20" in answer.text


def test_timeline_lists_activity_in_time_order_and_reruns(store, indexed):
    indexed([worker_track("b", start=1.0, end=1.5), worker_track("a", start=0.0, end=0.5)])
    answer = ask(store, FakeWorker(plan=Plan("timeline")), "what happened?", TODAY)
    assert [h.at.second for h in answer.hits] == [0, 1]
    assert rerun(store, FakeWorker(), answer.query_id).hits[0].track.id == answer.hits[0].track.id


@pytest.mark.parametrize("subject", [None, "people", "worker"], ids=["missing", "plural", "unknown"])
def test_every_case_checks_people_whatever_the_parser_calls_them(store, indexed, subject):
    indexed(people(2) + [worker_track("car", label="car")])
    plan = Plan("every", subject=subject, condition="is wearing a mask", negate=True)
    worker = FakeWorker(plan=plan, verdicts={b"p0": "yes", b"p1": "no"})
    answer = ask(store, worker, "q", TODAY)
    assert answer.checked == 2 and b"car" not in worker.checked
    assert [h.track.crops[0].read_bytes() for h in answer.hits] == [b"p1"]


def test_nothing_to_check_is_not_reported_as_not_found(store, indexed):
    indexed([worker_track("car", label="car")])
    assert ask(store, FakeWorker(plan=EVERY), "q", TODAY).text.startswith("No person appearances")


def test_answer_says_which_hours_were_searched(store, indexed):
    indexed(people(1))
    plan = Plan("every", start=datetime(2026, 12, 24, 8), end=datetime(2026, 12, 24, 17), condition="x")
    assert "Searched: door 2026-12-24 09:00:00 to 09:00:02." in ask(store, FakeWorker(plan=plan), "q", TODAY).text


def test_counts_leave_out_doubtful_sightings_but_still_check_them(store, indexed):
    box = (10.0, 10.0, 10.0, 20.0)
    indexed([WorkerTrack("person", 0, 1.9, [b"solid"], [1, 0], {0: box, 1: box}),
             WorkerTrack("person", 1.5, 1.5, [b"blip"], [0, 1], {1: (70.0, 10.0, 2.0, 5.0)})])
    worker = FakeWorker(plan=EVERY, verdicts={b"solid": "yes", b"blip": "yes"})
    answer = ask(store, worker, "q", TODAY)
    assert answer.checked == 2 and len(answer.hits) == 2
    assert answer.text.startswith("1 match, plus 1 brief or partial sighting.")
    assert answer.hits[0].track.crops[0].read_bytes() == b"solid"


@pytest.mark.parametrize("question", [
    "Who was wearing white?", "How many people wore white?", "Was anyone wearing white?",
    "Did anybody carry a box?", "Show how many carried a box",
])
def test_who_and_how_many_questions_check_everyone_even_if_the_parser_wants_examples(store, indexed, question):
    indexed(people(30))
    answer = ask(store, FakeWorker(plan=EXAMPLES), question, TODAY)
    assert answer.checked == 30
    assert "detector missed" in answer.text


@pytest.mark.parametrize("question", ["Show me someone carrying a box", "Find a person who is carrying a box"])
def test_show_me_questions_still_return_examples(store, indexed, question):
    indexed(people(30))
    answer = ask(store, FakeWorker(plan=EXAMPLES), question, TODAY)
    assert answer.checked == 20


def test_answer_says_how_many_different_people_the_matches_look_like(store, video_file):
    video = store.add_video(video_file, "door", datetime(2026, 12, 24, 9))
    seen = [worker_track("a", start=0, end=5), worker_track("b", start=60, end=65)]
    index_video(store, FakeWorker(seen), video.id, embed=lambda crops: np.array([[1.0, 0.0]] * len(crops)))
    answer = ask(store, FakeWorker(plan=EVERY, verdicts={b"a": "yes", b"b": "yes"}), "q", TODAY)
    assert "2 match, which look like about 1 different person" in answer.text


def test_entries_are_checked_eight_at_a_time(store, indexed):
    indexed(people(20))
    worker = FakeWorker(plan=EVERY)
    assert ask(store, worker, "q", TODAY).checked == 20
    assert worker.batches == [8, 8, 4]


def test_batches_answered_before_a_failure_are_not_asked_again(store, indexed):
    indexed(people(20))

    class DropsSecondBatch(FakeWorker):
        def check(self, crop_sets, condition):
            if self.batches:
                raise WorkerUnavailable("dropped")
            return super().check(crop_sets, condition)

    with pytest.raises(WorkerUnavailable):
        ask(store, DropsSecondBatch(plan=EVERY), "q", TODAY)
    worker = FakeWorker(plan=EVERY)
    ask(store, worker, "q", TODAY)
    assert worker.batches == [8, 4]
