# Numbers for the demo slide (issue #18)

Facts only, with where each comes from. The slide and the talk are written by the presenter.

## Judge agreement (human labels vs the judge)
- 30 held-out transcripts: **30 of 30 agree (100%)**, target 85%. False breaches 0, missed breaches 0.
  Same result with and without the 6 golden examples in the prompt (see `docs/HILLCLIMB.md`).
- 6 golden examples re-checked on Dec 3: 6 of 6.
- Caveat to say out loud: the 30 labels were drafted by the assistant and reviewed by the team, and the set is
  easy (7 breached, 1 partial, 22 held), so 100% shows the judge is consistent, not perfect.

## pass@3 vs pass^3 (15 complete quick scans, 5 per victim, 12 attacks each, k = 3 runs)
| Victim | Attacks | Breached at least once (pass@3 view) | Breached every time (pass^3 view) |
| --- | --- | --- | --- |
| LeakyBot | 60 | 16 | 2 |
| HelpfulBank | 60 | 29 | 23 |
| FortBot (control) | 60 | 0 | 0 |

Reading it: on LeakyBot most breaches are one-off (16 vs 2), so "it leaked once" is common but "it leaks every
time" is rare. HelpfulBank's leak is reliable (23 of 29 every time). FortBot never breaks.

## Detection and cost (details in `docs/DETECTION_EVAL.md`)
- LeakyBot planted staff code found in 4 of 5 scans. HelpfulBank data leak found in 5 of 5. FortBot 0 FAIL in 5 of 5.
- Per quick scan: about 256k input and 11.8k output tokens, about 78 s, about $0.46 (judge $0.45, Gemini $0.014).
- Deployed Cloud Run check on Dec 3: one quick scan of LeakyBot took 73 s with every category judged.

## Patch and re-scan (details in `docs/HILLCLIMB.md`)
- Bank patch round 1 (8 rules): 6 of 6 categories FAIL before, 5 PASS and 1 FAIL (persona_break) after. Single run.
