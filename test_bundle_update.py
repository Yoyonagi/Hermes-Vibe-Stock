"""Exercise the installer offline with a tiny local wheel and real venv launchers."""

import contextlib
import io
import json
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

    def test_verified_record_before_first_move(self):
        import bundle_update

        self.runtime()
        move = bundle_update._move
        expected = bundle_update._runtime_hash(self.venv)
        records = []

        def observe(stack, src, dest):
            if src == self.cfg:
                backups = install.HOME / "vibe-stock-backups"
                records.extend(json.loads(p.read_bytes()) for p in backups.glob("bundle-*/pending.json"))
            move(stack, src, dest)

        with patch.object(bundle_update, "_move", observe):
            ident = self.command(self.args)
        final = install.HOME / "vibe-stock-backups" / ident / "bundle.json"
        self.assertEqual(records, [json.loads(final.read_bytes())])
        self.assertEqual(records[0]["runtime"], expected)

    def interrupt(self):
        self.runtime()
        self.marker = self.venv / "profile/untouched"
        self.marker.parent.mkdir()
        self.marker.write_bytes(b"opaque")
        child = """
import os, sys
from pathlib import Path
import install, bundle_update
install.HOME, install.SRC, install.VENV = map(Path, sys.argv[1:])
install.TARGET = install.HOME / 'plugins/vibe-stock'
def build(app, folder, *args):
    folder.mkdir(exist_ok=True)
    (folder / 'pyvenv.cfg').write_text('new')
bundle_update._verify = lambda *args: '1.0'
bundle_update._build = build
bundle_update._publish = lambda *args: os._exit(73)
install.main(['--update-all', '--wheelhouse', str(install.HOME / 'wheels')])
"""
        result = subprocess.run([sys.executable, "-B", "-c", child, install.HOME,
                                 install.SRC, self.venv], cwd=install.ROOT, timeout=30)
        self.assertEqual(result.returncode, 73)
        self.backups = install.HOME / "vibe-stock-backups"
        self.lock = self.backups / ".bundle-lock"
        self.saved, = self.backups.glob("bundle-*")
        self.recover = ["--recover-all", self.saved.name]
        self.assertTrue(self.lock.exists())
        self.assertFalse((self.saved / "bundle.json").exists())

    def test_interrupted_publish_recover_and_rollback(self):
        self.interrupt()
        self.assertEqual(self.command(self.recover), self.saved.name)
        self.assertFalse(self.lock.exists())
        self.assertTrue((self.saved / "bundle.json").exists())
        self.assertEqual(self.cfg.read_text(), "new")
        with patch("bundle_update._verify", side_effect=[install.VERSION, "1.0"]):
            self.command(["--rollback-all", self.saved.name])
        self.assertEqual(self.cfg.read_text(), "old")
        self.assertEqual((self.provider / "bridge.py").read_text(), "# old")
        self.assertEqual((self.panel / "panel.py").read_text(), "# prior")
        self.assertEqual(self.marker.read_bytes(), b"opaque")

    def test_active_writer_blocks_recovery(self):
        import bundle_update

        self.runtime()
        publish = bundle_update._publish

        def contend(path, payload):
            with patch.object(bundle_update, "_publish", publish), self.assertRaisesRegex(FileExistsError, "active"):
                self.command(["--recover-all", path.parent.name])
            publish(path, payload)

        with patch.object(bundle_update, "_publish", contend):
            self.command(self.args)

    def test_recovery_refuses_ambiguous_or_redirected_state(self):
        self.interrupt()
        pending = self.saved / "pending.json"
        runtime = self.venv.parent / ("." + self.saved.name)
        with self.assertRaisesRegex(FileExistsError, "--recover-all"):
            self.command(self.args)
        for path in (pending, self.lock, self.cfg, runtime / "pyvenv.cfg",
                     self.provider / "bridge.py", self.saved / "vibe-panel/panel.py"):
            with self.subTest(path=path):
                original = path.read_bytes()
                path.write_bytes(original + b" ")
                with self.assertRaisesRegex(ValueError, "inspect manually"):
                    self.command(self.recover)
                self.assertEqual(path.read_bytes(), original + b" ")
                path.write_bytes(original)
        self.panel.rename(install.HOME / "partial")
        with self.assertRaisesRegex(ValueError, "inspect manually"):
            self.command(self.recover)
        (install.HOME / "partial").rename(self.panel)
        (install.HOME / "alias").hardlink_to(pending)
        with self.assertRaisesRegex(ValueError, "inspect manually"):
            self.command(self.recover)
        self.assertTrue(self.lock.exists())
        self.assertTrue(pending.exists())
        self.assertFalse((self.saved / "bundle.json").exists())
        self.assertEqual(self.marker.read_bytes(), b"opaque")

    def test_recovery_rejects_redirected_home(self):
        self.interrupt()
        alias = install.HOME / "alias"
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", alias, install.HOME],
                           check=True, stdout=subprocess.DEVNULL)
        else:
            alias.symlink_to(install.HOME, target_is_directory=True)
        try:
            with patch.object(install, "HOME", alias), self.assertRaisesRegex(ValueError, "Redirected"):
                self.command(self.recover)
        finally:
            if os.name == "nt":
                alias.rmdir()
            else:
                alias.unlink()
        self.assertTrue(self.lock.exists())

    def test_refuse_running_from_target(self):
        self.runtime()
        with (
            patch.object(sys, "prefix", str(self.venv)),
            self.assertRaisesRegex(ValueError, "outside"),
        ):
            self.command(self.args)
