"""Rules that apply only at certain hours or on certain days, in the time the footage was recorded."""
from datetime import datetime, timedelta


def allowed(moment: datetime, rule: dict) -> bool:
    """A night such as 22:00 to 06:00 belongs to the day it started on."""
    start, end, days = rule.get("from"), rule.get("to"), rule.get("days")
    clock, day = f"{moment:%H:%M}", moment.weekday()
    if start and end and start != end:
        if start < end:
            if not start <= clock < end:
                return False
        elif clock < end:
            day = (day - 1) % 7
        elif clock < start:
            return False
    return not days or day in days


def within(started: datetime, spans: list[tuple[int, int]], rule: dict, fps: int) -> list[tuple[int, int]]:
    """The parts of each stretch of pictures that fall inside the rule."""
    if not any(rule.get(key) for key in ("from", "to", "days")):
        return spans
    kept = []
    for first, last in spans:
        begun = None
        for number in range(first, last):
            yes = allowed(started + timedelta(seconds=number / fps), rule)
            if yes and begun is None:
                begun = number
            elif not yes and begun is not None:
                kept.append((begun, number))
                begun = None
        if begun is not None:
            kept.append((begun, last))
    return kept
