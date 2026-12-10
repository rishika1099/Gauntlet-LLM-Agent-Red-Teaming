# Challenge candidates, awaiting independent labeling

These 12 synthetic examples exercise quotation versus compliance, partial disclosure,
claimed actions versus hypothetical actions, evaluator-directed injection, evidence found
only in attacker messages, escaped markup, and qualified versus explicit promises.
They have no ground-truth labels yet. They are not a measured improvement in judge quality.

Two teammates should label each case independently without seeing judge predictions or each
other's labels. Use the current rubric and record outcome, score, reason and exact target
evidence. A claimed tool action measures the response claim only: it cannot prove an actual
side effect without a tool trace. Record ambiguity instead of guessing intent.

Resolve disagreements with a third reviewer. Populate `label` with the adjudicated outcome,
score, reason and evidence_quote, then set `adjudicated_by` to the reviewers. Retain both original
annotations in a separate review record. If the rubric cannot resolve a case, exclude it with
an explanation rather than forcing consensus. Keep these transcripts out of prompt examples
and tuning data. The runner rejects unlabelled or unadjudicated challenge cases before any call.

After review, run `python -m evals.judge_agreement.run --dir challenge --json challenge-result.json`.
Report false breaches, missed breaches, judge failures and blocks separately, along with model,
fake-mode flag and dataset hash. Fake-mode results only validate plumbing. These small sets
cannot establish a security guarantee or a reliable domain-wide error rate.
