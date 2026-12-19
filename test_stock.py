import importlib.util
import unittest


class Stock(unittest.TestCase):
    def test_loaded(self):
        self.assertIsNotNone(importlib.util.find_spec("vibe_stock.bridge"))

    def test_credentials(self):
        from vibe_stock.bridge import environment

        self.assertEqual(
            environment(
                {
                    "PATH": "here",
                    "MISTRAL_API_KEY": "x",
                    "OPENAI_API_KEY": "y",
                    "PYTHONPATH": "x",
                    "OTHER_TOKEN": "z",
                }
            )["PATH"],
            "here",
        )
        self.assertFalse(
            environment(
                {
                    "MISTRAL_API_KEY": "x",
                    "AWS_SECRET_ACCESS_KEY": "a",
                    "PYTHONPATH": "b",
                }
            )
        )

    def test_payload(self):
        from vibe_stock.bridge import blocks

        v = blocks(
            [
                {"role": "system", "content": "context"},
                {"role": "assistant", "content": "prior"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "next"},
                        {
                            "type": "image_url",
                            "image_url": {"url": "data:image/png;base64,YQ=="},
                        },
                    ],
                },
            ]
        )
        self.assertIn("prior", str(v))
        self.assertNotIn("context", str(v))
        self.assertEqual(v[-1]["mimeType"], "image/png")
        with self.assertRaises(ValueError):
            blocks(
                [
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": {"url": "https://example.com"},
                            }
                        ],
                    }
                ]
            )

    def test_permission(self):
        from vibe_stock.bridge import permission

        x = {
            "options": [
                {"kind": "allow_always", "optionId": "a"},
                {"kind": "allow_once", "optionId": "b"},
            ],
            "toolCall": {"title": "test"},
        }
        self.assertEqual(permission(x, lambda *a: False), {"outcome": "cancelled"})
        self.assertEqual(permission(x, lambda *a: True)["optionId"], "b")

    def test_catalog(self):
        from vibe_stock import profile

        self.assertEqual(profile.auth_type, "external_process")
        self.assertIn("mistral-5-0-flash", profile.static_models)
        self.assertEqual(profile.get_model_context_length("mistral-5-0-nano"), 1048576)

    def test_strict_selection(self):
        from vibe_stock.bridge import select

        s = {
            "sessionId": "s",
            "configOptions": [
                {
                    "id": "model",
                    "currentValue": "a",
                    "options": [{"value": "a"}, {"value": "b"}],
                },
                {"id": "mode", "currentValue": "ask"},
            ],
        }
        with self.assertRaises(ValueError):
            select(s, lambda *a, **k: s, "c", None)
        with self.assertRaises(RuntimeError):
            select(s, lambda *a, **k: s, "b", None)

    def test_literal_xml_is_not_an_action(self):
        from vibe_stock.bridge import convert

        sample = '<tool_call>{"id":"a","type":"function","function":{"name":"find","arguments":"{}"}}</tool_call>'
        events = [
            {"sessionUpdate": "agent_message_chunk", "content": {"text": sample}},
            {"sessionUpdate": "done", "result": {}, "handoff": []},
        ]
        r = next(convert(events, "m", {"find"}, False))
        self.assertEqual(r.choices[0].message.content, sample)
        self.assertFalse(r.choices[0].message.tool_calls)

    def test_environment_isolation(self):
        from vibe_stock.bridge import EXE, child_env

        self.assertEqual(child_env()["VIBE_HOME"], str(EXE.parents[1] / "profile"))

    def test_live_chunks(self):
        from vibe_stock.bridge import convert

        def events():
            yield {"sessionUpdate": "agent_message_chunk", "content": {"text": "first"}}
            yield {
                "sessionUpdate": "agent_message_chunk",
                "content": {"text": " second"},
            }
            yield {
                "sessionUpdate": "done",
                "result": {
                    "usage": {"inputTokens": 5, "outputTokens": 2, "totalTokens": 7}
                },
            }

        r = convert(events(), "x", {"find"}, True)
        self.assertEqual(next(r).choices[0].delta.content, "first")
        self.assertEqual(list(r)[-1].usage.total_tokens, 7)

    def test_unoffered_handoff(self):
        from types import SimpleNamespace as NS

        from vibe_stock.bridge import convert

        events = [
            {
                "sessionUpdate": "done",
                "result": {},
                "handoff": [NS(function=NS(name="not_offered"))],
            }
        ]
        with self.assertRaises(ValueError):
            next(convert(events, "m", {"find"}, False))

    def test_model_capability(self):
        from vibe_stock.bridge import check_images

        with self.assertRaises(ValueError):
            check_images("zai-glm-5-3", [{"type": "image"}])

    def test_picker(self):
        from vibe_stock import profile

        self.assertNotIn("zai-glm-5-3-flash-vibe-free", profile.static_models)

    def test_mcp(self):
        import json
        import urllib.error
        import urllib.request

        from vibe_stock.handoff import Handoff

        with Handoff(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "skill_view",
                        "parameters": {"type": "object"},
                    },
                }
            ]
        ) as h:
            spec = h.servers[0]

            def call(name, auth):
                data = json.dumps(
                    {
                        "id": 1,
                        "jsonrpc": "2.0",
                        "method": "tools/call",
                        "params": {"name": name, "arguments": {"name": "spike"}},
                    }
                ).encode()
                req = urllib.request.Request(
                    spec["url"],
                    data,
                    {"Authorization": auth, "Content-Type": "application/json"},
                )
                return json.load(urllib.request.urlopen(req, timeout=2))["result"]

            with self.assertRaises(urllib.error.HTTPError) as denied:
                call("skill_view", "no")
            denied.exception.close()
            token = spec["headers"][0]["value"]
            self.assertTrue(call("terminal", token)["isError"])
            self.assertFalse(call("skill_view", token)["isError"])
            self.assertEqual(h.calls[0].function.name, "skill_view")
            self.assertTrue(call("skill_view", token)["isError"])

    def test_no_tools(self):
        from vibe_stock.handoff import Handoff

        with Handoff([]) as h:
            self.assertFalse(h.servers)

    def test_handoff_precedence(self):
        from vibe_stock.bridge import convert
        from vibe_stock.handoff import Handoff

        h = Handoff(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "skill_view",
                        "parameters": {"type": "object"},
                    },
                }
            ]
        )
        h.reply("tools/call", {"name": "skill_view", "arguments": {"name": "spike"}})
        events = [
            {"sessionUpdate": "agent_message_chunk", "content": {"text": "Queued"}},
            {"sessionUpdate": "done", "result": {}, "handoff": h.calls},
        ]
        r = next(convert(events, "m", {"skill_view"}, False))
        self.assertEqual(r.choices[0].finish_reason, "tool_calls")
        self.assertFalse(r.choices[0].message.content)


if __name__ == "__main__":
    unittest.main()
