import json
from datetime import datetime

import anyio
import pytest

from tests.conftest import make_video
from tests.test_agent import call, make  # noqa: F401  (make is a fixture)
from tests.test_count import app as counting, zone  # noqa: F401

REPORT = call("report", text="All quiet.", proof=[])
HOOK = "https://hooks.slack.com/services/T0/B0/secret"


def tick(app, now):
    anyio.run(app.app.state.tick, now)


def saved(app, **schedule):
    return app.post("/agents", json={"name": "Night", "job": "check the belt"} | schedule).json()["id"]


def runs(app):
    return app.get("/agents").json()["runs"]


def test_an_agent_runs_once_a_day_at_its_time(make):
    app, _ = make(REPORT, REPORT)
    saved(app, daily="18:00")
    app.put("/agents/1/schedule", json={"daily": "18:00"})
    app.app.state.store.set_schedule(1, last="2026-12-23")
    tick(app, datetime(2026, 12, 24, 17, 59))
    assert runs(app) == []
    tick(app, datetime(2026, 12, 24, 18, 0))
    tick(app, datetime(2026, 12, 24, 18, 1))
    assert [r["status"] for r in runs(app)] == ["done"]
    tick(app, datetime(2026, 12, 25, 18, 5))
    assert len(runs(app)) == 2


def test_an_agent_runs_on_each_new_video_and_only_on_it(make, tmp_path):
    app, brain = make(REPORT)
    saved(app, on_new=True)
    tick(app, datetime(2026, 12, 24, 10))
    assert runs(app) == []
    app.post("/videos", json={"path": str(make_video(tmp_path / "new.mp4", seconds=3)), "camera": "gate",
                              "started_at": "2026-12-24T12:00:00"})
    tick(app, datetime(2026, 12, 24, 12))
    tick(app, datetime(2026, 12, 24, 12, 1))
    assert len(runs(app)) == 1
    assert "camera gate" in brain.prompts[0] and "belt cam" not in brain.prompts[0]


def test_a_scheduled_run_without_a_pod_says_it_did_not_happen(make):
    app, _ = make(ready=False)
    saved(app, daily="18:00")
    app.app.state.store.set_schedule(1, last="2026-12-23")
    tick(app, datetime(2026, 12, 24, 19))
    [run] = runs(app)
    assert run["status"] == "failed" and "No GPU pod" in run["report"]


@pytest.fixture
def outbox(counting):
    sent = []
    counting.app.state.send = lambda channel, config, text: sent.append((channel, text))
    return counting, sent


def alert_rule(app):
    area = zone(app, [[0, 0], [0.45, 0], [0.45, 1], [0, 1]]).json()["id"]
    app.post("/monitors", json={"word": "sack", "zone_id": area, "missing": False, "minutes": 0})


def test_a_new_alert_is_sent_once(outbox):
    app, sent = outbox
    assert app.put("/notify/slack", json={"webhook": HOOK}).status_code == 200
    alert_rule(app)
    tick(app, datetime(2026, 12, 24, 10))
    tick(app, datetime(2026, 12, 24, 10, 1))
    [(channel, text)] = sent
    assert channel == "slack" and "sack in belt" in text and "belt cam" in text


def test_alerts_from_before_setting_up_are_not_sent(outbox):
    app, sent = outbox
    alert_rule(app)
    app.put("/notify/slack", json={"webhook": HOOK})
    tick(app, datetime(2026, 12, 24, 10))
    assert sent == []


def test_a_message_that_could_not_be_sent_is_tried_again(outbox):
    app, sent = outbox
    app.put("/notify/slack", json={"webhook": HOOK})
    alert_rule(app)

    def fail(channel, config, text):
        raise OSError(HOOK)
    app.app.state.send = fail
    tick(app, datetime(2026, 12, 24, 10))
    error = app.get("/notify").json()["error"]
    assert "slack" in error and "secret" not in error
    app.app.state.send = lambda channel, config, text: sent.append(text)
    tick(app, datetime(2026, 12, 24, 10, 1))
    assert len(sent) == 1 and app.get("/notify").json()["error"] == ""


def test_secrets_are_never_sent_back(outbox):
    app, _ = outbox
    app.put("/notify/slack", json={"webhook": HOOK})
    assert app.get("/notify").json()["channels"]["slack"]["set"] is True
    assert "secret" not in json.dumps(app.get("/notify").json())


@pytest.mark.parametrize("channel, config", [
    ("slack", {"webhook": "http://127.0.0.1:8000/x"}),
    ("whatsapp", {"sid": "../../x", "token": "t", "from": "+1", "to": "+2"}),
    ("email", {"host": "smtp.example.com"}),
    ("pigeon", {}),
], ids=["not_slack", "not_an_account", "missing_fields", "unknown"])
def test_settings_that_cannot_be_right_are_refused(outbox, channel, config):
    app, _ = outbox
    assert app.put(f"/notify/{channel}", json=config).status_code in (400, 404)


def test_a_form_on_another_site_cannot_change_where_alerts_go(outbox):
    app, _ = outbox
    response = app.put("/notify/slack", content=json.dumps({"webhook": HOOK}), headers={"Content-Type": "text/plain"})
    assert response.status_code == 422
