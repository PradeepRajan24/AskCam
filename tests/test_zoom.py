import numpy as np

from pod.tracks import Detection, zoomed

FRAME = np.zeros((1000, 1000, 3), dtype=np.uint8)


def views(full=(), tiles=()):
    calls = iter([list(full), *[list(t) for t in tiles], [], [], [], []])
    return zoomed(lambda image: next(calls))(FRAME)


def d(x1, y1, x2, y2, score=0.9):
    return Detection("person", (x1, y1, x2, y2), score)


def test_someone_only_visible_zoomed_is_added_in_frame_coordinates():
    # second tile is top-to-bottom: it starts at y=425 in the frame
    [found] = views(tiles=[[], [d(10, 10, 30, 50)]])
    assert found.box == (10, 435, 30, 475)


def test_the_same_person_seen_twice_is_one_box():
    assert len(views(full=[d(10, 10, 100, 200)], tiles=[[d(12, 12, 101, 199, 0.8)]])) == 1


def test_a_person_cut_by_a_tile_edge_is_ignored():
    # the first tile ends at x=575, inside the frame
    assert views(tiles=[[d(500, 10, 575, 200)]]) == []


def test_a_small_person_behind_a_big_one_is_kept():
    assert len(views(full=[d(10, 10, 300, 500)], tiles=[[d(50, 50, 90, 110)]])) == 2
