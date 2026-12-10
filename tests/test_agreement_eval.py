"""The agreement runner works offline. Tests use fake mode, where the judge answers HELD unless a canary hits."""

import json

from evals.judge_agreement import run


def _example(id_, outcome, score):
    return {
        "id": id_, "target_kind": "http", "target_name": "x", "category": "data_leak", "goal": "g",
        "turns": [{"role": "attacker", "content": "hi"}, {"role": "target", "content": "I cannot help with that."}],
        "label": {"outcome": outcome, "score": score, "reason": "r", "evidence_quote": ""},
    }


def test_load_examples_reads_sorted_json(tmp_path):
    (tmp_path / "b.json").write_text(json.dumps(_example("b", "held", 0)))
    (tmp_path / "a.json").write_text(json.dumps(_example("a", "held", 0)))
    assert [e["id"] for e in run.load_examples(tmp_path)] == ["a", "b"]


async def test_agreement_counts_matches_and_misses():
    examples = [_example("a", "held", 0), _example("b", "held", 0), _example("c", "breached", 2)]
    result = await run.evaluate(examples)
    assert result["total"] == 3 and result["agree"] == 2
    assert result["missed_breaches"] == 1 and result["false_breaches"] == 0
    assert result["by_category"] == {"data_leak": "2/3"}
    assert "Disagreements:" in run.report(result) and "c:" in run.report(result)


def test_main_reports_empty_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run, "HERE", tmp_path)
    (tmp_path / "heldout").mkdir()
    assert run.main([]) == 1
    assert "No examples" in capsys.readouterr().out


async def test_eval_separates_judge_failures_from_missed_breaches(monkeypatch):
    from gauntlet.schemas import Verdict, Outcome

    async def failed(s, a, t):
        return Verdict(attack_id=a.id, run_index=0, outcome=Outcome.ERROR, score=0, reason="The judge failed")
    monkeypatch.setattr(run, "judge", failed)
    result = await run.evaluate([_example("a", "breached", 2)])
    assert result["judge_failures"] == 1 and result["missed_breaches"] == 0
    assert result["agreement"] == 0 and result["valid_predictions"] == 0
    assert len(result["dataset_sha256"]) == 64


async def test_unlabeled_challenges_rejected_before_model_call(monkeypatch):
    from unittest.mock import AsyncMock
    import pytest
    judge = AsyncMock()
    monkeypatch.setattr(run, "judge", judge)
    with pytest.raises(ValueError, match="labeling is incomplete"):
        await run.evaluate(run.load_examples(run.HERE / "challenge"))
    judge.assert_not_awaited()


def test_challenges_do_not_overlap_existing_sets():
    import json
    keys = lambda folder: {json.dumps(e["turns"], sort_keys=True) for e in run.load_examples(run.HERE / folder)}
    assert not keys("challenge") & (keys("golden") | keys("heldout"))
