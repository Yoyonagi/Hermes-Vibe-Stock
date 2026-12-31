import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_panel import load

panel = load("preferences_panel", "vibe_stock/panel.py")
cli = load("preferences_cli", "desktop/__init__.py")
ENV = {"prewarm": "PREWARM", "picker": "PICKER_WARM", "adaptive": "ADAPTIVE_WARM",
       "retire": "ASYNC_RETIRE", "reads": "PARK_READS"}


class Preferences(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HERMES_HOME=str(self.home)))
        for suffix in ENV.values():
            os.environ.pop("HERMES_VIBE_" + suffix, None)

    def test_defaults_and_environment(self):
        self.assertEqual(panel.report()["settings"], {
            key: {"value": "1" if key == "prewarm" else "0", "source": "default"}
            for key in ENV})
        for key, suffix in ENV.items():
            value = "auto" if key == "reads" else "1"
            os.environ["HERMES_VIBE_" + suffix] = value
            self.assertEqual(panel.preference(key), value)
            self.assertEqual(panel.report()["settings"][key], {"value": value, "source": "env"})
            os.environ["HERMES_VIBE_" + suffix] = "PRIVATE"
            self.assertEqual(panel.preference(key), "0")
        self.assertNotIn("PRIVATE", json.dumps(panel.report()))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_scoped_updates_and_reset(self):
        panel.set_option("reads", "auto")
        panel.set_option("prewarm", "0")
        self.assertEqual(panel.preference("reads"), "auto")
        self.assertEqual(panel.report()["settings"]["prewarm"], {"value": "0", "source": "profile"})
        with patch.dict(os.environ, HERMES_VIBE_PARK_READS="0"):
            self.assertEqual(panel.preference("reads"), "0")
        with patch.dict(os.environ, HERMES_HOME=str(self.home / "other")):
            self.assertEqual(panel.preference("reads"), "0")
        panel.set_option("prewarm", "default")
        self.assertEqual(panel.preference("prewarm"), "1")
        self.assertEqual(panel.preference("reads"), "auto")

    def test_invalid_and_failed_writes(self):
        for key, value in [("../other", "default"), ("picker", "auto"), ("reads", 1), ("picker", "yes")]:
            with self.assertRaises(ValueError):
                panel.set_option(key, value)
        self.assertFalse(list(self.home.iterdir()))
        panel.set_option("picker", "1")
        before = set(self.home.iterdir())
        with patch.object(os, "replace", side_effect=PermissionError), self.assertRaises(OSError):
            panel.set_option("picker", "0")
        self.assertEqual(set(self.home.iterdir()), before)
        self.assertEqual(panel.preference("picker"), "1")

    def test_ignore_untrusted_file_fields(self):
        path = self.home / "vibe-stock-settings.json"
        path.write_text('{"picker":"auto","adaptive":true,"reads":[],"secret":"PRIVATE"}')
        self.assertEqual(panel.preference("picker"), "0")
        panel.set_option("reads", "auto")
        self.assertEqual(json.loads(path.read_text()), {"reads": "auto"})

    def invoke(self, *args):
        parser = argparse.ArgumentParser()
        cli.setup(parser)
        output = io.StringIO()
        with patch.dict(sys.modules, {"preferences_cli.panel": panel}), contextlib.redirect_stdout(output):
            cli.show(parser.parse_args(args))
        return json.loads(output.getvalue())

    def test_cli_actions(self):
        state = {"pin": "3.2.10", "latest": None, "checked": None, "state": "unchecked"}
        with patch.object(panel, "runtime_report", create=True, return_value=state) as check:
            report = self.invoke("--threshold", "-1", "--set-option", "reads", "auto")
            self.assertEqual(report["settings"]["reads"]["value"], "auto")
            check.assert_called_once_with(self.home, refresh=False)
            self.assertEqual(self.invoke("--check-runtime")["runtime"], state)
            check.assert_called_with(self.home, refresh=True)
            self.assertEqual(self.invoke("--set-option", "reads", "default")["settings"]["reads"]["source"], "default")

    def test_cli_rejects_bad_actions_before_execution(self):
        action = ("--set-option", "picker", "1")
        with contextlib.redirect_stderr(io.StringIO()), patch.object(panel, "runtime_report", create=True) as check:
            for args in [action * 2, action + ("--check-runtime",), ("--check-runtime",) * 2,
                         ("--set-option", "picker", "auto"), ("--set-opt", "picker", "1")]:
                with self.assertRaises(SystemExit) as caught:
                    self.invoke(*args)
                self.assertNotEqual(caught.exception.code, 0)
            check.assert_not_called()
        self.assertFalse(list(self.home.iterdir()))

    def test_no_action_if_unbound(self):
        os.environ.pop("HERMES_HOME")
        with patch.object(panel, "_home", return_value=self.home), self.assertRaises(SystemExit):
            self.invoke("--set-option", "picker", "1")
        self.assertFalse(list(self.home.iterdir()))

    def test_context_override_isolated_from_cli_binding(self):
        from types import SimpleNamespace

        other = self.home / "other"
        other.mkdir()
        panel.set_option("picker", "1", home=other)
        constants = SimpleNamespace(get_hermes_home=lambda: other)
        with patch.dict(sys.modules, {"hermes_constants": constants}):
            self.assertEqual(panel.preference("picker"), "1")
            with self.assertRaises(SystemExit):
                self.invoke("--set-option", "reads", "auto")
        self.assertEqual(panel.preference("picker"), "0")
        self.assertEqual(panel.preference("reads"), "0")

    def test_read_failure_never_erases_other_overrides(self):
        panel.set_option("reads", "auto")
        path = self.home / "vibe-stock-settings.json"
        original = Path.open

        def guarded(file, *args, **kwargs):
            if file == path:
                raise PermissionError
            return original(file, *args, **kwargs)

        with patch.object(Path, "open", guarded), self.assertRaises(PermissionError):
            panel.set_option("picker", "1")
        self.assertEqual(panel.preference("reads"), "auto")

    def test_parser_error_is_json_only(self):
        parser = argparse.ArgumentParser()
        cli.setup(parser)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            parser.parse_args(["--check-runtime", "--set-option", "picker", "1"])
        self.assertEqual(err.getvalue(), "")
        self.assertIn("error", json.loads(out.getvalue()))
