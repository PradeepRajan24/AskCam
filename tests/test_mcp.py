from datetime import datetime

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from tests.conftest import FakeWorker, make_video
from tests.test_count import moving_sack
from vs.mcp_server import build
from vs.web import create_app


@pytest.fixture
def make(store, tmp_path):
    video = store.add_video(make_video(tmp_path / "belt.mp4", seconds=10), "belt cam", datetime(2026, 12, 24, 9))
    store.add_zone("belt cam", "belt", [[0.5, 0], [0.5, 1]])

    def server(run=lambda job: job()):
        app = create_app(store, FakeWorker(down=True), finder=moving_sack, run=run)
        return build(TestClient(app, base_url="http://127.0.0.1:8080"), wait=0.1)
    return server, video.id


def use(server, name, **args):
    async def call():
        async with Client(server) as client:
            return await client.call_tool(name, args)
    return anyio.run(call)


def words(result):
    return "\n".join(block.text for block in result.content if block.type == "text")


def test_an_assistant_is_offered_only_tools_that_read(make):
    server, _ = make

    async def listed():
        async with Client(server()) as client:
            return (await client.list_tools()).tools
    assert sorted(t.name for t in anyio.run(listed)) == ["alerts", "ask", "find", "look", "videos"]


def test_videos_are_listed_with_their_zones(make):
    server, video = make
    text = words(use(server(), "videos"))
    assert video in text and "belt cam" in text and "belt (line)" in text


def test_find_counts_against_a_zone_and_links_the_clips(make):
    server, video = make
    text = words(use(server(), "find", video=video, thing="sack", zone="Belt"))
    assert "1 sack crossed belt" in text and "http://127.0.0.1:8080/moment/" in text


def test_a_scan_that_takes_long_says_to_call_again(make):
    server, video = make
    text = words(use(server(run=lambda job: None), "find", video=video, thing="sack"))
    assert "Still looking" in text and "again" in text


def test_look_returns_the_picture(make):
    server, video = make
    [picture] = [b for b in use(server(), "look", video=video, at_seconds=2).content if b.type == "image"]
    assert picture.mime_type == "image/jpeg"


@pytest.mark.parametrize("name, args, says", [
    ("find", {"video": "nope", "thing": "sack"}, "no video"),
    ("find", {"video": "VIDEO", "thing": "sack", "zone": "door"}, "no zone"),
    ("find", {"video": "VIDEO", "thing": "a!"}, "2 to 40"),
    ("look", {"video": "nope", "at_seconds": 1}, "Video not found"),
], ids=["no_video", "no_zone", "not_a_thing", "no_picture"])
def test_what_cannot_be_done_is_explained(make, name, args, says):
    server, video = make
    result = use(server(), name, **{k: video if v == "VIDEO" else v for k, v in args.items()})
    assert result.is_error and says in words(result)


def test_an_app_that_is_not_running_is_explained(make):
    import httpx

    def refuse(request):
        raise httpx.ConnectError("refused")

    server = build(httpx.Client(base_url="http://127.0.0.1:8080", transport=httpx.MockTransport(refuse)))
    result = use(server, "videos")
    assert result.is_error and "not running" in words(result)
