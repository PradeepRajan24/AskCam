import json

import httpx
import pytest

from vs.form import Form, NoModel, read_question


def model(reply, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": reply}})
    return httpx.Client(transport=httpx.MockTransport(handle), base_url="http://model")


def test_a_question_is_read_into_a_form_limited_to_the_drawn_zones():
    seen = []
    reply = json.dumps({"ask": "crossed", "thing": "sack", "zone": "belt", "start": "14:00", "end": None})
    form = read_question("how many sacks crossed the belt after 2pm?", ["belt"], model(reply, seen))
    assert form == Form("crossed", "sack", "belt", "14:00", None)
    assert seen[0]["format"]["properties"]["zone"]["enum"] == ["belt", None]


@pytest.mark.parametrize("reply", [
    "not json", '{"ask": "delete"}', '{"ask": "seen", "thing": "x", "zone": "nowhere"}',
    '{"ask": "seen", "thing": "dog", "start": "6pm"}',
], ids=["not_json", "unknown_kind", "zone_not_drawn", "bad_time"])
def test_a_reply_that_is_not_a_valid_form_is_cannot_tell(reply):
    assert read_question("?", ["belt"], model(reply)).ask == "cannot"


def test_no_local_model_is_reported():
    def refuse(request):
        raise httpx.ConnectError("refused")
    with pytest.raises(NoModel):
        read_question("?", [], httpx.Client(transport=httpx.MockTransport(refuse), base_url="http://model"))
