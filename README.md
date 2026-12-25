# Video search

    uv run python -m vs.web          # then open http://127.0.0.1:8080

Indexing and asking need the model service: see `pod/README.md`.

Tests: `uv run pytest`

Measure: `uv run python -m eval.score missed LABELS.json VIDEO_ID` and
`uv run python -m eval.score questions eval/questions.json`.
A question's `expect` is `null` (nothing should match) or
`{"camera": "...", "from": "ISO time", "to": "ISO time"}`.

Seats left empty: `uv run python -m vs.seats VIDEO_ID SECONDS`. Edit `data/seats-<camera>.json` to correct the seats.
