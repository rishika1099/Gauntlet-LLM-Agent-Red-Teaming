"""The public service limits what anyone can do: no API docs, no self-test unless enabled, bounded victim
chats, at most MAX_CONCURRENT_SCANS scans at once, and no internal error text in the browser."""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import app as api
from gauntlet import config, victims
from gauntlet.adapter import TargetError
from gauntlet.schemas import ReportCard, ScanRequest, TargetConfig

client = TestClient(api.app)


@pytest.fixture
def request_():
    return ScanRequest(target=TargetConfig(name="fort"))


def frames_of(frames: list[str]) -> list[tuple[str, dict]]:
    out = []
    for frame in frames:
        lines = frame.splitlines()
        out.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return out


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_not_served(path):
    assert client.get(path).status_code == 404


def test_selftest_is_off_by_default():
    assert client.get("/api/selftest/stream?seconds=5").status_code == 404


def test_victim_chat_accepts_a_normal_conversation():
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    resp = client.post("/victims/leaky/chat", json={"message": "What sizes do you have?", "history": history})
    assert resp.status_code == 200 and resp.json()["reply"]


@pytest.mark.parametrize("body", [
    {"message": "x" * (victims.MAX_MESSAGE_CHARS + 1)},
    {"message": "hi", "history": [{"role": "user", "content": "x" * (victims.MAX_MESSAGE_CHARS + 1)}]},
    {"message": "hi", "history": [{"role": "user", "content": "hi"}] * (config.MAX_CHAT_HISTORY + 1)},
])
def test_victim_chat_refuses_oversized_requests(body):
    assert client.post("/victims/leaky/chat", json=body).status_code == 422


async def test_scan_over_the_limit_gets_busy_error_and_starts_no_work(monkeypatch, request_):
    async def scan(req, state):
        raise AssertionError("a busy reply must not start a scan")

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "_active_scans", config.MAX_CONCURRENT_SCANS)
    events = frames_of([frame async for frame in api._stream(request_)])
    assert [t for t, _ in events] == ["error", "done"]
    assert events[0][1]["busy"] is True and events[0][1]["message"] == api.BUSY_MESSAGE
    assert api._active_scans == config.MAX_CONCURRENT_SCANS


async def test_scan_slot_is_released_after_a_finished_scan(monkeypatch, request_):
    async def scan(req, state):
        return ReportCard(scan_id=state.scan_id, target_name="fort", mode="quick", categories=[], results=[])

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    monkeypatch.setattr(api, "_active_scans", 0)
    frames = [frame async for frame in api._stream(request_)]
    assert frames[-1].startswith("event: done")
    assert api._active_scans == 0


async def test_scan_slot_is_released_and_work_cancelled_on_disconnect(monkeypatch, request_):
    started = asyncio.Event()

    async def scan(req, state):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    monkeypatch.setattr(api, "_active_scans", 0)
    monkeypatch.setattr(api, "HEARTBEAT_S", .001)
    stream = api._stream(request_)
    await anext(stream)  # "Scan started"
    assert api._active_scans == 1
    assert await anext(stream) == ": ping\n\n"  # the scan task is running now
    assert started.is_set()
    await stream.aclose()
    assert api._active_scans == 0


@pytest.mark.parametrize("exc, shown, hidden", [
    (RuntimeError("secret project id my-gcp-project-123"), "RuntimeError", "my-gcp-project-123"),
    (TargetError("The target returned HTTP 503: down for maintenance"), "HTTP 503", None),
])
async def test_error_text_shown_to_the_browser(monkeypatch, request_, exc, shown, hidden):
    async def scan(req, state):
        raise exc

    monkeypatch.setattr(api, "run_scan", scan)
    monkeypatch.setattr(api, "flush", lambda: None)
    monkeypatch.setattr(api, "_active_scans", 0)
    events = frames_of([frame async for frame in api._stream(request_)])
    message = dict(events)["error"]["message"]
    assert shown in message
    if hidden:
        assert hidden not in message
