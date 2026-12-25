"""Throwaway trial: can a small classifier learn a yes/no check from marked pictures?

    uv run python -m eval.teach_trial data/labels/trial-20260817165615.json
    uv run --with 'transformers>=4.52,<5' python -m eval.teach_trial LABELS.json 0.15 0.1 0.85 0.6   # left top right bottom
"""
import json
import sys
from pathlib import Path

import numpy as np

from vs.store import Store


def train(x, y, l2=1e-2, steps=2000, rate=0.5):
    """Logistic regression, with yes and no weighted equally however rare yes is."""
    x = np.hstack([x, np.ones((len(x), 1))])
    weight = np.where(y, 0.5 / y.sum(), 0.5 / (~y).sum())
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x @ w))
        w -= rate * (x.T @ (weight * (p - y)) + l2 * np.r_[w[:-1], 0] / len(y))
    return w


def score(w, x):
    return 1 / (1 + np.exp(-(x @ w[:-1] + w[-1])))


def same_person(vectors, at):
    """Group entries that look like one person, so nobody is in both teaching and testing."""
    like, groups = vectors @ vectors.T >= at, []
    for i in range(len(vectors)):
        home = next((g for g in groups if like[i, g].all()), None)  # like every member, so no chaining
        if home is None:
            groups.append([i])
        else:
            home.append(i)
    group = np.zeros(len(vectors), int)
    for number, members in enumerate(groups):
        group[members] = number
    return group


def unit(rows):
    rows = np.array(rows, dtype=float)
    return rows / np.linalg.norm(rows, axis=1, keepdims=True)


def embed(tracks, ids, region):
    """Vectors for part of each saved crop, from the same image model the pod uses."""
    import torch
    from PIL import Image
    from transformers import AutoImageProcessor, AutoModel

    name = "google/siglip2-base-patch16-384"
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = AutoModel.from_pretrained(name, use_safetensors=True).to(device).eval()
    processor = AutoImageProcessor.from_pretrained(name)
    left, top, right, bottom = region
    out = []
    for i in ids:
        images = [Image.open(p).convert("RGB") for p in tracks[i].crops]
        parts = [im.crop((int(left * im.width), int(top * im.height), int(right * im.width), int(bottom * im.height)))
                 for im in images]
        with torch.no_grad():
            found = model.get_image_features(**processor(images=parts, return_tensors="pt").to(device))
        out.append(unit(found.cpu().numpy()).mean(0))
    return out


def main(labels_path, region=None):
    store = Store(Path("data"))
    tracks = {t.id: t for t in store.tracks([v.id for v in store.videos()])}
    for name, marks in json.loads(Path(labels_path).read_text()).items():
        ids = list(marks)
        y = np.array([marks[i] for i in ids])
        x = unit(embed(tracks, ids, region) if region else [tracks[i].image_vec for i in ids])
        x = unit(x - x.mean(0))  # raw vectors all point much the same way
        group = same_person(unit([tracks[i].person_vec for i in ids]), 0.75)
        rng = np.random.default_rng(0)
        names = rng.permutation(np.unique(group))
        fold = np.array([np.where(names == g)[0][0] % 5 for g in group])
        print(f"\n{name}: {y.sum()} yes, {(~y).sum()} no, {len(names)} look-alike groups, largest {np.bincount(group).max()}")
        for examples in (20, 40, None):
            results = []
            for seed in range(20 if examples else 1):
                pick = np.random.default_rng(seed)
                found = np.zeros(len(y), bool)
                for k in range(5):
                    teach, test = np.where(fold != k)[0], fold == k
                    if examples:  # a person marking pictures: a quarter of them yes
                        teach = np.r_[pick.permutation(teach[y[teach]])[: examples // 4],
                                      pick.permutation(teach[~y[teach]])[: examples * 3 // 4]]
                    found[test] = score(train(x[teach], y[teach]), x[test]) >= 0.5
                right = (found & y).sum()
                results.append((right / y.sum(), right / max(found.sum(), 1), found.sum()))
            caught, correct, said = np.mean(results, axis=0)
            print(f"  {examples or 'all':>3} examples: found {caught:.0%} of the real ones; "
                  f"{correct:.0%} of its yes answers were right ({said:.0f} yes)")


if __name__ == "__main__":
    main(sys.argv[1], [float(v) for v in sys.argv[2:6]] or None)
