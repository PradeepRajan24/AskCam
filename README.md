# Video search

    uv run python -m vs.web          # then open http://127.0.0.1:8080

Indexing and asking need the model service: see `pod/README.md`.

Tests: `uv run pytest`

Measure: `uv run python -m eval.score missed LABELS.json VIDEO_ID` and
`uv run python -m eval.score questions eval/questions.json`.
A question's `expect` is `null` (nothing should match) or
`{"camera": "...", "from": "ISO time", "to": "ISO time"}`.

Seats left empty: `uv run python -m vs.seats VIDEO_ID SECONDS`. Edit `data/seats-<camera>.json` to correct the seats.

To zoom into a camera's far rows, put `[left, top, right, bottom]` (fractions of the frame) in
`data/zoom-<camera>.json`. It makes indexing slower.

Person matching runs on the Mac. Put `osnet_ain_x1_0_msmt17_...pth` from huggingface.co/kaiyangzhou/osnet at
`data/models/osnet_ain_msmt17.pth`, then `uv run python -m vs.reid` updates videos indexed earlier.
