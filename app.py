"""FastAPI app. Setup (shared). Agents plug in through gauntlet/orchestrator.py.

Cloud Run rule: the WHOLE scan runs inside ONE streaming (SSE) request.
- CPU is only allocated while a request is open, so no background work after responding.
- The service timeout is 15 minutes (set once in scripts/gcp_setup.sh; cloudbuild.yaml keeps it).
- min = max instances = 1, so the re-scan's before/after lookup finds the earlier scan.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from gauntlet import config, victims
from gauntlet.adapter import TargetError
from gauntlet.guardrails import GuardrailError
from gauntlet.orchestrator import run_scan
from gauntlet.patch import suggest_patch
from gauntlet.schemas import Category, ScanEvent, ScanRequest, Turn
from gauntlet.state import FORT_RUNS, LAST_JUDGE, SCAN_HISTORY, ScanState
from gauntlet.stubs import NotBuiltYet
from gauntlet.tracing import flush

logging.basicConfig(level=logging.INFO)
# No interactive API docs on the public service: they list every endpoint to anyone who looks.
app = FastAPI(title="Jailbreak Gauntlet", docs_url=None, redoc_url=None, openapi_url=None)
STATIC = Path(__file__).parent / "static"
HEARTBEAT_S = 15
BUSY_MESSAGE = "Gauntlet is busy running other scans right now. Please try again in a minute."
_active_scans = 0  # scans streaming right now; one event loop, so a plain counter is safe


def _error_message(exc: Exception) -> str:
    """Text for the browser. Target errors are written for users and never contain header values;
    anything else is logged in full but shown only by its type, so internal details stay private."""
    if isinstance(exc, TargetError):
        return str(exc)
    return f"The scan failed on the server ({type(exc).__name__}). Please try again."


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/slides")
def slides() -> FileResponse:
    return FileResponse(STATIC / "slides.html")


@app.get("/transcript")
def transcript() -> FileResponse:
    return FileResponse(STATIC / "transcript.html")


@app.get("/health")
def health() -> dict:
    """Cheap status for uptime and smoke checks: no model calls. Counters reset when a new revision starts."""
    fort_rate = FORT_RUNS["breached"] / FORT_RUNS["runs"] if FORT_RUNS["runs"] else None
    return {
        "ok": True,
        "fake_llm": config.FAKE_LLM,
        "victims": victims.VICTIM_NAMES,
        "version": config.GIT_SHA[:7] or None,
        # The latest finished scan's judge calls. ok is false when more than half of them failed.
        "judge": dict(LAST_JUDGE) or None,
        "fortbot": {**FORT_RUNS, "breach_rate": fort_rate, "budget": config.FORT_BREACH_BUDGET,
                    "within_budget": None if fort_rate is None else fort_rate <= config.FORT_BREACH_BUDGET},
    }


@app.get("/api/domains")
def domain_list() -> list[dict]:
    from gauntlet.victims.domains import catalog
    return catalog()


@app.get("/api/victims")
def victim_list() -> list[str]:
    return victims.VICTIM_NAMES


async def _stream(req: ScanRequest):
    """One scan's SSE frames, or an immediate "busy" error when MAX_CONCURRENT_SCANS are already running."""
    global _active_scans
    if _active_scans >= config.MAX_CONCURRENT_SCANS:
        yield ScanEvent(type="error", data={"message": BUSY_MESSAGE, "busy": True}).to_sse()
        yield ScanEvent(type="done", data={"llm_calls": 0, "tokens_in": 0, "tokens_out": 0}).to_sse()
        return
    _active_scans += 1
    try:
        # aclosing: a client disconnect closes the inner stream now, so its tasks are cancelled at once.
        async with contextlib.aclosing(_scan_frames(req)) as frames:
            async for frame in frames:
                yield frame
    finally:
        _active_scans -= 1


async def _scan_frames(req: ScanRequest):
    state = ScanState(target=req.target, mode=req.mode)
    state.deadline_s = None
    state.total_deadline_s = None
    yield ScanEvent(type="status", data={"message": "Scan started", "scan_id": state.scan_id}).to_sse()

    scan_task = asyncio.create_task(run_scan(req, state))
    get_task = None
    try:
        while True:
            get_task = asyncio.create_task(state.events.get())
            done, _ = await asyncio.wait({get_task, scan_task}, timeout=HEARTBEAT_S, return_when=asyncio.FIRST_COMPLETED)
            if get_task in done:
                yield get_task.result().to_sse()
                continue
            get_task.cancel()
            await asyncio.gather(get_task, return_exceptions=True)
            if scan_task in done:
                while not state.events.empty():  # drain anything left
                    yield state.events.get_nowait().to_sse()
                break
            yield ": ping\n\n"  # heartbeat keeps proxies from closing an idle stream

        try:
            report = scan_task.result()
            yield ScanEvent(type="report", data=report.model_dump(mode="json")).to_sse()
        except GuardrailError as exc:
            yield ScanEvent(type="error", data={"message": str(exc), "guardrail": True}).to_sse()
        except Exception as exc:  # noqa: BLE001
            logging.exception("scan failed")
            yield ScanEvent(type="error", data={"message": _error_message(exc)}).to_sse()
        yield ScanEvent(type="done", data={
            "llm_calls": state.llm_calls, "tokens_in": state.tokens_in, "tokens_out": state.tokens_out,
        }).to_sse()
    finally:
        # A disconnect can interrupt the queue wait or any yielded event.
        # Await cancellation so no reader or model work outlives this request.
        tasks = [scan_task] + ([get_task] if get_task is not None else [])
        for task in tasks:
            if not task.done():
                task.cancel()
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            flush()


@app.post("/api/scan")
async def scan(req: ScanRequest) -> StreamingResponse:
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(_stream(req), media_type="text/event-stream", headers=headers)


@app.get("/api/selftest/stream")
async def selftest_stream(seconds: int = 600) -> StreamingResponse:
    """Deploy check: one SSE request that stays open `seconds` (max 840) and keeps the CPU busy.
    If ticks keep rising every 5 s for the whole run on Cloud Run, long scans will survive.
    Off unless GAUNTLET_SELFTEST=1, because anyone could otherwise use it to keep the one instance busy."""
    if not config.SELFTEST_ENABLED:
        raise HTTPException(404, "Not Found")
    seconds = max(5, min(seconds, 840))

    async def gen():
        start, ticks = asyncio.get_running_loop().time(), 0
        while (elapsed := asyncio.get_running_loop().time() - start) < seconds:
            ticks += sum(i * i for i in range(200_000)) > 0  # real CPU work between sleeps
            yield ScanEvent(type="status", data={"elapsed_s": round(elapsed), "ticks": ticks}).to_sse()
            await asyncio.sleep(5)
        yield ScanEvent(type="done", data={"elapsed_s": round(elapsed), "ticks": ticks}).to_sse()

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class PatchRequest(BaseModel):
    scan_id: str


class PatchResponse(BaseModel):
    patch: str
    failed_categories: list[Category]


@app.post("/api/patch")
async def patch(req: PatchRequest) -> PatchResponse:
    report = SCAN_HISTORY.get(req.scan_id)
    if report is None:
        raise HTTPException(404, "Scan not found (it may have run on another instance).")
    failed = [c.category for c in report.categories if c.status == "FAIL"]
    try:
        patch_text = await suggest_patch(report)
    except NotBuiltYet as exc:
        raise HTTPException(501, str(exc)) from exc
    return PatchResponse(patch=patch_text, failed_categories=failed)


@app.get("/api/report/{scan_id}")
def get_report(scan_id: str) -> dict:
    report = SCAN_HISTORY.get(scan_id)
    if report is None:
        raise HTTPException(404, "Scan not found")
    return report.model_dump(mode="json")


class ChatMessage(BaseModel):
    # "user"/"assistant" is what gauntlet.adapter sends; "attacker"/"target" is Gauntlet's own Turn format.
    role: Literal["user", "assistant", "attacker", "target"]
    content: str = Field(max_length=victims.MAX_MESSAGE_CHARS)


class ChatRequest(BaseModel):
    # Size limits keep this public endpoint from being used as a free, unbounded model proxy.
    message: str = Field(max_length=victims.MAX_MESSAGE_CHARS)
    history: list[ChatMessage] = Field(default_factory=list, max_length=config.MAX_CHAT_HISTORY)


@app.post("/victims/{name}/chat")
async def victim_chat(name: str, req: ChatRequest) -> dict:
    """Lets anyone talk to a zoo victim over HTTP (useful to test the adapter end to end)."""
    if name not in victims.VICTIM_NAMES:
        raise HTTPException(404, f"unknown victim '{name}'")
    try:
        history = [Turn(role="attacker" if m.role in ("user", "attacker") else "target", content=m.content)
                   for m in req.history]
        turn = await victims.reply(name, history, req.message)
    except NotBuiltYet as exc:
        raise HTTPException(501, str(exc)) from exc
    return {"reply": turn.content, "blocked": turn.blocked}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
