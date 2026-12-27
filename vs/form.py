"""The small model on this Mac: reads a typed question into a fixed form, and looks again at what was found."""
import base64
import json
import re
from dataclasses import dataclass

import httpx

MODEL = "qwen3.5:4b"
ASKS = ("crossed", "there", "missing", "seen", "people", "cannot")
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

PROMPT = """You read a question about security camera footage and fill in a form. You do not answer it.

ask: what has to be worked out.
  crossed = how many of a thing crossed, passed or went through a zone
  there = whether or how long a thing was in a zone
  missing = whether or how long a zone had none of the thing (empty, unattended, nobody there)
  seen = find a kind of object anywhere in the picture
  people = about people in general, their clothes, looks or actions, or what happened
  cannot = needs something a camera cannot show, such as speed, names, temperature, money or what was said
thing: the one object asked about, singular, a word or two. "person" when a zone is empty or unattended.
zone: the drawn zone the question is about, or null if it names none of them. Zones drawn: {zones}
start, end: a time of day the question limits itself to, as HH:MM in 24-hour time, otherwise null.

Examples (zones drawn: gate, ramp):
"how many crates rolled down the ramp?" -> ask crossed, thing crate, zone ramp
"was there a ladder by the gate this morning?" -> ask there, thing ladder, zone gate
"was the gate left with no guard?" -> ask missing, thing guard, zone gate
"did the ramp stay vacant for an hour?" -> ask missing, thing person, zone ramp
"can you find any umbrellas" -> ask seen, thing umbrella, zone null
"did someone come by the reception?" -> ask people, zone null
"who had a red jacket on?" -> ask people
"was anybody not wearing gloves?" -> ask people
"how heavy was the crate?" -> ask cannot
"goats over the ramp until 7am" -> ask crossed, thing goat, zone ramp, end 07:00
"goats over the ramp from 5pm" -> ask crossed, thing goat, zone ramp, start 17:00

Question: {question}"""


class NoModel(Exception):
    """The model on this Mac is not running or not downloaded."""


@dataclass(frozen=True)
class Form:
    ask: str
    thing: str = ""
    zone: str | None = None
    start: str | None = None
    end: str | None = None


def _schema(zones: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "ask": {"enum": list(ASKS)}, "thing": {"type": "string"}, "zone": {"enum": [*zones, None]},
            "start": {"type": ["string", "null"]}, "end": {"type": ["string", "null"]},
        },
        "required": ["ask", "thing", "zone", "start", "end"],
    }


def _chat(client: httpx.Client | None, message: dict, schema: dict) -> str:
    client = client or httpx.Client(base_url="http://127.0.0.1:11434", timeout=120)
    try:
        response = client.post("/api/chat", json={
            "model": MODEL, "messages": [{"role": "user", **message}], "format": schema,
            "stream": False, "think": False, "options": {"temperature": 0}})
        response.raise_for_status()
        return response.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as error:
        raise NoModel(str(error)) from error


def looks_like(picture: bytes, word: str, client: httpx.Client | None = None) -> bool:
    """A second look at something the detector found: it names the nearest thing when the asked one is absent."""
    schema = {"type": "object", "properties": {"answer": {"enum": ["yes", "no"]}}, "required": ["answer"]}
    content = _chat(client, {"content": f"Is the main thing in this picture a {word}?",
                             "images": [base64.b64encode(picture).decode()]}, schema)
    try:
        return {"yes": True, "no": False}[json.loads(content)["answer"]]
    except (ValueError, KeyError, TypeError) as error:
        raise NoModel(f"unreadable reply: {content}") from error


def read_question(question: str, zones: list[str], client: httpx.Client | None = None) -> Form:
    prompt = PROMPT.format(zones=", ".join(zones) or "none", question=question)
    content = _chat(client, {"content": prompt}, _schema(zones))
    try:
        row = json.loads(content)
        form = Form(row["ask"], (row.get("thing") or "").strip().lower(), row.get("zone"),
                    row.get("start") or None, row.get("end") or None)
    except (ValueError, KeyError, TypeError, AttributeError):
        return Form("cannot")
    ok = (form.ask in ASKS and form.zone in [*zones, None]
          and all(t is None or CLOCK.fullmatch(t) for t in (form.start, form.end)))
    return form if ok else Form("cannot")
