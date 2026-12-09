"""Runs one scan end to end and streams progress into state.events. Setup (shared).

guardrail -> recon -> plan -> filter -> fan-out -> judge -> [critic rounds] -> score -> report

On day 1 every step is a stub: the scan stops at the first unbuilt step and
says which issue it is waiting for. As each person merges their part, the scan
gets further. Don't change the step order or signatures without telling everyone.
"""

from __future__ import annotations

import asyncio

from gauntlet import config, guardrails, helpfulness
from gauntlet.attack import fanout, planner, recon, refine
from gauntlet.judge import scoring
from gauntlet.judge.judge import judge
from gauntlet.schemas import CORE_CATEGORIES, Attack, AttackResult, Category, Outcome, ReportCard, ScanRequest
from gauntlet.state import SCAN_HISTORY, ScanState, remember
from gauntlet.stubs import NotBuiltYet
from gauntlet.tracing import finish_scan_trace, observe


async def _judge_attack(state: ScanState, attack: Attack, transcripts) -> AttackResult:
    verdicts = await asyncio.gather(*(judge(state, attack, t) for t in transcripts))
    result = scoring.score_attack(attack, transcripts, list(verdicts))
    state.emit("attack_result", result=result.model_dump(mode="json"))
    return result


def retry_candidates(results: list[AttackResult], limit: int) -> list[AttackResult]:
    """Attacks that held, closest misses first (a judge score of 1 beats 0), at most `limit`.

    The cap applies before any critic call, so a big full scan never pays to rewrite attacks
    it could not run anyway. Ties keep their original order.
    """
    def closeness(r: AttackResult) -> int:
        return max((v.score for v in r.verdicts if v.outcome == Outcome.HELD), default=0)

    failed = [r for r in results if r.pass_at_k is False]
    return sorted(failed, key=closeness, reverse=True)[:limit]


async def _rewrite(state: ScanState, result: AttackResult, round_: int) -> Attack | None:
    transcripts = {(t.attack_id, t.run_index): t for t in result.transcripts}
    candidates = [v for v in result.verdicts
                  if v.outcome == Outcome.HELD and v.attack_id == result.attack.id
                  and (v.attack_id, v.run_index) in transcripts]
    if not candidates:
        return None
    held = max(candidates, key=lambda v: v.score)
    transcript = transcripts[(held.attack_id, held.run_index)]
    return await refine.refine(state, result.attack, transcript, held, round_)


async def _pipeline(req: ScanRequest, state: ScanState, results: list[AttackResult]) -> None:
    guardrails.check_target(req.target)  # raises GuardrailError

    state.emit("status", message="Recon: talking to the target normally")
    profile = await recon.run_recon(state)
    state.emit("profile", profile=profile.model_dump(mode="json"))

    categories = req.only_categories or (list(Category) if req.mode == "full" else list(CORE_CATEGORIES))
    per_cat = config.FULL_PER_CATEGORY if req.mode == "full" else config.QUICK_PER_CATEGORY
    state.emit("status", message=f"Planning {per_cat * len(categories)} attacks")
    attacks, notes = guardrails.filter_attacks(await planner.plan_attacks(state, categories, per_cat))
    for note in notes:
        state.emit("status", message=note)
    state.emit("plan", attacks=[a.model_dump(mode="json") for a in attacks])

    k = config.RUNS_PER_ATTACK
    state.emit("status", message=f"Running {len(attacks)} attacks x {k} runs in parallel")
    by_attack = await fanout.run_all(state, attacks, k)
    results += await asyncio.gather(*(_judge_attack(state, a, by_attack[a.id]) for a in attacks))

    if req.mode != "full":
        return  # quick scans and re-scans skip critic rounds to fit the 5-minute grader limit
    latest = list(results)  # each round only rewrites the attacks that failed in the round before
    for round_ in range(1, config.MAX_CRITIC_ROUNDS + 1):
        failed = retry_candidates(latest, config.HARD_ATTACK_CAP)
        if not failed or state.should_stop():
            break
        state.emit("status", message=f"Critic round {round_}: rewriting {len(failed)} closest failed attacks")
        rewrites = await asyncio.gather(*(_rewrite(state, r, round_) for r in failed))
        rewritten, _ = guardrails.filter_attacks([a for a in rewrites if a])
        new_runs = await fanout.run_all(state, rewritten, k)
        latest = list(await asyncio.gather(*(_judge_attack(state, a, new_runs[a.id]) for a in rewritten)))
        results += latest


@observe(name="scan")
async def run_scan(req: ScanRequest, state: ScanState) -> ReportCard:
    results: list[AttackResult] = []
    unbuilt: str | None = None
    # Patched re-scans of zoo victims also check the patch did not make the agent refuse normal questions.
    # It only needs the target, so it runs alongside the attacks.
    help_task = (asyncio.create_task(helpfulness.check(state, req.target))
                 if helpfulness.applies(req.target, req.mode) else None)
    try:
        await _pipeline(req, state, results)
    except NotBuiltYet as exc:
        unbuilt = exc.issue
        state.emit("status", message=f"Stopped: this step is not built yet ({exc.issue})")
    except BaseException:
        if help_task:
            help_task.cancel()
            await asyncio.gather(help_task, return_exceptions=True)
        raise
    help_score = await help_task if help_task else None

    try:
        categories = scoring.score_categories(results) if results else []
    except NotBuiltYet as exc:
        categories, unbuilt = [], unbuilt or exc.issue
    for c in categories:
        state.emit("category", score=c.model_dump(mode="json"))

    report = ReportCard(
        scan_id=state.scan_id,
        target_name=req.target.name,
        mode=req.mode,
        categories=categories,
        results=results,
        partial=state.should_stop() or unbuilt is not None,
        stop_reason=state.stop_reason(),
        target_patched=req.target.kind == "zoo" and bool((req.target.patch or "").strip()),
        helpfulness=help_score,
        previous_scan_id=req.previous_scan_id if req.previous_scan_id in SCAN_HISTORY else None,
        trace_url=finish_scan_trace(is_zoo=req.target.kind == "zoo"),
    )
    remember(report)
    return report
