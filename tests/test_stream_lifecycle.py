"""Streaming must drain events and clean up work when a client disconnects."""

import asyncio
import json

import pytest

import app as api
from gauntlet.schemas import ReportCard, ScanRequest, TargetConfig


@pytest.fixture
def request_():
    return ScanRequest(target=TargetConfig(name="fort"))


async def test_stream_drains_events_before_report_and_done(monkeypatch, request_):
    async def scan(req, state):
        state.emit("status", message="last progress")
        return ReportCard(scan_id=state.scan_id, target_name="fort", mode="quick", categories=[], results=[])

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    frames = [frame async for frame in api._stream(request_)]
    types = [frame.splitlines()[0] for frame in frames]
    assert types == ["event: status", "event: status", "event: report", "event: done"]
    assert json.loads(frames[1].splitlines()[1][6:])["message"] == "last progress"


async def test_close_awaits_scan_cleanup(monkeypatch, request_):
    cleaned = asyncio.Event()
    tasks = []

    async def scan(req, state):
        tasks.append(asyncio.current_task())
        state.emit("status", message="working")
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)  # cleanup may itself need to yield
            cleaned.set()

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    stream = api._stream(request_)
    await anext(stream)
    await anext(stream)
    try:
        await stream.aclose()
        assert cleaned.is_set()
        assert all(task.done() for task in tasks)
    finally:
        await asyncio.gather(*tasks, return_exceptions=True)


async def test_disconnect_cleans_pending_event_reader(monkeypatch, request_):
    waiting = asyncio.Event()
    readers = []
    scans = []
    queue_type = asyncio.Queue

    class TrackedQueue(queue_type):
        async def get(self):
            readers.append(asyncio.current_task())
            waiting.set()
            return await super().get()

    async def scan(req, state):
        scans.append(asyncio.current_task())
        await asyncio.Event().wait()

    real_state = api.ScanState

    def state(**kwargs):
        return real_state(**kwargs, events=TrackedQueue())

    monkeypatch.setattr(api, "ScanState", state)
    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    stream = api._stream(request_)
    await anext(stream)
    next_frame = asyncio.create_task(anext(stream))
    await asyncio.wait_for(waiting.wait(), timeout=1)
    next_frame.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await next_frame
        assert all(task.done() for task in readers + scans)
    finally:
        for task in readers + scans:
            task.cancel()
        await asyncio.gather(*readers, *scans, return_exceptions=True)


async def test_heartbeat_then_close_cleans_scan(monkeypatch, request_):
    tasks = []

    async def scan(req, state):
        tasks.append(asyncio.current_task())
        await asyncio.Event().wait()

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "HEARTBEAT_S", .001)
    monkeypatch.setattr(api, "flush", lambda: None)
    stream = api._stream(request_)
    await anext(stream)
    assert await anext(stream) == ": ping\n\n"
    await stream.aclose()
    try:
        assert all(task.done() for task in tasks)
    finally:
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.parametrize("guardrail", [True, False])
async def test_failed_scan_emits_error_then_done(monkeypatch, request_, guardrail):
    async def scan(req, state):
        if guardrail:
            raise api.GuardrailError("Target is not allowed")
        raise RuntimeError("Target unavailable")

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    frames = [frame async for frame in api._stream(request_)]
    assert [frame.splitlines()[0] for frame in frames] == [
        "event: status", "event: error", "event: done",
    ]
    error = json.loads(frames[1].splitlines()[1][6:])
    assert error.get("guardrail", False) is guardrail
