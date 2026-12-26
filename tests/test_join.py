import numpy as np

from datetime import datetime

from vs.query import Hit, _people
from vs.join import doubtful, join_tracks, same_people
from vs.store import Track

HERE, THERE = (10, 10, 10, 20), (70, 10, 10, 20)


def track(name, start, end, box=HERE, vec=(1.0, 0.0), label="person"):
    return Track(name, "v", label, start, end, [f"{name}.jpg"], np.array(vec),
                 {s: box for s in range(int(start), int(end) + 1)})


def test_pieces_of_one_person_become_one():
    [joined] = join_tracks([track("a", 0, 3), track("b", 5, 9)])
    assert (joined.id, joined.start_s, joined.end_s) == ("a", 0, 9)
    assert joined.crops == ["a.jpg", "b.jpg"] and sorted(joined.boxes) == [0, 1, 2, 3, 5, 6, 7, 8, 9]


def test_a_duplicate_box_on_the_same_person_is_folded_in():
    assert len(join_tracks([track("a", 0, 9), track("b", 4, 4)])) == 1


def test_different_places_looks_times_or_labels_stay_apart():
    first = track("a", 0, 3)
    for other in [track("far", 5, 9, box=THERE), track("other_look", 5, 9, vec=(0.0, 1.0)),
                  track("much_later", 30, 40), track("bag", 5, 9, label="car"),
                  track("beside", 1, 3, box=THERE)]:
        assert len(join_tracks([first, other])) == 2, other.id


def test_blips_and_boxes_inside_a_longer_one_are_doubtful_but_kept():
    main = track("main", 0, 20, box=(10, 10, 20, 40))
    inside = track("inside", 4, 6, box=(12, 12, 8, 10))
    blip = track("blip", 8, 8, box=THERE)
    passer = track("passer", 2, 6, box=THERE)
    assert doubtful([main, inside, blip, passer]) == {"inside", "blip"}


def test_two_long_overlapping_people_are_both_counted():
    front = track("front", 0, 20, box=(10, 10, 20, 40))
    behind = track("behind", 0, 18, box=(12, 12, 8, 10))
    assert doubtful([front, behind]) == set()


def seen_as(name, start, end, look):
    return Track(name, "v", "person", start, end, [], np.array((1.0, 0.0)),
                 {s: HERE for s in range(int(start), int(end) + 1)}, None if look is None else np.array(look))


def test_entries_that_look_alike_are_counted_as_one_person():
    found = same_people([seen_as("a", 0, 9, (1, 0)), seen_as("b", 60, 69, (1, 0.1)), seen_as("c", 90, 99, (0, 1))])
    assert [[t.id for t in group] for group in found] == [["a", "b"], ["c"]]


def test_look_alikes_seen_at_the_same_time_are_different_people():
    assert len(same_people([seen_as("a", 0, 9, (1, 0)), seen_as("b", 0, 9, (1, 0))])) == 2


def test_entries_with_no_person_match_score_each_count_alone():
    assert len(same_people([seen_as("a", 0, 9, None), seen_as("b", 60, 69, None)])) == 2


def test_only_somewhat_alike_entries_are_counted_as_different_people():
    assert len(same_people([seen_as("a", 0, 9, (1, 0)), seen_as("b", 60, 69, (1, 0.48))])) == 2


def test_the_same_clothes_on_another_day_count_as_another_person():
    entries = [seen_as("a", 0, 9, (1, 0)), seen_as("b", 60, 69, (1, 0)), seen_as("c", 30, 39, (1, 0))]
    days = 24, 24, 25
    hits = [Hit(t, None, datetime(2026, 12, day, 9)) for t, day in zip(entries, days)]
    assert _people(hits, set()) == ", which look like about 2 different people"
