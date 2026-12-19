"""Exercise the stock Hermes pending gate and the ACP wire loop without a live model."""

import io
import json
import unittest
import uuid
from unittest.mock import Mock, patch

from approval import gate

from vibe_stock import bridge


class GatewayDecisions(unittest.TestCase):
    def test_slow_card_does_not_consume_model_budget(self):
        for choice in ("deny", "once"):
            with self.subTest(choice=choice):
                self.exercise(choice)

    def exercise(self, choice):
        key = "test-" + uuid.uuid4().hex
        clock = Mock()
        clock.monotonic.return_value = 0
        budgets = []
        cards = []

        def notify(data):
            cards.append(data)
            clock.monotonic.return_value = 65
            gate.resolve_gateway_approval(
                key, choice, request_id=data.get("request_id")
            )

        packets = iter(
            [
                {"id": 1, "result": {}},
                {
                    "method": "session/update",
                    "params": {
                        "sessionId": "s",
                        "update": {
                            "sessionUpdate": "tool_call",
                            "toolCallId": "a",
                            "title": "Synthetic read",
                            "rawInput": {"path": "fixture.txt"},
                        },
                    },
                },
                {
                    "id": 90,
                    "method": "session/request_permission",
                    "params": {
                        "sessionId": "s",
                        "toolCall": {"toolCallId": "a"},
                        "options": [{"kind": "allow_once", "optionId": "one"}],
                    },
                },
                {"id": 2, "result": {"stopReason": "end_turn"}},
            ]
        )

        def get(timeout):
            budgets.append(timeout)
            packet = next(packets)
            if packet.get("id") == 90:
                clock.monotonic.return_value = 5
            return packet

        proc = Mock(stdout=io.StringIO(), stdin=io.StringIO())
        host = bridge.Client()
        gate.register_gateway_notify(key, notify)
        try:
            with (
                patch.object(gate, "get_current_session_key", return_value=key),
                patch.object(gate, "_presence", return_value=(None, False, True, True)),
                patch.object(gate, "_yolo_active", return_value=False),
                patch.object(
                    gate.approval_context, "_get_approval_mode", return_value="manual"
                ),
                patch.object(bridge, "time", clock),
                patch.object(bridge, "check_workspace"),
                patch.object(
                    bridge.resume, "open_session", return_value={"sessionId": "s"}
                ),
                patch.object(bridge, "queue") as queues,
            ):
                queues.SimpleQueue.return_value.get.side_effect = get
                with host._connect_isolated(30, [], None, None, proc) as (
                    _,
                    call,
                    _rpc,
                ):
                    call("session/prompt", sessionId="s", prompt=[])
                    response = json.loads(proc.stdin.getvalue().splitlines()[-1])
            self.assertEqual(len(cards), 1)
            self.assertIn("fixture.txt", str(cards[0]))
            self.assertEqual(
                response["result"]["outcome"],
                {"outcome": "selected", "optionId": "one"}
                if choice == "once"
                else {"outcome": "cancelled"},
            )
            self.assertEqual(budgets[-1], 25)
        finally:
            gate.unregister_gateway_notify(key)
            host.close()
