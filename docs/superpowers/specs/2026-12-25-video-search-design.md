# Video search: design

Working name: `video-search`. Items marked **(my call)** were chosen by the writer, not discussed.

## Intent
"Datadog for video surveillance": ask about camera footage in plain language and get the matching video clips back. It is an idea being explored, meant to work anywhere: offices, roads, industry, factories, hospitals.

Example questions:
- "What happened on Thursday?"
- "Did someone walk past my office?"
- "Did anyone not wear a mask in the hospital?" Show the clip.
- "Show that person in the other videos."

## Research track: our own model
The owner wants to build a model from existing code with new components mixed in (not trained from scratch). It gets its own design once stage 1 can measure a baseline. Ideas to test, one at a time against that baseline:
- Combine detectors (for example RF-DETR and SAM 3.1) to miss fewer people.
- State-space (SSM) layers over time, so tracks survive blocking and long stillness.
- Mixture of experts by scene type (office, road, factory).
- A dedicated person-matching head for "find this person".

Models stay behind the `Worker` interface so they can be swapped without touching the app.

## Product stages
Like Datadog, the product is more than search (owner's requirement). Each stage is designed and planned on its own, in this order **(order is my call)**:
1. **Search:** index footage, ask questions, get clips. The goals below.
2. **Monitors and alerts:** a monitor is a saved question or rule; an alert fires when it matches. Runs on each new file first, then on live feeds.
3. **Dashboards:** counts and trends over time (people, violations, busy areas), each number opening its clips.
4. **Agents:** started for a custom task, such as a daily safety report or following up an incident, using search, monitors and dashboards as tools.

Stage 1 must therefore keep what it finds as timestamped, queryable records per camera, and make every query something that can be saved and re-run.

## Goals (first version)
1. Add recorded video files, each with a camera name and recording start time **(my call)**.
2. Index them automatically on a RunPod GPU.
3. Ask a question in natural language and get playable clips with camera and timestamp.
4. Pick a person in a clip and find likely matches in other videos.

## Non-goals (first version)
- Live camera feeds and alerts (next, after search works).
- Industry-specific detectors (later, as plug-ins).
- Naming people: no face recognition against a list of identities **(my call)**. "Same person as this clip" only.
- Accounts, multiple users, hosting **(my call)**.

## Anti-goals
- Answers with no clip as evidence.
- Saying "no" as if certain. Empty results mean "not found in what was indexed".
- Presenting a person match as a confirmed identity.
- GPU cost that depends on a large model reading every frame.

## Constraints
- Code is private: local git only, no GitHub or any remote.
- GPU work runs on RunPod, so footage leaves the Mac while being processed.
- Original footage and the index live on the Mac; the pod is temporary and footage on it is deleted after processing **(my call)**.
- Creating a paid pod needs the owner's go-ahead with the hourly price shown.
- Only use footage you are allowed to process.
- Model licences should permit a commercial product later (avoid AGPL, e.g. Ultralytics YOLO) **(my call)**.

## Approaches
| Approach | Trade-off |
|---|---|
| A. Fixed detectors per rule | Cheap and accurate, but only answers planned questions |
| **B. Light index, vision-language model on demand (chosen)** | Open questions at reasonable cost; can miss what the cheap pass did not record |
| C. Vision-language model describes all footage | Simple text search, but cost grows with every camera hour and unrecorded details are lost |

B was chosen because it keeps questions open without paying a large model for every hour of footage.

## Shape of B
1. **Ingest:** register file, camera, start time.
2. **Index (GPU):** skip still periods; detect and track people and objects; store per track the time range, a few crops, an image/text embedding and a person-appearance embedding.
3. **Query:** turn the question into a time/camera filter plus a text search over embeddings; a vision-language model checks the top candidate clips.
4. **Answer:** short text plus clips, each with camera, time and why it matched.
5. **Follow a person:** search appearance embeddings from the chosen track. Reliable within a day with the same clothes, unreliable across days; show as ranked candidates.

"What happened on Thursday?" has no search term, so it returns a timeline of activity for that day, summarised from sampled tracks **(my call)**.

## Scale and query-time GPU **(my call)**
- v1 handles a few hours of recorded test files, not continuous multi-camera recording.
- Questions needing the vision-language model use a pod started for a search session and stopped afterwards, not one per question.
- No third-party model APIs: footage goes only to the RunPod pod.
- GPU spend is shown and approved before each pod is started; no standing budget.

## "Every case" questions
Questions like "did anyone not wear a mask?" must cover every case, not just examples (decided by the owner).
- Every person track in the asked time and camera range is checked, not only the top search matches.
- Each result is **yes**, **no** or **can't tell** (face turned away, too small, blocked). "Can't tell" clips are listed, never counted as compliant.
- The answer states how many people were checked. A check is saved so the same question is not paid for twice.
- Limit: a person the detector never picked up cannot be checked. Detection therefore favours finding people over avoiding false boxes, and the miss rate is measured against hand labels and stated.
- This replaces "top candidates only" in step 3 of the shape above for these questions.

## Test setting and success
Start with the camera folders already in the project folder (kept out of git): per-camera detection pre-labels, and one 30-second 1920x1080 video (`entrance_side_ch4/demo.mp4`). The other videos are needed before person-following can be tested **(my call)**. Success: a hand-written list of about 20 questions with known answers, scored on whether the right clip appears in the top 5, including questions whose answer is "nothing".

## Left to the builder
Language, models, storage, the interface (a local web page is expected), and how the pod is started and stopped.
