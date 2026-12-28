import pytest
from fastapi.testclient import TestClient

from tests.conftest import FakeWorker
from vs.web import create_app

LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def app(store):
    with TestClient(create_app(store, FakeWorker(down=True)), base_url="http://127.0.0.1:8080") as client:
        yield client


def new_key(app, name="my laptop"):
    return app.post("/keys", json={"name": name}).json()


def listed(app, key=None):
    headers = ACCEPT | ({"Authorization": f"Bearer {key}"} if key else {})
    return app.post("/mcp", json=LIST, headers=headers)


def test_a_key_lets_an_assistant_in(app):
    response = listed(app, new_key(app)["key"])
    assert response.status_code == 200
    assert sorted(t["name"] for t in response.json()["result"]["tools"]) == ["alerts", "ask", "find", "look", "videos"]


@pytest.mark.parametrize("key", [None, "vs_wrong", ""], ids=["no_key", "wrong_key", "empty_key"])
def test_without_a_key_nobody_gets_in(app, key):
    new_key(app)
    assert listed(app, key).status_code == 401


def test_a_revoked_key_stops_working(app):
    made = new_key(app)
    app.delete(f"/keys/{made['id']}")
    assert listed(app, made["key"]).status_code == 401


def test_a_key_is_shown_once_and_only_its_hash_is_kept(app, store):
    key = new_key(app)["key"]
    [saved] = app.get("/keys").json()["keys"]
    assert saved["name"] == "my laptop" and key.startswith(saved["starts"]) and saved["used"] is None
    assert key not in str(saved) and key not in "\n".join(store.db.iterdump())


def test_using_a_key_records_when(app):
    listed(app, new_key(app)["key"])
    assert app.get("/keys").json()["keys"][0]["used"]


def test_a_key_needs_a_name(app):
    assert app.post("/keys", json={"name": "  "}).status_code == 422
