import unittest
from unittest.mock import patch

from vibe_stock import warm
from vibe_stock.handoff import Draft202012Validator, Handoff


class TurnSafety(unittest.TestCase):
    @patch.dict("vibe_stock.handoff._checked", clear=True)
    def test_schema_snapshot(self):
        schema = {"type": "object", "required": ["original_field_08"]}
        tools = [
            {"type": "function", "function": {"name": "probe", "parameters": schema}}
        ]
        with patch.object(
            Draft202012Validator,
            "check_schema",
            wraps=Draft202012Validator.check_schema,
        ) as check:
            first = Handoff(tools)
            second = Handoff(tools)
            self.assertEqual(check.call_count, 1)
            schema["required"].clear()
            third = Handoff(tools)
            self.assertEqual(check.call_count, 2)
        for h in (first, second):
            self.assertTrue(h.reply("tools/call", {"name": "probe"})["isError"])
        self.assertFalse(third.reply("tools/call", {"name": "probe"})["isError"])

    def test_rollover_after_tool_result_not_mid_call(self):
        from types import SimpleNamespace as NS
        from unittest.mock import Mock

        self.addCleanup(warm.drain)
        history = [{"role": "user", "content": "read"}]
        call = NS(id="abc123xyz", function=NS(name="read_file", arguments="{}"))
        with warm.lease("boundary", history) as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.turns = 24
            item.mark = warm.checkpoint(history, "", [call])
        history.extend(
            [
                {
                    "role": "assistant",
                    "tool_calls": [{"id": call.id, "function": vars(call.function)}],
                },
                {"role": "tool", "tool_call_id": call.id, "content": "ok"},
            ]
        )
        with warm.lease("boundary", history) as (item, tail):
            self.assertEqual(tail, history[-1:])
            item.mark = warm.checkpoint(history, "done", [])
        self.assertNotIn("boundary", warm.idle)

    def test_malformed_tool_replay_falls_back(self):
        from types import SimpleNamespace as NS

        call = NS(id="abc123xyz", function=NS(name="read_file", arguments="{}"))
        mark = warm.checkpoint([], "", [call])
        for malformed in ([None], [{"id": call.id, "function": 42}]):
            self.assertIsNone(
                warm.delta(
                    mark,
                    [
                        {"role": "assistant", "tool_calls": malformed},
                        {"role": "tool", "tool_call_id": call.id},
                    ],
                )
            )

    def test_scoped_tool_transport(self):
        from vibe_stock import bridge

        tools = [{"type": "function", "function": {"name": "read_file"}}]
        doc, _ = bridge.prepare([], tools)
        self.assertIn("transport", doc)
        self.assertIn("explicitly forbidden", doc)
        self.assertNotIn("run_typescript", bridge.prepare([])[0])

    def test_conflicting_names_never_replace_a_schema(self):
        def tool(required):
            schema = {"type": "object", "required": required}
            return {
                "type": "function",
                "function": {"name": "probe", "parameters": schema},
            }

        h = Handoff([tool(["path"]), tool([]), tool([])])
        self.assertNotIn("probe", h.specs)
        self.assertTrue(h.reply("tools/call", {"name": "probe"})["isError"])
