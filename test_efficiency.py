import json
import os
import unittest
from unittest.mock import patch

import vibe_stock
from vibe_stock import bridge, profile, resume, warm


class Efficiency(unittest.TestCase):
    def test_picker_prediction(self):
        with (patch.dict(os.environ, HERMES_VIBE_PREWARM="1", HERMES_VIBE_PICKER_WARM="1"),
              patch.object(vibe_stock, "catalog", return_value=["flash"]) as catalog,
              patch.object(bridge, "prewarm") as spawn,
              patch.object(warm, "needs_spare", return_value=True) as needed):
            profile.fetch_models()
            spawn.assert_not_called()
            self.assertEqual(profile.picker_catalog(True), ["flash"])
            spawn.assert_called_once()
            needed.return_value = False
            profile.picker_catalog(False)
            needed.return_value = True
            os.environ["HERMES_VIBE_PREWARM"] = "0"
            profile.picker_catalog(False)
            os.environ["HERMES_VIBE_PREWARM"] = "1"
            catalog.return_value = None
            self.assertIsNone(profile.picker_catalog(False))
            spawn.assert_called_once()

    def test_repeat_roundtrip(self):
        value = "[tool output]\n" * 400 + "end"
        history = [{"role": "tool", "tool_call_id": str(i), "content": text}
                   for i, text in enumerate([value, value, value + "!", value, "ok", "ok"])]
        history.append({"role": "user", "content": value})
        messages = history + [{"role": "user", "content": "next"}]
        scope = ("test", "profile", ".", "m", "low", [], None)
        with patch.dict(os.environ, HERMES_VIBE_COMPACT_HISTORY="0"):
            regular = bridge.blocks(messages)[1]["resource"]["text"]
            key = resume.scope(*scope)[0]
        with patch.dict(os.environ, HERMES_VIBE_COMPACT_HISTORY="1"):
            compact = bridge.blocks(messages)[1]["resource"]["text"]
            self.assertNotEqual(key, resume.scope(*scope)[0])
        self.assertEqual(json.loads(regular), history)
        self.assertLess(len(compact), len(regular) * 0.8)
        rows = json.loads(compact)
        for i in (1, 3):
            self.assertEqual(rows[i].pop("same_tool_output_as_index"), 0)
            rows[i]["content"] = rows[0]["content"]
        self.assertEqual(rows, history)

    def test_compact_wire_catalog(self):
        from urllib.request import Request, urlopen
        from vibe_stock.handoff import Handoff

        tools = [{"type": "function", "function": {"name": "probe", "description": "a b",
                  "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}}}]
        with Handoff(tools) as h:
            server = h.servers[0]
            req = Request(server["url"], json.dumps({"jsonrpc": "2.0", "id": 7,
                          "method": "tools/list"}).encode(),
                          {"Authorization": server["headers"][0]["value"]})
            with urlopen(req, timeout=4) as response:
                body = response.read()
        self.assertEqual(json.loads(body)["result"]["tools"], list(h.specs.values()))
        self.assertEqual(body, json.dumps(json.loads(body), separators=(",", ":")).encode())

    def test_no_loss_from_cold_history(self):
        with patch.dict(os.environ, HERMES_VIBE_COMPACT_HISTORY="1"):
            rows = [{"role": "tool", "content": str(i) * 900} for i in range(50)]
            self.assertEqual(json.loads(bridge.blocks(rows)[1]["resource"]["text"]), rows)
