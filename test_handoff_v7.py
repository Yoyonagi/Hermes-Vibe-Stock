"""Offline checks against Hermes' real OpenAI tool-call adapter."""

import json
from http.client import HTTPConnection
from unittest import TestCase
from unittest.mock import patch

from vibe_stock.handoff import Handoff


def tool(name, **schema):
    return {
        "type": "function",
        "function": {"name": name, "parameters": {"type": "object", **schema}},
    }


def send(queue, name, args):
    return queue.reply("tools/call", {"name": name, "arguments": args})


def post(queue, fields):
    auth = queue.servers[0]["headers"][0]["value"]
    body = '{"jsonrpc":"2.0","method":"tools/call",' + fields + "}"
    conn = HTTPConnection("127.0.0.1", queue.http.server_port, timeout=2)
    try:
        conn.request("POST", "/mcp", body, {"Authorization": auth})
        with conn.getresponse() as response:
            return response.status, response.read()
    finally:
        conn.close()


class HandoffTests(TestCase):
    def test_validate_before_reserving_a_slot(self):
        queue = Handoff(
            [
                tool(
                    "read_file",
                    required=["path"],
                    additionalProperties=False,
                    properties={
                        "path": {"type": "string"},
                        "limit": {"type": "integer"},
                    },
                ),
            ]
        )
        for args in (
            {},
            {"path": None},
            {"path": "a", "limit": True},
            {"path": "a", "extra": 1},
            [],
            None,
            '{"path":"a"}',
        ):
            with self.subTest(args=args):
                self.assertTrue(send(queue, "read_file", args)["isError"])
        self.assertFalse(send(queue, "read_file", {"path": "a"})["isError"])
        self.assertEqual(
            [json.loads(c.function.arguments) for c in queue.end()], [{"path": "a"}]
        )

    def test_bad_payloads_do_not_break_or_poison_queue(self):
        queue = Handoff(
            [tool("read_file"), tool("terminal", **{"$ref": "urn:missing"})]
        )
        for args in (
            {"n": float("nan")},
            {"a": [float("inf")]},
            {1: "bad"},
            {"value": object()},
            {"path": "\ud800"},
        ):
            with self.subTest(args=args):
                self.assertTrue(send(queue, "read_file", args)["isError"])
        self.assertTrue(queue.reply("tools/call", None)["isError"])
        self.assertTrue(send(queue, "terminal", {})["isError"])
        self.assertFalse(send(queue, "read_file", {"path": "é"})["isError"])
        self.assertEqual(len(queue.end()), 1)

    def test_batch_is_handed_off_once(self):
        queue = Handoff([tool("read_file"), tool("web_search"), tool("terminal")])
        first = {"options": {"x": 1, "y": 2}}
        self.assertFalse(send(queue, "read_file", first)["isError"])
        reverse = {"options": {"y": 2, "x": 1}}
        self.assertTrue(send(queue, "read_file", reverse)["isError"])
        self.assertTrue(send(queue, "terminal", {})["isError"])
        for i in range(3):
            self.assertFalse(send(queue, "web_search", {"q": i})["isError"])
        self.assertTrue(send(queue, "web_search", {"q": 3})["isError"])
        calls = queue.end()
        self.assertEqual(len({c.id for c in calls}), 4)
        self.assertEqual(json.loads(calls[0].function.arguments), first)
        self.assertEqual(queue.end(), [])
        self.assertTrue(send(queue, "terminal", {})["isError"])
        queue.begin()
        self.assertFalse(send(queue, "terminal", {})["isError"])
        self.assertTrue(send(queue, "terminal", {})["isError"])
        self.assertTrue(send(queue, "read_file", first)["isError"])
        self.assertEqual([c.function.name for c in queue.end()], ["terminal"])

    def test_wire_rejects_ambiguous_requests_without_queueing(self):
        with Handoff([tool("terminal")]) as queue:
            for fields in (
                '"id":1,"params":{"name":"terminal","arguments":{"x":1,"x":2}}',
                '"id":true,"params":{"name":"terminal"}',
                '"id":null,"params":{"name":"terminal"}',
                '"id":2,"params":{"name":"terminal","arguments":{"x":NaN}}',
            ):
                with self.subTest(fields=fields):
                    self.assertEqual(post(queue, fields)[0], 400)
            self.assertEqual(queue.calls, [])

    def test_adapter_failure_closes_turn_without_retry_or_leak(self):
        queue = Handoff([tool("terminal")])
        with patch(
            "vibe_stock.handoff.build_openai_tool_call",
            side_effect=RuntimeError("private details"),
        ) as build:
            for _ in range(2):
                result = send(queue, "terminal", {})
                self.assertTrue(result["isError"])
                self.assertNotIn("private details", str(result))
            build.assert_called_once()
        self.assertEqual(queue.end(), [])
        queue.begin()
        self.assertFalse(send(queue, "terminal", {})["isError"])

    def test_bad_spec_cannot_disable_other_tools_or_bypass_validation(self):
        valid = tool("read_file")
        valid["function"]["description"] = None
        invalid = tool("terminal")
        invalid["function"]["parameters"] = None
        queue = Handoff([valid, invalid, tool("web_search", required="q")])
        self.assertEqual(list(queue.specs), ["read_file"])
        self.assertTrue(send(queue, "terminal", {})["isError"])
        self.assertFalse(send(queue, "read_file", {})["isError"])

    def test_request_cannot_cross_turn_boundary_while_decoding(self):
        with Handoff([tool("terminal")]) as queue:

            def rollover(pairs):
                queue.end()
                queue.begin()
                return dict(pairs)

            with patch("vibe_stock.handoff._unique_object", rollover):
                status, body = post(queue, '"id":1,"params":{"name":"terminal"}')
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["result"]["isError"])
            self.assertEqual(queue.end(), [])
