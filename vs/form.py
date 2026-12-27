"""A typed question, turned by a small model on this Mac into a fixed form that code can run."""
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


def read_question(question: str, zones: list[str], client: httpx.Client | None = None) -> Form:
    client = client or httpx.Client(base_url="http://127.0.0.1:11434", timeout=120)
    prompt = PROMPT.format(zones=", ".join(zones) or "none", question=question)
    try:
        response = client.post("/api/chat", json={
            "model": MODEL, "messages": [{"role": "user", "content": prompt}], "format": _schema(zones),
            "stream": False, "think": False, "options": {"temperature": 0}})
        response.raise_for_status()
        content = response.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as error:
        raise NoModel(str(error)) from error
    try:
        row = json.loads(content)
        form = Form(row["ask"], (row.get("thing") or "").strip().lower(), row.get("zone"),
                    row.get("start") or None, row.get("end") or None)
    except (ValueError, KeyError, TypeError, AttributeError):
        return Form("cannot")
    ok = (form.ask in ASKS and form.zone in [*zones, None]
          and all(t is None or CLOCK.fullmatch(t) for t in (form.start, form.end)))
    return form if ok else Form("cannot")
