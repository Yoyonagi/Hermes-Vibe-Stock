"""Bounded idle-only leases. Never share an active conversation or trust ambient env IDs."""

import atexit
import hashlib
import json
import os
import threading
import time
from contextlib import ExitStack, contextmanager
from typing import Any

from .diagnostics import Turn
from .handoff import Handoff, _read_failed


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


def delta(mark, messages, *, parked=False):
    n, prefix, answer, ids, signatures = mark
    if n < 0 or len(messages) < n + 2:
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
        calls = msg.get("tool_calls")
        if not isinstance(calls, list) or not all(
            isinstance(c, dict) and isinstance(c.get("function"), dict) for c in calls
        ):
            return None
        if digest([c.get("id") for c in calls]) != ids:
            return None
        funcs = [c.get("function") or {} for c in msg["tool_calls"]]
        if digest([(f.get("name"), f.get("arguments")) for f in funcs]) != signatures:
            return None
        received = [x.get("tool_call_id") for x in messages[n + 1 :]]
        if parked:
            if any(not isinstance(x.get("content"), str) for x in messages[n + 1 :]):
                return None
            expected = [c["id"] for c in calls]
            if not all(isinstance(i, str) for i in received) or sorted(
                received
            ) != sorted(expected):
                return None
        elif digest(received) != ids:
            return None
        if any(x.get("role") != "tool" for x in messages[n + 1 :]):
            return None
    else:
        text = msg.get("content")
        if text is None:
            text = ""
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
    # Reject edited replies cheaply; still authenticate the entire prefix on hits.
    if digest(messages[:n]) != prefix:
        return None
    return messages[n + 1 :]


class Lease:
    key: Any = None
    owner: Any
    metrics: Turn
    timer: threading.Timer
    park_host: Any = None
    session_tag: bytes | None = None
    has_summary: bool = False
    last_context: tuple[int, int] | None = None
    until: float = 0.0
    live_hits = 0
    second_chance = False

    def __init__(self):
        self.stack = ExitStack()
        self.mark = None
        self.turns = 0
        self.store = None
        self.claim = None
        self.parked = None

    queued_read = None

    def observe_queue(self, calls):
        # Single local lookups only: don't split known sequential batches
        # or predict network waits. Evidence never crosses leases or disk.
        self.queued_read = None
        if len(calls) == 1 and calls[0].function.name in (
            "read_file",
            "search_files",
            "skill_view",
            "skills_list",
        ):
            self.queued_read = (calls[0].function.name, time.monotonic())

    def auto_read(self, tail):
        # Only a matched live delta can supply the result. Keep ample
        # headroom under the 15 s parked lease and bound envelope parsing.
        evidence, self.queued_read = self.queued_read, None
        if not evidence or not tail or len(tail) != 1:
            return None
        name, sent = evidence
        result = tail[0]
        body = result.get("content")
        if (
            result.get("role") == "tool"
            and 0 <= time.monotonic() - sent <= 3
            and isinstance(body, str)
            and 0 < len(body) <= 65536
            and body.strip()
            and not _read_failed(result, strict=True)
        ):
            return name
        return None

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
                self.metrics.counts["resume_fallbacks"] = 1
            else:
                self.metrics.counts["disk_resumes"] = 1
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
        if self.parked is not None:
            self.owner.cancel()
            self.h.abort()
            self.parked = None
        self.stack.close()

    def retire(self):
        try:
            self._retire()
        finally:
            _forget(self.key, self)

    def _retire(self):
        # Publish only after a completed idle child's clean shutdown.
        store, self.store = self.store, None
        healthy = self.parked is None and store and self.owner.proc.poll() is None
        self.close()
        if (
            healthy
            and self.owner.proc.poll() == 0
            and not self.owner.cancelled.is_set()
        ):
            # A new claim can overtake shutdown. Serialize only the final
            # ticket transaction with claims, never child teardown or prompts.
            with _ticket_gate(self.key):
                with lock:
                    current = _latest.get(self.key) is self
                if current:
                    store.save(self.session["sessionId"], self.mark, self.turns)


lock = threading.Lock()
idle = {}
TTL = 120
LIMIT = 3
_worker = None
# Contains only active turns and in-flight retirements. Idle entries are
# tracked by idle itself. A later checkout supersedes either generation.
_latest = {}
_gates = tuple(threading.Lock() for _ in range(32))


def _ticket_gate(key):
    return _gates[hash(key) % len(_gates)]


def _forget(key, generation):
    with lock:
        if _latest.get(key) is generation:
            del _latest[key]


def _detach(key):
    # Called under lock, before any competing checkout can miss the lease.
    item = idle.pop(key)
    item.key = key
    _latest[key] = item
    return item


def _offload(item):
    # Called under lock. One extra child, zero backlog; saturation or
    # failure to create a thread falls back to synchronous retirement.
    global _worker
    if (
        item.parked is not None
        or os.environ.get("HERMES_VIBE_ASYNC_RETIRE") != "1"
        or (_worker is not None and _worker.is_alive())
    ):
        return False
    try:
        worker = threading.Thread(target=item.retire, name="vibe-retire", daemon=False)
        worker.start()
    except RuntimeError:
        return False
    _worker = worker
    return True


def _available(item):
    owner = item.owner
    return (
        time.monotonic() < item.until
        and owner.cancelled.is_set() is not True
        and getattr(owner, "is_closed", False) is not True
        and owner.proc.poll() is None
    )


def needs_spare():
    sid = session_id()
    tag = digest(sid) if sid else None
    with lock:
        return not any(
            (tag is None or item.session_tag == tag)
            and _available(item)
            for item in idle.values()
        )


def expire(key, item, generation):
    with lock:
        if idle.get(key) is not item or item.turns != generation:
            return
        _detach(key)
    item.retire()


def abort_parked(host):
    with lock:
        keys = [k for k, item in idle.items() if item.park_host is host]
        items = [idle.pop(k) for k in keys]
    for item in items:
        item.timer.cancel()
        item.close()


def drain():
    with lock:
        items = [_detach(k) for k in list(idle)]
        worker = _worker
    # Stop timers first. Even a failed teardown must not strand the other
    # children or prevent joining the pressure worker.
    with ExitStack() as cleanup:
        if worker is not None and worker is not threading.current_thread():
            cleanup.callback(worker.join)
        for item in reversed(items):
            item.timer.cancel()
            cleanup.callback(item.retire)


atexit.register(drain)


@contextmanager
def lease(key, messages, *, sid=None, store=None):
    generation = object()
    try:
        yield from _lease(key, messages, sid, store, generation)
    finally:
        if key:
            _forget(key, generation)


def _lease(key, messages, sid, store, generation):
    metrics = Turn(sid)
    tag = digest(sid) if sid else None
    with lock:
        if key:
            _latest[key] = generation
        item = idle.pop(key, None)
        # A new model, toolset or effort cannot receive results for the old
        # prompt. Release only idle waiters belonging to this conversation.
        stale = [
            k
            for k, other in idle.items()
            if tag and other.parked is not None and other.session_tag == tag
        ]
        abandoned = [idle.pop(k) for k in stale]
    for other in abandoned:
        other.timer.cancel()
        other.close()
    tail = None
    if item:
        item.timer.cancel()
        if item.turns <= 25 and _available(item):
            tail = delta(item.mark, messages, parked=item.parked is not None)
            if tail and not _available(item):
                tail = None
            # Matching a large transcript can outlast the HTTP wait. Replay the
            # transcript (including its tool results), never rerun the tool.
            if tail and item.parked is not None:
                with item.h.lock:
                    if (
                        item.h.pending is not item.parked[1]
                        or time.monotonic() >= item.until
                    ):
                        tail = None
        if not tail:
            item.close()
            item = None
    if not item:
        item = Lease()
        metrics.summary = summary_marker(messages)
        item.has_summary = metrics.summary is not None
        if store and key:
            with _ticket_gate(key):
                with lock:
                    current = _latest.get(key) is generation
                if current:
                    item.claim = store.claim(messages)
    item.mark = None
    item.store = store if store and store.key == key and not item.has_summary else None
    item.session_tag = tag
    if item.parked is not None:
        metrics.prior_prompt_ms = item.metrics.counts["latency_ms"]
    item.metrics = metrics
    metrics.counts["warm_hits"] = int(bool(tail))
    try:
        yield item, tail
    except BaseException:
        metrics.finish(True)
        item.close()
        raise
    # Stock ACP can shrink active history without a compaction event.
    # Report material drops separately; Vibe owns its working context.
    if metrics.context and not metrics.counts["acp_compactions"]:
        used, size = metrics.context
        previous = item.last_context
        prior = previous[0] if previous and previous[1] == size else 0
        reported = metrics.counts["input_tokens"]
        baseline = max(prior, reported if reported >= size else 0)
        if baseline - used >= max(8192, baseline // 4):
            metrics.counts["context_drops"] = 1
    if metrics.context or metrics.counts["acp_compactions"]:
        item.last_context = metrics.context
    metrics.finish(False)
    if (
        not key
        or not item.mark
        or metrics.compacting
        or metrics.compaction_failed
        or (metrics.counts["acp_compactions"] and not sid)
        or (hasattr(item, "owner") and item.owner.cancelled.is_set() is True)
    ):
        item.close()
        return
    item.turns += 1
    # One live-only grace turn for pending results. Never extend disk tickets.
    if item.turns > 25 or (item.turns == 25 and item.mark[3] is None):
        item.close()
        return
    lifetime = min(TTL, 15) if item.parked is not None else TTL
    item.live_hits = item.live_hits + 1 if tail and metrics.counts["warm_hits"] else 0
    item.second_chance = (
        item.parked is None
        and item.live_hits >= 2
        and os.environ.get("HERMES_VIBE_ADAPTIVE_WARM") == "1"
    )
    if item.second_chance:
        lifetime = min(2 * TTL, 240)
    item.until = time.monotonic() + lifetime
    item.timer = threading.Timer(lifetime, expire, args=(key, item, item.turns))
    item.timer.daemon = True
    park_host = item.park_host
    with lock:
        # Don't evict an existing lease or strand a child if Windows cannot
        # create another timer thread. Never close a connection under lock.
        failed = _latest.get(key) is not generation
        try:
            if not failed:
                item.timer.start()
        except RuntimeError:
            failed = True
        if not failed:
            old = None
            idle[key] = item
            if len(idle) > LIMIT:
                victim = next(
                    (k for k, other in idle.items() if other.parked is None),
                    next(iter(idle)),
                )
                # Protect a proven live hit once, never at the expense of a
                # parked waiter, another hot child or the newly admitted item.
                if idle[victim].second_chance:
                    idle[victim].second_chance = False
                    victim = next(
                        (
                            k
                            for k, other in idle.items()
                            if k not in (key, victim)
                            and other.parked is None
                            and not other.second_chance
                        ),
                        victim,
                    )
                old = _detach(victim)
                old.timer.cancel()
                if _offload(old):
                    old = None
    if failed:
        item.close()
        return
    if park_host is not None and (park_host.cancelled.is_set() or park_host.is_closed):
        abort_parked(park_host)
    if old:
        old.retire()
