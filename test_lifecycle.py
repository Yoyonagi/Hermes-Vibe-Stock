import unittest
from unittest.mock import Mock

from vibe_stock import bridge, warm


class Lifecycle(unittest.TestCase):
    def tearDown(self):
        warm.drain()

    def park(self, key, sid, host):
        with warm.lease(key, [], sid=sid) as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.h = Mock()
            item.park_host = host
            item.parked = (None, None)
            item.mark = warm.checkpoint([], "yes", [])
        return item

    def test_close_releases_host_waiters_only(self):
        host = bridge.Client()
        first = self.park("one", "alpha", host)
        other = self.park("two", "beta", bridge.Client())
        host.close()
        self.assertNotIn("one", warm.idle)
        first.h.abort.assert_called_once()
        other.h.abort.assert_not_called()

    def test_model_switch_releases_old_waiters_not_other_chats(self):
        host = bridge.Client()
        first = self.park("one", "alpha", host)
        other = self.park("two", "beta", host)
        with warm.lease("new", [], sid="alpha"):
            self.assertNotIn("one", warm.idle)
            first.h.abort.assert_called_once()
            other.h.abort.assert_not_called()

    def test_late_client_close_cannot_leave_parked_lease(self):
        host = bridge.Client()
        with warm.lease("one", [], sid="alpha") as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.h = Mock()
            item.park_host = host
            item.parked = (None, None)
            item.mark = warm.checkpoint([], "yes", [])
            host.close()
        self.assertNotIn("one", warm.idle)
        item.h.abort.assert_called_once()
