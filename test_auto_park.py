import os
import queue
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from unittest.mock import Mock, patch

from test_parked import TOOLS, request
from vibe_stock import bridge, warm


class AutoPark(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ, HERMES_VIBE_PARK_READS="auto", HERMES_VIBE_STOCK_RESUME="0"
            )
        )
        self.enterContext(patch.object(bridge, "select"))
        self.enterContext(patch.object(bridge.panel, "publish"))
        self.sid = self.enterContext(
            patch.object(warm, "session_id", return_value="auto-test")
        )
        self.client = bridge.Client()
        self.history = [{"role": "user", "content": "fixture"}]
        self.starts = []
        self.requests = []
        self.results = []
        pool = self.enterContext(ThreadPoolExecutor(max_workers=2))
        self.addCleanup(warm.drain)

        @contextmanager
        def connection(owner, timeout, servers, **kwargs):
            owner.proc = Mock()
            owner.proc.poll.return_value = None
            owner.inbox = queue.Queue()
            owner.validate_read = Mock()

            def rpc(method, **params):
                self.starts.append(method)
                if self.requests:
                    name, args = self.requests.pop(0)
                    future = pool.submit(request, servers[0], name, args)
                    future.add_done_callback(lambda _: owner.inbox.put(None))
                    event = owner.inbox.get(timeout=2)
                    if event is not None:
                        yield event
                        self.assertIsNone(owner.inbox.get(timeout=2))
                    self.results.append(future.result()["content"][0]["text"])
                    if event is None:
                        return {"stopReason": "end_turn"}
                yield {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"text": "done"},
                }
                return {"stopReason": "end_turn"}

            yield {"sessionId": "s"}, None, rpc

        self.enterContext(patch.object(bridge.Client, "connect", connection))

    def turn(self, **kwargs):
        return (
            self.client._create_chat_completion(
                model="m", messages=self.history, tools=TOOLS, **kwargs
            )
            .choices[0]
            .message
        )

    def read(self, body="ok", **kwargs):
        self.requests.append(("read_file", {"index": len(self.history)}))
        (call,) = self.turn(**kwargs).tool_calls
        self.history.extend(
            [
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": call.id,
                            "function": {
                                "name": call.function.name,
                                "arguments": call.function.arguments,
                            },
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": call.id, "content": body},
            ]
        )

    def test_disabled_then_forced_have_independent_scopes(self):
        self.read()
        original = set(warm.idle)
        with patch.dict(os.environ, HERMES_VIBE_PARK_READS="0"):
            self.read()
            self.assertEqual(len(self.results), 2)
            self.assertEqual(len(set(warm.idle) - original), 1)
        with patch.dict(os.environ, HERMES_VIBE_PARK_READS="1"):
            self.read("forced")
            self.assertEqual(len(warm.idle), 3)
            self.assertEqual(self.turn().content, "done")
            self.assertEqual(self.results[-1], "forced")
            self.assertEqual(len(self.starts), 3)

    def test_quick_repeated_read_saves_one_prompt(self):
        self.read()
        self.assertIn("queued", self.results[0])
        self.read("second")
        self.assertEqual(self.turn().content, "done")
        self.assertEqual(self.starts, ["session/prompt"] * 2)
        self.assertEqual(self.results[1:], ["second"])

    def test_expired_waiter_replays_history_not_request(self):
        self.read()
        self.read("already executed")
        (item,) = warm.idle.values()
        self.assertIsNotNone(item.parked)
        item.h.abort()
        with patch.object(bridge, "prepare", wraps=bridge.prepare) as prepare:
            self.assertEqual(self.turn().content, "done")
            self.assertEqual(
                prepare.call_args.args[0][-1]["content"], "already executed"
            )
        self.assertEqual(len(self.starts), 3)
        self.assertEqual(len(self.history), 5)

    def test_other_session_cannot_borrow_evidence(self):
        self.read()
        self.sid.return_value = "another-chat"
        self.read()
        self.assertEqual(len(self.results), 2)
        self.assertTrue(all("queued" in text for text in self.results))

    def test_failed_or_uncertain_reads_stay_queued(self):
        for body in ('{"error":"denied"}', "{malformed", " " * 5, "x" * 65537):
            self.read(body)
        self.read()
        self.assertEqual(len(self.results), 5)
        self.assertTrue(all("queued" in text for text in self.results))

    def test_slow_read_or_batch_does_not_predict_fast_singleton(self):
        item = warm.Lease()
        call = Mock()
        call.function.name = "read_file"
        tail = [{"role": "tool", "content": "ok"}]
        with patch.object(warm.time, "monotonic", side_effect=[1, 5]):
            item.observe_queue([call])
            self.assertIsNone(item.auto_read(tail))
        item.observe_queue([call, call])
        self.assertIsNone(item.auto_read(tail))
        for name in ("web_search", "write_file", "web_extract"):
            call.function.name = name
            item.observe_queue([call])
            self.assertIsNone(item.auto_read(tail))

    def test_first_mismatch_locks_batch_to_queue(self):
        h = warm.Handoff(
            TOOLS
            + [
                {
                    "type": "function",
                    "function": {
                        "name": "web_search",
                        "parameters": {"type": "object"},
                    },
                }
            ]
        )
        h.begin(notify=Mock(), park_name="read_file")
        for name in ("web_search", "read_file"):
            result = h.reply("tools/call", {"name": name})
            self.assertIn("queued", result["content"][0]["text"])
            self.assertIsNone(h.park_notify)
        self.assertEqual(len(h.end()), 2)
