import unittest


class Probe(unittest.TestCase):
    def test_only_safe_week_fields(self):
        import usage

        week = dict(name="week", usage_percentage=97.5, resets_at=None)
        monthly = dict(included=True, usage_percentage=23, reset_at="2027-01-01T00:00:00Z")
        raw = dict(monthly, windows=[None, dict(week, private="SECRET"),
                                     dict(week, name="month"), dict(week, usage_percentage=True)],
                   email="SECRET")
        self.assertEqual(usage.sanitize({"vibe_budget": raw, "private": 42}),
                         {"vibe_budget": dict(monthly, windows=[week])})
