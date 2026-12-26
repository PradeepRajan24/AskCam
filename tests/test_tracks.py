import numpy as np

from pod.tracks import Detection, build_tracks, with_tracker, zoomed


def frame(at=None, size=(1080, 1920)):
    image = np.zeros((*size, 3), dtype=np.uint8)
    if at is not None:
        image[500:600, at:at + 40] = 255
    return image


def frames(images, fps=4):
    return [(i / fps, image) for i, image in enumerate(images)]


class Detect:
    def __init__(self, *results):
        self.results, self.calls = list(results), 0

    def __call__(self, image):
        self.calls += 1
        return self.results[min(self.calls, len(self.results)) - 1]


def person(x=100, score=0.9):
    return Detection("person", (x, 500, x + 40, 600), score)


def test_still_frames_reuse_detections_so_a_standing_person_stays():
    detect = Detect([person()])
    [track] = build_tracks(frames([frame(100)] * 40), detect)
    assert (track.start_s, track.end_s) == (0.0, 9.75)
    assert detect.calls == 2  # once, then the 5 s re-check


def test_small_change_in_a_large_frame_is_detected_again():
    detect = Detect([person(100)], [person(120)])
    build_tracks(frames([frame(100), frame(120)]), detect)
    assert detect.calls == 2


def test_someone_seen_in_a_single_sample_is_kept():
    detect = Detect([], [person(score=0.25)], [])
    [track] = build_tracks(frames([frame(), frame(100), frame()]), detect)
    assert (track.label, track.start_s, track.end_s) == ("person", 0.25, 0.25)


def test_two_people_apart_stay_two_tracks():
    detect = Detect([person(100), person(900)])
    assert len(build_tracks(frames([frame(100)] * 8), detect)) == 2


def test_track_keeps_at_most_five_crops_and_one_box_per_second():
    [track] = build_tracks(frames([frame(100)] * 200), Detect([person()]))
    assert len(track.crops) == 5
    assert sorted(track.boxes) == list(range(50))
    assert track.boxes[0] == (100 / 1920 * 100, 500 / 1080 * 100, 40 / 1920 * 100, 100 / 1080 * 100)


def test_still_scene_is_detected_again_so_one_miss_does_not_hide_someone():
    detect = Detect([], [person()])
    [track] = build_tracks(frames([frame(100)] * 40), detect)
    assert track.start_s == 5.0


def test_empty_box_is_ignored():
    assert build_tracks(frames([frame(100)]), Detect([Detection("person", (5, 5, 5, 50), 0.9)])) == []


def test_people_of_different_sizes_are_followed_across_frames():
    small = Detection("person", (100, 500, 140, 600), 0.9)
    large = Detection("person", (900, 300, 1000, 700), 0.8)
    detect = Detect([small, large])
    assert len(build_tracks(frames([frame(100), frame(900), frame(100)]), detect)) == 2


class Tracker:
    """Stands in for OccluBoost: same id for every person box, or none while unconfirmed."""

    def __init__(self, confirm=True):
        self.confirm, self.seen = confirm, []

    def update(self, rows, image):
        self.seen.append(image)
        return np.array([[*r[:4], 7, r[4], 0, i] for i, r in enumerate(rows) if self.confirm]).reshape(-1, 8)


def test_the_tracker_decides_who_is_who_even_across_a_long_gap():
    detect = Detect([person(100)], [], [person(900)])
    images = [frame(100)] + [frame()] * 40 + [frame(900)]
    [track] = build_tracks(frames(images), detect, assign=with_tracker(Tracker()))
    assert (track.start_s, track.end_s) == (0.0, 10.25)


def test_the_tracker_gets_pictures_in_the_colour_order_it_expects():
    image = frame()
    image[..., 0] = 200  # red, in the RGB frames build_tracks reads
    tracker = Tracker()
    build_tracks(frames([image]), Detect([person()]), assign=with_tracker(tracker))
    assert tracker.seen[0][0, 0].tolist() == [0, 0, 200]


def test_vehicles_are_not_given_to_the_person_tracker_and_faint_ones_are_dropped():
    car = Detection("car", (900, 300, 1100, 400), 0.9)
    faint = Detection("car", (200, 300, 400, 400), 0.2)
    [track] = build_tracks(frames([frame()] * 4), Detect([car, faint]), assign=with_tracker(Tracker(confirm=False)))
    assert track.label == "car"


def test_extra_tiles_over_the_back_find_someone_in_frame_coordinates():
    image = np.zeros((1000, 1000, 3), dtype=np.uint8)
    calls = []

    def detect(part):
        calls.append(part.shape[:2])
        return [Detection("person", (10, 10, 30, 50), 0.9)] if len(calls) == 6 else []

    [found] = zoomed(detect, back=(0.5, 0.0, 1.0, 0.4))(image)
    assert calls[5] == (250, 250)
    assert found.box == (510, 10, 530, 50)


def test_a_clearer_second_look_raises_the_score_of_the_same_person():
    calls = iter([[Detection("person", (10, 10, 100, 200), 0.2)], [Detection("person", (12, 12, 101, 199), 0.8)]])
    [found] = zoomed(lambda image: next(calls, []))(np.zeros((1000, 1000, 3), dtype=np.uint8))
    assert (found.box, found.score) == ((10, 10, 100, 200), 0.8)
