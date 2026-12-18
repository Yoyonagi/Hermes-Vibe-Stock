from unittest import TestCase
from unittest.mock import patch

from vibe_stock import bridge


class Recovery(TestCase):
    def test_no_secret_echo(self):
        self.assertNotIn(
            "private-marker", bridge.explain("provider error private-marker")
        )
        self.assertIn("--setup", bridge.explain("token expired"))
        self.assertIn("allowance", bridge.explain("429 quota exceeded"))

    def test_throttle(self):
        with (
            patch.object(bridge, "_backoff", {}),
            patch.object(bridge.time, "monotonic", return_value=10) as clock,
        ):
            msg = bridge.failure(
                "nano", {"message": "HTTP 429", "data": {"retry_after": 42}}
            )
            self.assertIn("42s", msg)
            bridge.ready("flash")
            with self.assertRaisesRegex(RuntimeError, "42s"):
                bridge.ready("nano")
            clock.return_value = 53
            bridge.ready("nano")

    def test_outage_no_replay(self):
        with patch.object(bridge, "_backoff", {}):
            self.assertIn(
                "unavailable",
                bridge.failure("flash", {"code": 503, "message": "gateway"}),
            )
            with self.assertRaises(RuntimeError):
                bridge.ready("flash")
            bridge.failure("other", {"message": "unauthorized"})
            bridge.ready("other")
