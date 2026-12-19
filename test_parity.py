import base64
import json
import unittest

from vibe_stock import bridge


class Parity(unittest.TestCase):
    def test_native_tool_discovery(self):
        doc, _ = bridge.prepare(
            [], [{"type": "function", "function": {"name": "skill_view"}}]
        )
        self.assertIn("tools.mcp_hermes.skill_view", doc)
        self.assertIn("search_tool_functions", doc)
        self.assertNotIn("tools.mcp_hermes.skill_view", bridge.prepare([])[0])

    def test_default_resume_with_opt_out(self):
        import os
        from unittest.mock import patch

        from vibe_stock import resume

        with patch.dict(os.environ):
            os.environ.pop("HERMES_VIBE_STOCK_RESUME", None)
            args = ("bench", "profile", ".", "model", "low", [], None)
            self.assertIsNotNone(resume.scope(*args)[1])
            os.environ["HERMES_VIBE_STOCK_RESUME"] = "0"
            self.assertIsNone(resume.scope(*args)[1])

    def test_resumed_prompt_avoids_reencoding_old_images(self):
        messages = [
            {"role": "system", "content": "style"},
            {
                "role": "user",
                "content": [{"type": "image_url", "image_url": "not-read-on-resume"}],
            },
        ]
        doc, blocks = bridge.prepare(messages, instructions_only=True)
        self.assertIn("style", doc)
        self.assertEqual(blocks, [])

    def test_selected_client_prewarms_once(self):
        import os
        from unittest.mock import patch

        from vibe_stock import profile

        with patch.dict(os.environ), patch.object(bridge, "prewarm") as start:
            os.environ.pop("HERMES_VIBE_PREWARM", None)
            profile.create_client(acp_cwd=None)
            start.assert_called_once()
            os.environ["HERMES_VIBE_PREWARM"] = "0"
            profile.create_client(acp_cwd=None)
            start.assert_called_once()

    def test_memory_boundary(self):
        sep = "═" * 46
        body = "first\n\n# private\nété"
        text = f"Style\n\n{sep}\nUSER PROFILE (who the user is) [1% — {len(body):,}/8,000 chars]\n{sep}\n{body}\n\n# Host\nKeep this"
        doc, blocks = bridge.prepare(
            [{"role": "system", "content": text}, {"role": "user", "content": "hello"}]
        )
        self.assertIn("# Host\nKeep this", doc)
        self.assertEqual(blocks[1]["resource"]["text"], body)
        self.assertNotIn("private", doc)

    def test_duplicate_images(self):
        part = {
            "type": "image_url",
            "image_url": "data:image/png;base64," + base64.b64encode(b"a").decode(),
        }
        _, blocks = bridge.prepare(
            [
                {
                    "role": "user",
                    "content": [
                        part,
                        part,
                        dict(part, image_url="data:image/png;base64,Yg=="),
                    ],
                }
            ]
        )
        self.assertEqual(
            [x["data"] for x in blocks if x["type"] == "image"], ["YQ==", "Yg=="]
        )
        self.assertEqual(blocks[0]["text"].count("[attachment 1]"), 2)
        self.assertIn("[attachment 2]", blocks[0]["text"])

    def test_history(self):
        history = [
            {"role": "assistant", "content": "é", "tool_calls": [{"id": "abc"}]},
            {"role": "tool", "tool_call_id": "abc", "content": "ok"},
        ]
        _, blocks = bridge.prepare(history)
        raw = blocks[1]["resource"]["text"]
        self.assertEqual(json.loads(raw), history)
        self.assertNotIn(": ", raw)
