"""Offline isolation tests; no Hermes imports, CLI launch or inference."""

import os
import runpy
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).parent / "vibe_stock/isolation.py"
POLICY = 'enabled_tools = ["hermes_*", "mcp_hermes_*"]\n'


class IsolationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.profile = self.root / "profile"
        self.profile.mkdir()
        self.config = self.profile / "config.toml"
        self.config.write_text(POLICY, encoding="utf-8")
        self.workspace = runpy.run_path(str(MODULE))["isolated_workspace"]

    def test_private_empty_directory_per_connection(self):
        with (
            self.workspace(self.profile) as first,
            self.workspace(self.profile) as second,
        ):
            self.assertNotEqual(first, second)
            for path in (first, second):
                self.assertEqual(path.parent, self.root)
                self.assertEqual(list(path.iterdir()), [])
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())
        self.assertEqual(self.config.read_text(encoding="utf-8"), POLICY)

    def test_require_exact_profile_policy(self):
        for bad in (
            None,
            "[",
            "",
            "enabled_tools = []",
            'enabled_tools = ["*"]',
            "[tools]\n" + POLICY,
            POLICY + '[[mcp_servers]]\nname="hermes"',
        ):
            with self.subTest(bad=bad):
                if bad is None:
                    self.config.unlink()
                else:
                    self.config.write_text(bad, encoding="utf-8")
                with self.assertRaises(RuntimeError), self.workspace(self.profile):
                    self.fail("Unsafe profile accepted")

    def test_recheck_during_warm_lease(self):
        check = runpy.run_path(str(MODULE))["check_workspace"]
        with self.workspace(self.profile) as cwd:
            check(self.profile, cwd)
            self.config.write_text('enabled_tools = ["*"]', encoding="utf-8")
            with self.assertRaises(RuntimeError):
                check(self.profile, cwd)
            self.config.write_text(POLICY, encoding="utf-8")
            (cwd / ".vibe").mkdir()
            with self.assertRaises(RuntimeError):
                check(self.profile, cwd)

    def test_stock_discovery_with_trusted_project(self):
        # Run with the stock venv interpreter for the real discovery/matcher check.
        with patch.dict(os.environ, VIBE_HOME=str(self.profile)):
            try:
                from vibe.core.config.harness_files._harness_manager import (
                    HarnessFilesManager,
                )
                from vibe.core.utils.matching import name_matches
            except ModuleNotFoundError as exc:
                if exc.name == "vibe":
                    self.skipTest("Requires stock Vibe interpreter")
                raise

            project = self.root / "project"
            local = project / ".vibe"
            (local / "tools").mkdir(parents=True)
            override = local / "config.toml"
            override.write_text('enabled_tools = ["*"]', encoding="utf-8")
            manager = HarnessFilesManager(sources=("user", "project"))
            unsafe = manager.trusting(project).for_session(project)
            self.assertEqual(unsafe.config_file, override)
            self.assertEqual(unsafe.project_tools_dirs, [local / "tools"])
            with self.workspace(self.profile) as cwd:
                safe = manager.trusting(cwd).for_session(cwd)
                self.assertEqual(safe.workspace_roots, [cwd])
                self.assertEqual(safe.config_file, self.config)
                self.assertFalse(safe.project_tools_dirs)
                patterns = tomllib.loads(safe.config_file.read_text())["enabled_tools"]
                for name in ("bash", "read_file", "write_file", "mcp_other_read"):
                    self.assertFalse(name_matches(name, patterns))
                for name in ("hermes_read_file", "mcp_hermes_read_file"):
                    self.assertTrue(name_matches(name, patterns))
