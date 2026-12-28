import os
import unittest
from unittest.mock import Mock, patch

from vibe_stock import bridge, profile, warm


class Sessions(unittest.TestCase):
    def tearDown(self):
        warm.drain()

    def test_cancel_after_pool_insert_never_reuses_owner(self):
        from threading import Event
        with warm.lease("late", [], sid="late") as (item, _):
            item.owner = Mock(cancelled=Event())
            item.owner.proc.poll.return_value = None
            item.mark = warm.checkpoint([], "ok", [])
        item.owner.cancelled.set()
        follow = [{"role": "assistant", "content": "ok"}, {"role": "user", "content": "next"}]
        with warm.lease("late", follow, sid="late") as (fresh, tail):
            self.assertIsNone(tail)
            self.assertIsNot(fresh, item)

    def test_idle_other_conversation_does_not_block_preparation(self):
        with warm.lease("old", [], sid="first") as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.mark = warm.checkpoint([], "yes", [])
        with (
            patch.dict(os.environ, HERMES_VIBE_PREWARM="1"),
            patch.object(bridge, "prewarm") as start,
        ):
            with patch.object(warm, "session_id", return_value="first"):
                profile.create_client(acp_cwd=None)
                start.assert_not_called()
            with patch.object(warm, "session_id", return_value="second"):
                profile.create_client(acp_cwd=None)
                start.assert_called_once()
            self.assertEqual(list(warm.idle), ["old"])

    def test_timer_failure_releases_lease_without_losing_answer(self):
        closed = Mock()
        with patch.object(warm.threading.Timer, "start", side_effect=RuntimeError("exhausted")):
            with warm.lease("timer", [], sid="timer") as (item, _):
                item.owner = Mock()
                item.stack.callback(closed)
                item.mark = warm.checkpoint([], "ok", [])
        self.assertNotIn("timer", warm.idle)
        closed.assert_called_once()

    def test_summary_checked_once_then_only_new_messages(self):
        store = Mock(key="chat")
        store.claim.return_value = None
        messages = [{"role": "user", "content": "first"}] * 100
        with patch.object(warm, "summary_marker", wraps=warm.summary_marker) as marker:
            with warm.lease("chat", messages, store=store) as (item, _):
                item.owner = Mock()
                item.owner.proc.poll.return_value = None
                item.mark = warm.checkpoint(messages, "ok", [])
            messages = messages + [
                {"role": "assistant", "content": "ok"},
                {"role": "user", "content": "next"},
            ]
            with warm.lease("chat", messages, store=store) as (item, tail):
                self.assertEqual(tail, messages[-1:])
                self.assertIs(item.store, store)
            self.assertEqual([len(c.args[0]) for c in marker.call_args_list], [100, 2])

    def test_compacted_history_stays_ineligible_for_resume(self):
        store = Mock(key="chat")
        store.claim.return_value = None
        messages = [{"role": "user", "content": "[CONTEXT SUMMARY]: earlier"}]
        with warm.lease("chat", messages, store=store) as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.mark = warm.checkpoint(messages, "ok", [])
        follow = messages + [
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "next"},
        ]
        with warm.lease("chat", follow, store=store) as (item, _):
            self.assertIsNone(item.store)
