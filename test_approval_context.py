import json
import unittest
from unittest.mock import Mock

from vibe_stock import bridge


class ApprovalDetails(unittest.TestCase):
    def setUp(self):
        self.ask = Mock(return_value=False)
        self.req = {
            "toolCall": {"toolCallId": "a"},
            "options": [{"kind": "allow_once", "optionId": "yes"}],
        }
        self.start = {
            "sessionUpdate": "tool_call",
            "toolCallId": "a",
            "title": "Request file",
            "kind": "read",
            "rawInput": {"path": "first"},
            "rawOutput": "private",
            "content": ["private"],
        }

    def test_exact_id_latest_input_only(self):
        context = bridge.ApprovalContext()
        context.observe(self.start)
        context.observe(dict(self.start, toolCallId="b", title="Unrelated"))
        context.observe(
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "a",
                "rawInput": {"path": "second"},
            }
        )
        context.decide(self.req, self.ask, None)
        self.ask.assert_called_once()
        info = json.loads(self.ask.call_args.args[1])
        self.assertEqual(
            info,
            {
                "title": "Request file",
                "kind": "read",
                "toolCallId": "a",
                "rawInput": {"path": "second"},
            },
        )
        context.decide(self.req, self.ask, None)
        self.ask.assert_called_once()

    def test_no_blind_permissions(self):
        for events in [
            [],
            [self.start, self.start],
            [
                self.start,
                dict(self.start, sessionUpdate="tool_call_update", status="completed"),
            ],
            [dict(self.start, toolCallId="other")],
        ]:
            context = bridge.ApprovalContext()
            for e in events:
                context.observe(e)
            self.assertEqual(
                context.decide(self.req, self.ask, None), {"outcome": "cancelled"}
            )
        self.ask.assert_not_called()

    def test_invalid_descriptions_never_prompt(self):
        self.ask.return_value = True
        for fields in (
            {"title": " \t"},
            {"title": True},
            {"title": ["Read"], "rawInput": {"path": "a"}},
            {"rawInput": " \n"},
            {"rawInput": True},
        ):
            with self.subTest(fields=fields):
                context = bridge.ApprovalContext()
                req = dict(self.req, toolCall={"toolCallId": "a", **fields})
                self.assertEqual(
                    context.decide(req, self.ask, None), {"outcome": "cancelled"}
                )
        self.ask.assert_not_called()

    def test_standalone_subagent_call(self):
        context = bridge.ApprovalContext()
        req = dict(
            self.req,
            toolCall={
                "toolCallId": "a",
                "title": "Read fixture",
                "rawInput": {"path": "a"},
            },
        )
        self.ask.return_value = True
        self.assertEqual(
            context.decide(req, self.ask, None),
            {"outcome": "selected", "optionId": "yes"},
        )
        context.decide(req, self.ask, None)
        self.ask.assert_called_once()
