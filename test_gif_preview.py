import base64
import io
import unittest
from unittest.mock import patch

from PIL import Image
from vibe_stock import bridge


class GifPreview(unittest.TestCase):
    def setUp(self):
        data = io.BytesIO()
        Image.new("RGB", (6, 6), "red").save(
            data, format="GIF", save_all=True,
            append_images=[Image.new("RGB", (6, 6), "blue")], duration=100,
        )
        self.item = {"type": "image_url", "image_url": "data:image/gif;base64," +
                     base64.b64encode(data.getvalue()).decode("ascii")}

    def blocks(self):
        return bridge.blocks([{"role": "user", "content": [self.item, self.item]}])

    def test_preview_is_labeled_once_and_references_preserved(self):
        original = dict(self.item)
        blocks = self.blocks()
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[1]["mimeType"], "image/png")
        self.assertEqual(blocks[0]["text"].count("[attachment 1]"), 2)
        self.assertIn("first frame only", blocks[0]["text"])
        self.assertEqual(original, self.item)
        with Image.open(io.BytesIO(base64.b64decode(blocks[1]["data"]))) as image:
            self.assertEqual(image.convert("RGB").getpixel((0, 0)), (255, 0, 0))

    def test_invalid_gif(self):
        self.item["image_url"] = "data:image/gif;base64,YQ=="
        with self.assertRaisesRegex(ValueError, "GIF"):
            self.blocks()

    def test_oversized_canvas(self):
        with patch.object(bridge, "GIF_PIXELS", 35, create=True):
            with self.assertRaisesRegex(ValueError, "GIF"):
                self.blocks()
