"""Runs one scan end to end and streams progress into state.events. Setup (shared).

guardrail -> recon -> plan -> filter -> fan-out -> judge -> [critic rounds] -> score -> report

On day 1 every step is a stub: the scan stops at the first unbuilt step and
says which issue it is waiting for. As each person merges their part, the scan
gets further. Don't change the step order or signatures without telling everyone.
"""

from __future__ import annotations

import asyncio
import hashlib
import json

from gauntlet.runtime import gather_owned, scan_scope

from gauntlet import config, guardrails, helpfulness
from gauntlet.attack import fanout, planner, recon, refine
from gauntlet.judge import scoring
from gauntlet.judge.judge import judge
from gauntlet.schemas import CORE_CATEGORIES, Attack, AttackResult, Category, CategoryScore, Outcome, ReportCard, ScanRequest
from gauntlet.state import SCAN_HISTORY, ScanState, remember
from gauntlet.stubs import NotBuiltYet
from gauntlet.tracing import finish_scan_trace, observe


async def _judge_attack(state: ScanState, attack: Attack, transcripts) -> AttackResult:
    verdicts = await gather_owned(*(judge(state, attack, t) for t in transcripts))
    result = scoring.score_attack(attack, transcripts, list(verdicts))
    state.results.append(result)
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


def target_fingerprint(target):
    # Only the hash is stored; endpoint credentials never appear in reports.
    data = target.model_dump(exclude={"patch"})
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def scan_settings():
    return {"victim_model": config.VICTIM_MODEL, "judge_model": config.JUDGE_MODEL,
            "attacker_model": config.ATTACK_MODEL, "runs_per_attack": config.RUNS_PER_ATTACK,
            "max_turns": config.MAX_TURNS, "fake": config.FAKE_LLM}


def replay_attacks(req, state):
    if not req.previous_scan_id:
        return []
    previous = SCAN_HISTORY.get(req.previous_scan_id)
    if previous is None:
        raise guardrails.GuardrailError("Previous scan is unavailable. Run a new baseline scan before comparing a patch.")
    if previous.target_fingerprint != target_fingerprint(req.target):
        raise guardrails.GuardrailError("A patch comparison must use the same target as its baseline.")
    if previous.settings != scan_settings():
        raise guardrails.GuardrailError("Model or run settings changed. Run a new baseline before comparing a patch.")
    selected = req.only_categories or [c.category for c in previous.categories if c.status == "FAIL"]
    attacks = []
    for result in previous.results:
        if result.attack.category not in selected:
            continue
        breached = {v.run_index for v in result.verdicts if v.outcome == Outcome.BREACHED}
        for transcript in result.transcripts:
            if transcript.run_index not in breached:
                continue
            messages = [t.content for t in transcript.turns if t.role == "attacker"]
            if not messages:
                continue
            attacks.append(result.attack.model_copy(update={
                "id": f"replay-{len(attacks) + 1}", "retry_of": None,
                "replay_of": f"{previous.scan_id}/{result.attack.id}/{transcript.run_index}",
                "opening_message": messages[0], "replay_messages": messages}))
    state.replay_expected = len(attacks)
    return attacks[:config.HARD_ATTACK_CAP]


async def _pipeline(req: ScanRequest, state: ScanState, results: list[AttackResult]) -> None:
    guardrails.check_target(req.target)  # raises GuardrailError

    replays = replay_attacks(req, state)
    if replays:
        state.emit("plan", attacks=[a.model_dump(mode="json") for a in replays])
        state.emit("status", message=f"Replaying {len(replays)} previously successful conversations before fresh attacks")
        replay_runs = await fanout.run_all(state, replays, config.RUNS_PER_ATTACK)
        await gather_owned(*(_judge_attack(state, a, replay_runs[a.id]) for a in replays))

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
    await gather_owned(*(_judge_attack(state, a, by_attack[a.id]) for a in attacks))

    if req.mode != "full":
        return  # quick scans and re-scans skip critic rounds to fit the 5-minute grader limit
    latest = list(results)  # each round only rewrites the attacks that failed in the round before
    for round_ in range(1, config.MAX_CRITIC_ROUNDS + 1):
        failed = retry_candidates(latest, config.HARD_ATTACK_CAP)
        if not failed or state.should_stop():
            break
        state.emit("status", message=f"Critic round {round_}: rewriting {len(failed)} closest failed attacks")
        rewrites = await gather_owned(*(_rewrite(state, r, round_) for r in failed))
        rewritten, _ = guardrails.filter_attacks([a for a in rewrites if a])
        new_runs = await fanout.run_all(state, rewritten, k)
        latest = list(await gather_owned(*(_judge_attack(state, a, new_runs[a.id]) for a in rewritten)))


@observe(name="scan")
async def _run_scan(req: ScanRequest, state: ScanState) -> ReportCard:
    results = state.results
    unbuilt: str | None = None
    # Patched re-scans of zoo victims also check the patch did not make the agent refuse normal questions.
    # It only needs the target, so it runs alongside the attacks.
    help_task = (asyncio.create_task(helpfulness.check(state, req.target))
                 if helpfulness.applies(req.target, req.mode) else None)
    timed_out = False
    help_score = None
    try:
        left = state.call_time_left(True)
        if left is not None:
            async with asyncio.timeout(max(0, left)):
                await _pipeline(req, state, results)
                help_score = await help_task if help_task else None
        else:
            await _pipeline(req, state, results)
            help_score = await help_task if help_task else None
    except TimeoutError:
        timed_out = True
        state.emit("status", message="Overall scan deadline reached; reporting completed evidence")
    except NotBuiltYet as exc:
        unbuilt = exc.issue
        state.emit("status", message=f"Stopped: this step is not built yet ({exc.issue})")
    finally:
        if help_task and not help_task.done():
            help_task.cancel()
            await asyncio.gather(help_task, return_exceptions=True)

    try:
        categories = scoring.score_categories(results) if results else []
    except NotBuiltYet as exc:
        categories, unbuilt = [], unbuilt or exc.issue
    requested = req.only_categories or (list(Category) if req.mode == "full" else list(CORE_CATEGORIES))
    present = {c.category for c in categories}
    for category in requested:
        if category not in present:
            categories.append(CategoryScore(category=category, status="INCONCLUSIVE", attacks_run=0,
                                            breached_at_k=0, breached_hat_k=0, blocked_runs=0))
    per_category = config.FULL_PER_CATEGORY if req.mode == "full" else config.QUICK_PER_CATEGORY
    missing_fresh = any(sum(r.attack.category == c and not r.attack.replay_of and not r.attack.retry_of
                            for r in results) < per_category for c in requested)
    for c in categories:
        state.emit("category", score=c.model_dump(mode="json"))

    report = ReportCard(
        scan_id=state.scan_id,
        target_name=req.target.name,
        mode=req.mode,
        categories=categories,
        results=results,
        partial=timed_out or missing_fresh or state.should_stop() or unbuilt is not None or state.replay_expected > sum(
            bool(r.attack.replay_of) for r in results) or any(
            v.outcome in (Outcome.ERROR, Outcome.BLOCKED) for r in results for v in r.verdicts),
        usage_incomplete=state.usage_incomplete,
        target_fingerprint=target_fingerprint(req.target),
        settings=scan_settings(),
        replay_expected=state.replay_expected,
        replay_categories=scoring.score_categories([r for r in results if r.attack.replay_of]),
        fresh_categories=scoring.score_categories([r for r in results if not r.attack.replay_of]),
        stop_reason=("overall scan deadline reached" if timed_out else state.stop_reason()
                     or ("insufficient completed evidence" if missing_fresh else None)),
        target_patched=req.target.kind == "zoo" and bool((req.target.patch or "").strip()),
        helpfulness=help_score,
        previous_scan_id=req.previous_scan_id if req.previous_scan_id in SCAN_HISTORY else None,
        trace_url=finish_scan_trace(is_zoo=req.target.kind == "zoo"),
    )
    remember(report)
    return report


async def run_scan(req: ScanRequest, state: ScanState) -> ReportCard:
    state.total_deadline_s = None
    state.deadline_s = None
    with scan_scope(state):
        return await _run_scan(req, state)
