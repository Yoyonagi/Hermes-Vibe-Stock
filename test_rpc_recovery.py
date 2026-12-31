from unittest import TestCase
from unittest.mock import Mock, patch
import io
import queue

from vibe_stock import bridge


class RpcRecovery(TestCase):
    def test_native_error_codes_take_precedence_over_message(self):
        for code, hint in (
            (-32002, "not found"),
            (-31011, "another Vibe process"),
            (-31010, "already running"),
            (-31013, "connection ended"),
            (-31004, "context too long"),
            (-31006, "compaction failed"),
            (-31009, "sign-in check"),
            (-32000, "Mistral sign-in"),
        ):
            with self.subTest(code=code):
                result = bridge.failure(None, {"code": code, "message": "401 private"})
                self.assertIn(hint, result)
                self.assertNotIn("private", result)

    def test_usage_denial_only_shows_safe_window_and_reset(self):
        for data, message in (
            ({"window": "week", "resetAt": "2027-01-03T03:00:00+02:00"}, "401 private"),
            ({}, "Weekly Vibe budget exhausted. Resets at 2027-01-03T01:00:00Z. private"),
        ):
            result = bridge.failure(None, {"code": -31001, "message": message,
                                          "data": {"reason": "usage_limit", **data}})
            self.assertIn("weekly", result)
            self.assertIn("2027-01-03 01:00 UTC", result)
            self.assertNotIn("private", result)
        result = bridge.failure(None, {"code": -31001, "data": {
            "reason": "usage_limit", "window": "private", "resetAt": "2027-02-31T12:00:00Z private"}})
        self.assertIn("allowance", result)
        self.assertNotIn("private", result)
        self.assertNotIn("2027", result)
        with patch.object(bridge, "_backoff", {}):
            self.assertIn("rate limit", bridge.failure("fixture", {"code": -31001}))
            with self.assertRaises(RuntimeError):
                bridge.ready("fixture")

    def test_reset_delay_is_not_a_billing_window(self):
        for delay in ("one day", "a week", "1 month"):
            with self.subTest(delay=delay):
                result = bridge.explain(f"Usage limit reached. Resets in {delay}.")
                self.assertTrue(result.startswith("Vibe allowance exhausted."), result)
        for window, expected in (("day", "daily "), ("monthly", "monthly "), ("one week", "")):
            with self.subTest(window=window):
                result = bridge.failure(None, {"data": {"reason": "usage_limit", "window": window}})
                self.assertTrue(result.startswith(f"Vibe {expected}allowance exhausted."), result)

    def test_sign_in_uses_the_cli_for_native_and_legacy_errors(self):
        for error in ({"code": -32000}, {"message": "Token expired"}):
            with self.subTest(error=error):
                result = bridge.failure(None, error)
                self.assertEqual(result.split('"')[1], str(bridge.CLI))
                self.assertIn('" --setup.', result)

    def test_failed_compaction_is_not_active(self):
        turn = bridge.diagnostics.Turn(None)
        turn.event({"sessionUpdate": "compaction_update", "status": "in_progress"})
        turn.event({"sessionUpdate": "compaction_update", "status": "failed"})
        self.assertTrue(turn.compaction_failed)
        self.assertFalse(turn.compacting)

    def exchange(self, updates, *, late=False, session="s"):
        host = bridge.Client()
        self.addCleanup(host.close)
        proc = Mock(stdout=io.StringIO(), stdin=io.StringIO())
        inbox = Mock()
        packets = [{"method": "session/update", "params": {"sessionId": session, "update": u}}
                   for u in updates]
        inbox.get.side_effect = [{"id": 1, "result": {}}, *packets, queue.Empty,
                                 queue.Empty if late else {"id": 2, "result": "done"}]
        with (
            patch.object(bridge, "check_workspace"), patch.object(bridge, "_stop"),
            patch.object(bridge.queue, "SimpleQueue", return_value=inbox),
            patch.object(bridge.resume, "open_session", return_value={"sessionId": "s"}),
            host._connect_isolated(5, [], None, None, proc) as (_, call, _),
        ):
            try:
                return call("session/prompt", sessionId="s", prompt=[])
            finally:
                self.assertEqual(proc.stdin.getvalue().count('"session/prompt"'), 1)
                self.waits = [x.kwargs["timeout"] for x in inbox.get.call_args_list]

    def test_one_bounded_extension_only_for_active_native_compaction(self):
        start = {"sessionUpdate": "compaction_update", "status": "in_progress"}
        self.assertEqual(self.exchange([start]), "done")
        self.assertTrue(0 < self.waits[-1] <= 125)
        legacy = {"sessionUpdate": "tool_call", "title": "Compacting conversation history...",
                  "status": "in_progress"}
        with self.assertRaisesRegex(TimeoutError, "compaction"):
            self.exchange([legacy, legacy], late=True)
        for updates in ([], [start, dict(start, status="completed")],
                        [start, dict(start, status="failed")],
                        [{"sessionUpdate": "agent_message_chunk", "title": legacy["title"]}]):
            with self.assertRaises(TimeoutError):
                self.exchange(updates)
        with self.assertRaises(TimeoutError):
            self.exchange([start], session="other")

    def test_legacy_errors_without_codes(self):
        for message, hint in (
            ("Session not found: private-401", "not found"),
            ("This session is open in another Vibe process (pid 429)", "locked"),
            ("Compaction failed: context too long", "compaction failed"),
            ("Context too long for private", "context too long"),
        ):
            with self.subTest(message=message):
                result = bridge.explain(message)
                self.assertIn(hint, result)
                self.assertNotIn("private", result)
