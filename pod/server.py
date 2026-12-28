"""Model service for the RunPod pod. Binds to localhost only; reach it through an SSH tunnel."""
import base64
import io
import json
import os
import re
import shutil
import tempfile
from datetime import date, datetime, time
from pathlib import Path
from threading import Lock
from typing import Literal

import numpy as np
from fastapi import FastAPI, Form, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, confloat, field_validator, model_validator

from pod.find import load_detector
from pod.tracks import Detection, build_tracks, to_verdict, with_tracker, zoomed

SAMPLE_FPS = 4
THRESHOLD = 0.1  # low on purpose: the tracker uses faint boxes to hold on to people it already follows
REID_WEIGHTS = Path(__file__).with_name("osnet_ain_x1_0_msmt17.pt")
KEEP = {"person", "bicycle", "car", "motorcycle", "bus", "truck"}

PARSE_PROMPT = """Turn a question about security camera footage into one JSON object with these keys:
kind: "every" if the answer must cover all people ("who ...", "how many ...", "did anyone ..."),
  "timeline" for "what happened", otherwise "examples" ("show me a ...").
camera: one of [{cameras}] only if the question names it, else null.
start, end: null unless the question names a date or time. end is inclusive; a whole day runs from
  T00:00:00 to T23:59:59. No timezone. Today is {today} ({weekday}); use it only to resolve words like
  "yesterday" or "Thursday".
subject: person, bicycle, car, motorcycle, bus, truck or vehicle; null for timeline.
condition: what to look for on one subject, as a positive statement that can be judged from a picture,
  never containing "not". Name the body part or item and spell out vague words ("top" means shirt, t-shirt,
  hoodie or jacket). null only for timeline.
negate: true if a match is where the condition is false, else false.

Examples:
Question: Did anyone not wear a helmet?
{{"kind": "every", "camera": null, "start": null, "end": null, "subject": "person", "condition": "is wearing a helmet", "negate": true}}
Question: How many people were wearing white?
{{"kind": "every", "camera": null, "start": null, "end": null, "subject": "person", "condition": "has a white upper-body garment (shirt, t-shirt, hoodie or jacket)", "negate": false}}
Question: Show me a red car
{{"kind": "examples", "camera": null, "start": null, "end": null, "subject": "car", "condition": "is red", "negate": false}}
Question: What happened on 3 March 2025?
{{"kind": "timeline", "camera": null, "start": "2025-03-03T00:00:00", "end": "2025-03-03T23:59:59", "subject": null, "condition": null, "negate": false}}

Question: {question}
Reply with the JSON only."""

CHECK_PROMPT = """These pictures show one subject from a security camera. Judge only the main subject in the
middle of each picture, not other people, furniture or the background. Is this true: the subject {condition}?
Reply with exactly one word: yes, no, or unsure. Say unsure if the pictures do not let you see it clearly."""


class PlanOut(BaseModel):
    kind: Literal["examples", "every", "timeline"]
    camera: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    subject: str | None = None
    condition: str | None = None
    negate: bool | None = False

    @field_validator("end", mode="before")
    @classmethod
    def whole_day(cls, value):
        return f"{value}T23:59:59" if isinstance(value, str) and len(value) == 10 else value

    @model_validator(mode="after")
    def local_times(self):
        self.negate = bool(self.negate and self.condition)
        self.start = self.start and self.start.replace(tzinfo=None)
        self.end = self.end and self.end.replace(tzinfo=None)
        if self.end and self.end == self.start and self.end.time() == time():
            self.end = self.end.replace(hour=23, minute=59, second=59)
        return self


Area = TypeAdapter(tuple[confloat(ge=0, le=1), confloat(ge=0, le=1), confloat(ge=0, le=1), confloat(ge=0, le=1)] | None)


class TextIn(BaseModel):
    text: str


class ParseIn(BaseModel):
    question: str
    today: date
    cameras: list[str]


class CheckIn(BaseModel):
    items: list[list[str]] = Field(min_length=1, max_length=16)  # one list of pictures per entry
    condition: str


class AgentIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=100_000)
    pictures: list[str] = Field(default=[], max_length=8)


class Models:
    one_at_a_time = Lock()  # two batches at once run the card out of memory

    def __init__(self):
        self.detector_by_name = None
        self.can_index = not (os.environ.get("FIND_ONLY") or os.environ.get("AGENT_ONLY"))
        if os.environ.get("FIND_ONLY"):  # finding named things needs one small model and any card
            self.detector_by_name = load_detector()  # now, so that two first requests cannot both load it
            return
        import torch
        from transformers import AutoModel, AutoProcessor

        self.torch = torch
        if not os.environ.get("AGENT_ONLY"):  # agents need no indexing detector or person weights
            from rfdetr import RFDETRLarge
            from rfdetr.assets.coco_classes import COCO_CLASSES

            self.names, self.detector = COCO_CLASSES, RFDETRLarge()
        clip = "google/siglip2-base-patch16-384"
        self.clip = AutoModel.from_pretrained(clip).to("cuda").eval()
        self.clip_processor = AutoProcessor.from_pretrained(clip)
        if os.environ.get("INDEX_ONLY"):  # indexing needs no checking model, so a smaller card will do
            return
        from transformers import AutoModelForImageTextToText

        vlm = "Qwen/Qwen3.8-27B"  # about 56 GB, needs an 80 GB card
        self.vlm = AutoModelForImageTextToText.from_pretrained(vlm, dtype="auto").to("cuda").eval()
        self.vlm_processor = AutoProcessor.from_pretrained(vlm)
        self.vlm_processor.tokenizer.padding_side = "left"  # so every reply in a batch starts at the same place

    def find(self, images, word: str) -> list:
        with self.one_at_a_time:
            self.detector_by_name = self.detector_by_name or load_detector()
            return self.detector_by_name(images, word)

    def frames(self, path: Path):
        import cv2

        video = cv2.VideoCapture(str(path))
        wanted = 0.0
        while video.grab():
            at = video.get(cv2.CAP_PROP_POS_MSEC) / 1000  # real timestamps; frame count / fps drifts
            if at >= wanted:
                wanted = max(wanted + 1 / SAMPLE_FPS, at)
                ok, image = video.retrieve()
                if ok:
                    yield at, cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        video.release()

    def detect(self, image):
        found = self.detector.predict(image, threshold=THRESHOLD)
        return [
            Detection(self.names[int(c)], tuple(int(v) for v in box), float(score))
            for box, score, c in zip(found.xyxy, found.confidence, found.class_id)
            if self.names.get(int(c)) in KEEP
        ]

    def assigner(self):
        """A fresh tracker for one video. Settings tried on the office camera at 4 samples a second."""
        from boxmot import OccluBoost, OccluBoostConfig, ReIDConfig

        return with_tracker(OccluBoost(
            OccluBoostConfig(use_cmc=False, det_thresh=0.35, new_track_thresh=0.4, instant_confirm_thresh=0.4),
            reid=ReIDConfig(model=str(REID_WEIGHTS), device="cuda", allow_download=False),
        ))

    def jpeg(self, image) -> bytes:
        from PIL import Image

        out = io.BytesIO()
        Image.fromarray(image).save(out, format="JPEG", quality=90)
        return out.getvalue()

    def embed_images(self, images):
        inputs = self.clip_processor(images=images, return_tensors="pt").to("cuda")
        with self.torch.no_grad():
            return _features(self.clip.get_image_features(**inputs))

    def embed_text(self, text: str):
        inputs = self.clip_processor(
            text=[text.lower()], padding="max_length", max_length=64, truncation=True, return_tensors="pt"
        ).to("cuda")
        with self.torch.no_grad():
            return _features(self.clip.get_text_features(**inputs))[0]

    def generate(self, prompt: str, images=(), tokens: int = 200) -> str:
        return self.generate_many(prompt, [images], tokens)[0]

    def generate_many(self, prompt: str, image_sets, tokens: int = 200) -> list[str]:
        """The same prompt about several sets of pictures, answered as one batch."""
        from PIL import Image

        texts = [
            self.vlm_processor.apply_chat_template(
                [{"role": "user", "content": [{"type": "image"} for _ in images] + [{"type": "text", "text": prompt}]}],
                tokenize=False, add_generation_prompt=True, enable_thinking=False)
            for images in image_sets
        ]
        pictures = [Image.open(io.BytesIO(i)).convert("RGB") for images in image_sets for i in images]
        inputs = self.vlm_processor(text=texts, images=pictures or None, padding=True, return_tensors="pt").to("cuda")
        with self.one_at_a_time, self.torch.no_grad():
            out = self.vlm.generate(**inputs, max_new_tokens=tokens, do_sample=False)
        replies = self.vlm_processor.batch_decode(out[:, inputs.input_ids.shape[1]:], skip_special_tokens=True)
        return [re.sub(r"(?s)^.*</think>", "", reply).strip() for reply in replies]


def _features(out) -> np.ndarray:
    """SigLIP features: transformers 5 wraps them in an output object, 4 returned them bare."""
    return getattr(out, "pooler_output", out).cpu().numpy()


def _unit(vector) -> list[float]:
    vector = np.asarray(vector, dtype=np.float32)
    return (vector / (np.linalg.norm(vector) or 1.0)).tolist()


def create_app(models) -> FastAPI:
    app = FastAPI()

    @app.post("/index")
    def index(video: UploadFile, duration_s: float = Form(), zoom: str = Form("null")):
        try:
            back = Area.validate_json(zoom)
        except ValidationError as error:
            raise HTTPException(422, "The back area must be four fractions: left, top, right, bottom") from error
        if not getattr(models, "can_index", True):
            raise HTTPException(503, "This pod was started without indexing; start it without AGENT_ONLY or FIND_ONLY")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"upload{Path(video.filename or '').suffix}"
            with path.open("wb") as handle:
                shutil.copyfileobj(video.file, handle)
            reached = []

            def frames():
                for at, image in models.frames(path):
                    reached[:] = [at]
                    yield at, image

            tracks = build_tracks(frames(), zoomed(models.detect, back), assign=models.assigner())
        if not reached or reached[0] < duration_s - 2:
            raise HTTPException(422, "The pod could not decode the whole video. Convert it to H.264 MP4 and retry.")
        return [
            {
                "label": t.label, "start_s": t.start_s, "end_s": t.end_s, "boxes": t.boxes,
                "crops": [base64.b64encode(models.jpeg(c)).decode() for c in t.crops],
                "image_vec": _unit(np.mean([_unit(v) for v in models.embed_images(t.crops)], axis=0)),
            }
            for t in tracks
        ]

    @app.post("/find")
    def find(pictures: list[UploadFile], word: str = Form(min_length=1, max_length=80)):
        if len(pictures) > 16:
            raise HTTPException(422, "At most 16 pictures at once")
        try:
            images = [Image.open(picture.file).convert("RGB") for picture in pictures]
        except UnidentifiedImageError as error:
            raise HTTPException(422, "Not a picture") from error
        return {"boxes": models.find(images, word)}

    @app.get("/health")
    def health():
        return {"agent": getattr(models, "vlm", None) is not None}

    @app.post("/agent")
    def agent(body: AgentIn):
        if getattr(models, "vlm", None) is None:
            raise HTTPException(503, "This pod was started without the agent's model")
        pictures = [base64.b64decode(p) for p in body.pictures]
        return {"reply": models.generate(body.prompt, pictures, 1000)}

    @app.post("/embed_text")
    def embed_text(body: TextIn):
        return {"vector": _unit(models.embed_text(body.text))}

    @app.post("/parse")
    def parse(body: ParseIn):
        reply = models.generate(PARSE_PROMPT.format(
            today=body.today.isoformat(), weekday=body.today.strftime("%A"),
            cameras=", ".join(body.cameras) or "none", question=body.question))
        match = re.search(r"\{.*\}", reply, re.DOTALL)
        try:
            return PlanOut(**json.loads(match.group() if match else ""))
        except (json.JSONDecodeError, TypeError, ValidationError) as error:
            print(f"unparsed reply: {reply!r}", flush=True)
            raise HTTPException(422, "Could not understand the question") from error

    @app.post("/check")
    def check(body: CheckIn):
        image_sets = [[base64.b64decode(c) for c in crops] for crops in body.items]
        replies = models.generate_many(CHECK_PROMPT.format(condition=body.condition), image_sets)
        return {"verdicts": [to_verdict(reply) for reply in replies]}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(Models()), host="127.0.0.1", port=8000)
