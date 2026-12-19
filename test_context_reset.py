import unittest
from unittest.mock import Mock

from vibe_stock import diagnostics, warm


class ContextReset(unittest.TestCase):
    def tearDown(self):
        warm.drain()

    def test_silent_drop_preserves_live_context(self):
        sid = "context-drop"
        store = Mock(key=sid)
        store.claim.return_value = None
        history = []
        for used in (140813, 275855, 154306):
            with warm.lease(sid, history, sid=sid, store=store) as (item, tail):
                if history:
                    self.assertTrue(tail)
                item.owner = Mock()
                item.owner.proc.poll.return_value = None
                item.metrics.event(
                    {"sessionUpdate": "usage_update", "used": used, "size": 400000}
                )
                item.mark = warm.checkpoint(history, "OK", [])
            history = history + [
                {"role": "assistant", "content": "OK"},
                {"role": "user", "content": "continue"},
            ]
        self.assertIn(sid, warm.idle)
        with warm.lease(sid, history, sid=sid) as (reused, tail):
            self.assertIs(item, reused)
            self.assertEqual(tail, history[-1:])
        store.save.assert_not_called()
        stats = diagnostics.snapshot(sid)
        self.assertEqual(stats["context_drops"], 1)
        self.assertEqual(stats["acp_compactions"], 0)

    def test_usage_boundary_and_jitter(self):
        for key, amount, reuse in [
            ("boundary", 430431, True),
            ("normal", 155000, True),
        ]:
            with warm.lease(key, []) as (item, _):
                item.owner = Mock()
                item.owner.proc.poll.return_value = None
                item.metrics.event(
                    {"sessionUpdate": "usage_update", "used": 154306, "size": 400000}
                )
                item.metrics.usage({"inputTokens": amount})
                item.mark = warm.checkpoint([], "OK", [])
            self.assertEqual(key in warm.idle, reuse)
