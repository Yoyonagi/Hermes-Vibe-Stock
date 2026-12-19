import unittest
from unittest.mock import Mock

from vibe_stock.bridge import permission


class Decisions(unittest.TestCase):
    def test_only_one_unambiguous_decision(self):
        once = {"optionId": "1", "kind": "allow_once"}
        alt = {"optionId": "2", "kind": "allow_once"}
        call = {"title": "Synthetic approval"}
        for options in [
            [once, alt],
            [once, {"optionId": "1", "kind": "allow_always"}],
            [None],
            None,
        ]:
            ask = Mock(side_effect=[False, True])
            with self.subTest(options=options):
                self.assertEqual(
                    permission({"toolCall": call, "options": options}, ask),
                    {"outcome": "cancelled"},
                )
                ask.assert_not_called()
        for decision in [
            Mock(return_value="false"),
            Mock(side_effect=TimeoutError),
            Mock(side_effect=RuntimeError),
            Mock(return_value=False),
        ]:
            self.assertEqual(
                permission({"toolCall": call, "options": [once]}, decision),
                {"outcome": "cancelled"},
            )
            decision.assert_called_once()
        ask = Mock(return_value=True)
        self.assertEqual(permission({"options": [once]}, ask), {"outcome": "cancelled"})
        ask.assert_not_called()

    def test_cancel_during_approval_wins(self):
        import threading

        flag = threading.Event()

        def decision(*args):
            flag.set()
            return True

        req = {
            "toolCall": {"title": "Synthetic"},
            "options": [{"optionId": "a", "kind": "allow_once"}],
        }
        self.assertEqual(
            permission(req, decision, cancelled=flag), {"outcome": "cancelled"}
        )
        ask = Mock(return_value=True)
        self.assertEqual(permission(req, ask, cancelled=flag), {"outcome": "cancelled"})
        ask.assert_not_called()
