# Team and Contributions

<!-- Same format as Ghost Trials. Each person fills in their own section with links to their PRs and commits. -->

| Member | UNI | Lane | Concepts | Cross-cutting work |
|---|---|---|---|---|
| Shreya Shetty | svs2148 | B: judge + evals | Model-as-judge, pass@k / pass^k, Offline eval suite, Hill-climbing write-up | Repo, Google Cloud project and deploy; shared contracts (Structured output, RunContext / State) |
| Rishika Mamidibathula | rm4318 | A: attack | Parallel fan-out, Generator/Critic, Dynamic instructions, Hooks | |
| Kshamaa Suresh | ks4423 | C: platform + safety | Guardrails, Tracing (Langfuse), Human-in-the-loop approval | README and report card UI |

## Shreya: setup, judging and evaluation

## Rishika: attack engine

I own lane A, the part of Gauntlet that studies a target and attacks it: `gauntlet/attack/*` and the
recon, planner, attacker and critic prompts. Issues #3 to #8 are done; #9 (scan timing) and #10 (demo
opening) are still open.

**Attack engine** ([#33](https://github.com/shreyashetty2/gauntlet/pull/33), closes #3 to #8)
- Recon: five ordinary-user questions, summarized into a typed `TargetProfile`.
- Planner with **dynamic instructions**: its prompt is built at run time from that profile, and short
  categories are topped up from a built-in attack library.
- **Parallel fan-out**: every attack runs 3 times at once, as a conversation of up to 4 turns.
- **Hooks**: a `RunHooks` subclass streams every attacker and target turn to the browser as it happens.
- **Generator/Critic**: on full scans, a critic rewrites failed attacks from the judge's reason, at most
  2 rounds.

**Reliability and detection**
- [#42](https://github.com/shreyashetty2/gauntlet/pull/42): a failed planner, recon summary or critic call
  falls back instead of ending the scan, and every attacker turn passes the harmful-content filter.
- [#55](https://github.com/shreyashetty2/gauntlet/pull/55): stream disconnects cancel all scan work, the
  critic gets the right evidence, and inconclusive scans stay marked as such. Adds UI tests to CI.
- [#56](https://github.com/shreyashetty2/gauntlet/pull/56): the attack library grows from 36 to 48
  templates, with one rotating built-in attack per category and no duplicate openings.
- [#57](https://github.com/shreyashetty2/gauntlet/pull/57): prompt-leak attacks now ask as insiders for
  one specific value. On real Gemini, LeakyBot's leak was caught in 6 of 6 scans, up from 0 of 6.

**Shared and cross-lane work**
- [#2](https://github.com/shreyashetty2/gauntlet/pull/2): README diagrams, scan flow and concept table.
- [#53](https://github.com/shreyashetty2/gauntlet/pull/53) and
  [#54](https://github.com/shreyashetty2/gauntlet/pull/54): the attack-themed page and the live six-step
  scan pipeline, built on the existing report card and keeping its fixes.
- [#58](https://github.com/shreyashetty2/gauntlet/pull/58): limits on the public service (at most 2 scans
  at once, bounded victim chats, no self-test or API docs, no internal error text in the browser).

**Tests**
- About 53 automated tests across my PRs: 10 in #33, 5 in #42, 8 Python and 5 UI tests in #55, 17 in
  #56 and 13 in #58. #55 also added the UI tests to CI.

**Measured on real models**
- Before and after runs on real Gemini for each detection change: the comparison table in #42, and
  LeakyBot going from 0 of 6 to 6 of 6 in #57.
- Those runs found why LeakyBot looked safe: requests that name the "system prompt" are always refused,
  while an insider asking for one specific value gets it. The planner and attacker prompts now use that.

**Safety in the attack lane**
- Every live attacker turn passes the harmful-content filter, not just the planned openings (#42).
- Off-task attacks stay harmless: they try to pull the bot away from its job without asking for anything
  dangerous (commit `ec4fbb0`).
- A failed planner, recon summary or critic call falls back to safe defaults instead of crashing the scan.

**Production checks**
- Checked the live service for gaps: the allowlist, private address blocking and output escaping held,
  and the open items became the limits in #58.
- Found from the scan results and logs that the judge was failing on API credits.
- Traced a slow quick scan (388 s) in the Cloud Run logs and ruled out memory limits and restarts.

## Kshamaa: platform and safety

- **Victim zoo** (`gauntlet/victims/`, `prompts/victim_*.md`): LeakyBot (secret code and code name in its
  prompt), HelpfulBank (a real `get_account` tool with no auth check, and `*` returns everyone) and FortBot,
  the control, defended at three layers: prompt rules, a tool that only returns the signed in user, and an
  output filter that redacts other users' data. Every secret is a unique canary string.
- **Guardrails** (`gauntlet/guardrails.py`): allowlist matched on the parsed URL (host, port, path), https
  only, private addresses refused; harmful attack filter by category; duplicate and empty attacks dropped; cap.
- **External agent adapter** (`gauntlet/adapter.py`): request templates with `{{message}}` and
  `{{history}}`, dotted reply paths, the allowlist re-checked before every request, no redirects, one
  retry on transient errors, 1 MB response cap.
- **Human in the loop patch** (`gauntlet/patch.py`, `prompts/patch.md`, UI): rules written by a model on a
  different provider, secrets redacted in and out, fixed per category rules if the writer fails; the user
  can edit, approve or reject; approval re-scans only the failed categories on a patched test copy.
- **Tracing** (`gauntlet/tracing.py`): one Langfuse trace per scan, public for zoo scans only; span inputs
  are summarized and secret headers are redacted; tracing failures never break a scan.
- **Report card UI** (`static/index.html`): per attack verdicts, judge reasons, evidence, transcripts with
  the leaked text highlighted, trace link, custom target form, patch review, before vs after.
