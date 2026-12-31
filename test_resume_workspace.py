import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

from vibe_stock import bridge, resume, warm


class ResumeWorkspace(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.profile = base / "profile"
        self.profile.mkdir()
        (self.profile / "config.toml").write_text(
            'enabled_tools = ["hermes_*", "mcp_hermes_*"]\n'
        )
        self.enterContext(patch.object(bridge, "EXE", Path(__file__)))
        env = {"VIBE_HOME": str(self.profile)}
        self.enterContext(patch.object(bridge, "child_env", return_value=env))
        self.enterContext(patch.object(bridge, "_stop"))
        self.spawn = self.enterContext(patch.object(bridge, "_spawn"))
        self.spawn.return_value.poll.return_value = None
        self.addCleanup(bridge.drain_spare)
        self.store = resume.Store(base / "cache", bytes(32))
        self.prev = [{"role": "user", "content": "one"}]
        self.follow = self.prev + [
            {"role": "assistant", "content": "two"},
            {"role": "user", "content": "three"},
        ]

    def connect(self, claimed=None):
        @contextmanager
        def handshake(timeout, servers, profile, cwd, proc, resume_id, guard):
            self.assertEqual(str(cwd), self.spawn.call_args.kwargs["cwd"])
            self.assertFalse(any(cwd.iterdir()))
            caps = {"agentCapabilities": {"sessionCapabilities": {"resume": {}}}}
            result = {"sessionId": resume_id or str(uuid4()), "configOptions": [{}]}
            call = MagicMock(return_value=result)
            yield resume.open_session(call, caps, cwd, [], resume_id), cwd.resolve()

        client = bridge.Client()
        client.instructions = "offline"
        with (
            patch.object(client, "_connect_isolated", handshake),
            client.connect(5, resume_id=claimed) as (session, path),
        ):
            acp = session["sessionId"]
        self.assertFalse(path.exists())
        self.store.save(acp, warm.checkpoint(self.prev, "two", []), 1)
        return path, acp

    def test_prewarmed_new_and_repeated_resume_match_after_cleanup(self):
        bridge.prewarm()
        first, acp = self.connect()
        self.assertEqual(self.spawn.call_count, 1)
        for _ in range(2):
            claimed, *_ = self.store.claim(self.follow)
            self.assertEqual(claimed, acp)
            self.assertEqual(self.connect(claimed), (first, acp))

    def test_bad_cache_token_is_consumed_without_opening_a_workspace(self):
        for token in ("../profile", "f" * 31, "A" * 32, "a" * 32 + "\n"):
            self.connect()
            with self.store._transaction() as (db, _):
                db.execute("UPDATE tickets SET token=?", (token,))
            self.assertIsNone(self.store.claim(self.follow))
            self.assertIsNone(self.store.claim(self.follow))

    def test_release_retry_preserves_replacement_leaf(self):
        from vibe_stock import isolation

        busy = PermissionError()
        busy.winerror = 32
        remove = isolation.os.rmdir

        def replace_leaf(delay):
            cwd.rename(cwd.with_name("original"))
            cwd.mkdir()

        with patch.object(isolation.time, "sleep", replace_leaf), \
                patch.object(isolation.os, "rmdir", wraps=remove, side_effect=[busy, unittest.mock.DEFAULT]), \
                self.assertRaisesRegex(RuntimeError, "workspace changed"):
            with isolation.session_workspace(self.profile) as cwd:
                pass
        self.assertTrue(cwd.is_dir())

    def test_occupied_leaf_is_not_adopted_or_deleted_and_spare_survives(self):
        first, _ = self.connect()
        claimed, *_ = self.store.claim(self.follow)
        first.mkdir()
        bridge.prewarm()
        with self.assertRaises(FileExistsError):
            self.connect(claimed)
        self.assertTrue(first.is_dir())
        (first / "foreign").touch()
        with self.assertRaises(FileExistsError):
            self.connect(claimed)
        self.assertTrue((first / "foreign").is_file())
        second, _ = self.connect()
        self.assertNotEqual(first, second)
        self.assertEqual(self.spawn.call_count, 2)

    def test_second_interpreter_claims_and_recreates_same_resolved_leaf(self):
        first, _ = self.connect()
        worker = """
import json, sys
from pathlib import Path
from vibe_stock import isolation, resume
profile = Path(sys.argv[1])
store = resume.Store(profile.parent / "cache", bytes(32))
acp, *_ = store.claim(json.loads(sys.argv[2]))
with isolation.session_workspace(profile, acp.token) as cwd:
    print(json.dumps(str(cwd.resolve())))
"""
        output = subprocess.check_output(
            [sys.executable, "-B", "-c", worker, str(self.profile), json.dumps(self.follow)],
            cwd=Path(__file__).parent,
            timeout=30,
        )
        self.assertEqual(json.loads(output), str(first))
        self.assertFalse(first.exists())
        self.assertIsNone(self.store.claim(self.follow))
