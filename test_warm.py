import concurrent.futures
import unittest


class Warm(unittest.TestCase):
    def test_invalid_tail_skips_prefix_work(self):
        from unittest.mock import patch
        from vibe_stock import warm
        prev = [{"role": "user", "content": "large"}]
        mark = warm.checkpoint(prev, "ok", [])
        bad = prev + [{"role": "assistant", "content": "edited"}, prev[0]]
        with patch.object(warm, "digest", wraps=warm.digest) as spy:
            self.assertIsNone(warm.delta(mark, bad))
            self.assertNotIn((prev,), [call.args for call in spy.call_args_list])

    def test_malformed_assistant_is_never_an_empty_answer(self):
        from vibe_stock.warm import checkpoint, delta
        mark = checkpoint([], "", [])
        for value in (False, 0, [], {}):
            with self.subTest(value=value):
                bad = [{"role": "assistant", "content": value}, {"role": "user", "content": "ok"}]
                self.assertIsNone(delta(mark, bad))

    def test_prefix(self):
        from vibe_stock.warm import checkpoint, delta

        prev = [
            {"role": "system", "content": "context"},
            {"role": "user", "content": "question"},
        ]
        c = checkpoint(prev, "answer", [])
        follow = prev + [
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "next"},
        ]
        self.assertEqual(delta(c, follow), follow[-1:])
        self.assertIsNone(delta(c, prev))
        follow[0] = {"role": "system", "content": "other"}
        self.assertIsNone(delta(c, follow))

    def test_edits(self):
        from vibe_stock.warm import checkpoint, delta

        prev = [{"role": "user", "content": "A"}]
        c = checkpoint(prev, "B", [])
        self.assertIsNone(
            delta(
                c,
                prev
                + [
                    {"role": "assistant", "content": "C"},
                    {"role": "user", "content": "D"},
                ],
            )
        )

    def test_batch(self):
        from vibe_stock.handoff import Handoff

        h = Handoff(
            [
                {
                    "type": "function",
                    "function": {"name": n, "parameters": {"type": "object"}},
                }
                for n in ("skill_view", "terminal")
            ]
        )
        h.begin()

        def send(n):
            return h.reply(
                "tools/call", {"name": "skill_view", "arguments": {"name": str(n)}}
            )["isError"]

        with concurrent.futures.ThreadPoolExecutor(4) as t:
            self.assertEqual(list(t.map(send, [0, 1, 1, 2])).count(False), 3)
        self.assertTrue(h.reply("tools/call", {"name": "terminal"})["isError"])
        self.assertRegex(h.calls[0].id, r"^[a-zA-Z0-9]{9}$")
        self.assertEqual(len(h.end()), 3)
        self.assertTrue(send(5))
        h.begin()
        self.assertFalse(send(5))
        h.end()

    def test_approval(self):
        from vibe_stock.bridge import permission

        self.assertEqual(
            permission(
                {"options": [{"kind": "allow_always", "optionId": "all"}]},
                lambda *_: True,
            )["outcome"],
            "cancelled",
        )

    def test_effort(self):
        from vibe_stock import profile

        self.assertEqual(
            profile.supported_reasoning_efforts("mistral-5-0-flash"),
            ("low", "high", "max"),
        )
        self.assertEqual(
            profile.supported_reasoning_efforts("mistral-large-4-0"),
            ("low", "medium", "high"),
        )

    def test_wire_effort(self):
        from vibe_stock import profile

        for requested, effective in [
            ("low", "low"),
            ("xhigh", "max"),
            ("medium", "high"),
        ]:
            args = profile.build_api_kwargs_extras(
                model="mistral-5-0-flash",
                reasoning_config={"enabled": True, "effort": requested},
            )[1]
            self.assertEqual(args.get("reasoning_effort"), effective)

    def test_errors(self):
        from vibe_stock.bridge import explain

        self.assertIn("--setup", explain("Missing API key for mistral provider."))
        self.assertIn("allowance", explain("quota exceeded"))
        self.assertIn("rate limit", explain("429"))

    def test_cancel(self):
        from vibe_stock import warm

        with self.assertRaises(GeneratorExit), warm.lease("aborted", []) as (item, _):
            item.mark = True
            raise GeneratorExit
        self.assertNotIn("aborted", warm.idle)


if __name__ == "__main__":
    unittest.main()
