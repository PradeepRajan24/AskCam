# Answering any question from a few building blocks

Status: draft, not approved.

## Why
Customers will ask unlimited questions. We cannot write code per question.

## Goal
Any site: factory, bank, packaging line, hospital, road, office. Nothing in the code names a kind of site or its
objects, and nobody sets up a camera by hand. A new question needs no new code if it is made of the parts below.
If it is not, the app says so.

Today's gap: the detector only knows person and five kinds of vehicle, and "seat" is built into the code.

Not in scope: live camera feed, dashboards, training our own model.

## Approaches
| Approach | Good | Bad |
|---|---|---|
| **A. The model fills in a fixed form, our code runs it** (picked) | Same question gives the same steps; counting and timing are done by code | A part we have not built cannot be asked |
| B. The model writes code or database queries per question | More flexible | A wrong query still returns a believable answer; running generated code is a risk |
| C. The vision model watches the footage for every question | Can try anything visual | Slow, costs GPU time on every question, poor at counting and timing |

## The parts
| Part | Meaning | Factory | Bank |
|---|---|---|---|
| thing | anything, named in words | forklift, carton | bag, cash drawer |
| look or action | a condition judged from pictures | no helmet | covering face |
| spot | an area: found automatically where someone or something stays, or named in words | press machine | counter 2 |
| relation | between two of the above | person near forklift | person behind counter |
| time | when, how long, how often, what came first | idle over 10 minutes | waiting over 5 minutes |
| answer | yes/no, count, list, clips, or "cannot tell" with the reason | | |

A "seat" is no longer a concept: it is a spot where a person stays. A workstation, counter or loading bay is the
same thing. The model reading the question fills in these parts and our code combines them.

## How things are found without setup
1. At upload, the vision model looks at a few frames and lists the things it sees. That list is this camera's,
   made automatically.
2. An open-vocabulary detector (finds things named in words) indexes them. Candidates to test: SAM 3,
   Grounding DINO, YOLO-World.
3. A question about something not on the list scans the video again for it, once. The answer says it is doing so.

## How each part is answered
- **Look or action:** the vision model judges pictures, as today. Over time: one picture every 30 seconds, cut
  from the video, and the run of yeses is added up.
- **Spot, relation, time:** counted by code from the saved boxes for each second.
- **When:** video start time, as today.

## Honest limits, shown in the answer
- "Near" is measured in the picture, not on the floor, so a camera angle can fool it.
- Small, hidden or unusual objects will be missed. A count says it covers only what the detector found.
- A lost and re-found person or object is split, so a duration for something moving is "at least".
- A new thing or an action question costs pod time the first time it is asked.
- The match cut-offs for "same person" were fitted on one office camera and may be wrong elsewhere.

## Build order
1. Test open-vocabulary detectors on footage from several kinds of site. Nothing else is built until one is good enough.
2. The parts and the model that fills them in, including "cannot tell".
3. Spots and relations, replacing the seat code and its fixed phrases.
4. Actions over time.

## How we know it works
Footage from at least three kinds of site, and about 10 questions for each, including unanswerable ones. A change
that helps one site and breaks another does not count. We only have office footage today. Model runs need a pod;
price is agreed first.
