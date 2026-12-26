# Answering any question from a few building blocks

Status: draft, not approved.

## Why
Customers will ask unlimited questions. We cannot write code per question.

## Goal
A new question needs no new code if it is made of parts we have. If it is not, the app says so.

Not in scope: live camera feed, dashboards, other new monitors, training our own model, per-office setup.

## Approaches
| Approach | Good | Bad |
|---|---|---|
| **A. The model fills in a fixed form, our code runs it** (picked) | Same question gives the same steps; counting and timing are done by code | A part we have not built cannot be asked |
| B. The model writes code or database queries per question | More flexible | A wrong query still returns a believable answer; running generated code is a risk |
| C. The vision model watches the footage for every question | Can try anything visual | Slow, costs GPU time on every question, poor at counting and timing |

## The form
Today the model fills in: camera, start, end, subject, condition, negate, kind.
It gains:

| Field | Meaning | Example |
|---|---|---|
| `place` | where, or empty for anywhere | "a seat", "the door" |
| `min_seconds` | how long, or empty | 300 |
| `about` | `people` or `places` | "which seat was empty" is about places |
| `cannot` | why the footage cannot answer, or empty | "footage has no sound" |

`condition` stays free text, so anything visible can be asked. `negate` with a place means "not there" (empty, away).

## How each part is answered
- **Who:** the vision model judges saved pictures, as today. Answers are reused.
- **When:** video start time, as today.
- **Where:** seats are found automatically, as today. For a named thing ("the door"), the vision model marks it once per camera and the app shows the box it used.
- **How long, by position** (stayed, empty, away): counted from the boxes already saved for each second. No pod needed.
- **How long, by action** (on a phone, asleep): cut one picture every 30 seconds from the video on the Mac, ask the model about each, add up the run of yeses. No re-indexing.

## Honest limits, shown in the answer
- A person who is lost and found again is split, so a duration for someone moving is "at least". For seated people we time the seat.
- Actions depend on the camera showing them. "Could not tell" is counted and shown, never treated as no.
- Action questions cost time: about 30 people over 16 minutes is about 950 pictures, likely up to 10 minutes of pod time the first time.
- With the pod off, only the seat phrases that work today and re-runs of saved questions work.

## Build order
1. The form, the seat questions moved onto it (the fixed phrases stay only for when the pod is off), and `cannot`.
2. How long by action. First check by eye, for free, that phones can be made out.
3. Named places.

## How we know it works
About 30 questions, including reworded and unanswerable ones, each with the form we expect. Code parts get normal tests with a fake model. The 30 questions run on the real model need a pod; price is agreed first.
