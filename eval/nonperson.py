"""Can the stored SigLIP vectors tell entries with no person apart? Scored against hand labels.

    uv run --with 'transformers>=4.52,<5' --with sentencepiece --with protobuf python -m eval.nonperson LABELS.json
"""
import json
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("HF_HOME", str(Path("data/models/hf").resolve()))

from vs.store import Store

PERSON = ["a photo of a person", "a photo of a person's head", "a photo of a person sitting at a desk"]
OTHER = ["a photo of a backpack", "a photo of a bag on a desk", "a photo of an empty chair", "a photo of a computer monitor"]


def main(labels):
    import torch
    from transformers import AutoModel, AutoTokenizer

    name = "google/siglip2-base-patch16-384"
    model, tokens = AutoModel.from_pretrained(name, use_safetensors=True).eval(), AutoTokenizer.from_pretrained(name)

    def embed(texts):
        batch = tokens([t.lower() for t in texts], padding="max_length", max_length=64, truncation=True, return_tensors="pt")
        with torch.no_grad():
            vectors = model.get_text_features(**batch).numpy()
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)

    person, other = embed(PERSON), embed(OTHER)
    marks = json.loads(Path(labels).read_text())
    store = Store(Path("data"))
    video = next(v for v in store.videos() if marks["video"] in v.path.name)
    tracks = [t for t in store.tracks([video.id]) if t.label == "person"]
    margin = {}
    for t in tracks:
        vec = t.image_vec / np.linalg.norm(t.image_vec)
        margin[t.id] = float((person @ vec).max() - (other @ vec).max())
    objects = set(marks["object"])
    people = [t.id for t in tracks if t.id not in objects and t.id not in marks["unsure"] and t.id not in marks["part"]]
    print(f"{len(objects)} objects, {len(people)} people")
    for cut in (-0.04, -0.02, -0.01, 0.0, 0.01, 0.02):
        caught = sum(margin[i] < cut for i in objects)
        lost = sum(margin[i] < cut for i in people)
        print(f"margin < {cut:+.2f}: objects flagged {caught}/{len(objects)}, people wrongly flagged {lost}/{len(people)}")


if __name__ == "__main__":
    main(*sys.argv[1:])
