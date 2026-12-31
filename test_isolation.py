"""Offline isolation tests; no Hermes imports, CLI launch or inference."""

import os
import runpy
import subprocess
import sys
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

    def test_workspace_release_after_delayed_windows_exit(self):
        real = os.rmdir
        busy = PermissionError('synthetic sharing violation')
        busy.winerror = 32
        failures = []
        with self.workspace(self.profile) as cwd:
            def delayed(path, *args, **kwargs):
                if Path(path) == cwd and len(failures) < 2:
                    failures.append(1)
                    raise busy
                return real(path, *args, **kwargs)
            self.enterContext(patch('os.rmdir', delayed))
        self.assertEqual(len(failures), 2)
        self.assertFalse(cwd.exists())

    def test_slow_session_leaf_release(self):
        workspace = runpy.run_path(str(MODULE))["session_workspace"]
        error = PermissionError("still exiting")
        error.winerror = 32
        real = os.rmdir
        attempts = []

        def delayed(path):
            attempts.append(path)
            if len(attempts) <= 8:
                raise error
            real(path)

        with patch("time.sleep"), patch("os.rmdir", delayed), workspace(self.profile) as cwd:
            self.assertTrue(cwd.is_dir())
        self.assertFalse(cwd.exists())

    def test_access_denied_not_retried(self):
        error = PermissionError("access denied")
        error.winerror = 5
        workspace = self.workspace.__wrapped__.__globals__["_Workspace"]
        obj = workspace(dir=self.root)
        with obj as directory:
            with patch.object(tempfile.TemporaryDirectory, "cleanup", side_effect=error), patch("time.sleep") as wait:
                with self.assertRaises(PermissionError):
                    obj.cleanup()
                wait.assert_not_called()
            self.assertTrue(Path(directory).exists())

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

    def crash(self):
        code = """
import os, runpy, sys
from pathlib import Path
ctx = runpy.run_path(sys.argv[1])["agent_doc"](Path(sys.argv[2]), "secret")
print(ctx.__enter__()(), flush=True)
os._exit(0)
"""
        folder = Path(
            subprocess.check_output(
                [sys.executable, "-B", "-c", code, str(MODULE), str(self.profile)],
                text=True,
                timeout=15,
            ).strip()
        )
        agent = folder / ".vibe/agents/hermes-stock.toml"
        name = tomllib.loads(agent.read_text())["system_prompt_id"]
        prompt = self.profile / "prompts" / (name + ".md")
        self.assertEqual(prompt.read_bytes(), b"secret")
        return folder, prompt

    def test_recover_crash_without_touching_live_or_unowned_files(self):
        folder, prompt = self.crash()
        other = prompt.with_name("hermes-example.md")
        other.touch()
        unrelated = self.root / "acp-example"
        unrelated.mkdir()
        doc = runpy.run_path(str(MODULE))["agent_doc"]
        with doc(self.profile, "first") as first, doc(self.profile, "second"):
            self.assertTrue(first().is_dir())
            self.assertFalse(prompt.exists())
            self.assertFalse(folder.exists())
            self.assertTrue(other.is_file())
            self.assertTrue(unrelated.is_dir())

    def test_setup_failure_leaves_no_lease_or_root(self):
        self.config.write_text("enabled_tools = []")
        with (
            self.assertRaises(RuntimeError),
            runpy.run_path(str(MODULE))["agent_doc"](self.profile, "secret"),
        ):
            self.fail("Unsafe policy accepted")
        self.assertEqual(list(self.root.iterdir()), [self.profile])
        self.assertFalse(list(self.profile.glob("*.lease")))

    def test_unverifiable_crash_is_not_cleaned(self):
        folder, prompt = self.crash()
        agent = folder / ".vibe/agents/hermes-stock.toml"
        agent.write_bytes(b"not ours")
        with runpy.run_path(str(MODULE))["agent_doc"](self.profile, "next"):
            self.assertEqual(agent.read_bytes(), b"not ours")
            self.assertEqual(prompt.read_bytes(), b"secret")

    def test_cleanup_can_resume_after_prompt_unlink(self):
        folder, prompt = self.crash()
        prompt.unlink()
        with runpy.run_path(str(MODULE))["agent_doc"](self.profile, "next"):
            self.assertFalse(folder.exists())

    def test_workspace_recovery_skips_unknown_locks(self):
        folder, prompt = self.crash()
        with (
            patch.dict(self.workspace.__wrapped__.__globals__, _lock=self.deny_lock),
            self.workspace(self.profile),
        ):
            self.assertTrue(folder.exists())
            self.assertTrue(prompt.exists())
        with self.workspace(self.profile):
            self.assertFalse(folder.exists())
            self.assertFalse(prompt.exists())

    def test_workspace_recovery_skips_replaced_prompts(self):
        other_folder, other_prompt = self.crash()
        other_prompt.rename(other_prompt.with_suffix(".saved"))
        other_prompt.write_bytes(b"replacement")
        with self.workspace(self.profile):
            self.assertTrue(other_folder.exists())
            self.assertEqual(other_prompt.read_bytes(), b"replacement")

    @staticmethod
    def deny_lock(stream):
        raise PermissionError("unknown lock status")

    def test_private_instructions(self):
        api = runpy.run_path(str(MODULE))
        self.assertIn("agent_doc", api)
        with api["agent_doc"](self.profile, "Bonjour") as check:
            folder = check()
            agent = folder / ".vibe/agents/hermes-stock.toml"
            self.assertTrue(agent.exists())
            name = tomllib.loads(agent.read_text())["system_prompt_id"]
            prompt = self.profile / "prompts" / (name + ".md")
            self.assertEqual(prompt.read_bytes(), b"Bonjour")
            self.addCleanup(lambda: self.assertFalse(prompt.exists()))
            other = folder / ".vibe/config.toml"
            other.touch()
            with self.assertRaises(RuntimeError):
                check()
            other.unlink()
            prompt.write_bytes(b"changed")
            with self.assertRaises(RuntimeError):
                check()
        self.assertFalse(folder.exists())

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
