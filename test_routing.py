"""Offline ACP markers, routed through the actual Hermes stream collector."""

from unittest import TestCase
from unittest.mock import patch

from vibe_stock import bridge, profile, warm


def marker(kind, text):
    return {
        "sessionUpdate": f"agent_{kind}_chunk",
        "content": {"type": "text", "text": text},
    }


class Routing(TestCase):
    def test_collector(self):
        from agent.chat_completion_helpers import _StreamingCall
        from run_agent import AIAgent

        a = AIAgent(
            provider=profile.name,
            model="mistral-5-0-flash",
            base_url=profile.base_url,
            api_key="external_process",
            api_mode="chat_completions",
            acp_command=profile.process_command,
            enabled_toolsets=[],
            quiet_mode=True,
        )
        thought = []
        answer = []
        a.reasoning_callback = thought.append
        a.stream_delta_callback = answer.append
        events = [
            marker("message", "FIRST-"),
            marker("thought", "MARK-A"),
            marker("thought", "MARK-B"),
            marker("message", "ANSWER"),
            {"sessionUpdate": "done", "result": {}},
        ]
        call = _StreamingCall(a, {"model": a.model, "messages": []}, None)
        with patch.object(
            call,
            "_open_chat_stream",
            return_value=bridge.convert(events, a.model, set(), True),
        ):
            response = call._call_chat_completions(call._start_stream_attempt())
        self.assertEqual("".join(thought), "MARK-AMARK-B")
        self.assertEqual("".join(answer), "FIRST-ANSWER")
        msg = response.choices[0].message
        self.assertEqual(msg.content, "FIRST-ANSWER")
        self.assertEqual(msg.reasoning_content, "MARK-AMARK-B")

    def test_native_form_scope(self):
        class Opened(Exception):
            pass

        tool = {"type": "function", "function": {"name": "clarify", "parameters": {"type": "object"}}}
        for tools, choice, expected in [([tool], "auto", True), ([], None, False),
                                        ([tool], "none", False), ([tool], "required", False)]:
            def start(item, *args):
                self.assertIs(getattr(item.owner, "clarify_offered", False), expected)
                raise Opened

            with patch.object(warm.Lease, "start", start), self.assertRaises(Opened):
                bridge.Client().chat.completions.create(
                    model="mistral-5-0-nano", tools=tools, tool_choice=choice,
                    messages=[{"role": "user", "content": "offline"}], stream=False,
                )

    def test_late_thought(self):
        from vibe_stock.handoff import Handoff

        def start(item, client, tools, *args):
            item.h = Handoff(tools)
            item.session = {"sessionId": "offline"}

            def rpc(*args, **kwargs):
                yield marker("thought", "BEFORE")
                item.h.reply("tools/call", {"name": "read_file", "arguments": {}})
                yield marker("thought", "AFTER")
                yield marker("message", "Queued")
                self.assertEqual(item.metrics.counts["first_answers"], 0)
                return {"stopReason": "end_turn"}

            item.rpc = rpc

        with (
            patch.object(warm.Lease, "start", start),
            patch.object(warm, "session_id", return_value=None),
        ):
            tools = [
                {
                    "type": "function",
                    "function": {"name": "read_file", "parameters": {"type": "object"}},
                }
            ]
            for stream in (False, True):
                r = bridge.Client().chat.completions.create(
                    model="mistral-5-0-nano",
                    messages=[{"role": "user", "content": "offline"}],
                    tools=tools,
                    stream=stream,
                )
                if stream:
                    ds = [c.choices[0].delta for c in r if c.choices]
                    self.assertFalse(any(d.content for d in ds))
                    self.assertEqual(
                        "".join(d.reasoning_content or "" for d in ds), "BEFOREAFTER"
                    )
                else:
                    msg = r.choices[0].message
                    self.assertFalse(msg.content)
                    self.assertEqual(msg.reasoning_content, "BEFOREAFTER")

    def test_external_stop(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor

        from agent.chat_completion_helpers import _StreamingCall

        ready = threading.Event()

        def start(item, client, tools, *args):
            from vibe_stock.handoff import Handoff

            item.h = Handoff(tools)
            item.session = {"sessionId": "offline"}

            def rpc(*args, **kwargs):
                ready.set()
                if not item.owner.cancelled.wait(2):
                    raise AssertionError("cancel not forwarded")
                raise InterruptedError("stopped")
                yield

            item.rpc = rpc

        with patch.object(warm.Lease, "start", start), ThreadPoolExecutor(1) as pool:
            stream = bridge.Client().chat.completions.create(
                model="mistral-5-0-flash",
                messages=[{"role": "user", "content": "offline"}],
                stream=True,
            )
            holder = type("Holder", (), {"managed_stream_holder": {"stream": stream}})()
            future = pool.submit(next, stream)
            self.assertTrue(ready.wait(1))
            _StreamingCall._close_managed_stream(holder)
            with self.assertRaises((InterruptedError, StopIteration)):
                future.result(timeout=3)

    def test_interrupt_client(self):
        host, child, other = bridge.Client(), bridge.Client(), bridge.Client()
        with host.bound(child):
            host.cancel()
            self.assertTrue(child.cancelled.is_set())
        self.assertFalse(other.cancelled.is_set())
        with self.assertRaises(RuntimeError), host.bound(other):
            self.fail("late bind")
