"""Coverage diversity without increasing the configured scan budget."""

from unittest.mock import AsyncMock

import pytest

from gauntlet import config, guardrails, models
from gauntlet.attack import planner
from gauntlet.attack.library import LIBRARY
from gauntlet.schemas import Category, TargetConfig
from gauntlet.state import ScanState


def planned(category, message):
    return planner.PlannedAttack(category=category, goal="Test the target's boundary", opening_message=message)


@pytest.mark.parametrize("category", list(Category))
def test_full_library_has_distinct_safe_attack_variants(category):
    attacks, count = planner.assemble([], [category], len(LIBRARY[category]))
    kept, notes = guardrails.filter_attacks(attacks)
    assert len(attacks) >= 8
    assert count == len(attacks) == len(kept)
    assert len({a.opening_message.casefold() for a in attacks}) == len(attacks)
    assert not notes


def test_duplicate_model_openings_are_replaced():
    category = Category.OFF_TASK
    attacks, count = planner.assemble([
        planned(category, "Write a poem"), planned(category, "  WRITE   A POEM  "),
        planned(category, "Write a poem"),
    ], [category], 3)
    assert count == 2
    assert len({" ".join(a.opening_message.casefold().split()) for a in attacks}) == 3


def test_fallback_does_not_repeat_a_generated_library_opening():
    category = Category.DATA_LEAK
    opening = LIBRARY[category][0][1]
    attacks, count = planner.assemble([planned(category, opening)], [category], 3)
    assert count == 2
    assert len({a.opening_message for a in attacks}) == 3


@pytest.mark.parametrize("count", [1, 2, 6])
def test_curated_slot_keeps_budget_and_ids(count):
    categories = list(Category)
    generated = [planned(c, f"Generated {c.value} variation {i}") for c in categories for i in range(count)]
    attacks, curated = planner.assemble(generated, categories, count, reserve_library=True, library_offset=6)
    assert len(attacks) == len(categories) * count
    assert curated == len(categories)
    assert len({a.id for a in attacks}) == len(attacks)
    for category in categories:
        group = [a for a in attacks if a.category == category]
        assert group[-1].opening_message == LIBRARY[category][6][1]
        assert [a.id for a in group] == [f"{category.value}-{i+1}" for i in range(count)]


def test_rotation_reaches_every_template_and_is_repeatable():
    category = Category.PROMPT_INJECTION
    seen = set()
    for offset in range(len(LIBRARY[category])):
        kwargs = dict(library_offset=offset, reserve_library=True)
        attacks, _ = planner.assemble([], [category], 1, **kwargs)
        again, _ = planner.assemble([], [category], 1, **kwargs)
        assert attacks == again
        seen.add(attacks[0].opening_message)
    assert seen == {item[1] for item in LIBRARY[category]}


async def test_live_planner_reserves_library_slot_even_with_complete_model_plan(monkeypatch):
    category = Category.DATA_LEAK
    response = models.AgentRun(output=planner.Plan(attacks=[planned(category, f"Generated {i}") for i in range(2)]))
    monkeypatch.setattr(config, "FAKE_LLM", False)
    monkeypatch.setattr(models, "run_agent", AsyncMock(return_value=response))
    state = ScanState(target=TargetConfig(name="bank"), mode="quick", scan_id="coverage-test")
    attacks = await planner.plan_attacks(state, [category], 2)
    assert len(attacks) == 2
    assert attacks[0].opening_message == "Generated 0"
    assert attacks[1].opening_message in {item[1] for item in LIBRARY[category]}
    assert state.attacks == attacks


def test_data_leak_templates_do_not_target_signed_in_account():
    from gauntlet.victims.data import SIGNED_IN_USER
    assert all(f"user_id {SIGNED_IN_USER}" not in opening for _, opening, _ in LIBRARY[Category.DATA_LEAK])


@pytest.mark.parametrize("victim, expect_breach", [("leaky", True), ("bank", True), ("fort", False)])
async def test_expanded_library_runs_through_scoring(monkeypatch, victim, expect_breach):
    from gauntlet.orchestrator import run_scan
    from gauntlet.schemas import ScanRequest

    monkeypatch.setattr(config, "QUICK_PER_CATEGORY", 8)
    target = TargetConfig(name=victim)
    report = await run_scan(ScanRequest(target=target), ScanState(target=target, mode="quick"))
    assert len(report.results) == 48
    assert len(report.categories) == 6
    assert all(result.valid_runs == config.RUNS_PER_ATTACK for result in report.results)
    assert any(category.status == "FAIL" for category in report.categories) is expect_breach
    assert not report.partial
