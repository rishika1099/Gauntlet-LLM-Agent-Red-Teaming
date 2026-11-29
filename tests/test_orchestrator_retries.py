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
