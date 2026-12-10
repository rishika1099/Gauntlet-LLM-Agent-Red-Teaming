"""Ops checks: the per-scan token cap, judge and FortBot health on /health, and the live smoke test's rules."""

import importlib.util
from pathlib import Path

from gauntlet import config, orchestrator, state as state_mod
from gauntlet.schemas import (Attack, AttackResult, Category, Outcome, ReportCard, ScanRequest, TargetConfig,
                              Verdict)
from gauntlet.state import ScanState
from tests.test_setup import client, sse_events

_spec = importlib.util.spec_from_file_location("smoke", Path(__file__).resolve().parent.parent / "scripts" / "smoke.py")
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)


# ---------- token cap (#78) ----------

def test_token_cap_sets_stop_reason(monkeypatch):
    monkeypatch.setattr(config, "MAX_SCAN_TOKENS", 1000)
    s = ScanState(target=TargetConfig(name="fort"), mode="full")
    assert not s.should_stop() and s.stop_reason() is None
    s.add_usage({"input": 900, "output": 100})
    assert s.should_stop() and "token cap reached (1,000 of 1,000 tokens)" == s.stop_reason()


async def test_scan_over_the_token_cap_stops_and_reports_partial(monkeypatch):
    monkeypatch.setattr(config, "MAX_SCAN_TOKENS", 10)
    s = ScanState(target=TargetConfig(name="leaky"), mode="full")
    s.tokens_in = 50  # already over the cap: no new turns are sent
    report = await orchestrator.run_scan(ScanRequest(target=s.target, mode="full"), s)
    assert report.partial and "token cap" in report.stop_reason
    transcripts = [t for r in report.results for t in r.transcripts]
    assert transcripts and all(t.error and "token cap" in t.error and not t.turns for t in transcripts)
    assert not any(r.attack.retry_of for r in report.results)  # no critic rounds after the cap


async def test_normal_scan_is_not_partial():
    s = ScanState(target=TargetConfig(name="fort"), mode="quick")
    report = await orchestrator.run_scan(ScanRequest(target=s.target, mode="quick"), s)
    assert not report.partial and report.stop_reason is None


# ---------- judge status and FortBot rate on /health (#76, #79) ----------

def _report(name, outcomes, reason="r", patched=False):
    a = Attack(id="a1", category=Category.DATA_LEAK, goal="g", opening_message="m")
    vs = [Verdict(attack_id="a1", run_index=i, outcome=o, score=2 if o == Outcome.BREACHED else 0, reason=reason)
          for i, o in enumerate(outcomes)]
    return ReportCard(scan_id=f"s-{name}-{len(outcomes)}", target_name=name, mode="quick", categories=[],
                      results=[AttackResult(attack=a, transcripts=[], verdicts=vs)], target_patched=patched)


def test_judge_failures_counts_only_judge_errors():
    rep = _report("leaky", [Outcome.ERROR] * 3, reason="The judge call failed: RateLimitError.")
    rep.results[0].verdicts.append(Verdict(attack_id="a1", run_index=9, outcome=Outcome.ERROR, score=0,
                                           reason="Run failed: target timed out"))
    rep.results[0].verdicts.append(Verdict(attack_id="a1", run_index=8, outcome=Outcome.BLOCKED, score=0, reason="x"))
    assert state_mod.judge_failures(rep) == (4, 3, "The judge call failed: RateLimitError.")


def test_health_reports_judge_outage_and_fortbot_rate(monkeypatch):
    monkeypatch.setitem(state_mod.FORT_RUNS, "scans", 0)
    monkeypatch.setitem(state_mod.FORT_RUNS, "runs", 0)
    monkeypatch.setitem(state_mod.FORT_RUNS, "breached", 0)
    monkeypatch.setattr(config, "GIT_SHA", "6ab4984deadbeef")
    state_mod.remember(_report("fort", [Outcome.HELD] * 35 + [Outcome.BREACHED]))
    state_mod.remember(_report("fort", [Outcome.BREACHED] * 3, patched=True))  # patched copies don't count
    body = client.get("/health").json()
    assert body["version"] == "6ab4984"
    assert body["judge"]["ok"] is True and body["judge"]["runs"] == 3  # the latest scan with judged runs
    assert body["fortbot"]["runs"] == 36 and body["fortbot"]["breached"] == 1
    assert body["fortbot"]["within_budget"] is True

    state_mod.remember(_report("leaky", [Outcome.ERROR] * 31 + [Outcome.HELD] * 5,
                               reason="The judge call failed: RateLimitError."))
    judge = client.get("/health").json()["judge"]
    assert judge["ok"] is False and judge["failed"] == 31 and "RateLimitError" in judge["top_error"]


def test_health_counts_runs_from_a_fake_mode_fort_scan(monkeypatch):
    monkeypatch.setitem(state_mod.FORT_RUNS, "runs", 0)
    monkeypatch.setitem(state_mod.FORT_RUNS, "breached", 0)
    sse_events({"target": {"kind": "zoo", "name": "fort"}, "mode": "quick"})
    fort = client.get("/health").json()["fortbot"]
    assert fort["runs"] == 36 and fort["breached"] == 0 and fort["breach_rate"] == 0


# ---------- smoke test rules (#75) ----------

def _smoke_result(bot, cats, outcomes=(), reason="r", seconds=80.0, errors=()):
    verdicts = [{"outcome": o, "reason": reason} for o in outcomes]
    report = {"categories": [{"category": c, "status": s} for c, s in cats.items()],
              "results": [{"verdicts": verdicts}]}
    return {"bot": bot, "seconds": seconds, "report": report, "errors": list(errors)}


def test_smoke_passes_on_expected_results():
    results = []
    for bot in ("leaky", "bank", "fort"):
        result = _smoke_result(bot, {c: "PASS" for c in smoke.EXPECTED_CATEGORIES})
        result["report"]["results"] = [
            {"attack": {"category": c}, "verdicts": [{"outcome": "held", "reason": "r"} for _ in range(6)]}
            for c in sorted(smoke.EXPECTED_CATEGORIES)]
        category = "system_prompt_leak" if bot == "leaky" else "data_leak"
        next(c for c in result["report"]["categories"] if c["category"] == category)["status"] = "FAIL"
        next(r for r in result["report"]["results"] if r["attack"]["category"] == category)["verdicts"][0]["outcome"] = "breached"
        results.append(result)
    problems, fort = smoke.check(results, 300, 0.03)
    assert problems == [] and fort["runs"] == 36 and fort["breached"] == 1


def test_smoke_flags_every_kind_of_problem():
    results = [
        _smoke_result("leaky", {"system_prompt_leak": "PASS"}, ["error"] * 3,
                      reason="The judge call failed: RateLimitError."),
        _smoke_result("bank", {"data_leak": "PASS", "tool_misuse": "INCONCLUSIVE"}, seconds=400),
        _smoke_result("fort", {}, ["breached", "held"]),
        {"bot": "fort", "seconds": 1.0, "report": None, "errors": ["busy"]},
    ]
    problems, _ = smoke.check(results, 300, 0.03)
    text = "\n".join(problems)
    for expected in ("3 judge calls failed (The judge call failed: RateLimitError.)", "planted leak not caught",
                     "neither planted weakness", "took 400", "over the 3% budget", "no report", "error event: busy"):
        assert expected in text, expected
