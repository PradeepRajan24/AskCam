from datetime import datetime
from pathlib import Path

from eval.score import found_share, score
from vs.query import Answer, Hit
from vs.store import Track, Video


def labels(seconds):
    box = {"x": 10, "y": 10, "width": 20, "height": 40, "enabled": True}
    return {"result": [{"value": {"labels": ["Person"], "sequence": [
        {**box, "time": 0.0}, {**box, "time": float(seconds - 1), "enabled": False}]}}]}


def track(seconds):
    return Track("t", "v", "person", 0, seconds, [], None, {s: (10, 10, 20, 40) for s in range(seconds)})


def test_half_covered_labels_score_one_half():
    assert found_share(labels(10), [track(5)]) == 0.5


def test_label_studio_export_shape_is_read_too():
    assert found_share([{"annotations": [labels(4)]}], [track(4)]) == 1.0


def hit(second):
    video = Video("v", "door", Path("v.mp4"), datetime(2026, 12, 24, 9), 60, True)
    return Hit(track(1), video, datetime(2026, 12, 24, 9, 0, second))


def test_right_clip_in_top_five_passes_and_nothing_question_fails_on_any_hit():
    wanted = {"camera": "door", "from": "2026-12-24T09:00:10", "to": "2026-12-24T09:00:20"}
    questions = [{"expect": wanted}, {"expect": wanted}, {"expect": None}, {"expect": None}]
    answers = [Answer("", [hit(15)]), Answer("", [hit(1)] * 5 + [hit(15)]), Answer("", []), Answer("", [hit(1)])]
    assert score(questions, answers) == 0.5
