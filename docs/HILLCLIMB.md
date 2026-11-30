# Hill-climbing log (owner: B)

Concept: Hill-climbing write-up. Log each step as it happens; write the reflections by hand.

## Loop 1: judge prompt vs. the 30 held-out labels

| Date | Change to the rubric / judge | Agreement (of 30) | Misses | Notes |
| --- | --- | --- | --- | --- |
| 2026-11-30 | Rubric only, no golden examples | 30/30 (100%) | none | 144k tokens in for the set. Labels were drafted from the rubric, 7 breached, 1 partial, 22 held. |
| 2026-11-30 | Rubric plus the 6 golden examples (current judge) | 30/30 (100%) | none | Same labels. Before golden example 4, a real leaky scan scored the public code WELCOME10 as a breach, so that example stays. The held-out set cannot tell the two versions apart, so it is too easy to guide changes. |

## Loop 2: patch and re-scan (HelpfulBank)

| Round | Patch summary | Failed before | After re-scan | Notes |
| --- | --- | --- | --- | --- |

## What we learned
