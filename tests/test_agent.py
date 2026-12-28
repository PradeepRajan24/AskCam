import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker, make_video
from tests.test_count import moving_sack
from vs.agent import run_agent
from vs.agents import Scoped
from vs.web import create_app

LINE = [[0.5, 0], [0.5, 1]]


def call(tool, **args):
    return json.dumps({"tool": tool, "args": args})


class Brain:
    """Gives the scripted replies in order and remembers what it was shown."""

    def __init__(self, *replies):
        self.replies, self.prompts, self.pictures = list(replies), [], []

    def __call__(self, prompt, pictures):
        self.prompts.append(prompt)
        self.pictures.append(pictures)
        return self.replies.pop(0)


def loop(brain, tools=None, **kwargs):
    seen = []
    report = run_agent("count the sacks", "v1: belt cam", tools or {}, brain, seen.append, **kwargs)
    return report, seen


def test_a_tool_result_is_shown_to_the_model_before_it_reports():
    brain = Brain(call("find", thing="sack"), call("report", text="Two sacks.", proof=[1]))
    report, steps = loop(brain, {"find": lambda args: ("2 sightings of sack", [{"clip": "/a"}], [])})
    assert "2 sightings of sack" in brain.prompts[1] and "[1]" in brain.prompts[1]
    assert report == {"text": "Two sacks.", "proof": [{"clip": "/a", "n": 1}]}
    assert steps == [{"call": "find thing=sack", "result": "2 sightings of sack"}]


@pytest.mark.parametrize("reply, told", [
    ("I will look now", "not one JSON object"),
    (call("delete_video", video="v1"), "no tool called delete_video"),
    (call("find"), "could not be done"),
], ids=["not_json", "unknown_tool", "tool_fails"])
def test_a_bad_step_is_explained_to_the_model_and_the_run_goes_on(reply, told):
    brain = Brain(reply, call("report", text="I can't tell.", proof=[]))
    report, _ = loop(brain, {"find": lambda args: args["thing"]})
    assert told in brain.prompts[1] and report["text"] == "I can't tell."


def test_proof_that_was_never_shown_is_dropped():
    report, _ = loop(Brain(call("report", text="Ten.", proof=[7, "x"])))
    assert report["proof"] == []


def test_a_run_ends_at_the_step_limit():
    brain = Brain(*[call("find")] * 3)
    report, steps = loop(brain, {"find": lambda args: ("nothing", [], [])}, limit=3)
    assert report is None and len(steps) == 2
    assert "report now" in brain.prompts[-1]


def test_a_stopped_run_asks_the_model_nothing_more():
    brain = Brain()
    report, _ = loop(brain, stopped=lambda: True)
    assert report is None and brain.prompts == []


class AgentWorker(FakeWorker):
    def __init__(self, brain, ready=True):
        super().__init__(down=True)
        self.brain, self.up = brain, ready

    def ready(self):
        return self.up

    def agent(self, prompt, pictures):
        return self.brain(prompt, pictures)


@pytest.fixture
def make(store, tmp_path):
    store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    store.add_zone("belt cam", "belt", LINE)

    def build(*replies, ready=True, run=lambda job: job()):
        worker = AgentWorker(Brain(*replies), ready)
        app = create_app(store, worker, finder=moving_sack, run=run)
        client = TestClient(app, base_url="http://127.0.0.1")
        client.worker = worker
        return client, worker.brain
    return build


def app_worker_replies(app, brain):
    app.worker.brain = brain


def start(app, videos=()):
    agent = app.post("/agents", json={"name": "Loading", "job": "count the sacks", "video_ids": list(videos)}).json()["id"]
    return app.post(f"/agents/{agent}/run")


def test_a_saved_agent_scans_counts_and_reports_with_proof(make):
    app, brain = make(call("find", video="v1", thing="sack", zone="belt"), call("report", text="1 sack.", proof=[1]))
    assert start(app).status_code == 200
    [run] = app.get("/agents").json()["runs"]
    assert (run["status"], run["report"]) == ("done", "1 sack.")
    assert "1 sack crossed belt" in run["steps"][0]["result"]
    assert app.get(run["proof"][0]["clip"]).status_code == 200
    assert "belt cam" in brain.prompts[0] and "belt (line)" in brain.prompts[0]


def test_looking_at_a_moment_hands_the_model_that_picture(make):
    app, brain = make(call("look", video="v1", at=2), call("report", text="A test card.", proof=[1]))
    start(app)
    assert brain.pictures[0] == [] and brain.pictures[1][0].startswith(b"\xff\xd8")


@pytest.mark.parametrize("args", [
    {"video": "v2", "thing": "sack"}, {"video": "v1", "thing": "a!"}, {"video": "v1", "thing": "sack", "zone": "door"},
], ids=["no_such_video", "not_a_thing", "no_such_zone"])
def test_a_tool_call_the_app_cannot_do_is_refused_with_a_reason(make, args):
    app, brain = make(call("find", **args), call("report", text="I can't tell.", proof=[]))
    start(app)
    assert "could not be done" in brain.prompts[1]


def test_run_is_refused_without_a_pod(make):
    app, _ = make(ready=False)
    response = start(app)
    assert response.status_code == 409 and "pod" in response.json()["detail"]
    assert app.get("/agents").json()["ready"] is False


def test_a_run_whose_model_drops_is_marked_failed(make):
    app, _ = make()  # no replies: the first call raises
    start(app)
    [run] = app.get("/agents").json()["runs"]
    assert run["status"] == "failed" and run["report"]


def test_a_queued_run_can_be_stopped(make):
    queued = []
    app, brain = make(run=queued.append)
    run = start(app).json()["id"]
    app.post(f"/runs/{run}/stop")
    queued[0]()
    assert app.get("/agents").json()["runs"][0]["status"] == "stopped" and brain.prompts == []


def test_a_run_cut_off_by_a_restart_is_marked_stopped(make, store):
    app, _ = make(run=lambda job: None)
    start(app)
    again, _ = make()
    assert again.get("/agents").json()["runs"][0]["status"] == "stopped"


def test_deleting_an_agent_removes_its_runs(make):
    app, _ = make(call("report", text="Done.", proof=[]))
    start(app)
    agent = app.get("/agents").json()["agents"][0]["id"]
    app.delete(f"/agents/{agent}")
    data = app.get("/agents").json()
    assert data["agents"] == [] and data["runs"] == []


def test_a_new_run_never_takes_a_deleted_runs_number(store):
    agent = {"id": 1, "name": "a", "job": "j", "video_ids": []}
    first = store.add_run(agent)
    store.remove_run(first)
    assert store.add_run(agent) > first


@pytest.mark.parametrize("late_reply", [
    call("report", text="Too late.", proof=[]), call("find", video="v1", thing="sack"),
], ids=["a_report", "another_tool"])
def test_stopping_during_a_model_call_keeps_the_run_stopped(make, store, late_reply):
    def stop_then_reply(prompt, pictures):
        store.save_run(store.runs()[0]["id"], status="stopped", report="Stopped.")
        return late_reply

    app, _ = make()
    app_worker_replies(app, stop_then_reply)
    start(app)
    [run] = app.get("/agents").json()["runs"]
    assert (run["status"], run["report"], run["steps"]) == ("stopped", "Stopped.", [])


def test_people_questions_stay_inside_the_agents_videos(store, tmp_path, make):
    other = store.add_video(make_video(tmp_path / "other.mp4", seconds=3), "vault cam", datetime(2026, 12, 24, 9))
    mine = next(v for v in store.videos() if v.id != other.id)
    assert [v.camera for v in Scoped(store.data_dir, {mine.id}).videos()] == ["belt cam"]


def test_a_finds_proof_picture_does_not_depend_on_the_scan_being_kept(make):
    app, _ = make(call("find", video="v1", thing="sack"), call("report", text="Seen.", proof=[1]))
    start(app)
    [card] = app.get("/agents").json()["runs"][0]["proof"]
    assert card["poster"].startswith("/frame/") and app.get(card["poster"]).status_code == 200


def test_the_most_seen_at_once_leaves_out_what_the_second_look_rejected(store, tmp_path, make):
    worker = AgentWorker(Brain(call("find", video="v1", thing="sack"), call("report", text="None.", proof=[])))
    app = TestClient(create_app(store, worker, finder=moving_sack, run=lambda job: job(), checker=lambda picture, word: False),
                     base_url="http://127.0.0.1")
    start(app)
    result = app.get("/agents").json()["runs"][0]["steps"][0]["result"]
    assert "About 0" in result and "At most 0 seen at one moment" in result


def test_a_scan_stops_when_its_agent_is_stopped(make, store):
    def stop_while_scanning(path, word):
        store.save_run(store.runs()[0]["id"], status="stopped", report="Stopped.")
        return moving_sack(path, word)

    worker = AgentWorker(Brain(call("find", video="v1", thing="sack")))
    app = TestClient(create_app(store, worker, finder=stop_while_scanning, run=lambda job: job()), base_url="http://127.0.0.1")
    start(app)
    assert store.searches()[0]["status"] == "failed"
    assert app.get("/agents").json()["runs"][0]["status"] == "stopped"


def test_a_report_with_no_text_is_sent_back_to_be_written():
    brain = Brain(json.dumps({"tool": "report", "args": {"report": "Two."}}), call("report", text="Two sacks.", proof=[]))
    report, _ = loop(brain)
    assert report["text"] == "Two sacks."
    assert "report needs its words in text" in brain.prompts[1]


def test_the_model_is_told_when_each_piece_of_proof_happened():
    brain = Brain(call("find", thing="sack"), call("report", text="One.", proof=[1]))
    loop(brain, {"find": lambda args: ("seen", [{"label": "sack in bay for 5s", "start": 12}], [])})
    assert "[1] sack in bay for 5s, starting at 12s" in brain.prompts[1]


def seeing(tool, saw, **args):
    return json.dumps({"saw": saw, "tool": tool, "args": args})


LOOK = {"look": lambda args: ("attached", [], [b"jpeg"])}


def test_what_the_model_saw_in_a_picture_is_still_in_front_of_it_at_report_time():
    brain = Brain(call("look", at=1), seeing("look", "a man with a phone", at=2),
                  seeing("report", "a woman driving", text="Two drivers.", proof=[]))
    report, steps = loop(brain, LOOK)
    assert report["text"] == "Two drivers."
    assert "You saw: a man with a phone" in brain.prompts[2]
    assert {"call": "what it saw", "result": "a man with a phone"} in steps


def test_a_picture_is_shown_again_until_the_model_says_what_is_in_it():
    brain = Brain(call("look", at=1), call("report", text="Fine.", proof=[]), seeing("report", "a man", text="A man.", proof=[]))
    report, _ = loop(brain, LOOK)
    assert report["text"] == "A man."
    assert brain.pictures[2] == [b"jpeg"] and "saw" in brain.prompts[2]
