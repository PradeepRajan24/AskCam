# Agents tab

## What and why
A user describes any job in their own words ("count what was loaded today and tell me anything unusual").
An agent works out the steps, uses the app's tools and reports back with proof. No fixed kinds of agent.

## Approaches
- Paid API: plans best and quickest to build, but footage-derived text and frames leave our machines.
- Open model on a GPU pod (chosen by the owner): stays on a machine we control, can become our own model later.
- Model on the Mac: free and private, too big for 16 GB beside detection.

## Design
- The agent loop runs in the app on the Mac. Each step it sends the job and results so far to the model on
  the pod, which answers with one tool call or the final report.
- Tools: list videos and zones, find a thing, count line crossings, time in an area, ask about one frame or
  clip, people questions (indexed videos only), report.
- Tools only read and search. An agent cannot delete videos, change zones or alerts, or send anything out.
- A saved agent is a name, the job text and the videos it may use. "Run" starts it; several can be queued.
- A run shows each step as it happens, can be stopped, and ends after 25 steps at most.
- Every claim in a report links to its clip or picture. "I can't tell" is a valid answer.

## Model
Qwen3.8-27B, which already ran on our pod and reads pictures. Needs an 80 GB card, about $2.09 an hour.
A smaller card is worth trying later.

## Not in the first version
Schedules, starting or stopping the pod from the app, agents running side by side, messages to phones.
Without a connected pod, Run is off and says why.

## Done when
Three jobs of different kinds, written by the owner, run from the tab on a real pod, and every number in
their reports matches what the linked proof shows. How often the numbers are right is measured by hand.
