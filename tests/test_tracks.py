import numpy as np

from pod.tracks import Detection, build_tracks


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
