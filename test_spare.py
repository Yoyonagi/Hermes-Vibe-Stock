from unittest import TestCase
from unittest.mock import MagicMock, patch

from vibe_stock import bridge


class Spare(TestCase):
    def test_replace_dead_spare_before_request(self):
        first, second = MagicMock(), MagicMock()
        first.enter_context.return_value = (None, MagicMock())
        second.enter_context.return_value = (None, MagicMock())
        first.enter_context.return_value[1].poll.return_value = 1
        second.enter_context.return_value[1].poll.return_value = None
        self.addCleanup(bridge.drain_spare)
        with patch.object(bridge, "ExitStack", side_effect=[first, second]):
            bridge.prewarm()
            bridge.prewarm()
            bridge.take_spare(first)  # delayed timer must not reclaim replacement
            self.assertIsNotNone(bridge.take_spare())
            first.close.assert_called_once()
            second.close.assert_not_called()

    def test_stalled_timer_cannot_lend_expired_process(self):
        stack = MagicMock()
        stack.enter_context.return_value = (None, MagicMock())
        stack.enter_context.return_value[1].poll.return_value = None
        self.addCleanup(bridge.drain_spare)
        with patch.object(bridge, "ExitStack", return_value=stack), patch.object(
            bridge.time, "monotonic", return_value=100
        ) as now:
            bridge.prewarm()
            now.return_value = 131
            self.assertIsNone(bridge.take_spare())
            stack.close.assert_called_once()

    def test_cleanup_outside_pool_lock(self):
        first, second = MagicMock(), MagicMock()
        first.enter_context.return_value = (None, MagicMock())
        second.enter_context.return_value = (None, MagicMock())
        first.enter_context.return_value[1].poll.return_value = 1
        second.enter_context.return_value[1].poll.return_value = None
        self.addCleanup(bridge.drain_spare)
        first.close.side_effect = lambda: self.assertFalse(bridge._spare_lock.locked())
        with patch.object(bridge, "ExitStack", side_effect=[first, second]):
            bridge.prewarm()
            bridge.prewarm()
            first.close.assert_called_once()

    def test_take_once(self):
        with patch.object(bridge, "transport") as factory:
            stack = MagicMock()
            stack.enter_context.return_value = (None, MagicMock())
            stack.enter_context.return_value[1].poll.return_value = None
            factory.return_value = stack
            with patch.object(bridge, "ExitStack", return_value=stack):
                bridge.prewarm()
                bridge.prewarm()
                self.assertEqual(factory.call_count, 1)
                self.assertIsNotNone(bridge.take_spare())
                self.assertIsNone(bridge.take_spare())
