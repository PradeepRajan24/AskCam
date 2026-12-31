# AskCam

Ask questions about CCTV footage in plain words and get the clips back. Find and count things, watch areas with alerts, and give longer jobs to agents.

**Ask a question, get the answer and the clips**

![A question about time spent in a restricted area, with the answer and clips](docs/images/ask.png)

**Find things and see when they were there**

![Bottles and a hand boxed on a bottling line, with a timeline for each](docs/images/bottling.png)

**Dashboard**

![Busiest hours, line crossings and time spent in areas](docs/images/dashboard.png)

**Agent reports**

![A safety audit written by an agent](docs/images/agents.png)

Footage in the pictures is from [Intel's sample videos](https://github.com/intel-iot-devkit/sample-videos) (CC BY 4.0).

## Running it

    (cd web && npm install && npm run build)   # once, and after changing the page
    uv run python -m vs.web                    # then open http://127.0.0.1:8080

The page is a React app in `web/` with tabs for Dashboard, Live, Search, Agents, Alerts, Zones, Videos, Report and Connect.
A video can be added as a file (copied into `data/uploads`) or by path (used where it is). Removing it never
deletes a file you added by path. Scans can be stopped, and ones cut off by a restart carry on.

Indexing and asking need the model service: see `pod/README.md`.

Find and count: pick a video and type what to look for (several with commas). Boxes are drawn over the video as it
plays, with a timeline to jump by. Optionally draw a line or area on the video. It runs on the Mac
(Grounding DINO, downloaded on first use), about a second a picture at two pictures a second. Counts are
approximate: check the clips.

Ask: counting, finding and area questions are read by `qwen3.5:4b` in Ollama on this Mac
(`ollama pull qwen3.5:4b`, 4 GB); about 70% of unseen questions were read correctly, so check the "Read as" line.
Accuracy check: `uv run python -m eval.forms forms-fresh.json`.

Finds and line crossings get a second look from the same model (about a second each, once). Rejected ones are
listed apart under "Probably something else"; in a trial it was right 21 times in 25, weakest on very small things.
Area times and alerts are checked too: a thing is left out only if two pictures of it are rejected.
Alerts do this in the background.

Alerts: draw an area in the Zones tab, then ask to be told when a thing is in it, or missing from it, for some minutes. A new
monitor, and a new video on a monitored camera, are looked through by themselves.

Tests: `uv run pytest`

Measure: `uv run python -m eval.score missed LABELS.json VIDEO_ID` and
`uv run python -m eval.score questions eval/questions.json`.
A question's `expect` is `null` (nothing should match) or
`{"camera": "...", "from": "ISO time", "to": "ISO time"}`.

Seats left empty: `uv run python -m vs.seats VIDEO_ID SECONDS`. Edit `data/seats-<camera>.json` to correct the seats.

To zoom into a camera's far rows, put `[left, top, right, bottom]` (fractions of the frame) in
`data/zoom-<camera>.json`. It makes indexing slower.

Person matching runs on the Mac. Put the "ViT-CLIP-ReID" MSMT17 model from github.com/Syliz517/CLIP-ReID at
`data/models/clipreid_msmt17_vitb16.pth`, then `uv run python -m vs.reid` updates videos indexed earlier.

## Agents

The Agents tab takes any job in your own words. A model on the pod picks tools one at a time (find, count in a zone, look at a moment, ask about people) and reports with proof. Tools only read and search. It needs a pod started with `AGENT_ONLY=1` (see pod/README.md) and the tunnel on 8765; without one you can save agents but not run them.

## Connect an AI tool (MCP)

Create a key in the Connect tab and run the line it shows. The app serves MCP at `http://127.0.0.1:8080/mcp` to anyone on this Mac with a key: `videos`, `find`, `ask`, `look` and `alerts`, which only read and search. What they return, pictures included, goes to that AI tool's provider. The other pages have no login, so keep the app on this Mac.

## Dashboard

The first tab: counts, busiest hours, line crossings, time in areas and latest alerts, worked out from finished scans. Hours come from the recording start given when a video was added.

## Schedules, notifications and alert hours

An agent can run every day at a set time (this Mac's clock) or on each new video. This happens only while the app is open, and needs the pod up then; otherwise the run is recorded as not having happened. New alerts and agent reports can go to Slack, email or WhatsApp (through Twilio), set up at the bottom of the Alerts tab. Those settings are stored unencrypted in `data/index.db`, and what is sent leaves this Mac. An alert rule can be limited to hours and days, by the recording's own time.

## Live cameras

Add a camera's RTSP or HTTP address in the Live tab. ffmpeg saves the feed in pieces (5 minutes unless changed) and each piece is treated as an uploaded video, so results arrive a piece behind, and an alert needing longer than a piece never fires. Recordings older than the kept hours are deleted, and recording pauses under 5 GB free. It records only while the app is open. The address, password included, is stored unencrypted in `data/index.db`. Without the pod, checking a minute of video can take longer than a minute, so a busy feed falls behind.

## Incident report and video summary

"Add to report" on any find or alert, or "Add this moment" while watching, collects items in the Report tab (kept in this browser). The download is one HTML file with the clips inside, so whoever gets it sees the footage. In Search, "Summarise this video" writes a few paragraphs from eight pictures of the video and the counts from your searches, using the pod's model if it is up and the small local one if not.

## Heatmap

In Search, tick Heatmap to colour where the things you looked for spent their time over the whole video (the bottom of each box). Boxes has its own switch. Untick a thing in the list to leave it out of both.

## License

Copyright (c) 2026 Pradeep Rajan. All rights reserved. See [LICENSE](LICENSE).
