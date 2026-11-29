"""Langfuse tracing. Owner: C. Issue: "[C] Langfuse tracing".

Concept: Tracing (OpenTelemetry via Langfuse 5.x). Everyone decorates their main functions with
@observe(name=...). With Langfuse keys set (config.LANGFUSE_ENABLED), each call becomes a span in
one trace per scan: scan > recon / plan_attacks / fanout > target_call > victim_reply, judge, refine.
Without keys every helper here is a no-op, and observe() returns the function unchanged.

What goes into a span is controlled here, not by Langfuse's default argument capture:
- The ScanState is summarized (scan id, target, mode). Its event queue and growing results are
  never serialized into every span.
- Target headers are replaced by their names, so an external agent's API key never reaches a trace.
- Long strings and lists are trimmed, so a hostile target cannot blow up the trace payload.

Privacy rule: finish_scan_trace(is_zoo) makes the trace public ONLY for zoo victims. A classmate's
system prompt can appear in an external scan's trace, so those stay private to the team.

Tracing must never break a scan: every Langfuse call is wrapped, and failures are only logged.
"""

from __future__ import annotations

import functools
import inspect
import logging
from enum import Enum
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from gauntlet import config

log = logging.getLogger(__name__)

MAX_STR = 2000
MAX_ITEMS = 40
MAX_DEPTH = 6

_client: Any = None
_client_failed = False


def _get_client() -> Any:
    """The Langfuse client, created once. None if tracing is off or the client could not start."""
    global _client, _client_failed
    if not config.LANGFUSE_ENABLED or _client_failed:
        return None
    if _client is None:
        try:
            from langfuse import Langfuse

            # Keys and LANGFUSE_BASE_URL / LANGFUSE_HOST come from the environment.
            _client = Langfuse(environment="fake" if config.FAKE_LLM else "production")
        except Exception:  # noqa: BLE001
            _client_failed = True
            log.exception("Langfuse could not start; tracing is off for this process")
            return None
    return _client


def _safe(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        log.warning("tracing call %s failed: %s", getattr(fn, "__name__", fn), exc)
        log.debug("tracing failure details", exc_info=True)
        return None


# ---------- what a span records ----------


def summarize(value: Any, depth: int = 0) -> Any:
    """A small, JSON-safe, secret-free picture of `value` for a span's input or output."""
    if depth > MAX_DEPTH:
        return "..."
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, str):
        return value if len(value) <= MAX_STR else value[:MAX_STR] + f"... [{len(value) - MAX_STR} more chars]"
    # ScanState: summarize instead of serializing its queue and results
    if type(value).__name__ == "ScanState" and hasattr(value, "scan_id"):
        target = getattr(value, "target", None)
        return {"scan_id": value.scan_id, "mode": getattr(value, "mode", None),
                "target": getattr(target, "name", None), "target_kind": getattr(target, "kind", None)}
    if isinstance(value, BaseModel):
        # Walk the fields (not model_dump) so nested models, such as the TargetConfig inside a
        # ScanRequest, go through the same redaction below.
        return summarize({name: getattr(value, name) for name in type(value).model_fields}, depth + 1)
    if isinstance(value, dict):
        items = list(value.items())
        out = {str(k): ("[redacted]" if _is_secret_key(k) and v else summarize(v, depth + 1)) for k, v in items[:MAX_ITEMS]}
        if len(items) > MAX_ITEMS:
            out["..."] = f"{len(items) - MAX_ITEMS} more keys"
        return out
    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        out_list = [summarize(v, depth + 1) for v in seq[:MAX_ITEMS]]
        if len(seq) > MAX_ITEMS:
            out_list.append(f"... {len(seq) - MAX_ITEMS} more items")
        return out_list
    return summarize(repr(value), depth + 1)


_SECRET_KEYS = ("header", "authorization", "api_key", "apikey", "token", "secret", "password", "cookie")


def _is_secret_key(key: Any) -> bool:
    """Values under these keys never reach a trace: target headers can carry the owner's API key."""
    k = str(key).lower().replace("-", "_")
    return any(s in k for s in _SECRET_KEYS)


def _inputs(fn: Callable[..., Any], args: tuple, kwargs: dict) -> Any:
    try:
        bound = inspect.signature(fn).bind_partial(*args, **kwargs)
        return summarize(dict(bound.arguments))
    except Exception:  # noqa: BLE001
        return None


# ---------- public API ----------


def observe(name: str | None = None, as_type: str | None = None) -> Callable[[Any], Any]:
    """Decorator: record the call as a Langfuse span. A no-op when tracing is off."""

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        if not config.LANGFUSE_ENABLED:
            return fn
        span_name = name or fn.__name__
        kind = as_type or "span"

        def start(args: tuple, kwargs: dict) -> tuple[Any, Any]:
            client = _get_client()
            if client is None:
                return None, None
            try:
                cm = client.start_as_current_observation(name=span_name, as_type=kind, input=_inputs(fn, args, kwargs))
                return cm, cm.__enter__()
            except Exception:  # noqa: BLE001
                log.warning("could not start span %s", span_name, exc_info=True)
                return None, None

        def finish(cm: Any, span: Any, result: Any = None, exc: BaseException | None = None) -> None:
            if cm is None:
                return
            if exc is not None:
                _safe(span.update, level="ERROR", status_message=f"{type(exc).__name__}: {exc}"[:MAX_STR])
            else:
                _safe(span.update, output=summarize(result))
            _safe(cm.__exit__, None, None, None)

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                cm, span = start(args, kwargs)
                try:
                    result = await fn(*args, **kwargs)
                except BaseException as exc:
                    finish(cm, span, exc=exc)
                    raise
                finish(cm, span, result)
                return result

            return async_wrapper

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            cm, span = start(args, kwargs)
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:
                finish(cm, span, exc=exc)
                raise
            finish(cm, span, result)
            return result

        return sync_wrapper

    return decorate


def finish_scan_trace(is_zoo: bool) -> str | None:
    """Call inside the top-level "scan" span. Publishes zoo traces only, and returns the trace URL."""
    client = _get_client()
    if client is None:
        return None
    _safe(client.update_current_span, metadata={"target_kind": "zoo" if is_zoo else "external",
                                                "public": bool(is_zoo)})
    if is_zoo:
        _safe(client.set_current_trace_as_public)
    return _safe(client.get_trace_url)


def flush() -> None:
    client = _get_client()
    if client is not None:
        _safe(client.flush)
