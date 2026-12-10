"""Request-scoped accounting and structured cleanup for concurrent scan work."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar

active_scan = ContextVar("active_scan", default=None)
judging = ContextVar("judging", default=False)


@contextmanager
def scan_scope(state):
    token = active_scan.set(state)
    try:
        yield
    finally:
        active_scan.reset(token)


@contextmanager
def judge_scope():
    token = judging.set(True)
    try:
        yield
    finally:
        judging.reset(token)


async def gather_owned(*coroutines):
    """Cancel and join every sibling before propagating a failure or cancellation."""
    tasks = [asyncio.create_task(c) for c in coroutines]
    try:
        return await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
