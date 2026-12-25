"""Model service for the RunPod pod. Binds to localhost only; reach it through an SSH tunnel."""
import base64
import io
import json
import re
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException, UploadFile
from pydantic import BaseModel, ValidationError

from pod.tracks import Detection, build_tracks, to_verdict

SAMPLE_FPS = 4
THRESHOLD = 0.2  # favours finding people over avoiding false boxes
KEEP = {"person", "bicycle", "car", "motorcycle", "bus", "truck"}

PARSE_PROMPT = """You turn a question about security camera footage into JSON.
Today is {today} ({weekday}). Cameras: {cameras}.
Keys: kind ("every" if the answer must cover all people, such as "did anyone not ..."; "timeline" for
"what happened"; otherwise "examples"), camera (one of the cameras, or null), start and end (ISO datetime
or null), subject ("person" or a vehicle type, or null), condition (what to look for, phrased as a
statement that is true of a match, such as "is not wearing a mask", or null for timeline).
Question: {question}
Reply with the JSON only."""

CHECK_PROMPT = """These pictures show one subject from a security camera. Is this true: the subject {condition}?
Reply with exactly one word: yes, no, or unsure. Say unsure if the pictures do not let you see it clearly."""


class PlanOut(BaseModel):
    kind: Literal["examples", "every", "timeline"]
    camera: str | None = None
    start: datetime | None = None
    end: datetime | None = None
    subject: str | None = None
    condition: str | None = None


class TextIn(BaseModel):
    text: str


class ParseIn(BaseModel):
    question: str
    today: date
    cameras: list[str]


class CheckIn(BaseModel):
    crops: list[str]
    condition: str


class Models:
    def __init__(self):
        import torch
        from rfdetr import RFDETRLarge
        from rfdetr.assets.coco_classes import COCO_CLASSES
        from transformers import AutoModel, AutoProcessor, Qwen2_5_VLForConditionalGeneration

        self.torch, self.names = torch, COCO_CLASSES
        self.detector = RFDETRLarge()
        clip = "google/siglip2-base-patch16-384"
        self.clip = AutoModel.from_pretrained(clip).to("cuda").eval()
        self.clip_processor = AutoProcessor.from_pretrained(clip)
        vlm = "Qwen/Qwen2.5-VL-7B-Instruct"
        self.vlm = Qwen2_5_VLForConditionalGeneration.from_pretrained(vlm, torch_dtype="auto").to("cuda").eval()
        self.vlm_processor = AutoProcessor.from_pretrained(vlm)

    def frames(self, path: Path):
        import cv2

        video = cv2.VideoCapture(str(path))
        fps = video.get(cv2.CAP_PROP_FPS) or SAMPLE_FPS
        number, wanted = 0, 0.0
        while video.grab():
            at = number / fps
            number += 1
            if at >= wanted:
                wanted += 1 / SAMPLE_FPS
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

    def jpeg(self, image) -> bytes:
        from PIL import Image

        out = io.BytesIO()
        Image.fromarray(image).save(out, format="JPEG", quality=90)
        return out.getvalue()

    def embed_images(self, images):
        inputs = self.clip_processor(images=images, return_tensors="pt").to("cuda")
        with self.torch.no_grad():
            return self.clip.get_image_features(**inputs).cpu().numpy()

    def embed_text(self, text: str):
        inputs = self.clip_processor(
            text=[text.lower()], padding="max_length", max_length=64, truncation=True, return_tensors="pt"
        ).to("cuda")
        with self.torch.no_grad():
            return self.clip.get_text_features(**inputs).cpu().numpy()[0]

    def generate(self, prompt: str, images=()) -> str:
        from PIL import Image

        content = [{"type": "image"} for _ in images] + [{"type": "text", "text": prompt}]
        text = self.vlm_processor.apply_chat_template(
            [{"role": "user", "content": content}], tokenize=False, add_generation_prompt=True)
        pictures = [Image.open(io.BytesIO(i)).convert("RGB") for i in images] or None
        inputs = self.vlm_processor(text=[text], images=pictures, return_tensors="pt").to("cuda")
        with self.torch.no_grad():
            out = self.vlm.generate(**inputs, max_new_tokens=200, do_sample=False)
        return self.vlm_processor.batch_decode(
            out[:, inputs.input_ids.shape[1]:], skip_special_tokens=True)[0]


def _unit(vector) -> list[float]:
    vector = np.asarray(vector, dtype=np.float32)
    return (vector / (np.linalg.norm(vector) or 1.0)).tolist()


def create_app(models) -> FastAPI:
    app = FastAPI()

    @app.post("/index")
    def index(video: UploadFile):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"upload{Path(video.filename or '').suffix}"
            with path.open("wb") as handle:
                shutil.copyfileobj(video.file, handle)
            tracks = build_tracks(models.frames(path), models.detect)
        return [
            {
                "label": t.label, "start_s": t.start_s, "end_s": t.end_s, "boxes": t.boxes,
                "crops": [base64.b64encode(models.jpeg(c)).decode() for c in t.crops],
                "image_vec": _unit(np.mean([_unit(v) for v in models.embed_images(t.crops)], axis=0)),
            }
            for t in tracks
        ]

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
            raise HTTPException(422, "Could not understand the question") from error

    @app.post("/check")
    def check(body: CheckIn):
        crops = [base64.b64decode(c) for c in body.crops]
        return {"verdict": to_verdict(models.generate(CHECK_PROMPT.format(condition=body.condition), crops))}

    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(Models()), host="127.0.0.1", port=8000)
