import pytest

from vs.zones import crossings, empty, follow, occupied


def box(cx, cy, size=0.1):
    return [cx - size / 2, cy - size / 2, size, size, 0.9]


def test_a_thing_moving_a_little_each_picture_is_one_track():
    frames = [[box(0.1 + 0.05 * i, 0.5)] for i in range(6)]
    assert [len(t) for t in follow(frames)] == [6]


def test_two_things_apart_stay_two_tracks_and_a_short_miss_is_bridged():
    frames = [[box(0.2, 0.2), box(0.8, 0.8)], [box(0.8, 0.8)], [box(0.2, 0.2), box(0.8, 0.8)]]
    assert sorted(len(t) for t in follow(frames)) == [2, 3]


DOWN = [(0.5, 0.0), (0.5, 1.0)]


def moving(*xs, y=0.5):
    return follow([[box(x, y, 0.2)] for x in xs])


@pytest.mark.parametrize(("xs", "expected"), [
    ((0.35, 0.45, 0.55, 0.65), 1),
    ((0.65, 0.55, 0.45, 0.35), 1),
    ((0.45, 0.55, 0.45, 0.45), 0),
    ((0.45, 0.55, 0.45, 0.55), 1),
    ((0.1, 0.2, 0.3, 0.4), 0),
], ids=["one_way", "other_way", "jitter_back", "jitter_then_through", "never_reaches"])
def test_each_thing_counts_once_and_only_if_it_ends_up_across(xs, expected):
    assert len(crossings(moving(*xs), DOWN)) == expected


def test_passing_beyond_the_end_of_the_line_does_not_count():
    assert crossings(moving(0.35, 0.45, 0.55, y=0.9), [(0.5, 0.0), (0.5, 0.5)]) == []


def test_the_two_directions_differ():
    [there], [back] = crossings(moving(0.45, 0.55), DOWN), crossings(moving(0.55, 0.45), DOWN)
    assert there[1] == -back[1]


AREA = [(0.0, 0.0), (0.5, 0.0), (0.5, 1.0), (0.0, 1.0)]


def test_time_in_an_area_bridges_flicker_and_ignores_a_single_picture():
    inside, outside = [box(0.2, 0.5)], [box(0.8, 0.5)]
    frames = [inside, inside, [], inside, outside, outside, outside, outside, inside, outside, outside, outside]
    assert occupied(frames, AREA, bridge=2) == [(0, 4)]


def test_empty_time_is_what_is_left():
    assert empty([(2, 4), (6, 8)], 10) == [(0, 2), (4, 6), (8, 10)]
