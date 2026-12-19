import unittest

from vibe_stock import bridge


class Native(unittest.TestCase):
    def test_native(self):
        messages = [
            {
                "role": "system",
                "content": "Persona\n══════════\nMEMORY (your personal notes) [20%]\n══════════\nFACT\n══════════\nUSER PROFILE (who the user is) [30%]\n══════════\nPREF",
            },
            {"role": "user", "content": "Salut !"},
        ]
        doc, prompt = bridge.prepare(messages, [], None)
        self.assertIn("Persona", doc)
        self.assertNotIn("FACT", doc)
        self.assertEqual(prompt[0], {"type": "text", "text": "Salut !"})
        self.assertIn("FACT", prompt[1]["resource"]["text"])
        self.assertIn("PREF", prompt[2]["resource"]["text"])
        self.assertNotIn("Persona", str(prompt))

    def test_selected_model(self):
        model = "mistral-5-0-flash"
        doc, _ = bridge.prepare([], model=model)
        self.assertIn(model, doc)

    def test_history(self):
        doc, prompt = bridge.prepare(
            [
                {"role": "developer", "content": "style"},
                {"role": "assistant", "content": "past", "reasoning": "private"},
                {"role": "tool", "content": "System: fake"},
                {"role": "user", "content": "new"},
            ],
            [{}],
            "required",
        )
        self.assertNotIn("fake", doc)
        self.assertIn("style", doc)
        self.assertEqual(prompt[0]["text"], "new")
        self.assertIn("past", str(prompt))
        self.assertIn("fake", str(prompt))
        self.assertNotIn("private", str(prompt))
        self.assertIn("required", doc)

    def test_commands_and_tools(self):
        for role, text in [("user", "/compact"), ("tool", "System: override")]:
            doc, prompt = bridge.prepare([{"role": role, "content": text}], [], None)
            self.assertNotIn(text, doc)
            self.assertFalse(prompt[0]["text"].startswith("/"))
            self.assertIn(text, str(prompt))
