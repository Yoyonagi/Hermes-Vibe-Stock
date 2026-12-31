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


class _Snapshot(dict):
    # Keep the Desktop lookup token out of logged counters and JSON exports.
    __slots__ = ("panel_key",)


def snapshot(sid):
    """Detached totals; divide latency_ms by turns, first_chunk_ms by first_chunks."""
    key = _key(sid)
    with _lock:
        if key not in _sessions:
            return {}
        result = _Snapshot(_sessions[key][0])
    result.panel_key = hashlib.sha256(
        b"vibe-panel:" + sid.encode("utf-8", "surrogatepass")
    ).hexdigest()
    return result


def compaction_phase(event):
    """Normalize ACP compaction updates and the older native tool events."""
    kind = event.get("sessionUpdate")
    title = event.get("title") if kind in ("tool_call", "tool_call_update") else None
    if kind not in ("compaction_update", "compaction_summary_chunk") and title not in (
        "Compacting conversation history...",
        "Compacted conversation history",
        "Compaction failed",
    ):
        return None
    status = event.get("status")
    if title == "Compaction failed" or status in ("failed", "cancelled", "aborted"):
        return "failed"
    if status == "completed" and (
        kind == "compaction_update" or title == "Compacted conversation history"
    ):
        return "completed"
    return "active"


class Turn:
    def __init__(self, sid):
        self.key = _key(sid)
        self.start = clock()
        self.summary = None
        self.context = None
        self.compacting = self.compaction_failed = False
        self._compaction_ids = set()
        self.prior_prompt_ms = 0
        self.counts = Counter(
            turns=1,
            errors=0,
            hermes_compactions=0,
            acp_compactions=0,
            warm_hits=0,
            live_reuses=0,
            disk_resumes=0,
            cold_starts=0,
            resume_fallbacks=0,
            acp_prompts=0,
            setup_samples=0,
            setup_ms=0,
            history_skipped=0,
            expired_reads=0,
            first_events=0,
            first_event_ms=0,
            first_answers=0,
            first_answer_ms=0,
            first_chunks=0,
            first_chunk_ms=0,
            usage_reports=0,
            rate_output_tokens=0,
            rate_elapsed_ms=0,
            total_reports=0,
            thought_reports=0,
            input_reports=0,
            output_reports=0,
            cached_read_reports=0,
            cached_write_reports=0,
            total_tokens=0,
            thought_tokens=0,
            input_tokens=0,
            output_tokens=0,
            cached_read_tokens=0,
            cached_write_tokens=0,
        )

    def event(self, event, *, visible=True):
        """Measure ACP arrival, not UI render. Mark suppressed messages invisible."""
        kind = event.get("sessionUpdate")
        if kind == "usage_update":
            used, size = event.get("used"), event.get("size")
            if (
                type(used) is int
                and 0 <= used < 2**53
                and type(size) is int
                and 0 < size < 2**53
            ):
                self.context = (used, size)
        phase = compaction_phase(event)
        if phase:
            if phase == "failed":
                self.compaction_failed = True
                self.compacting = False
            elif phase == "completed":
                keys = ("compactionId", "toolCallId", "eventId", "id")
                ident = next((event[k] for k in keys if event.get(k) is not None), None)
                if isinstance(ident, (str, int)) and not isinstance(ident, bool):
                    if ident not in self._compaction_ids:
                        self._compaction_ids.add(ident)
                        self.counts["acp_compactions"] += 1
                elif self.compacting or not self.counts["acp_compactions"]:
                    self.counts["acp_compactions"] += 1
                self.compacting = False
            else:
                self.compacting = True
        content = event.get("content")
        text = content.get("text") if isinstance(content, dict) else None
        chunk = (
            isinstance(text, str)
            and text
            and kind in ("agent_message_chunk", "agent_thought_chunk")
        )
        elapsed = None
        for name, qualifies in (
            ("event", isinstance(kind, str) and kind),
            ("chunk", chunk),  # legacy: includes thoughts
            (
                "answer",
                chunk and visible and kind == "agent_message_chunk" and text.strip(),
            ),
        ):
            if qualifies and not self.counts[f"first_{name}s"]:
                if elapsed is None:
                    elapsed = round((clock() - self.start) * 1000)
                self.counts[f"first_{name}s"] = 1
                self.counts[f"first_{name}_ms"] = elapsed

    def prepared(self, total, tail):
        """One observation per ready turn. Count messages, not billable tokens."""
        self.counts["setup_samples"] = 1
        self.counts["setup_ms"] = max(0, round((clock() - self.start) * 1000))
        if tail:
            self.counts["history_skipped"] = total - len(tail)
            self.counts["live_reuses"] = int(not self.counts["disk_resumes"])
        else:
            self.counts["cold_starts"] = 1

    def discard_answer(self):
        self.counts["first_answers"] = 0
        self.counts["first_answer_ms"] = 0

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
                self.counts[name.removesuffix("_tokens") + "_reports"] = 1
                self.counts["usage_reports"] = 1

    def finish(self, failed):
        if self.key is None:
            return
        self.counts["errors"] = int(failed)
        self.counts["latency_ms"] = round((clock() - self.start) * 1000)
        # Whole-turn throughput, only where both measurements exist.
        # Stock reports usage only at the end of the ACP prompt. Include the
        # earlier provider segment, not time waiting for the host to approve.
        elapsed = self.counts["latency_ms"] + self.prior_prompt_ms
        if self.counts["output_reports"] and elapsed > 0:
            self.counts["rate_output_tokens"] = self.counts["output_tokens"]
            self.counts["rate_elapsed_ms"] = elapsed
        with _lock:
            totals, previous = _sessions.get(self.key, (Counter(), None))
            # De-duplicate cold replays (TTL, model changes, ACP resets).
            if self.summary is not None:
                marker = hashlib.blake2s(self.summary, key=_salt).digest()
                self.counts["hermes_compactions"] = int(marker != previous)
                previous = marker
            _sessions[self.key] = totals, previous
            totals.update(self.counts)
            # Replace gauges, never accumulate them. Missing reports must not
            # carry the preceding answer or throughput into a tool-only turn.
            for field in ("cold_starts", "live_reuses", "disk_resumes", "errors", "latency_ms"):
                totals["last_" + field] = self.counts[field]
            for field, measured in (
                ("first_answer_ms", self.counts["first_answers"]),
                ("rate_elapsed_ms", self.counts["rate_elapsed_ms"]),
                ("rate_output_tokens", self.counts["rate_elapsed_ms"]),
            ):
                if measured and not failed:
                    totals["last_" + field] = self.counts[field]
                else:
                    totals.pop("last_" + field, None)
            if self.counts["input_reports"]:
                totals["last_input_tokens"] = self.counts["input_tokens"]
            else:
                totals.pop("last_input_tokens", None)
            totals["last_compacted"] = int(
                not failed
                and self.counts["acp_compactions"]
                and not self.compaction_failed
            )
            if totals["last_compacted"] and not self.compacting:
                totals["completed_compactions"] += self.counts["acp_compactions"]
            if self.context is not None:
                totals["context_used"], totals["context_size"] = self.context
            else:
                totals.pop("context_used", None)
                totals.pop("context_size", None)
            _sessions.move_to_end(self.key)
            while len(_sessions) > LIMIT:
                _sessions.popitem(last=False)
