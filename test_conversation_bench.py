import unittest
import bench_acp as bench


class Conversation(unittest.TestCase):
    def test_no_retry_or_leak_after_miss(self):
        result = bench.conversation(lambda _: ("private", None, 1, {}), "never")
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]["exact"])
        self.assertNotIn("private", str(result))

    def test_reject_unsafe_budget(self):
        import json
        budget = {"usage_percentage": 0, "payg_enabled": False}
        for flag in (True, False):
            snapshot = {"api_budget": dict(budget, usage_percentage=int(not flag)),
                        "vibe_budget": budget}
            with self.assertRaises(RuntimeError):
                bench.allowance(json.dumps({"vibe_payg_enabled": flag}) + "\n"
                                + json.dumps(snapshot))

    def test_optional_subscription_api_payg_must_be_false_if_present(self):
        import json
        budgets = json.dumps({
            "api_budget": {"usage_percentage": 0, "payg_enabled": False},
            "vibe_budget": {"usage_percentage": 12, "payg_enabled": False},
        })

        def allowance(**flags):
            return bench.allowance(json.dumps({"vibe_payg_enabled": False, **flags})
                                   + "\n" + budgets)

        self.assertEqual(allowance(), 12)
        self.assertEqual(allowance(api_payg_enabled=False), 12)
        for flag in (True, None, 0, "false", [], {}):
            with self.subTest(flag=flag), self.assertRaises(RuntimeError):
                allowance(api_payg_enabled=flag)

    def test_read_probe_rejects_subscription_override(self):
        import json
        import contextvars
        import runpy
        import sys
        from pathlib import Path
        from unittest.mock import patch
        from vibe_stock import profile

        row = {"usage_percentage": 0, "payg_enabled": False}
        raw = json.dumps({"vibe_payg_enabled": False, "api_payg_enabled": True}) + "\n"
        raw += json.dumps({"api_budget": row, "vibe_budget": row})
        path = Path(__file__).with_name("bench_read.py")
        with (patch.object(sys, "argv", [str(path), "--live", "queued"]),
              patch("run_agent.AIAgent"), patch("subprocess.check_output", return_value=raw),
              patch("model_tools.get_tool_definitions", return_value=[]),
              patch.object(profile, "create_client") as create,
              self.assertRaisesRegex(RuntimeError, "Unexpected billing state")):
            create.return_value._create_chat_completion.side_effect = AssertionError("prompt")
            contextvars.copy_context().run(runpy.run_path, str(path))

    def test_followups_are_bounded_and_do_not_export_fixture(self):
        calls = []

        def turn(messages):
            calls.append(len(messages))
            return "cobalt", 0.3, 0.7, {"inputTokens": 123}

        report = bench.conversation(turn, "cobalt")
        self.assertEqual(calls, [102, 104, 106])
        self.assertNotIn("cobalt", str(report))
        self.assertEqual(report[1]["input_tokens"], 123)
        self.assertEqual(report[2]["answer_s"], 0.3)
