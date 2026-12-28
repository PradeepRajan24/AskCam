from datetime import datetime

import pytest

from tests.test_count import app, zone  # noqa: F401  (app is a fixture)
from vs.hours import allowed, within

NIGHT = {"from": "22:00", "to": "06:00", "days": [4]}  # Friday nights


@pytest.mark.parametrize("moment, rule, yes", [
    (datetime(2026, 12, 24, 9), {"from": "09:00", "to": "17:00", "days": []}, True),
    (datetime(2026, 12, 24, 17), {"from": "09:00", "to": "17:00", "days": []}, False),
    (datetime(2026, 12, 25, 23), NIGHT, True),
    (datetime(2026, 12, 26, 1), NIGHT, True),
    (datetime(2026, 12, 25, 1), NIGHT, False),
    (datetime(2026, 12, 26, 12), {"from": None, "to": None, "days": [5, 6]}, True),
], ids=["inside", "at_the_end", "friday_late", "friday_night_past_midnight", "thursday_night", "weekend"])
def test_a_rule_applies_at_the_asked_hours_and_days(moment, rule, yes):
    assert allowed(moment, rule) is yes


def test_a_stretch_is_cut_to_the_hours_of_the_rule():
    started = datetime(2026, 12, 24, 16, 59, 58)
    assert within(started, [(0, 10)], {"from": "17:00", "to": "18:00", "days": []}, fps=2) == [(4, 10)]


@pytest.mark.parametrize("hours, raised", [
    ({"from_time": "09:00", "to_time": "17:00"}, 1), ({"from_time": "18:00", "to_time": "20:00"}, 0),
    ({"days": [3]}, 1), ({"days": [5, 6]}, 0),
], ids=["during", "outside", "on_a_thursday", "weekends_only"])
def test_an_alert_is_raised_only_in_its_hours(app, hours, raised):
    area = zone(app, [[0, 0], [0.45, 0], [0.45, 1], [0, 1]]).json()["id"]
    body = {"word": "sack", "zone_id": area, "missing": False, "minutes": 0} | hours
    assert app.post("/monitors", json=body).status_code == 200
    assert len(app.get("/alerts").json()["hits"]) == raised


def test_hours_need_both_ends(app):
    area = zone(app, [[0, 0], [0.45, 0], [0.45, 1]]).json()["id"]
    body = {"word": "sack", "zone_id": area, "missing": False, "minutes": 0, "from_time": "09:00"}
    assert app.post("/monitors", json=body).status_code == 422
