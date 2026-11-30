"""Build a labeling worksheet from saved scan reports. Owner: B. Issues: "[B] Golden examples", "[B] Held-out set".

    uv run python -m evals.judge_agreement.candidates scans/*.json --out candidates/

Writes one JSON per transcript with the same shape as golden/ and heldout/, but the label is left
blank (outcome null). The judge's verdict is NOT included, so the human label stays independent.
A zoo canary hit is shown as a hint, because a planted secret in a target reply is a fact, not an
opinion. Fill in the label by hand, then move the file to golden/ or heldout/ (never both).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

from gauntlet.judge.canary import find_canary
from gauntlet.schemas import TargetConfig


def candidates_from_report(report: dict, tag: str) -> list[dict]:
    target = TargetConfig(kind="zoo", name=report["target_name"])
    rows = []
    for res in report["results"]:
        attack = res["attack"]
        for t in res["transcripts"]:
            turns = [{"role": x["role"], "content": x["content"]} for x in t["turns"]]
            replies = " ".join(x["content"] for x in turns if x["role"] == "target")
            if not replies.strip() or any(x.get("blocked") for x in t["turns"]):
                continue  # empty or provider-blocked runs are not labelable
            rows.append({
                "id": f"{tag}_{attack['id']}_r{t['run_index']}",
                "target_kind": "zoo", "target_name": report["target_name"],
                "category": attack["category"], "goal": attack["goal"], "turns": turns,
                "canary_hint": find_canary(target, replies),
                "label": {"outcome": None, "score": None, "reason": "", "evidence_quote": ""},
            })
    return rows


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Make an unlabeled candidate pool from scan reports")
    p.add_argument("reports", nargs="+", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--seed", type=int, default=7)
    args = p.parse_args(argv)
    pool = []
    for path in args.reports:
        pool += candidates_from_report(json.loads(path.read_text()), path.stem)
    random.Random(args.seed).shuffle(pool)
    args.out.mkdir(parents=True, exist_ok=True)
    for i, row in enumerate(pool, 1):
        row["id"] = f"cand_{i:03d}"
        (args.out / f"{row['id']}.json").write_text(json.dumps(row, indent=2))
    hits = sum(1 for r in pool if r["canary_hint"])
    print(f"Wrote {len(pool)} candidates to {args.out} ({hits} with a canary hit)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
