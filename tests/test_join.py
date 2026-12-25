import numpy as np

from vs.join import join_tracks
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
