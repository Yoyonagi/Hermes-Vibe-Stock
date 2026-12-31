import io
import json
import queue
import unittest
import uuid
from unittest.mock import Mock, patch

from approval import gate
from vibe_stock import bridge


class NativeRequests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(bridge, "_stop"))
        self.key = "fixture-" + uuid.uuid4().hex
        self.host = bridge.Client()
        self.addCleanup(self.host.close)
        self.source = queue.Queue()
        self.proc = Mock(stdout=(line for line in iter(self.source.get, None)), stdin=io.StringIO())
        self.push({"id": 1, "result": {}})
        self.enterContext(patch.object(bridge, "check_workspace"))
        self.enterContext(patch.object(bridge.resume, "open_session", return_value={"sessionId": "s"}))
        self.enterContext(patch.object(gate, "get_current_session_key", return_value=self.key))
        self.enterContext(patch.object(gate, "_presence", return_value=(None, False, True, True)))
        self.enterContext(patch.object(gate, "_yolo_active", return_value=False))
        self.enterContext(patch.object(gate.approval_context, "_get_approval_mode", return_value="manual"))
        self.cards = []
        gate.register_gateway_notify(self.key, self.notify)
        self.addCleanup(gate.unregister_gateway_notify, self.key)

    def push(self, packet):
        self.source.put(json.dumps(packet))

    def notify(self, data):
        self.cards.append(data)
        gate.resolve_gateway_approval(self.key, "once", request_id=data["request_id"])

    def exchange(self, method="session/request_permission", **params):
        self.push({"id": 90, "method": method, "params": {"sessionId": "s", **params}})
        self.push({"id": 2, "result": {"stopReason": "end_turn"}})
        with self.host._connect_isolated(5, [], None, None, self.proc) as (_, call, _):
            try:
                call("session/prompt", sessionId="s", prompt=[])
                self.init, _, response = map(json.loads, self.proc.stdin.getvalue().splitlines())
                return response
            finally:
                self.source.put(None)

    def permission(self, option="allow_once"):
        return self.exchange(toolCall={"toolCallId": "a", "title": "Fixture",
            "rawInput": {"path": "test.txt"}, "_meta": {"tool_name": "read_file",
            "effect_kind": "file_read", "approval_reason": "Check fixture", "extra": "private"},
            "rawOutput": "private"}, options=[{"kind": "allow_once", "optionId": option}])

    def test_permission_commit_serializes_with_withdrawal(self):
        from vibe_stock.native_requests import Requests

        requests = Requests(self.host.cancelled)
        stream = self.proc.stdin
        states = []

        def flush():
            if json.loads(stream.getvalue().splitlines()[-1])["id"] == 90:
                states.append((requests.lock.locked(), 90 in requests.pending))

        with patch("vibe_stock.native_requests.Requests", return_value=requests), \
                patch.object(stream, "flush", flush):
            self.assertEqual(self.permission()["result"]["outcome"]["optionId"], "allow_once")
        self.assertEqual(states, [(True, True)])
        self.assertFalse(requests.pending)

    def test_native_reason_and_effect_only(self):
        self.assertEqual(self.permission()["result"]["outcome"]["optionId"], "allow_once")
        for value in ("Check fixture", "read_file", "file_read"):
            self.assertIn(value, self.cards[0]["description"])
        self.assertNotIn("private", str(self.cards))

    def test_no_outside_grant(self):
        response = self.permission("allow_once_outside_workspace")
        self.assertEqual(response["result"]["outcome"], {"outcome": "cancelled"})
        self.assertFalse(self.cards)

    def test_withdraw_in_gate_rejects_late_grant(self):
        import threading
        withdrawn = threading.Event()
        original = gate.withdraw_gateway_approval

        def withdraw(*args):
            if original(*args):
                withdrawn.set()
                return True
            return False

        def notify(data):
            self.push({"method": "$/cancel_request", "params": {"requestId": 90}})
            withdrawn.wait(1)
            self.late = gate.resolve_gateway_approval(self.key, "once", request_id=data["request_id"])

        gate.register_gateway_notify(self.key, notify)
        with patch.object(gate, "withdraw_gateway_approval", withdraw):
            response = self.permission()
        self.assertTrue(withdrawn.is_set())
        self.assertEqual(self.late, 0)
        self.assertEqual(response["error"]["code"], -32800)
        self.assertFalse(gate.list_gateway_approvals(self.key))


    def test_scoped_form(self):
        from tools.mcp.elicitation import bound_form_asker
        asker = Mock(return_value={"outcome": "submitted", "answers": {"q0": "Blue"}})
        self.host.clarify_offered = True
        with bound_form_asker(asker), patch("approval.context._no_user_can_answer", return_value=False):
            response = self.exchange("elicitation/create", mode="form", message="User input required",
                requestedSchema={"type": "object", "required": ["q0"], "properties": {
                    "q0": {"type": "string", "description": "Colour?", "oneOf": [
                        {"const": "blue", "title": "Blue"}, {"const": "red", "title": "Red"}]}}})
        self.assertEqual(self.init["params"]["clientCapabilities"]["elicitation"], {"form": {}})
        self.assertEqual(response["result"], {"action": "accept", "content": {"q0": "blue"}})
        self.assertFalse(self.cards)

    def test_no_form_by_default(self):
        response = self.exchange("elicitation/create", mode="form", message="User input required")
        self.assertNotIn("elicitation", self.init["params"]["clientCapabilities"])
        self.assertEqual(response["result"], {"action": "decline"})


    def test_disguised_session_grant(self):
        response = self.permission("allow_session_exact")
        self.assertEqual(response["result"]["outcome"], {"outcome": "cancelled"})
        self.assertFalse(self.cards)
