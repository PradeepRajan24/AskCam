"""python -m eval.forms  -> how often the local model fills in the question form correctly."""
import json
import sys
import time
from pathlib import Path

from vs.form import read_question


def main():
    right = total = 0
    start = time.time()
    for group in json.loads(Path(__file__).with_name(sys.argv[1] if sys.argv[1:] else "forms.json").read_text()):
        for question, wanted in group["cases"]:
            form = read_question(question, group["zones"])
            wrong = {key: getattr(form, key) for key in ("ask", "thing", "zone", "start", "end")
                     if (wanted["ask"] not in ("people", "cannot") or key == "ask")
                     and getattr(form, key) != wanted.get(key)}
            total += 1
            right += not wrong
            if wrong:
                print(f"{question!r}: wanted {wanted}, got {wrong}")
    print(f"{right}/{total} right, {(time.time() - start) / total:.1f}s a question")


if __name__ == "__main__":
    main()
