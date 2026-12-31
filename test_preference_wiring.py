import unittest
from unittest.mock import patch
import vibe_stock as stock
from vibe_stock import bridge, panel, warm


class Wiring(unittest.TestCase):
    def test_preference_controls_client_and_picker(self):
        settings = {"prewarm":"0", "picker":"1"}
        with (patch.object(panel, "preference", side_effect=settings.__getitem__, create=True),
              patch.object(stock, "Client"), patch.object(stock, "catalog", return_value=["test"]),
              patch.object(warm, "needs_spare", return_value=True),
              patch.object(bridge, "prewarm") as prepare):
            stock.profile.create_client()
            self.assertEqual(stock._picker_catalog(), ["test"])
            prepare.assert_not_called()
            settings["prewarm"] = "1"
            stock._picker_catalog()
            stock.profile.create_client()
            self.assertEqual(prepare.call_count, 2)
            settings["picker"] = "0"
            stock._picker_catalog()
            self.assertEqual(prepare.call_count, 2)
