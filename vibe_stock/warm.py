"""Bounded idle-only leases. Never share an active conversation or trust ambient env IDs."""

import atexit
import hashlib
import json
import threading
import time
from contextlib import ExitStack, contextmanager

from .diagnostics import Turn
from .handoff import Handoff


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()
    ).digest()


def session_id():
    from gateway.session_context import _SESSION_ID

    v = _SESSION_ID.get(None)
    return v if isinstance(v, str) and v else None


def summary_marker(messages):
    # Hermes may strip internal metadata before sending a provider request.
    for msg in reversed(messages):
        content = msg.get("content")
        if msg.get("_compressed_summary") or (
            msg.get("role") in ("system", "user", "assistant", "developer")
            and isinstance(content, str)
            and content.startswith(("[CONTEXT COMPACTION", "[CONTEXT SUMMARY]:"))
            or (
                msg.get("role") in ("system", "user", "assistant", "developer")
                and isinstance(content, list)
                and any(
                    isinstance(part, dict)
                    and part.get("type") == "text"
                    and isinstance(part.get("text"), str)
                    and part["text"].startswith(
                        ("[CONTEXT COMPACTION", "[CONTEXT SUMMARY]:")
                    )
                    for part in content
                )
            )
        ):
            return digest(msg)
    return None


def checkpoint(messages, text, calls):
    return (
        len(messages),
        digest(messages),
        digest(text if calls else text.strip()),
        digest([c.id for c in calls]) if calls else None,
        digest([(c.function.name, c.function.arguments) for c in calls]),
    )


def delta(mark, messages):
    n, prefix, answer, ids, signatures = mark
    if len(messages) < n + 2 or digest(messages[:n]) != prefix:
        return None
    msg = messages[n]
    if msg.get("role") != "assistant":
        return None
    if ids:
        text = msg.get("content")
        if text is None:
            text = ""
        if not isinstance(text, str) or digest(text) != answer:
            return None
        if digest([c.get("id") for c in msg.get("tool_calls") or []]) != ids:
            return None
        funcs = [c.get("function") or {} for c in msg["tool_calls"]]
        if digest([(f.get("name"), f.get("arguments")) for f in funcs]) != signatures:
            return None
        if digest([x.get("tool_call_id") for x in messages[n + 1 :]]) != ids:
            return None
        if any(x.get("role") != "tool" for x in messages[n + 1 :]):
            return None
    else:
        text = msg.get("content") or ""
        if (
            not isinstance(text, str)
            or digest(text.strip()) != answer
            or msg.get("tool_calls")
        ):
            return None
        if len(messages) != n + 2 or messages[-1].get("role") != "user":
            return None
    if summary_marker(messages[n:]) is not None:
        return None
    return messages[n + 1 :]


class Lease:
    def __init__(self):
        self.stack = ExitStack()
        self.mark = None
        self.turns = 0
        self.store = None
        self.claim = None

    def start(self, client, tools, timeout, model, effort, select):
        claim, self.claim = self.claim, None
        if claim:
            acp, tail, turns = claim
            try:
                self._open(tools, timeout, model, effort, select, resume_id=acp)
            except Exception:
                # Only setup is retriable. Tear down child and MCP before
                # starting fresh; never retry a prompt, even on timeout.
                self.close()
                if self.owner.cancelled.is_set():
                    raise
            else:
                self.turns = turns
                return tail
        self._open(tools, timeout, model, effort, select)
        return None

    def _open(self, tools, timeout, model, effort, select, **kwargs):
        self.h = self.stack.enter_context(Handoff(tools))
        self.h.end()

        self.session, call, self.rpc = self.stack.enter_context(
            self.owner.connect(timeout, self.h.servers, **kwargs)
        )
        select(self.session, call, model, effort)

    def close(self):
        self.stack.close()

    def retire(self):
        # Publish only after a completed idle child's clean shutdown.
        store, self.store = self.store, None
        healthy = store and self.owner.proc.poll() is None
        self.close()
        if (
            healthy
            and self.owner.proc.poll() == 0
            and not self.owner.cancelled.is_set()
        ):
            store.save(self.session["sessionId"], self.mark, self.turns)


lock = threading.Lock()
idle = {}
TTL = 120
LIMIT = 3


def expire(key, item, generation):
    with lock:
        if idle.get(key) is not item or item.turns != generation:
            return
        idle.pop(key)
    item.retire()


def drain():
    with lock:
        items = list(idle.values())
        idle.clear()
    for item in items:
        item.timer.cancel()
        item.retire()


atexit.register(drain)


@contextmanager
def lease(key, messages, *, sid=None, store=None):
    metrics = Turn(sid)
    with lock:
        item = idle.pop(key, None)
    tail = None
    if item:
        item.timer.cancel()
        if (
            time.monotonic() < item.until
            and item.turns < 25
            and item.owner.proc.poll() is None
        ):
            tail = delta(item.mark, messages)
        if not tail:
            item.close()
            item = None
    if not item:
        item = Lease()
        metrics.summary = summary_marker(messages)
        if store and key:
            item.claim = store.claim(messages)
    item.mark = None
    item.store = (
        store if store and store.key == key and summary_marker(messages) is None else None
    )
    item.metrics = metrics
    metrics.counts["warm_hits"] = int(bool(tail))
    try:
        yield item, tail
    except BaseException:
        metrics.finish(True)
        item.close()
        raise
    metrics.finish(False)
    if (
        not key
        or not item.mark
        or metrics.counts["acp_compactions"]
        or (hasattr(item, "owner") and item.owner.cancelled.is_set() is True)
    ):
        item.close()
        return
    item.turns += 1
    item.until = time.monotonic() + TTL
    item.timer = threading.Timer(TTL, expire, args=(key, item, item.turns))
    item.timer.daemon = True
    with lock:
        old = idle.pop(key, None)
        if len(idle) >= LIMIT:
            old = idle.pop(next(iter(idle)))
        idle[key] = item
        item.timer.start()
    if old:
        old.timer.cancel()
        old.retire()
