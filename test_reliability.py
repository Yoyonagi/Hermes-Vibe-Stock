from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock

from vibe_stock import bridge, warm


def measure():
    messages = [{"role": "system", "content": "context " * 2000}]
    cold = size = 0
    try:
        for i in range(75):
            messages.append({"role": "user", "content": f"question {i}"})
            with warm.lease("stress", messages) as (item, tail):
                if not tail:
                    cold += 1
                    item.owner = Mock()
                    item.owner.proc.poll.return_value = None
                size += len(bridge.blocks(tail or messages, [{}])[0]["text"].encode())
                item.mark = warm.checkpoint(messages, "ok", [])
            messages.append({"role": "assistant", "content": "ok"})
        return cold, size
    finally:
        warm.drain()


class Reliability(TestCase):
    def tearDown(self):
        warm.drain()

    def test_forced_tool_choice(self):
        client = bridge.Client()
        tools = [{"type": "function", "function": {"name": n}} for n in ("a", "b")]
        named = tools[1]
        client.events = Mock(
            return_value=[
                {"sessionUpdate": "agent_message_chunk", "content": {"text": "answer"}},
                {"sessionUpdate": "done", "result": {}},
            ]
        )
        for choice in (named, "required"):
            for stream in (False, True):
                with (
                    self.subTest(choice=choice, stream=stream),
                    self.assertRaisesRegex((ValueError, RuntimeError), "tool"),
                ):
                    result = client._create_chat_completion(
                        model="m",
                        messages=[],
                        tools=tools,
                        tool_choice=choice,
                        stream=stream,
                    )
                    if stream:
                        next(result)  # No answer chunk before validation.
        call = NS(id="call", function=NS(name="b", arguments="{}"))
        client.events.return_value = [
            {"sessionUpdate": "done", "result": {}, "handoff": [call]}
        ]
        result = client._create_chat_completion(
            model="m", messages=[], tools=tools, tool_choice=named
        )
        self.assertEqual(result.choices[0].message.tool_calls, [call])
        self.assertEqual(client.events.call_args.args[4], [named])
        with self.assertRaises(ValueError):
            client._create_chat_completion(
                model="m", messages=[], tools=tools[:1], tool_choice=named
            )

    def test_repair_reinstalls_pin(self):
        import runpy
        from pathlib import Path
        from unittest.mock import patch

        path = Path(__file__).with_name("install.py")
        with (
            patch("sys.argv", [str(path), "--repair-cli"]),
            patch.object(Path, "is_file", return_value=True),
            patch("subprocess.run") as run,
            patch("subprocess.check_output", return_value='[null,"3.14.10"]'),
            self.assertRaisesRegex(SystemExit, "Expected Vibe"),
        ):
            runpy.run_path(str(path), run_name="__main__")
        command = run.call_args.args[0]
        self.assertIn("mistral-vibe==3.2.10", command)
        self.assertIn("--force-reinstall", command)

    def test_long(self):
        self.assertEqual(measure()[0], 3)

    def test_dead(self):
        history = [{"role": "user", "content": "hi"}]
        with warm.lease("dead", history) as (item, _):
            item.owner = Mock()
            item.owner.proc.poll.return_value = 1
            item.mark = warm.checkpoint(history, "ok", [])
        with warm.lease(
            "dead", history + [{"role": "assistant", "content": "ok"}, *history]
        ) as (_, tail):
            self.assertIsNone(tail)

    def test_cancel(self):
        host = bridge.Client()
        owner = Mock()
        owner.proc.poll.return_value = None
        with host.bound(owner):
            host.close()
        owner.cancel.assert_called_once()

    def test_tool_checkpoint_matches_visible_text(self):
        from contextlib import nullcontext
        from unittest.mock import patch

        call = NS(id="abcdefgh1", function=NS(name="read_file", arguments="{}"))
        tools = [{"type": "function", "function": {"name": "read_file"}}]
        history = [{"role": "user", "content": "read"}]

        def rpc(*args, **kwargs):
            yield {"sessionUpdate": "agent_message_chunk", "content": {"text": "intro"}}
            return {"stopReason": "end_turn"}

        for stream, choice, visible in (
            (False, None, ""),
            (True, None, "intro"),
            (True, "required", ""),
        ):
            item = Mock(session={"sessionId": "s"}, rpc=rpc, metrics=warm.Turn(None))
            item.h.calls = []
            item.h.end.return_value = [call]
            item.start.return_value = None
            with patch.object(warm, "lease", return_value=nullcontext((item, None))):
                result = bridge.Client()._create_chat_completion(
                    model="m",
                    messages=history,
                    tools=tools,
                    tool_choice=choice,
                    stream=stream,
                )
                if stream:
                    text = "".join(
                        c.choices[0].delta.content or "" for c in result if c.choices
                    )
                else:
                    text = result.choices[0].message.content
                self.assertEqual(text, visible)
                self.assertEqual(item.mark, warm.checkpoint(history, text, [call]))

    def test_edit_call(self):
        call = NS(id="abcdefgh1", function=NS(name="read_file", arguments="{}"))
        mark = warm.checkpoint([], "", [call])
        msgs = [
            {
                "role": "assistant",
                "tool_calls": [{"id": call.id, "function": vars(call.function).copy()}],
            },
            {"role": "tool", "tool_call_id": call.id, "content": "result"},
        ]
        self.assertTrue(warm.delta(mark, msgs))
        msgs[0]["content"] = "edited"
        self.assertIsNone(warm.delta(mark, msgs))
        msgs[0]["content"] = ""
        msgs[0]["tool_calls"][0]["function"]["arguments"] = '{"path":"changed"}'
        self.assertIsNone(warm.delta(mark, msgs))
