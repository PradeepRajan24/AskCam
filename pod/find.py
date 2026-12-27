"""Grounding DINO: boxes for a thing named in words. Used by the pod service and, without a pod, the Mac."""
REPO = "IDEA-Research/grounding-dino-base"


def overlap(a, b) -> float:
    """Shared fraction of two (left, top, width, height) boxes."""
    wide = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    high = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    shared = max(wide, 0) * max(high, 0)
    return shared / ((a[2] * a[3] + b[2] * b[3] - shared) or 1.0)


def load_detector():
    """Returns detect(images, word) -> one list of [x, y, w, h, score] per image, as fractions."""
    import torch
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    processor = AutoProcessor.from_pretrained(REPO)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(REPO, use_safetensors=True).to(device).eval()

    def detect(images, word: str) -> list:
        inputs = processor(images=images, text=[f"{word}."] * len(images), return_tensors="pt", padding=True).to(device)
        with torch.no_grad():
            output = model(**inputs)
        results = processor.post_process_grounded_object_detection(
            output, inputs.input_ids, threshold=0.3, text_threshold=0.25,
            target_sizes=[image.size[::-1] for image in images])
        return [_tidy(found, *image.size) for found, image in zip(results, images)]

    return detect


def _tidy(found, width: int, height: int) -> list:
    boxes = sorted(
        ([x / width, y / height, (r - x) / width, (b - y) / height, score]
         for (x, y, r, b), score in zip(found["boxes"].tolist(), found["scores"].tolist())),
        key=lambda box: -box[4])
    kept: list = []
    for box in boxes:  # the same thing often gets two boxes
        if all(overlap(box, other) < 0.5 for other in kept):
            kept.append([round(v, 4) for v in box])
    return kept
