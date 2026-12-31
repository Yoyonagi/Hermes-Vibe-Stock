import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install


class ProviderUpdates(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = home / "plugins" / "vibe-stock"
        self.src = home / "repo"
        self.enterContext(
            patch.multiple(install, HOME=home, TARGET=self.target, SRC=self.src)
        )
        for path, version in [(self.target, "old"), (self.src, "new")]:
            path.mkdir(parents=True)
            for name in install.FILES:
                (path / name).write_text(
                    "name: vibe-stock\nkind: model-provider\nversion: 0.1.0\n"
                    if name == "plugin.yaml"
                    else "# " + version
                )
        self.profile = home / "profile"
        self.profile.mkdir()
        (self.profile / "marker").write_text("untouched")

    def version(self):
        return (self.target / "bridge.py").read_text()

    def test_legacy_roundtrip(self):
        module = self.target / "native_requests.py"
        module.unlink(missing_ok=True)
        (self.target / "plugin.yaml").write_text(
            "name: vibe-stock\nkind: model-provider\nversion: 0.16.0\n"
        )
        backup = install.replace_provider()
        self.assertTrue(module.is_file())
        install.replace_provider(backup.name)
        self.assertFalse(module.exists())

    def test_packaged_modules(self):
        self.assertIn("native_requests.py", install.FILES)
        (self.src / "native_requests.py").unlink()
        with self.assertRaises(ValueError):
            install.replace_provider()

    def test_upgrade_from_018(self):
        module = self.target / "recovery.py"
        module.unlink(missing_ok=True)
        (self.target / "plugin.yaml").write_text(
            "name: vibe-stock\nkind: model-provider\nversion: 0.18.0\n"
        )
        backup = install.replace_provider()
        self.assertTrue(module.is_file())
        install.replace_provider(backup.name)
        self.assertFalse(module.exists())
        self.assertTrue((self.target / "native_requests.py").is_file())

    def test_roundtrip(self):
        backup = install.replace_provider()
        self.assertEqual(self.version(), "# new")
        self.assertEqual((backup / "bridge.py").read_text(), "# old")
        self.assertIsNone(install.replace_provider())
        saved = install.replace_provider(backup.name)
        self.assertEqual(self.version(), "# old")
        self.assertEqual((saved / "bridge.py").read_text(), "# new")
        self.assertEqual((self.profile / "marker").read_text(), "untouched")

    def test_last_moment_edit_is_restored_not_replaced(self):
        rename = Path.rename

        def changed(path, dst):
            if path == self.target:
                (path / "bridge.py").write_text("# concurrent edit")
            return rename(path, dst)

        with patch.object(Path, "rename", changed), self.assertRaises(RuntimeError):
            install.replace_provider()
        self.assertEqual(self.version(), "# concurrent edit")

    def test_failed_swap_restores_original(self):
        rename = Path.rename

        def fail(path, dst):
            if dst == self.target and (path / "bridge.py").read_text() == "# new":
                raise OSError("synthetic lock")
            return rename(path, dst)

        with patch.object(Path, "rename", fail), self.assertRaises(OSError):
            install.replace_provider()
        self.assertEqual(self.version(), "# old")

    def test_bad_source_cannot_touch_install(self):
        (self.src / "bridge.py").write_text("syntax error !")
        with self.assertRaises(SyntaxError):
            install.replace_provider()
        self.assertEqual(self.version(), "# old")

    def test_reject_unsafe_restore(self):
        for value in ("../repo", "C:/bad", "not-a-backup", ""):
            with self.assertRaises(ValueError):
                install.replace_provider(value)
        self.assertEqual(self.version(), "# old")

    def test_unknown_files_preserved(self):
        (self.target / "custom.py").write_text("# important")
        with self.assertRaises(ValueError):
            install.replace_provider()
        self.assertEqual(self.version(), "# old")

    def test_panel_first_install_update_and_rollback(self):
        target = install.HOME / "plugins/vibe-panel"
        self.assertIsNone(install.replace_panel())
        self.assertEqual(
            (target / "desktop/plugin.js").read_bytes(),
            (install.ROOT / "desktop/plugin.js").read_bytes(),
        )
        self.assertIsNone(install.replace_panel())
        (target / "panel.py").write_text("# prior")
        saved = install.replace_panel()
        self.assertEqual((saved / "panel.py").read_text(), "# prior")
        self.assertEqual(
            (target / "panel.py").read_bytes(),
            (install.ROOT / "vibe_stock/panel.py").read_bytes(),
        )
        with self.assertRaises(ValueError):
            install.replace_provider(saved.name)
        install.replace_panel(saved.name)
        self.assertEqual((target / "panel.py").read_text(), "# prior")
        self.assertEqual(self.version(), "# old")

    def test_panel_preserves_unknown_renderer(self):
        install.replace_panel()
        custom = install.HOME / "plugins/vibe-panel/desktop/extra.js"
        custom.write_text("custom")
        with self.assertRaises(ValueError):
            install.replace_panel()
        self.assertEqual(custom.read_text(), "custom")
