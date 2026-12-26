import json, re, sys, time
from pathlib import Path

import torch
from PIL import Image
from transformers import AutoModelForImageTextToText, AutoProcessor

PROMPT = """These pictures show one subject from a security camera. Judge only the main subject in the
middle of each picture, not other people, furniture or the background. Is this true: the subject {condition}?
Reply with exactly one word: yes, no, or unsure. Say unsure if the pictures do not let you see it clearly."""
CONDITIONS = {
    "white": "has a white upper-body garment (shirt, t-shirt, hoodie or jacket)",
    "cap": "is wearing a cap",
    "person": "is a person, not a bag, chair or other object",
}

name, out = sys.argv[1], Path(sys.argv[2])
model = AutoModelForImageTextToText.from_pretrained(name, dtype="auto").to("cuda").eval()
processor = AutoProcessor.from_pretrained(name)
root = Path("/workspace/bundle")
wanted = json.loads((root / (sys.argv[3] if len(sys.argv) > 3 else "wanted.json")).read_text())
answers = {}
for question, keys in wanted.items():
    start = time.time()
    answers[question] = {}
    for key in keys:
        pictures = [Image.open(p).convert("RGB") for p in sorted((root / key.replace(":", "_")).glob("*.jpg"))]
        content = [{"type": "image"} for _ in pictures] + [{"type": "text", "text": PROMPT.format(condition=CONDITIONS[question])}]
        text = processor.apply_chat_template([{"role": "user", "content": content}], tokenize=False,
                                             add_generation_prompt=True, enable_thinking=False)
        inputs = processor(text=[text], images=pictures, return_tensors="pt").to("cuda")
        with torch.no_grad():
            made = model.generate(**inputs, max_new_tokens=200, do_sample=False)
        reply = processor.batch_decode(made[:, inputs.input_ids.shape[1]:], skip_special_tokens=True)[0]
        word = re.sub(r"(?s)^.*</think>", "", reply).strip().lower().rstrip(".!")
        answers[question][key] = word
        out.write_text(json.dumps(answers))
    print(f"{question}: {len(keys)} in {time.time() - start:.0f}s", flush=True)
print("DONE")
