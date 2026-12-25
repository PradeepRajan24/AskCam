"""python -m eval.score missed LABELS.json VIDEO_ID | python -m eval.score questions eval/questions.json"""
import json
import sys
from datetime import date, datetime
from pathlib import Path

from pod.tracks import _iou
from vs.query import Answer, ask
from vs.store import Store, Track
from vs.worker_api import HttpWorker


def _corners(box):
    x, y, width, height = box
    return x, y, x + width, y + height


def _labelled(sequence):
    """Box per whole second, interpolated between Label Studio keyframes."""
    for start, end in zip(sequence, sequence[1:] + [None]):
        stop = end["time"] if end and start.get("enabled", True) else start["time"]
        second = int(-(-start["time"] // 1))
        while second < stop or (second == stop and (end is None or not end.get("enabled", True))):
            share = (second - start["time"]) / ((stop - start["time"]) or 1)
            after = end if stop > start["time"] else start
            yield second, tuple(start[k] + (after[k] - start[k]) * share for k in ("x", "y", "width", "height"))
            second += 1


def found_share(labels: dict | list, tracks: list[Track], iou: float = 0.3) -> float:
    if isinstance(labels, list):
        labels = labels[0]["annotations"][0]
    total = found = 0
    for region in labels["result"]:
        if [name.lower() for name in region["value"].get("labels", [])] != ["person"]:
            continue
        for second, box in dict(_labelled(region["value"]["sequence"])).items():
            total += 1
            found += any(
                t.label == "person" and second in t.boxes and _iou(_corners(t.boxes[second]), _corners(box)) >= iou
                for t in tracks)
    return found / total if total else 0.0


def _right(expect, answer: Answer) -> bool:
    if expect is None:
        return not answer.hits
    start, end = datetime.fromisoformat(expect["from"]), datetime.fromisoformat(expect["to"])
    return any(h.video.camera == expect["camera"] and start <= h.at <= end for h in answer.hits[:5])


def score(questions: list[dict], answers: list[Answer]) -> float:
    return sum(_right(q["expect"], a) for q, a in zip(questions, answers, strict=True)) / len(questions)


def main():
    mode, *args = sys.argv[1:]
    store = Store(Path("data"))
    if mode == "missed":
        labels = json.loads(Path(args[0]).read_text())
        print(f"Labelled person-seconds found: {found_share(labels, store.tracks([args[1]])):.0%}")
    else:
        questions = json.loads(Path(args[0]).read_text())
        worker = HttpWorker()
        answers = [ask(store, worker, q["question"], date.today()) for q in questions]
        print(f"Questions right: {score(questions, answers):.0%} of {len(questions)}")


if __name__ == "__main__":
    main()
