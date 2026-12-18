"""Offline installer tests. Never call pip or contact PyPI."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import install


class Installer(unittest.TestCase):
    def test_paths(self):
        home = Path("user")
        win = {"LOCALAPPDATA": "local"}
        self.assertEqual(install.hermes_home(home, win, True), Path("local/hermes"))
        self.assertEqual(install.hermes_home(home, {}, False), home / ".hermes")
        for windows in (True, False):
            env = {"HERMES_HOME": "custom"}
            self.assertEqual(install.hermes_home(home, env, windows), Path("custom"))
        self.assertEqual(
            install.commands(home, True),
            (
                home / "Scripts/python.exe",
                home / "Scripts/vibe-acp.exe",
                home / "Scripts/vibe.exe",
            ),
        )
        self.assertEqual(
            install.commands(home, False),
            (home / "bin/python", home / "bin/vibe-acp", home / "bin/vibe"),
        )

    def test_install_rejects_unsafe_profile_before_creating_target(self):
        for profile in (
            'enabled_tools = ["hermes_*", "mcp_hermes_*", "bash"]',
            'enabled_tools = ["hermes_*", "mcp_hermes_*"]\nmcp_servers = [{name = "extra"}]',
        ):
            with (
                self.subTest(profile=profile),
                patch.object(install, "TARGET") as target,
                patch.object(install, "VENV") as venv,
                patch("subprocess.run"),
                patch("shutil.copy2"),
                patch.object(install, "check"),
                redirect_stdout(io.StringIO()),
            ):
                target.exists.return_value = False
                cfg = venv / "profile/config.toml"
                cfg.exists.return_value = True
                cfg.read_text.return_value = profile
                with self.assertRaisesRegex(
                    SystemExit, "Existing isolated Vibe settings differ"
                ):
                    install.main(["--install"])
                target.mkdir.assert_not_called()

    def test_update_check(self):
        for latest, requires, expected in (
            (install.VERSION, ">=3.12", "matches pin"),
            ("3.10.0", ">=3.12", "newer; unverified"),
            ("4.0.0", ">=3.15", "incompatible"),
            ("4.0.0", None, "unknown"),
        ):
            with self.subTest(latest=latest, requires=requires):
                data = {
                    "info": {
                        "name": "mistral-vibe",
                        "version": latest,
                        "requires_python": requires,
                        "yanked": False,
                    }
                }
                out = io.StringIO()
                with (
                    patch(
                        "urllib.request.urlopen",
                        return_value=io.BytesIO(json.dumps(data).encode()),
                    ) as fetch,
                    patch.object(
                        install,
                        "local_versions",
                        return_value=(install.VERSION, "3.14.0"),
                    ),
                    patch("subprocess.run") as run,
                    redirect_stdout(out),
                ):
                    install.main(["--check-updates"])
                fetch.assert_called_once_with(
                    "https://pypi.org/pypi/mistral-vibe/json", timeout=10
                )
                run.assert_not_called()
                self.assertIn(expected, out.getvalue())
                self.assertIn(latest, out.getvalue())

    def test_check_is_offline(self):
        with (
            patch.object(install, "check") as check,
            patch("urllib.request.urlopen") as fetch,
        ):
            install.main(["--check"])
            check.assert_called_once_with()
            fetch.assert_not_called()

    def test_update_error(self):
        for error in (TimeoutError(), ValueError(), KeyError()):
            with (
                patch("urllib.request.urlopen", side_effect=error),
                self.assertRaisesRegex(SystemExit, "Update check failed"),
            ):
                install.main(["--check-updates"])

    def test_installed_drift_and_invalid_metadata(self):
        info = {"name": "mistral-vibe", "version": install.VERSION, "yanked": False}
        with (
            patch("urllib.request.urlopen") as fetch,
            patch.object(install, "local_versions", return_value=("3.1.0", "3.14.0")),
            redirect_stdout(io.StringIO()) as out,
        ):
            fetch.return_value = io.BytesIO(json.dumps({"info": info}).encode())
            install.main(["--check-updates"])
            self.assertIn("installed CLI differs", out.getvalue())
            for invalid in (
                {"yanked": True},
                {"version": "bad"},
                {"requires_python": []},
            ):
                fetch.return_value = io.BytesIO(
                    json.dumps({"info": info | invalid}).encode()
                )
                with self.assertRaisesRegex(SystemExit, "Update check failed"):
                    install.main(["--check-updates"])
