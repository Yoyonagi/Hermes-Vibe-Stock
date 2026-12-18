"""Process-local ACP turn totals. No transcripts, raw IDs, exception text or I/O."""

import hashlib
import secrets
import threading
from collections import Counter, OrderedDict
from time import monotonic as clock

LIMIT = 128
_salt = secrets.token_bytes(32)
_sessions = OrderedDict()
_lock = threading.Lock()


def _key(sid):
    if isinstance(sid, str) and sid:
        return hashlib.blake2s(sid.encode("utf-8", "surrogatepass"), key=_salt).digest()
    return None


def snapshot(sid):
    """Detached totals; divide latency_ms by turns, first_chunk_ms by first_chunks."""
    key = _key(sid)
    with _lock:
        return dict(_sessions[key][0]) if key in _sessions else {}


class Turn:
    def __init__(self, sid):
        self.key = _key(sid)
        self.start = clock()
        self.summary = None
        self.counts = Counter(
            turns=1,
            errors=0,
            hermes_compactions=0,
            acp_compactions=0,
            warm_hits=0,
            first_chunks=0,
            first_chunk_ms=0,
            usage_reports=0,
            total_tokens=0,
            thought_tokens=0,
            input_tokens=0,
            output_tokens=0,
            cached_read_tokens=0,
            cached_write_tokens=0,
        )

    def event(self, event):
        kind = event.get("sessionUpdate")
        # Count affected turns, not lifecycle packets. Even interrupted or
        # failed compaction leaves the native history unsafe to reuse.
        if kind in ("compaction_update", "compaction_summary_chunk") or (
            kind in ("tool_call", "tool_call_update")
            and event.get("title")
            in (
                "Compacting conversation history...",
                "Compacted conversation history",
                "Compaction failed",
            )
        ):
            self.counts["acp_compactions"] = 1
        if (
            not self.counts["first_chunks"]
            and kind in ("agent_message_chunk", "agent_thought_chunk")
            and (event.get("content") or {}).get("text")
        ):
            self.counts["first_chunks"] = 1
            self.counts["first_chunk_ms"] = round((clock() - self.start) * 1000)

    def usage(self, counts):
        # Only the final prompt response has per-request usage. usage_update
        # reports current context occupancy, not incremental billed tokens.
        if not isinstance(counts, dict):
            return
        for field, name in (
            ("totalTokens", "total_tokens"),
            ("thoughtTokens", "thought_tokens"),
            ("inputTokens", "input_tokens"),
            ("outputTokens", "output_tokens"),
            ("cachedReadTokens", "cached_read_tokens"),
            ("cachedWriteTokens", "cached_write_tokens"),
        ):
            value = counts.get(field)
            if type(value) is int and 0 <= value < 2**63:
                self.counts[name] = value
                self.counts["usage_reports"] = 1

    def finish(self, failed):
        if self.key is None:
            return
        self.counts["errors"] = int(failed)
        self.counts["latency_ms"] = round((clock() - self.start) * 1000)
        with _lock:
            totals, previous = _sessions.get(self.key, (Counter(), None))
            # De-duplicate cold replays (TTL, model changes, ACP resets).
            if self.summary is not None:
                marker = hashlib.blake2s(self.summary, key=_salt).digest()
                self.counts["hermes_compactions"] = int(marker != previous)
                previous = marker
            _sessions[self.key] = totals, previous
            totals.update(self.counts)
            _sessions.move_to_end(self.key)
            while len(_sessions) > LIMIT:
                _sessions.popitem(last=False)
