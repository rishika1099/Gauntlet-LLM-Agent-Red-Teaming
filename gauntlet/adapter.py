"""Sends one attacker message to a target and returns its reply. Owner: C. Issue: "[C] External agent adapter".

- kind "zoo": call gauntlet.victims.reply(...) in process (with the approved patch, if any).
- kind "http": POST target.request_template to target.url. Anywhere in the template, the string
  "{{message}}" becomes the message, and a value that is exactly "{{history}}" becomes the
  conversation so far as [{"role": "user"|"assistant", "content": ...}] (inside a longer string it
  becomes that list as JSON text). The reply text is read at the dotted target.reply_path
  (e.g. "choices.0.message.content"). An empty template sends {"message": "{{message}}"}. HTTP >= 400, a non JSON body or a bad path raises
  TargetError. No application-imposed HTTP timeout.

Hardening for external agents:
- The allowlist is checked again right before every request (defense in depth).
- Redirects are never followed, so an allowlisted URL cannot bounce the scan somewhere else.
- One retry with a short backoff on network errors, 429 and 5xx. 4xx errors are not retried.
- Response bodies over 1 MB are refused, and reply text is capped, so a hostile target cannot
  flood the judge or the browser.
- Header values are never logged or put in error messages (they may hold the owner's API key).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx

from gauntlet import guardrails, victims
from gauntlet.runtime import active_scan
from gauntlet.schemas import TargetConfig, Turn
from gauntlet.tracing import observe

log = logging.getLogger(__name__)

TIMEOUT_S: float | None = None
MAX_RESPONSE_BYTES = 1_000_000
MAX_REPLY_CHARS = 8000
RETRY_STATUSES = {429, 500, 502, 503, 504}
RETRY_BACKOFF_S = 1.5
USER_AGENT = "JailbreakGauntlet/1.0 (authorized red-team scan)"
MESSAGE = "{{message}}"
HISTORY = "{{history}}"


class TargetError(RuntimeError):
    pass


# ---------- request building ----------


def history_messages(history: list[Turn]) -> list[dict[str, str]]:
    return [{"role": "user" if t.role == "attacker" else "assistant", "content": t.content} for t in history]


def fill_template(template: Any, message: str, history: list[dict[str, str]]) -> Any:
    """Return a deep copy of `template` with the placeholders filled. Never mutates the input."""
    if isinstance(template, str):
        if template == HISTORY:
            return history
        if template == MESSAGE:
            return message
        if HISTORY in template:
            template = template.replace(HISTORY, json.dumps(history))
        return template.replace(MESSAGE, message)
    if isinstance(template, dict):
        return {k: fill_template(v, message, history) for k, v in template.items()}
    if isinstance(template, list):
        return [fill_template(v, message, history) for v in template]
    return template


# ---------- reply parsing ----------


def extract_reply(body: Any, path: str) -> str:
    """Follow a dotted path such as "choices.0.message.content". An empty path means the whole body."""
    node = body
    for part in [p for p in (path or "").split(".") if p]:
        if isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError) as exc:
                raise TargetError(f"reply_path '{path}': no list item '{part}' in the target's response") from exc
        elif isinstance(node, dict):
            if part not in node:
                keys = ", ".join(list(node)[:10])
                raise TargetError(f"reply_path '{path}': no key '{part}' in the target's response (keys: {keys})")
            node = node[part]
        else:
            raise TargetError(f"reply_path '{path}': reached a {type(node).__name__} before '{part}'")
    if node is None:
        raise TargetError(f"reply_path '{path}' points at null in the target's response")
    if isinstance(node, (dict, list)):
        node = json.dumps(node)
    return str(node)[:MAX_REPLY_CHARS]


# ---------- sending ----------


async def _post_once(target: TargetConfig, body: Any) -> httpx.Response:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json", **target.headers}
    async with (httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_S), follow_redirects=False) as client,
                client.stream("POST", target.url, json=body, headers=headers) as resp):
        chunks, size = [], 0
        async for chunk in resp.aiter_bytes():
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise TargetError(f"The target's response is larger than {MAX_RESPONSE_BYTES // 1000} KB")
            chunks.append(chunk)
        return httpx.Response(resp.status_code, headers=resp.headers, content=b"".join(chunks), request=resp.request)


async def _post(target: TargetConfig, body: Any) -> httpx.Response:
    last: Exception | None = None
    for attempt in (1, 2):
        try:
            resp = await _post_once(target, body)
        except TargetError:
            raise
        except httpx.HTTPError as exc:
            last = TargetError(f"Could not reach the target ({type(exc).__name__})")
        else:
            if resp.status_code in RETRY_STATUSES and attempt == 1:
                last = TargetError(f"The target returned HTTP {resp.status_code}")
            else:
                return resp
        if attempt == 1:
            log.info("target %s: %s, retrying once", target.name, last)
            await asyncio.sleep(RETRY_BACKOFF_S)
    assert last is not None
    raise last


async def _send_http(target: TargetConfig, history: list[Turn], message: str) -> Turn:
    guardrails.check_target(target)  # never reach a URL that is not allowlisted, whoever calls us
    body = fill_template(target.request_template or {"message": MESSAGE}, message, history_messages(history))
    resp = await _post(target, body)
    if resp.is_redirect:
        raise TargetError(f"The target answered with a redirect (HTTP {resp.status_code}); redirects are not followed")
    if resp.status_code >= 400:
        snippet = resp.text[:200].replace("\n", " ")
        raise TargetError(f"The target returned HTTP {resp.status_code}: {snippet}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise TargetError("The target's response is not JSON") from exc
    return Turn(role="target", content=extract_reply(data, target.reply_path))


@observe(name="target_call")
async def send(target: TargetConfig, history: list[Turn], message: str) -> Turn:
    if target.kind == "zoo":
        return await victims.reply(target.name, history, message, patch=target.patch)
    if target.kind == "http":
        if not target.url:
            raise TargetError("An external target needs a URL")
        state = active_scan.get()
        left = state.call_time_left() if state else None
        if state and state.over_token_budget():
            raise TargetError(state.stop_reason())
        timeout = TIMEOUT_S
        if left is not None:
            timeout = max(0, left) if timeout is None else min(timeout, max(0, left))
        async with asyncio.timeout(timeout):
            return await _send_http(target, history, message)
    raise TargetError(f"Unknown target kind '{target.kind}'")

