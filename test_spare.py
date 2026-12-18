from unittest import TestCase
from unittest.mock import MagicMock, patch

from vibe_stock import bridge


class Spare(TestCase):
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
