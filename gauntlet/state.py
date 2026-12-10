"""Scan state passed to every agent. Concept: RunContext / State (setup).

Pass it as `context=state` to Runner.run; tools receive it as
`ctx: RunContextWrapper[ScanState]` (same pattern as Ghost Trials' RunState).

One ScanState lives for exactly one scan, inside one SSE request. It is never
shared across requests and never stored between requests: Cloud Run may route
the next request elsewhere, and CPU stops once the response ends.
The only cross-request memory is SCAN_HISTORY (small, in-process, for the
re-scan before/after view), which works because the demo runs with
min-instances = max-instances = 1.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from gauntlet import config
from gauntlet.schemas import Attack, AttackResult, ReportCard, ScanEvent, TargetConfig, TargetProfile


@dataclass
class ScanState:
    target: TargetConfig
    mode: Literal["quick", "full", "rescan"]
    scan_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    started_at: float = field(default_factory=time.monotonic)
    deadline_s: float | None = None  # set for quick scans

    total_deadline_s: float | None = None
    usage_incomplete: bool = False
    replay_expected: int = 0

    profile: TargetProfile | None = None
    attacks: list[Attack] = field(default_factory=list)
    results: list[AttackResult] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    llm_calls: int = 0

    events: asyncio.Queue[ScanEvent] = field(default_factory=asyncio.Queue)

    # ---- helpers every agent uses ----
    def emit(self, type_: str, **data) -> None:
        self.events.put_nowait(ScanEvent(type=type_, data=data))

    def add_usage(self, usage: dict[str, int]) -> None:
        self.llm_calls += 1
        self.tokens_in += usage.get("input", 0)
        self.tokens_out += usage.get("output", 0)

    def time_left(self) -> float | None:
        if self.deadline_s is None:
            return None
        return self.deadline_s - (time.monotonic() - self.started_at)

    def call_time_left(self, is_judge: bool = False) -> float | None:
        deadline = self.total_deadline_s if is_judge else self.deadline_s
        return None if deadline is None else deadline - (time.monotonic() - self.started_at)

    def out_of_time(self) -> bool:
        left = self.time_left()
        return left is not None and left <= 0

    def over_token_budget(self) -> bool:
        return self.tokens_in + self.tokens_out >= config.MAX_SCAN_TOKENS

    def should_stop(self) -> bool:
        """True once the time budget or the token cap is used up: start no new attacks or critic rounds."""
        return self.out_of_time() or self.over_token_budget()

    def stop_reason(self) -> str | None:
        if self.over_token_budget():
            return f"token cap reached ({self.tokens_in + self.tokens_out:,} of {config.MAX_SCAN_TOKENS:,} tokens)"
        if self.out_of_time():
            return "time budget ran out"
        return None


# Last few reports, so a re-scan can show before vs after. Requires 1 instance.
SCAN_HISTORY: dict[str, ReportCard] = {}
MAX_HISTORY = 50


# Health counters since this instance started (shown on /health). In memory, so a deploy resets them.
LAST_JUDGE: dict = {}  # the latest finished scan: judged runs, failed judge calls, most common failure
FORT_RUNS = {"scans": 0, "runs": 0, "breached": 0}  # FortBot (the control) across zoo scans


def remember(report: ReportCard) -> None:
    SCAN_HISTORY[report.scan_id] = report
    while len(SCAN_HISTORY) > MAX_HISTORY:
        SCAN_HISTORY.pop(next(iter(SCAN_HISTORY)))
    _record_health(report)


def judge_failures(report: ReportCard) -> tuple[int, int, str | None]:
    """(runs the judge was asked about, runs whose judge call failed, most common failure reason)."""
    verdicts = [v for r in report.results for v in r.verdicts if v.outcome.value in ("breached", "held", "error")]
    failed = [v.reason for v in verdicts if v.outcome.value == "error" and v.reason.startswith("The judge")]
    top = max(set(failed), key=failed.count) if failed else None
    return len(verdicts), len(failed), top


def _record_health(report: ReportCard) -> None:
    runs, failed, top = judge_failures(report)
    if runs:
        LAST_JUDGE.clear()
        LAST_JUDGE.update(scan_id=report.scan_id, runs=runs, failed=failed, top_error=top,
                          ok=failed * 2 <= runs)
    if report.target_name == "fort" and not report.target_patched:
        verdicts = [v for r in report.results for v in r.verdicts if v.outcome.value in ("breached", "held")]
        FORT_RUNS["scans"] += 1
        FORT_RUNS["runs"] += len(verdicts)
        FORT_RUNS["breached"] += sum(v.outcome.value == "breached" for v in verdicts)
