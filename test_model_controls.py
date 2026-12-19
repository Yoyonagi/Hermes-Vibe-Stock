import unittest
from unittest.mock import patch

from vibe_stock import bridge, profile


class ModelControls(unittest.TestCase):
    def test_explicit_disabled_uses_real_off_if_offered(self):
        with patch.object(
            type(profile),
            "supported_reasoning_efforts",
            return_value=("none", "low", "high"),
        ):
            for config in ({"enabled": False, "effort": "high"}, {"effort": "off"}):
                _, extra = profile.build_api_kwargs_extras(
                    model="test", reasoning_config=config
                )
                self.assertEqual(extra, {"reasoning_effort": "none"})
            self.assertEqual(
                profile.build_api_kwargs_extras(model="test", reasoning_config=None),
                ({}, {}),
            )
        with patch.object(
            type(profile), "supported_reasoning_efforts", return_value=("low", "high")
        ):
            self.assertEqual(
                profile.build_api_kwargs_extras(
                    model="test", reasoning_config={"enabled": False}
                ),
                ({}, {}),
            )

    def test_stale_catalog_never_silently_keeps_high(self):
        s = {
            "sessionId": "s",
            "configOptions": [
                {"id": k, "currentValue": v, "options": [{"value": v}]}
                for k, v in [("mode", "ask"), ("model", "test"), ("thinking", "high")]
            ],
        }
        with self.assertRaisesRegex(ValueError, "reasoning"):
            bridge.select(s, None, "test", "none")

    def test_interleaved_cross_provider_images_share_attachment_ids(self):
        content = [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": "YQ=="},
            },
            {"type": "input_text", "text": "Compare them"},
            {"type": "image", "data": "Yg==", "mimeType": "image/jpeg"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,YQ=="}},
        ]
        result = bridge.blocks([{"role": "user", "content": content}])
        self.assertEqual([x.get("data") for x in result[1:]], ["YQ==", "Yg=="])
        self.assertEqual(result[0]["text"].count("[attachment 1]"), 2)
        self.assertIn("[attachment 2]", result[0]["text"])
        self.assertIn("Compare them", result[0]["text"])
        self.assertNotIn("YQ==", result[0]["text"])

    def test_invalid_images_are_not_silently_removed(self):
        for part in [
            {"type": "image", "source": {"type": "url", "url": "https://example.com"}},
            {"type": "image", "data": "bad", "mimeType": "image/png"},
            {"type": "image_url", "image_url": None},
            {"type": "image", "data": "YQ==", "mimeType": "text/plain"},
        ]:
            with self.subTest(kind=part["type"]), self.assertRaises(ValueError):
                bridge.blocks([{"role": "user", "content": [part]}])

    def test_nonvision_cold_request_fails_before_connect(self):
        from vibe_stock import warm

        with (
            patch.object(
                warm.Lease,
                "start",
                side_effect=AssertionError("unneeded ACP connection"),
            ),
            patch.object(warm, "session_id", return_value=None),
            self.assertRaisesRegex(ValueError, "lacks vision"),
        ):
            bridge.Client()._create_chat_completion(
                model="zai-glm-5-3",
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image_url",
                                "image_url": "data:image/png;base64,YQ==",
                            }
                        ],
                    }
                ],
            )
