import unittest
from unittest.mock import patch
from vibe_stock import diagnostics as d, panel


class Latest(unittest.TestCase):
    def test_latest_replaces_not_sums(self):
        sid = "test-latest"
        self.enterContext(patch.dict(d._sessions, clear=True))
        clock = self.enterContext(patch.object(d, "clock", return_value=0))
        for path in ("cold_starts", "live_reuses", "disk_resumes"):
            clock.return_value = 0
            t = d.Turn(sid)
            if path == "disk_resumes":
                t.counts[path] = 1
            t.prepared(5, [] if path == "cold_starts" else [1])
            clock.return_value = 0.125
            t.event({"sessionUpdate": "agent_message_chunk", "content": {"text": "ok"}})
            t.usage({"outputTokens": 10})
            t.prior_prompt_ms = 250
            clock.return_value = 0.25
            t.finish(False)
            row = d.snapshot(sid)
            self.assertEqual(row.get("last_" + path), 1)
            self.assertEqual(row["last_first_answer_ms"], 125)
            self.assertEqual(row["last_rate_elapsed_ms"], 500)
            self.assertEqual(row["last_rate_output_tokens"], 10)
            self.assertEqual(sum(row["last_"+k] for k in ("cold_starts", "live_reuses", "disk_resumes")), 1)
            self.assertTrue(set(k for k in row if k.startswith("last_")) <= set(panel.FIELDS))
        d.Turn(sid).finish(True)
        failed = d.snapshot(sid)
        self.assertEqual(failed["last_errors"], 1)
        self.assertNotIn("last_first_answer_ms", failed)
        self.assertNotIn("last_rate_output_tokens", failed)
        self.assertEqual(failed["first_answers"], 3)
