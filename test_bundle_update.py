"""Exercise the installer offline with a tiny local wheel and real venv launchers."""

import contextlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import install


def wheel(folder, version):
    name = f"mistral_vibe-{version}"
    info = name + ".dist-info/"
    with zipfile.ZipFile(folder / (name + "-py3-none-any.whl"), "w") as archive:
        archive.writestr(
            info + "METADATA",
            f"Metadata-Version: 2.1\nName: mistral-vibe\nVersion: {version}\n",
        )
        archive.writestr(
            info + "WHEEL",
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr(
            info + "entry_points.txt",
            "[console_scripts]\nvibe = stub:main\nvibe-acp = stub:main\n",
        )
        archive.writestr("stub.py", f"def main(): print('{version}')")
        archive.writestr(
            info + "RECORD", "".join(f"{n},,\n" for n in archive.namelist())
        )


class BundleTest(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.venv = home / "tools" / "stock"
        self.wheels = home / "wheels"
        self.wheels.mkdir()
        self.provider = home / "plugins/vibe-stock"
        self.panel = home / "plugins/vibe-panel"
        self.enterContext(
            patch.multiple(install, HOME=home, TARGET=self.provider, VENV=self.venv)
        )
        src = home / "repo"
        src.mkdir()
        for name in install.FILES:
            shutil.copyfile(install.SRC / name, src / name)
        self.enterContext(patch.object(install, "SRC", src))
        self.provider.mkdir(parents=True)
        for name in install.FILES:
            shutil.copyfile(install.SRC / name, self.provider / name)
        install.replace_panel()
        (self.provider / "bridge.py").write_text("# old")
        (self.panel / "panel.py").write_text("# prior")
        self.args = ["--update-all", "--wheelhouse", str(self.wheels)]

    def command(self, args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            install.main(args)
        return re.search(r"bundle-[a-f0-9]{32}", output.getvalue())[0]

    @unittest.skipUnless(
        os.environ.get("VIBE_TEST_WHEELS") == "1", "opt-in real pip/venv test"
    )
    def test_roundtrip(self):
        for version in ("1.0.0", install.VERSION):
            wheel(self.wheels, version)
        subprocess.run([sys.executable, "-I", "-m", "venv", self.venv], check=True)
        python, acp, cli = install.commands(self.venv, os.name == "nt")
        subprocess.run(
            [
                python,
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--no-index",
                "--find-links",
                self.wheels,
                "mistral-vibe==1.0.0",
            ],
            check=True,
        )
        marker = self.venv / "profile/untouched"
        marker.parent.mkdir()
        marker.write_text("opaque")
        ident = self.command(self.args)
        self.assertEqual(
            subprocess.check_output([acp], text=True).strip(), install.VERSION
        )
        self.assertEqual(
            install._checked_files(self.provider), install._checked_files(install.SRC)
        )
        self.assertEqual(
            (self.panel / "panel.py").read_bytes(),
            (install.SRC / "panel.py").read_bytes(),
        )
        self.command(["--rollback-all", ident])
        self.assertEqual(subprocess.check_output([cli], text=True).strip(), "1.0.0")
        self.assertEqual((self.provider / "bridge.py").read_text(), "# old")
        self.assertEqual((self.panel / "panel.py").read_text(), "# prior")
        self.assertEqual(marker.read_text(), "opaque")

    def runtime(self):
        self.venv.mkdir(parents=True)
        self.cfg = self.venv / "pyvenv.cfg"
        self.cfg.write_text("old")
        self.enterContext(patch("bundle_update._verify", return_value="1.0"))

        def build(app, folder, *args):
            folder.mkdir(exist_ok=True)
            (folder / "pyvenv.cfg").write_text("new")

        self.enterContext(patch("bundle_update._build", build))

    def test_panel_lock_reverts_runtime_and_provider(self):
        self.runtime()
        rename = Path.rename

        def fail(path, dest):
            if dest == self.panel and (path / "panel.py").read_text() != "# prior":
                raise PermissionError("locked")
            return rename(path, dest)

        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            self.command(self.args)
        self.assertEqual(self.cfg.read_text(), "old")
        self.assertEqual((self.provider / "bridge.py").read_text(), "# old")
        self.assertEqual((self.panel / "panel.py").read_text(), "# prior")

    def test_backup_tampering_and_path_traversal(self):
        self.runtime()
        with self.assertRaises(ValueError):
            self.command(["--rollback-all", "../other"])
        ident = self.command(self.args)
        (self.venv.parent / ("." + ident) / "pyvenv.cfg").write_text("bad")
        with (
            patch("bundle_update._verify", return_value=install.VERSION),
            self.assertRaisesRegex(ValueError, "Runtime backup"),
        ):
            self.command(["--rollback-all", ident])
        self.assertEqual(self.cfg.read_text(), "new")

    def test_current_pin_no_download_or_panel_install(self):
        self.venv.mkdir(parents=True)
        shutil.rmtree(self.panel)
        with (
            patch("bundle_update._verify", return_value=install.VERSION),
            patch("bundle_update._build") as build,
        ):
            ident = self.command(self.args)
            self.command(["--rollback-all", ident])
            build.assert_not_called()
        self.assertFalse(self.panel.exists())

    def test_bytecode_tampering_blocks_restore(self):
        self.runtime()
        leaf = Path("Lib" if os.name == "nt" else "lib") / "__pycache__" / "sample.pyc"
        (self.venv / leaf).parent.mkdir(parents=True)
        (self.venv / leaf).write_bytes(b"first")
        ident = self.command(self.args)
        (self.venv.parent / ("." + ident) / leaf).write_bytes(b"changed")
        with (patch("bundle_update._verify", return_value=install.VERSION),
              self.assertRaisesRegex(ValueError, "Runtime backup")):
            self.command(["--rollback-all", ident])
        self.assertEqual(self.cfg.read_text(), "new")

    def test_locked_stage_cleanup_returns_committed_id(self):
        self.runtime()
        with patch.object(tempfile.TemporaryDirectory, "cleanup", side_effect=PermissionError("busy")):
            ident = self.command(self.args)
        self.assertTrue((install.HOME / "vibe-stock-backups" / ident / "bundle.json").is_file())
        self.assertEqual(self.cfg.read_text(), "new")

    def test_stale_lock_keeps_outcome(self):
        self.runtime()
        lock = install.HOME / "vibe-stock-backups" / ".bundle-lock"
        unlink = Path.unlink

        def deny(path, *args, **kwargs):
            if path == lock:
                raise PermissionError("locked")
            return unlink(path, *args, **kwargs)

        errors = io.StringIO()
        with patch.object(Path, "unlink", deny), contextlib.redirect_stderr(errors):
            ident = self.command(self.args)
            self.assertTrue((lock.parent / ident / "bundle.json").is_file())
            self.assertTrue(lock.exists())
            unlink(lock)
            with self.assertRaisesRegex(RuntimeError, "original failure"):
                with install._installation_lock():
                    raise RuntimeError("original failure")
        self.assertEqual(errors.getvalue().count(".bundle-lock"), 2)
        self.assertEqual(self.cfg.read_text(), "new")

    def test_standalone_respects_bundle_lock(self):
        directory = install.HOME / "vibe-stock-backups"
        directory.mkdir(exist_ok=True)
        (directory / ".bundle-lock").touch()
        for action in (install.replace_panel, install.replace_provider):
            with self.assertRaises(FileExistsError):
                action()

    def test_refuse_running_from_target(self):
        self.runtime()
        with (
            patch.object(sys, "prefix", str(self.venv)),
            self.assertRaisesRegex(ValueError, "outside"),
        ):
            self.command(self.args)
