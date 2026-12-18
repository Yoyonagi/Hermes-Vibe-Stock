import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from vibe_stock import warm


class Context(unittest.TestCase):
    def tearDown(self):
        warm.drain()

    def test_summary_boundary(self):
        prev = [{"role": "user", "content": "question"}]
        mark = warm.checkpoint(prev, "ok", [])
        answer = {"role": "assistant", "content": "ok"}
        for summary in [
            {"role": "user", "_compressed_summary": True, "content": "summary"},
            {
                "role": "user",
                "content": "[CONTEXT COMPACTION — REFERENCE ONLY] earlier",
            },
            {"role": "user", "content": "[CONTEXT SUMMARY]: earlier"},
        ]:
            self.assertIsNone(warm.delta(mark, prev + [answer, summary]))
            fresh = warm.checkpoint([summary], "ok", [])
            self.assertEqual(warm.delta(fresh, [summary, answer, *prev]), prev)

    def test_metrics(self):
        from vibe_stock import diagnostics

        sid = "private-session"
        with patch.object(diagnostics, "clock", side_effect=[1, 1.25, 2, 3, 5]):
            with warm.lease(None, [], sid=sid) as (item, _):
                item.metrics.event(
                    {
                        "sessionUpdate": "agent_thought_chunk",
                        "content": {"text": "private"},
                    }
                )
                item.metrics.usage(
                    {
                        "inputTokens": 20,
                        "outputTokens": 3,
                        "cachedReadTokens": 9,
                        "totalTokens": 23,
                        "thoughtTokens": 2,
                        "raw": "private",
                    }
                )
            with self.assertRaises(TimeoutError), warm.lease(None, [], sid=sid):
                raise TimeoutError("private")
        stats = diagnostics.snapshot(sid)
        self.assertEqual(stats["turns"], 2)
        self.assertEqual(stats["errors"], 1)
        self.assertEqual(stats["latency_ms"], 3000)
        self.assertEqual(stats["first_chunk_ms"], 250)
        self.assertEqual(stats["input_tokens"], 20)
        self.assertEqual(stats["output_tokens"], 3)
        self.assertEqual(stats["cached_read_tokens"], 9)
        self.assertEqual(stats["total_tokens"], 23)
        self.assertEqual(stats["thought_tokens"], 2)
        self.assertNotIn("private", repr(diagnostics._sessions))
        stats.clear()
        self.assertTrue(diagnostics.snapshot(sid))
        with patch.object(diagnostics, "LIMIT", 2):
            for other in ("one", "two", None):
                with warm.lease(None, [], sid=other) as (item, _):
                    item.metrics.usage(
                        {"cachedReadTokens": None, "outputTokens": "private"}
                    )
            self.assertFalse(diagnostics.snapshot(sid))
            self.assertFalse(diagnostics.snapshot(None))
            self.assertEqual(diagnostics.snapshot("one")["output_tokens"], 0)

    def test_compactions(self):
        from vibe_stock import diagnostics

        sid = "compaction"
        history = [{"role": "user", "content": "original"}]
        summary = [{"role": "user", "_compressed_summary": True, "content": "new"}]
        owner = NS(proc=NS(poll=lambda: None), cancelled=NS(is_set=lambda: False))
        for messages in (history, summary):
            with warm.lease(sid, messages, sid=sid) as (item, tail):
                self.assertIsNone(tail)
                item.owner = owner
                item.mark = warm.checkpoint(messages, "ok", [])
                item.metrics.event(
                    {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"text": "Compacted conversation history"},
                    }
                )
        follow = summary + [{"role": "assistant", "content": "ok"}, *history]
        with warm.lease(sid, follow, sid=sid) as (item, tail):
            self.assertEqual(tail, history)
            item.metrics.event(
                {
                    "sessionUpdate": "tool_call",
                    "title": "Compacting conversation history...",
                }
            )
            item.metrics.event(
                {
                    "sessionUpdate": "tool_call_update",
                    "title": "Compacted conversation history",
                }
            )
            item.mark = warm.checkpoint(follow, "ok", [])
        self.assertNotIn(sid, warm.idle)
        stats = diagnostics.snapshot(sid)
        self.assertEqual(stats["warm_hits"], 1)
        self.assertEqual(stats["hermes_compactions"], 1)
        self.assertEqual(stats["acp_compactions"], 1)

    def test_native_updates_without_session_binding(self):
        for kind in ("compaction_update", "compaction_summary_chunk"):
            with warm.lease("acp", []) as (item, _):
                item.metrics.event({"sessionUpdate": kind, "status": "completed"})
                item.mark = warm.checkpoint([], "answer", [])
            self.assertNotIn("acp", warm.idle)

    def test_summary_replay_not_counted_twice(self):
        from vibe_stock import diagnostics

        sid = "replay"
        for content in ("one", "one", "two"):
            with warm.lease(
                None, [{"_compressed_summary": True, "content": content}], sid=sid
            ):
                pass
        self.assertEqual(diagnostics.snapshot(sid)["hermes_compactions"], 2)
