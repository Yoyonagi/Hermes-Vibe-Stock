"""Synthetic ACP only: real bridge routing, checkpoints, expiry and lease pool."""
import os
import unittest
from unittest.mock import patch, Mock

from vibe_stock import bridge, diagnostics, warm
from vibe_stock.handoff import Handoff


class LongSession(unittest.TestCase):
    def test_interleaved(self):
        sid = "stress-replay"
        started = []
        retired = []
        delivered = []
        models = ["mistral-5-0-flash", "mistral-5-0-nano"]
        identities = [sid + "-A", sid + "-B"]
        client = bridge.Client()
        self.addCleanup(client.close)
        self.addCleanup(warm.drain)
        self.enterContext(patch.dict(os.environ, HERMES_VIBE_STOCK_RESUME="0",
                                     HERMES_VIBE_COMPACT_HISTORY="1",
                                     HERMES_VIBE_NATIVE_METER="0"))
        self.enterContext(patch.dict(diagnostics._sessions, clear=True))
        self.enterContext(patch.object(bridge.panel, "publish"))
        self.enterContext(patch.object(warm, "session_id", side_effect=lambda: current))

        def start(item, host, tools, timeout, model, effort, select):
            bound = current
            index = len(started)
            started.append(index)
            item.stack.callback(retired.append, index)
            item.owner.proc = Mock()
            item.owner.proc.poll.return_value = None
            item.h = Handoff(tools)
            item.session = {"sessionId": str(index)}

            def rpc(method, sessionId, prompt):
                self.assertEqual((model, bound), (active, current))
                self.assertEqual(method, "session/prompt")
                self.assertEqual(sessionId, str(index))
                self.assertEqual(prompt[0]["text"], question)
                self.assertNotIn(identities[1 - slot], str(prompt))
                delivered.append(turn)
                if turn % 13 == 0:
                    for status in ("in_progress", "completed"):
                        yield {"sessionUpdate": "compaction_update", "status": status}
                yield {"sessionUpdate": "agent_message_chunk",
                       "content": {"text": answer, "type": "text"}}
                return {"stopReason": "end_turn", "usage": {"outputTokens": 1}}

            item.rpc = rpc

        self.enterContext(patch.object(warm.Lease, "start", start))
        chats = [[], []]
        for turn in range(320):
            slot = turn % 2
            current = identities[slot]
            active = models[(turn // 72) % 2]
            history = chats[slot]
            if turn in (110, 111, 240, 241):
                history[:] = [{"role": "user", "content": current + " summary",
                               "_compressed_summary": True}]
            question, answer = f"{current} q{turn}", f"{current} a{turn}"
            history.append({"role": "user", "content": question})
            response = client._create_chat_completion(model=active, messages=history,
                                                      reasoning_effort="low")
            self.assertEqual(response.choices[0].message.content, answer)
            history.append({"role": "assistant", "content": answer})
            self.assertLessEqual(len(warm.idle), warm.LIMIT)
        self.assertEqual(delivered, list(range(320)))
        for identity in identities:
            totals = diagnostics.snapshot(identity)
            self.assertEqual(totals["turns"], 160)
            self.assertGreater(totals["warm_hits"], 125)
            self.assertGreater(totals["acp_compactions"], 10)
        warm.drain()
        self.assertCountEqual(started, retired)
