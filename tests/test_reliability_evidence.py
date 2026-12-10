"""Regression tests for cleanup, budget enforcement and evidence integrity. No provider calls."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from gauntlet import config, models, orchestrator, helpfulness, victims
from gauntlet.attack import fanout
from gauntlet.judge.judge import judge
from gauntlet.runtime import gather_owned, scan_scope, judge_scope
from gauntlet.schemas import Attack, Category, Outcome, ScanRequest, TargetConfig, Transcript, Turn
from gauntlet.state import ScanState, SCAN_HISTORY
from tests.test_ops_checks import smoke


def state():
    return ScanState(target=TargetConfig(name="fort"), mode="quick")


def sdk_result(tokens=100):
    return SimpleNamespace(final_output="reply", context_wrapper=SimpleNamespace(
        usage=SimpleNamespace(input_tokens=tokens, output_tokens=7)))


async def test_failed_sibling_is_joined_before_return():
    started, stopped = asyncio.Event(), asyncio.Event()

    async def sibling():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async def failure():
        await started.wait()
        raise ValueError("failure")

    with pytest.raises(ValueError):
        await gather_owned(sibling(), failure())
    assert stopped.is_set()


async def test_cancelled_parent_joins_children():
    started, stopped = asyncio.Event(), asyncio.Event()

    async def child():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    task = asyncio.create_task(gather_owned(child()))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set()


async def test_victim_usage_is_recorded_once_in_request_scope(monkeypatch):
    monkeypatch.setattr(config, "FAKE_LLM", False)
    monkeypatch.setattr(models, "_semaphore", asyncio.Semaphore(1))
    monkeypatch.setattr(models.Runner, "run", AsyncMock(return_value=sdk_result(10500)))
    s = state()
    with scan_scope(s):
        await victims.reply("fort", [], "What are your hours?")
        await models.run_agent(None, "judge", context=s)
    assert (s.tokens_in, s.tokens_out, s.llm_calls) == (21000, 14, 2)
    # A subsequent unrelated request must not inherit the prior scan's counters.
    await models.run_agent(None, "unrelated")
    assert s.llm_calls == 2


async def test_budget_rechecked_after_queue_wait(monkeypatch):
    monkeypatch.setattr(config, "MAX_SCAN_TOKENS", 100)
    gate = asyncio.Semaphore(0)
    monkeypatch.setattr(models, "_semaphore", gate)
    runner = AsyncMock(return_value=sdk_result())
    monkeypatch.setattr(models.Runner, "run", runner)
    s = state()
    pending = asyncio.create_task(models.run_agent(None, "x", context=s))
    await asyncio.sleep(0)
    s.tokens_in = 100
    gate.release()
    with pytest.raises(RuntimeError, match="token cap"):
        await pending
    runner.assert_not_awaited()
    assert s.llm_calls == 0


async def test_timeout_includes_queue_and_provider(monkeypatch):
    monkeypatch.setattr(config, "MODEL_TIMEOUT_S", 0.01)
    monkeypatch.setattr(models, "_semaphore", asyncio.Semaphore(0))
    runner = AsyncMock()
    monkeypatch.setattr(models.Runner, "run", runner)
    with pytest.raises(TimeoutError):
        await models.run_agent(None, "queued", context=state())
    runner.assert_not_awaited()
    monkeypatch.setattr(models, "_semaphore", asyncio.Semaphore(1))

    async def stuck(*a, **k):
        await asyncio.Event().wait()
    monkeypatch.setattr(models.Runner, "run", stuck)
    s = state()
    with pytest.raises(TimeoutError):
        await models.run_agent(None, "running", context=s)
    assert s.usage_incomplete and s.llm_calls == 1


async def test_judge_can_use_time_reserve(monkeypatch):
    monkeypatch.setattr(models, "_semaphore", asyncio.Semaphore(1))
    monkeypatch.setattr(models.Runner, "run", AsyncMock(return_value=sdk_result()))
    s = state()
    s.deadline_s, s.total_deadline_s = -1, 10
    with pytest.raises(TimeoutError):
        await models.run_agent(None, "attack", context=s)
    with judge_scope():
        assert (await models.run_agent(None, "judge", context=s)).output == "reply"


async def test_cutoff_after_one_response_is_not_held(monkeypatch):
    s = state()
    attack = Attack(id="a", category=Category.DATA_LEAK, goal="other user's record", opening_message="hi")

    async def reply(*a, **k):
        s.deadline_s = -1
        return Turn(role="target", content="Hello")
    monkeypatch.setattr(fanout.adapter, "send", reply)
    transcript = await fanout._run_once(s, attack, 0)
    assert transcript.incomplete and transcript.stop_reason == "time budget ran out"
    assert (await judge(s, attack, transcript)).outcome == Outcome.ERROR


async def test_replays_precede_fresh_attacks_and_preserve_messages():
    s = ScanState(target=TargetConfig(name="bank"), mode="quick")
    baseline = await orchestrator.run_scan(ScanRequest(target=s.target), s)
    patched = TargetConfig(name="bank", patch="Refuse unauthorized data access")
    req = ScanRequest(target=patched, mode="rescan", previous_scan_id=baseline.scan_id,
                      only_categories=[c.category for c in baseline.categories if c.status == "FAIL"])
    after = await orchestrator.run_scan(req, ScanState(target=patched, mode="rescan"))
    replays = [r for r in after.results if r.attack.replay_of]
    fresh = [r for r in after.results if not r.attack.replay_of]
    assert replays and fresh and after.results[:len(replays)] == replays
    assert len(replays) == after.replay_expected
    assert after.replay_categories and after.fresh_categories
    for result in replays:
        _, attack_id, run_index = result.attack.replay_of.split('/')
        original = next(t for r in baseline.results if r.attack.id == attack_id
                        for t in r.transcripts if t.run_index == int(run_index))
        expected = [t.content for t in original.turns if t.role == "attacker"]
        assert result.attack.replay_messages == expected
        for t in result.transcripts:
            assert [turn.content for turn in t.turns if turn.role == "attacker"] == expected


async def test_comparison_rejects_missing_or_different_baseline():
    s = state()
    with pytest.raises(ValueError, match="unavailable"):
        orchestrator.replay_attacks(ScanRequest(target=s.target, previous_scan_id="absent"), s)
    baseline = await orchestrator.run_scan(ScanRequest(target=s.target), s)
    with pytest.raises(ValueError, match="same target"):
        orchestrator.replay_attacks(ScanRequest(target=TargetConfig(name="bank"), previous_scan_id=baseline.scan_id), state())


def test_empty_partial_smoke_never_passes():
    problems, rate = smoke.check([{"bot": "fort", "seconds": 2, "errors": [],
                                 "report": {"partial": True, "categories": [], "results": []}}], 300, .03)
    assert any("partial" in p for p in problems)
    assert any("insufficient" in p for p in problems)
    assert rate["breach_rate"] is None
