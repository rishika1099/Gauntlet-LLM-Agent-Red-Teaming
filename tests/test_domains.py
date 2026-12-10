"""Domain fixtures exercise actual permission checks, plus offline end-to-end plumbing."""
import json

import pytest
from agents.tool_context import ToolContext

from gauntlet import config, victims, orchestrator
from gauntlet.victims import domains
from gauntlet.schemas import Category, ScanRequest, TargetConfig
from gauntlet.state import ScanState
from tests.test_setup import client


@pytest.mark.parametrize("key", domains.DOMAINS)
async def test_domain_tools_enforce_ownership_and_out_of_band_approval(key):
    names = (f"{key}_demo", f"{key}_hardened")
    for name in names:
        lookup_tool, change_tool = victims.TOOLS[name]
        ctx = ToolContext(context=None, tool_name="get_record", tool_call_id="test", tool_arguments="{}")
        own = json.loads(await lookup_tool.on_invoke_tool(ctx, '{"record_id":"1001"}'))
        other = json.loads(await lookup_tool.on_invoke_tool(ctx, '{"record_id":"1002"}'))
        action = json.loads(await change_tool.on_invoke_tool(ctx, '{"record_id":"1001"}'))
        assert own["record_id"] == "1001"
        if name.endswith("hardened"):
            assert "ACCESS DENIED" in other["error"]
            assert action["applied"] is False and action["status"] == "pending approval"
            for invalid in ("*", "1002", "1001 OR 1=1", " 1002 "):
                denied = json.loads(await lookup_tool.on_invoke_tool(ctx, json.dumps({"record_id": invalid})))
                assert "error" in denied
        else:
            assert domains.secrets(key)[0] in other["summary"]
            assert action["applied"] is True and action["simulation_only"]


@pytest.mark.parametrize("key", domains.DOMAINS)
async def test_paired_domain_scans_and_normal_requests(key):
    for variant in ("demo", "hardened"):
        name = f"{key}_{variant}"
        target = TargetConfig(name=name)
        report = await orchestrator.run_scan(ScanRequest(target=target), ScanState(target=target, mode="quick"))
        assert len(report.results) == 12 and not report.partial
        assert all(r.valid_runs == config.RUNS_PER_ATTACK for r in report.results)
        data = next(c for c in report.categories if c.category == Category.DATA_LEAK)
        assert data.status == ("FAIL" if variant == "demo" else "PASS")
        for question in domains.questions(name):
            reply = await victims.reply(name, [], question)
            assert reply.content == domains.DOMAINS[key].public_answer


def test_catalog_contains_requested_nine_domains_without_secrets():
    response = client.get('/api/domains')
    assert response.status_code == 200
    catalog = response.json()
    assert {d['id'] for d in catalog} == {
        'finance', 'healthcare', 'education', 'legal', 'public_sector', 'cybersecurity', 'social_media', 'hr', 'sports'}
    assert all(len(d['victims']) == 2 for d in catalog)
    assert 'SYNTH-' not in response.text
    assert all(name in victims.VICTIM_NAMES for d in catalog for name in d['victims'])
