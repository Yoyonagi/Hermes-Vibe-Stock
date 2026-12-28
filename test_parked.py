import json
import queue
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen

from vibe_stock.handoff import Handoff

TOOLS = [
    {
        "type": "function",
        "function": {"name": "read_file", "parameters": {"type": "object"}},
    }
]


def request(server, name="read_file", args=None):
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": name, "arguments": args or {}},
        }
    ).encode()
    req = Request(server["url"], body, {"Authorization": server["headers"][0]["value"]})
    with urlopen(req, timeout=4) as response:
        return json.load(response)["result"]


class Parked(unittest.TestCase):
    def test_hermes_error_envelope_preserves_body(self):
        wake = queue.Queue()
        for body, failed in [
            ('{"content":"","error":"File not found"}', True),
            ('{"content":"error","error":null}', False),
            ('{"content":"{\\"error\\":true}"}', False),
            ("plain error text", False),
        ]:
            with (
                self.subTest(body=body),
                ThreadPoolExecutor() as pool,
                Handoff(TOOLS) as h,
            ):
                h.begin()
                h.park_notify = wake.put
                future = pool.submit(request, h.servers[0])
                token = wake.get(timeout=2)
                (call,) = h.end()
                h.deliver(
                    token, {"role": "tool", "tool_call_id": call.id, "content": body}
                )
                result = future.result(timeout=2)
                self.assertEqual(result["isError"], failed)
                self.assertEqual(result["content"][0]["text"], body)

    def test_http_waits_for_matching_hermes_result(self):
        wake = queue.Queue()
        with ThreadPoolExecutor() as pool, Handoff(TOOLS) as h:
            h.begin()
            h.park_notify = wake.put
            future = pool.submit(request, h.servers[0])
            token = wake.get(timeout=1)
            self.assertFalse(future.done())
            self.assertTrue(
                h.reply("tools/call", {"name": "read_file", "arguments": {"x": 1}})[
                    "isError"
                ]
            )
            (call,) = h.end()
            with self.assertRaises(ValueError):
                h.deliver(
                    token,
                    {"role": "tool", "tool_call_id": "wrong", "content": "private"},
                )
            h.deliver(
                token, {"role": "tool", "tool_call_id": call.id, "content": "exact"}
            )
            self.assertEqual(
                future.result(),
                {"isError": False, "content": [{"type": "text", "text": "exact"}]},
            )
            with self.assertRaises(ValueError):
                h.deliver(
                    token, {"role": "tool", "tool_call_id": call.id, "content": "again"}
                )

    def test_one_prompt_across_two_completions(self):
        import os
        from contextlib import contextmanager
        from unittest.mock import Mock, patch

        from vibe_stock import bridge, warm

        self.addCleanup(warm.drain)
        starts, checks = [], []

        @contextmanager
        def connection(owner, timeout, servers, **kwargs):
            owner.proc = Mock()
            owner.proc.poll.return_value = None
            owner.inbox = queue.Queue()
            owner.validate_read = Mock()
            checks.append(owner.validate_read)

            def rpc(method, **params):
                starts.append(method)
                with ThreadPoolExecutor() as pool:
                    future = pool.submit(request, servers[0])
                    yield owner.inbox.get(timeout=1)
                    text = future.result(timeout=2)["content"][0]["text"]
                    yield {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"text": text},
                    }
                return {"stopReason": "end_turn", "usage": {"outputTokens": 10}}

            yield {"sessionId": "s"}, None, rpc

        with (
            patch.dict(os.environ, HERMES_VIBE_PARK_READS="1"),
            patch.object(bridge.Client, "connect", connection),
            patch.object(bridge, "select"),
            patch.object(warm, "session_id", return_value="parked-rate"),
            patch.object(bridge.resume, "scope", return_value=(b"scope", None)),
            patch.object(bridge.panel, "publish"),
        ):
            client = bridge.Client()
            history = [{"role": "user", "content": "read"}]

            def turn():
                return (
                    client._create_chat_completion(
                        model="m", messages=history, tools=TOOLS
                    )
                    .choices[0]
                    .message
                )

            (call,) = turn().tool_calls
            history.extend(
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
                    {"role": "tool", "tool_call_id": call.id, "content": "fixture"},
                ]
            )
            with patch.object(bridge, "prepare", wraps=bridge.prepare) as prepare:
                self.assertEqual(turn().content, "fixture")
                self.assertEqual(prepare.call_count, 0)
            self.assertEqual(starts, ["session/prompt"])
            checks[0].assert_called_once()
            stats = bridge.diagnostics.snapshot("parked-rate")
            self.assertEqual(stats["rate_elapsed_ms"], stats["latency_ms"])
            self.assertEqual(stats["parked_batches"], 1)
            self.assertEqual(stats["setup_samples"], 2)
            self.assertEqual(stats["live_reuses"], 1)
            self.assertEqual(stats["cold_starts"], 1)
            self.assertEqual(stats["acp_prompts"], 1)
            self.assertEqual(stats["history_skipped"], 2)
            self.assertGreaterEqual(stats["setup_ms"], 0)
            self.assertEqual(stats["delivered_reads"], 1)

    def test_abort_releases_http_and_blocks_late_result(self):
        wake = queue.Queue()
        with ThreadPoolExecutor() as pool, Handoff(TOOLS) as h:
            h.park_notify = wake.put
            future = pool.submit(request, h.servers[0])
            token = wake.get(timeout=1)
            h.abort()
            self.assertTrue(future.result(timeout=1)["isError"])
            with self.assertRaises(ValueError):
                h.deliver(
                    token,
                    {"role": "tool", "tool_call_id": token.call_id, "content": "late"},
                )

    def test_stop_only_discards_own_parked_lease(self):
        import threading
        from unittest.mock import Mock

        from vibe_stock import bridge, warm

        self.addCleanup(warm.drain)
        host = bridge.Client()
        other = bridge.Client()
        for key, client in [("own", host), ("other", other)]:
            item = warm.Lease()
            item.owner = Mock()
            item.h = Mock()
            item.timer = threading.Timer(100, lambda: None)
            item.parked = (None, None)
            item.park_host = client
            warm.idle[key] = item
        own = warm.idle["own"]
        host.cancel()
        self.assertNotIn("own", warm.idle)
        own.h.abort.assert_called_once()
        own.owner.cancel.assert_called_once()
        self.assertIn("other", warm.idle)

    def test_continuation_claims_lease_during_host_check(self):
        from unittest.mock import Mock

        from vibe_stock import warm

        self.addCleanup(warm.drain)
        host = Mock(is_closed=False)
        history = [{"role": "user", "content": "read"}]

        def claim():
            # Interleave a continuation between the cancellation and closed checks.
            with warm.lock:
                claimed = warm.idle.pop("race")
            claimed.timer.cancel()
            claimed.park_host = None
            return False

        host.cancelled.is_set.side_effect = claim
        with warm.lease("race", history) as (item, _):
            item.owner = Mock()
            item.h = Mock()
            item.parked = (None, None)
            item.park_host = host
            item.mark = warm.checkpoint(history, "ready", [])
        self.assertIsNone(item.park_host)
        item.owner.cancel.assert_not_called()

    def test_expiry_never_publishes_pending_ticket(self):
        from unittest.mock import Mock

        from vibe_stock import warm

        item = warm.Lease()
        item.owner = Mock()
        item.h = Mock()
        item.parked = (None, None)
        store = item.store = Mock()
        warm.idle["expire"] = item
        warm.expire("expire", item, item.turns)
        self.assertNotIn("expire", warm.idle)
        store.save.assert_not_called()
        item.h.abort.assert_called_once()

    def test_delivery_continues_without_duplicate_read(self):
        wake = queue.Queue()
        with ThreadPoolExecutor() as pool, Handoff(TOOLS) as h:
            h.park_notify = wake.put
            future = pool.submit(request, h.servers[0])
            token = wake.get(timeout=1)
            h.end()
            h.deliver(
                token,
                {
                    "role": "tool",
                    "tool_call_id": token.call_id,
                    "content": "denied",
                    "is_error": True,
                },
            )
            self.assertTrue(future.result(timeout=1)["isError"])
            self.assertTrue(h.reply("tools/call", {"name": "read_file"})["isError"])
            self.assertFalse(
                h.reply(
                    "tools/call", {"name": "read_file", "arguments": {"path": "next"}}
                )["isError"]
            )
            self.assertEqual(len(h.end()), 1)

    def test_four_http_reads_one_notification_atomic_routing(self):
        wake = queue.Queue()
        tools = TOOLS + [
            {
                "type": "function",
                "function": {"name": "search_files", "parameters": {"type": "object"}},
            }
        ]
        with ThreadPoolExecutor(max_workers=4) as pool, Handoff(tools) as h:
            h.park_notify = wake.put
            h.batch_window = 0.6
            futures = [
                pool.submit(
                    request,
                    h.servers[0],
                    "search_files" if i % 2 else "read_file",
                    {"index": i},
                )
                for i in range(4)
            ]
            token = wake.get(timeout=2)
            calls = h.end()
            self.assertEqual(len(calls), 4)
            self.assertTrue(wake.empty())
            replies = []
            for call in reversed(calls):
                index = json.loads(call.function.arguments)["index"]
                replies.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": str(index),
                        "is_error": index == 2,
                    }
                )
            for invalid in [
                replies[:-1],
                replies[:-1] + [replies[0]],
                replies[:-1] + [dict(replies[-1], tool_call_id="wrong")],
            ]:
                with self.assertRaises(ValueError):
                    h.deliver(token, invalid)
                self.assertFalse(any(f.done() for f in futures))
            h.deliver(token, replies)
            for i, future in enumerate(futures):
                result = future.result(timeout=2)
                self.assertEqual(result["content"][0]["text"], str(i))
                self.assertEqual(result["isError"], i == 2)

    def test_delivery_race_only_replays_expired_waiter(self):
        for outcome, error in (
            ("expired", None),
            ("invalid", ValueError),
            ("abort", ValueError),
            ("cancel", InterruptedError),
            ("validation", PermissionError),
        ):
            with self.subTest(outcome=outcome):
                self._delivery_race(outcome, error)

    def _delivery_race(self, outcome, error):
        import os
        import threading
        from unittest.mock import Mock, patch

        from vibe_stock import bridge, warm

        self.addCleanup(warm.drain)
        with ThreadPoolExecutor() as pool:
            h = Handoff(TOOLS)
            h.batch_window = 0
            tokens = queue.Queue()
            timeout = threading.Event()

            def notify(token):
                token.ready.wait = lambda seconds: timeout.wait(3)
                tokens.put(token)

            h.park_notify = notify
            waiter = pool.submit(h.reply, "tools/call", {"name": "read_file"})
            token = tokens.get(timeout=2)
            (call,) = h.end()
            history = [{"role": "user", "content": "original question"}]
            scope = outcome.encode()
            key = warm.digest([scope.hex(), "park-read-v1"])
            owner = Mock()
            owner.proc.poll.return_value = None
            owner.cancelled.is_set.return_value = False
            with warm.lease(key, history) as (item, _):
                item.owner, item.h = owner, h
                item.parked = (None, token)
                item.mark = warm.checkpoint(history, "", [call])
            history.extend(
                [
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": call.id,
                                "function": {
                                    "name": "read_file",
                                    "arguments": call.function.arguments,
                                },
                            }
                        ],
                    },
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": "already read",
                    },
                ]
            )

            def validate():
                if outcome == "abort":
                    h.abort()
                timeout.set()
                self.assertTrue(waiter.result(timeout=2)["isError"])
                if outcome == "invalid":
                    history[-1]["tool_call_id"] = "wrong"
                if outcome == "cancel":
                    owner.cancelled.is_set.return_value = True
                if outcome == "validation":
                    raise PermissionError("workspace")

            owner.validate_read.side_effect = validate
            prompts = []

            def rpc(method, **params):
                prompts.append(params["prompt"])
                yield {
                    "sessionUpdate": "agent_message_chunk",
                    "content": {"text": "ok"},
                }
                return {"stopReason": "end_turn"}

            def start(fresh, *args):
                self.assertIsNot(fresh.owner, owner)
                self.assertIsNone(fresh.claim)
                fresh.owner.inbox = queue.Queue()
                fresh.h = Handoff(TOOLS)
                fresh.session = {"sessionId": "cold"}
                fresh.rpc = rpc

            with (
                patch.dict(os.environ, HERMES_VIBE_PARK_READS="1"),
                patch.object(bridge, "ready"),
                patch.object(warm, "session_id", return_value=None),
                patch.object(bridge.resume, "scope", return_value=(scope, None)),
                patch.object(warm.Lease, "start", start),
            ):
                events = bridge.Client().events("m", history, None, 10, TOOLS, None)
                if error:
                    with self.assertRaises(error):
                        list(events)
                    self.assertFalse(prompts)
                else:
                    self.assertEqual(list(events)[-1]["handoff"], [])
                    self.assertEqual(
                        prompts, [bridge.prepare(history, TOOLS, model="m")[1]]
                    )
                    owner.cancel.assert_called_once()
                owner.validate_read.assert_called_once()

    def test_read_expires_while_matching_long_history(self):
        from unittest.mock import Mock, patch

        from vibe_stock import warm
        from vibe_stock.handoff import PendingRead

        self.addCleanup(warm.drain)
        history = [{"role": "user", "content": "read"}]
        h = Handoff(TOOLS)
        h.reply("tools/call", {"name": "read_file", "arguments": {"path": "x"}})
        calls = h.end()
        token = PendingRead(calls[0].id)
        h.pending = token
        with warm.lease("expiry", history) as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.h = h
            item.parked = (None, token)
            item.mark = warm.checkpoint(history, "", calls)
        call = calls[0]
        history.extend(
            [
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": call.id,
                            "function": {
                                "name": "read_file",
                                "arguments": call.function.arguments,
                            },
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": call.id, "content": "already read"},
            ]
        )
        match = warm.delta

        def expire(*args, **kwargs):
            tail = match(*args, **kwargs)
            self.assertTrue(tail)
            h.abort()
            return tail

        with (
            patch.object(warm, "delta", expire),
            warm.lease("expiry", history) as (fresh, tail),
        ):
            self.assertIsNone(tail)
            self.assertIsNot(fresh, item)
            item.owner.cancel.assert_called_once()

    def test_only_parked_lease_matches_reordered_result_set(self):
        from unittest.mock import Mock

        from vibe_stock import warm

        self.addCleanup(warm.drain)
        history = [{"role": "user", "content": "read"}]
        h = Handoff(TOOLS)
        for path in ("a", "b"):
            h.reply("tools/call", {"name": "read_file", "arguments": {"path": path}})
        calls = h.end()
        mark = warm.checkpoint(history, "", calls)
        with warm.lease("parallel", history) as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = None
            item.h = h
            item.parked = (None, None)
            item.mark = mark
        history.append(
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": c.id,
                        "function": {
                            "name": c.function.name,
                            "arguments": c.function.arguments,
                        },
                    }
                    for c in calls
                ],
            }
        )
        history.extend(
            {"role": "tool", "tool_call_id": c.id, "content": "ok"}
            for c in reversed(calls)
        )
        self.assertIsNone(warm.delta(mark, history))
        with warm.lease("parallel", history) as (_, tail):
            self.assertIsNotNone(tail)
            self.assertEqual({m["tool_call_id"] for m in tail}, {c.id for c in calls})

    def test_idle_pressure_prefers_completed_sessions(self):
        from unittest.mock import Mock, patch

        from vibe_stock import warm

        self.addCleanup(warm.drain)
        with patch.object(warm, "LIMIT", 2):
            for k in ("waiting", "old", "new"):
                with warm.lease(k, []) as (item, _):
                    item.owner = Mock()
                    item.owner.proc.poll.return_value = None
                    item.mark = warm.checkpoint([], "ok", [])
                    if k == "waiting":
                        item.h = Mock()
                        item.parked = (None, None)
            self.assertEqual(set(warm.idle), {"waiting", "new"})

    def test_nontext_and_incomplete_batches_do_not_resume(self):
        from vibe_stock import warm

        h = Handoff(TOOLS)
        for path in ("a", "b"):
            h.reply("tools/call", {"name": "read_file", "arguments": {"path": path}})
        calls = h.end()
        mark = warm.checkpoint([], "", calls)
        history = [
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": c.id,
                        "function": {
                            "name": c.function.name,
                            "arguments": c.function.arguments,
                        },
                    }
                    for c in calls
                ],
            }
        ]
        results = [
            {"role": "tool", "tool_call_id": c.id, "content": "ok"} for c in calls
        ]
        for batch in [
            results[:1],
            results[:1] * 2,
            [results[0], dict(results[1], content=[{"type": "text", "text": "ok"}])],
        ]:
            self.assertIsNone(warm.delta(mark, history + batch, parked=True))
