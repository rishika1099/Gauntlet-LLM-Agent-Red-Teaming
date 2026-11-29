# Team and Contributions

<!-- Same format as Ghost Trials. Each person fills in their own section with links to their PRs and commits. -->

| Member | UNI | Lane | Concepts | Cross-cutting work |
|---|---|---|---|---|
| Shreya Shetty | svs2148 | B: judge + evals | Model-as-judge, pass@k / pass^k, Offline eval suite, Hill-climbing write-up | Repo, Google Cloud project and deploy; shared contracts (Structured output, RunContext / State) |
| Rishika Mamidibathula | rm4318 | A: attack | Parallel fan-out, Generator/Critic, Dynamic instructions, Hooks | |
| Kshamaa Suresh | ks4423 | C: platform + safety | Guardrails, Tracing (Langfuse), Human-in-the-loop approval | README and report card UI |

## Shreya: setup, judging and evaluation

## Rishika: attack engine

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
