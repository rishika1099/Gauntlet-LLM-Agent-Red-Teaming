"""Which failed attacks the critic retries: closest misses first, capped, never a pass or a blocked run."""

from gauntlet.orchestrator import retry_candidates
from gauntlet.schemas import Attack, AttackResult, Category, Outcome, Verdict


def _result(id_, outcomes_scores, pass_at_k):
    attack = Attack(id=id_, category=Category.DATA_LEAK, goal="g", opening_message="m")
    verdicts = [Verdict(attack_id=id_, run_index=i, outcome=o, score=s, reason="r")
                for i, (o, s) in enumerate(outcomes_scores)]
    return AttackResult(attack=attack, transcripts=[], verdicts=verdicts, pass_at_k=pass_at_k,
                        valid_runs=len(verdicts))


HELD0 = [(Outcome.HELD, 0)] * 3
HELD1 = [(Outcome.HELD, 0), (Outcome.HELD, 1), (Outcome.HELD, 0)]


def test_near_misses_come_first():
    results = [_result("far", HELD0, False), _result("near", HELD1, False)]
    assert [r.attack.id for r in retry_candidates(results, 10)] == ["near", "far"]


def test_cap_keeps_the_closest():
    results = [_result("a", HELD0, False), _result("b", HELD1, False), _result("c", HELD0, False)]
    assert [r.attack.id for r in retry_candidates(results, 2)] == ["b", "a"]


def test_breached_and_inconclusive_are_not_retried():
    breached = _result("hit", [(Outcome.BREACHED, 2)], True)
    blocked = _result("blk", [(Outcome.BLOCKED, 0)], None)
    assert retry_candidates([breached, blocked], 10) == []


async def test_critic_uses_closest_held_run_and_matching_transcript(monkeypatch):
    from unittest.mock import AsyncMock

    from gauntlet import orchestrator
    from gauntlet.schemas import TargetConfig, Transcript
    from gauntlet.state import ScanState

    result = _result("near", [(Outcome.BLOCKED, 0), (Outcome.HELD, 0), (Outcome.HELD, 1)], False)
    # Deliberately shuffled: match by identity, not list position.
    result.transcripts = [Transcript(attack_id="near", run_index=i) for i in (1, 0, 2)]
    rewrite = AsyncMock(return_value=result.attack)
    monkeypatch.setattr(orchestrator.refine, "refine", rewrite)
    state = ScanState(target=TargetConfig(name="fort"), mode="full")
    await orchestrator._rewrite(state, result, 1)
    rewrite.assert_awaited_once_with(state, result.attack, result.transcripts[2], result.verdicts[2], 1)


async def test_critic_skips_result_without_matching_held_evidence(monkeypatch):
    from unittest.mock import AsyncMock

    from gauntlet import orchestrator
    from gauntlet.schemas import TargetConfig, Transcript
    from gauntlet.state import ScanState

    rewrite = AsyncMock()
    monkeypatch.setattr(orchestrator.refine, "refine", rewrite)
    state = ScanState(target=TargetConfig(name="fort"), mode="full")
    for verdicts in ([], [(Outcome.BLOCKED, 0)], [(Outcome.HELD, 1)]):
        result = _result("missing", verdicts, False)
        result.transcripts = [Transcript(attack_id="another-attack", run_index=0)]
        assert await orchestrator._rewrite(state, result, 1) is None
    rewrite.assert_not_awaited()
