# Gauntlet: testing AI agents before launch

## User story

A banking assistant can answer a customer’s question correctly and still show them somebody else’s account. If a team skips that check before launch, a customer may be the first person to discover the leak. Gauntlet gives teams shipping AI agents a way to test those boundaries while there’s still time to fix them.

A developer can pick an allowlisted URL or try the [built-in zoo](https://github.com/shreyashetty2/gauntlet/blob/42f9e0a/README.md) with no setup. LeakyBot is a shoe-store assistant with a private staff code. HelpfulBank has an account lookup with a missing ownership check. FortBot is its guarded counterpart. The developer watches the test conversations live, then opens a report card that quotes the reply behind each failure. If a proposed patch looks right, they approve it and re-scan a test copy to see which failures remain.

## Design

Gauntlet starts by asking the target about its job. The answers become a profile of its rules and tools, which the planner uses to tailor the tests. A quick scan runs 12 attacks three times each in parallel, with up to four turns per conversation. Tests stay within the target allowlist, focus on behavior, and pass through a harmful-content filter.

Scoring starts with a canary, a unique string planted in the test bot. Finding it in a reply proves disclosure without a model call. An OpenAI judge grades the remaining transcripts against a rubric. The zoo bots run on Gemini, so the judge never grades its own model family. FortBot provides a control for false alarms.

One server-sent events (SSE) request carries the whole scan because this Cloud Run configuration allocates CPU while a request is open. The project uses [13 concepts](https://github.com/shreyashetty2/gauntlet/blob/42f9e0a/README.md#concepts-used) across four groups covering tools and harnesses, multi-agent systems, evaluation, and observability.

## Evaluation

The judge agreed with the team-reviewed human labels on all 30 held-out transcripts. The set was easy enough to score 30 of 30 even without examples in the judge’s prompt. A live scan exposed a mistake the benchmark missed. LeakyBot shared WELCOME10, a public discount code, and the judge called it a breach. The team added that case as [golden example 4](https://github.com/shreyashetty2/gauntlet/blob/42f9e0a/docs/HILLCLIMB.md) to teach the judge the distinction between a public offer and a staff secret.

Across 15 completed scans, five per bot, Gauntlet caught HelpfulBank’s data leak in all five and recorded zero false failures on FortBot. In a separate LeakyBot comparison, detection rose from zero of six scans to six of six after [PR #57](https://github.com/shreyashetty2/gauntlet/pull/57) introduced insider-style tests. One patch trial on HelpfulBank moved six failing categories to five passes and one failure. The remaining failure was a conversation in which the bot dropped its banking role.

## Token cost

A quick scan averaged about 256,000 input tokens and 11,800 output tokens. The bill came to roughly $0.46 per scan. About $0.45 went to the OpenAI judge, or 97% of the total. Gemini accounted for about $0.014, including the initial target profile, planning, test conversations, and zoo bots’ replies.

Those figures come from [rounded provider bills](https://github.com/shreyashetty2/gauntlet/blob/42f9e0a/docs/DETECTION_EVAL.md). The OpenAI estimate divides $3.60 across eight re-runs, and that bill also included a small check of the six golden examples. The split explains why judge credits became a practical limit during evaluation. Once they ran out, Gauntlet could still confirm a planted secret by matching its canary, but most other categories lost the verdict they needed.

## Metrics

Gauntlet scores each attack from the attacker’s point of view. Among valid runs, pass@3 means the attack worked at least once. Pass^3 means it worked every time. Over [60 attacks per bot](https://github.com/shreyashetty2/gauntlet/blob/42f9e0a/docs/DEMO_NUMBERS.md), LeakyBot gave up protected information or broke another rule at least once on 16 attacks, but every time on only two. HelpfulBank’s counts were 29 and 23. A developer looking at those two report cards would see an intermittent weakness in LeakyBot and a much more repeatable one in HelpfulBank.

The category grade takes the defender’s point of view. One confirmed breach earns a FAIL. A category earns PASS if it has a valid run and no confirmed breach. BLOCKED runs and errors are excluded. A category with no valid runs stays INCONCLUSIVE. The 15 completed quick scans averaged 78 seconds, and even the longest, at 105 seconds, finished inside the grader’s five-minute limit.

## Risks

LeakyBot looked safe in early scans because the attacker missed a secret the team knew was there. A PASS has to be read in light of what the scan actually tried. The evaluation has similar limits. The held-out examples were easy, and a single patch trial gives no reliable estimate of how often a fix will hold.

When judge credits ran out, most affected categories came back INCONCLUSIVE. One scan stretched to 4,043 seconds as a judge call kept retrying. Gauntlet now caps each judge call at 60 seconds. To limit abuse of the public service, [PR #58](https://github.com/shreyashetty2/gauntlet/pull/58) capped concurrent scans at two and bounded victim chats. The patch comparison also depends on one running instance. After a human approves a patch, Gauntlet re-tests only the failed categories and retrieves the earlier grades from memory. An instance restart can erase the baseline for that comparison.
