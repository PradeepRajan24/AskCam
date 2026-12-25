from tests.test_join import HERE, THERE, track
from vs.seats import longest_empty, propose_seats


def test_seats_are_where_someone_stayed_most_of_the_clip():
    seats = propose_seats([track("sitter", 0, 29), track("passer", 3, 5, box=THERE)], duration_s=30)
    assert seats == {"seat-1": HERE}


def test_longest_empty_stretch_ignores_who_it_is():
    tracks = [track("a", 0, 4), track("b", 17, 19), track("elsewhere", 5, 16, box=THERE)]
    assert longest_empty(HERE, tracks, duration_s=30) == (5, 17)


def test_occupied_throughout_has_no_empty_stretch():
    assert longest_empty(HERE, [track("a", 0, 29)], duration_s=30) == (0, 0)
