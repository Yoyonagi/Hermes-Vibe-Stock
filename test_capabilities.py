"""Offline catalog fixtures; no Vibe process or standalone home."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vibe_stock import profile


class CapabilitiesTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("vibe_stock.bridge.EXE", root / "Scripts/vibe-acp.exe"))
        self.cache = root / "profile/model_catalog_cache.json"
        self.cache.parent.mkdir()

    def write(self, *models):
        self.cache.write_text(
            json.dumps(
                {"key": {"stored_at_timestamp": 10, "payload": {"models": models}}}
            ),
            encoding="utf-8",
        )

    def test_new_model(self):
        self.write(
            {
                "id": "future",
                "label": "Future",
                "max_context_length": 123456,
                "parameters": {"reasoning": ["none", "high"]},
                "capabilities": {"vision": False},
            }
        )
        self.assertEqual(profile.get_model_context_length("future"), 123456)
        self.assertEqual(
            profile.supported_reasoning_efforts("future"), ("none", "high")
        )
        self.assertFalse(profile.model_supports_vision("future"))

    def test_partial_and_corrupt(self):
        model = "zai-glm-5-3"
        for data in (b"{", b"null", b"[]", b"\xff", b'{"bad": 4}'):
            self.cache.write_bytes(data)
            self.assertIs(profile.model_supports_vision(model), False)
            self.assertIsNone(profile.model_supports_vision("unknown"))
        self.write(
            None,
            {
                "id": model,
                "label": "GLM",
                "max_context_length": True,
                "parameters": {"reasoning": []},
                "capabilities": {"vision": True},
            },
        )
        self.assertEqual(profile.get_model_context_length(model), 1048576)
        self.assertEqual(profile.supported_reasoning_efforts(model), ())
        self.assertIs(profile.model_supports_vision(model), True)
        self.cache.unlink()
        self.assertIs(profile.model_supports_vision(model), False)

    def test_latest_snapshot_and_acp_picker(self):
        def snapshot(timestamp, context):
            row = {"id": "cached", "label": "Hidden", "max_context_length": context}
            return {"stored_at_timestamp": timestamp, "payload": {"models": [row]}}

        self.cache.write_text(
            json.dumps({"new": snapshot(20, 200), "old": snapshot(10, 100)})
        )
        self.assertEqual(profile.get_model_context_length("cached"), 200)
        with (
            patch("vibe_stock._cache", (0, [])),
            patch("vibe_stock.EXE", self.cache.parent / "vibe"),
            patch("vibe_stock.Client") as client,
        ):
            client.return_value.list_models.return_value = ["acp-only"]
            self.assertEqual(profile.fetch_models(), ["acp-only"])

    def test_native_level_precedes_alias(self):
        self.write(
            {
                "id": "future",
                "label": "Future",
                "parameters": {"reasoning": ["xhigh", "max"]},
            }
        )
        _, extras = profile.build_api_kwargs_extras(
            model="future", reasoning_config={"enabled": True, "effort": "xhigh"}
        )
        self.assertEqual(extras, {"reasoning_effort": "xhigh"})

    def test_acp_thinking_vocabulary(self):
        from vibe_stock.capabilities import select_effort

        self.assertEqual(select_effort("none", ["off", "high"]), "off")
        self.assertEqual(select_effort("none", ["none", "high"]), "none")
        self.assertIsNone(select_effort("none", ["high"]))
        self.assertIsNone(select_effort("medium", []))
