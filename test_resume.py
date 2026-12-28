import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from uuid import uuid4

from vibe_stock import warm


class Resume(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HERMES_VIBE_STOCK_RESUME="1"))
        self.enterContext(
            patch("hermes_constants.get_hermes_home", return_value=self.home)
        )
        self.addCleanup(warm.drain)
        self.args = [
            "secret-sid",
            self.home / "profile",
            self.home,
            "model",
            "high",
            [{"name": "secret-tool"}],
            None,
        ]
        self.prev = [{"role": "user", "content": "secret-question"}]
        self.follow = self.prev + [
            {"role": "assistant", "content": "secret-answer"},
            {"role": "user", "content": "next"},
        ]
        self.mark = warm.checkpoint(self.prev, "secret-answer", [])
        self.acp = str(uuid4())

    def scope(self):
        from vibe_stock import resume

        return resume.scope(*self.args)

    def test_resume_and_pre_prompt_fallback(self):
        from contextlib import contextmanager
        from threading import Event

        key, store = self.scope()
        for fail in (True, False):
            opened = []

            @contextmanager
            def connect(timeout, servers, *, resume_id=None, fail=fail, opened=opened):
                opened.append(resume_id)
                yield {"sessionId": resume_id or str(uuid4())}, None, None

            def select(session, *_, fail=fail):
                if fail and session["sessionId"] == self.acp:
                    raise RuntimeError("selection failed")

            store.save(self.acp, self.mark, 3)
            with warm.lease(key, self.follow, store=store) as (item, tail):
                self.assertIsNone(tail)
                item.owner = NS(connect=connect, cancelled=Event())
                tail = item.start(None, [], 5, "model", None, select)
                self.assertEqual(opened, [self.acp, None] if fail else [self.acp])
                self.assertEqual(tail, None if fail else self.follow[-1:])
                self.assertEqual(item.turns, 0 if fail else 3)
                self.assertEqual(item.metrics.counts["disk_resumes"], int(not fail))
                self.assertEqual(item.metrics.counts["resume_fallbacks"], int(fail))
                self.assertIsNone(store.claim(self.follow))

    def test_cancelled_resume_does_not_fallback(self):
        from contextlib import contextmanager
        from threading import Event

        key, store = self.scope()
        opened = []

        @contextmanager
        def connect(timeout, servers, *, resume_id=None):
            opened.append(resume_id)
            yield {"sessionId": resume_id or str(uuid4())}, None, None

        store.save(self.acp, self.mark, 1)
        with warm.lease(key, self.follow, store=store) as (item, _):
            cancelled = Event()
            item.owner = NS(connect=connect, cancelled=cancelled)

            def select(*_):
                cancelled.set()
                raise RuntimeError("cancelled")

            with self.assertRaises(RuntimeError):
                item.start(None, [], 5, "model", None, select)
            self.assertEqual(opened, [self.acp])
        self.assertIsNone(store.claim(self.follow))

    def test_stock_wire(self):
        from unittest.mock import Mock

        from vibe_stock import resume

        caps = {"agentCapabilities": {"sessionCapabilities": {"resume": {}}}}
        call = Mock(return_value={"configOptions": [{}]})
        session = resume.open_session(call, caps, self.home, ["new"], self.acp)
        call.assert_called_once_with(
            "session/resume", sessionId=self.acp, cwd=str(self.home), mcpServers=["new"]
        )
        self.assertEqual(session["sessionId"], self.acp)
        with self.assertRaises(RuntimeError):
            resume.open_session(call, {}, self.home, [], self.acp)
        self.assertEqual(call.call_count, 1)

    def test_crashing_process_consumes_claim(self):
        import subprocess
        import sys

        key, store = self.scope()
        store.save(self.acp, self.mark, 1)
        script = """
import json, os, sys
from pathlib import Path
from vibe_stock.resume import Store
store = Store(Path(sys.argv[1]), bytes.fromhex(sys.argv[2]))
claimed = store.claim(json.loads(sys.argv[3]))
os._exit(10 if claimed else 11)
"""
        import json

        args = [
            sys.executable,
            "-B",
            "-c",
            script,
            str(store.directory),
            key.hex(),
            json.dumps(self.follow),
        ]
        children = [subprocess.Popen(args, cwd=Path(__file__).parent) for _ in range(2)]
        self.assertEqual(sorted(child.wait(timeout=30) for child in children), [10, 11])
        self.assertIsNone(store.claim(self.follow))

    def test_bindings_and_opt_in(self):
        with patch.dict(os.environ, HERMES_VIBE_STOCK_RESUME="true"):
            self.assertIsNone(self.scope()[1])
            self.assertFalse(any(self.home.iterdir()))
        key, store = self.scope()
        store.save(self.acp, self.mark, 1)
        for i in range(len(self.args)):
            old = self.args[i]
            self.args[i] = "different"
            other, cache = self.scope()
            self.assertNotEqual(other, key)
            self.assertIsNone(cache.claim(self.follow))
            self.args[i] = old
        self.assertTrue(store.claim(self.follow))
        self.args[0] = None
        self.assertEqual(self.scope(), (None, None))

    def test_tool_hashes(self):
        store = self.scope()[1]
        call = NS(
            id="secret-id", function=NS(name="secret-name", arguments="secret-args")
        )
        mark = warm.checkpoint(self.prev, "", [call])
        follow = self.prev + [
            {
                "role": "assistant",
                "tool_calls": [{"id": call.id, "function": vars(call.function)}],
            },
            {"role": "tool", "tool_call_id": call.id, "content": "result"},
        ]
        store.save(self.acp, mark, 1)
        self.assertTrue(store.claim(follow))
        store.save(self.acp, mark, 1)
        self.assertNotIn(b"secret-", next(store.directory.iterdir()).read_bytes())
        follow[-1]["tool_call_id"] = "edited"
        self.assertIsNone(store.claim(follow))
        follow[-1]["tool_call_id"] = call.id
        self.assertIsNone(store.claim(follow))

    def test_retention_and_bad_cache(self):
        from vibe_stock import resume

        store = self.scope()[1]
        with patch.object(resume, "LIMIT", 1):
            store.save(self.acp, self.mark, 1)
            self.args[0] = "other"
            second = self.scope()[1]
            second.save(str(uuid4()), self.mark, 1)
            self.assertIsNone(store.claim(self.follow))
            with patch.object(resume, "TTL", 0):
                self.assertIsNone(second.claim(self.follow))
        for acp, turns in [("../bad", 1), (self.acp, 25)]:
            store.save(acp, self.mark, turns)
            self.assertIsNone(store.claim(self.follow))
        next(store.directory.iterdir()).write_bytes(b"not sqlite")
        store.save(self.acp, self.mark, 1)
        self.assertIsNone(store.claim(self.follow))

    def test_compaction_and_edits_burn_claim(self):
        store = self.scope()[1]
        changed = self.follow.copy()
        changed[0] = dict(changed[0], content="edit")
        store.save(self.acp, self.mark, 1)
        self.assertIsNone(store.claim(changed))
        self.assertIsNone(store.claim(self.follow))
        for i in (0, 1):
            changed = self.follow.copy()
            changed[i] = dict(changed[i], content="edit")
            store.save(self.acp, self.mark, 1)
            self.assertIsNone(store.claim(changed))
            self.assertIsNone(store.claim(self.follow))
        changed = self.follow.copy()
        changed[2] = dict(changed[2], content="new request")
        store.save(self.acp, self.mark, 1)
        self.assertEqual(store.claim(changed)[1], changed[-1:])
        self.assertIsNone(store.claim(changed))
        changed = self.follow.copy()
        changed[0] = dict(
            changed[0], content=[{"type": "text", "text": "[CONTEXT SUMMARY]: x"}]
        )
        store.save(self.acp, warm.checkpoint(changed[:1], "secret-answer", []), 1)
        self.assertIsNone(store.claim(changed))
        store.save(self.acp, self.mark, 1)
        self.assertEqual(store.claim(self.follow)[1], self.follow[-1:])

    def test_failed_turn_not_published(self):
        key, store = self.scope()
        for failure in ("cancel", "crash", "compact"):
            with warm.lease(key, self.prev, store=store) as (item, _):
                item.owner = NS(
                    proc=NS(
                        poll=lambda failure=failure: 1 if failure == "crash" else None
                    ),
                    cancelled=NS(is_set=lambda failure=failure: failure == "cancel"),
                )
                item.session = {"sessionId": self.acp}
                item.mark = self.mark
                if failure == "compact":
                    item.metrics.event({"sessionUpdate": "compaction_update"})
            warm.drain()
            self.assertIsNone(store.claim(self.follow))

    def test_idle_only(self):
        key, store = self.scope()
        proc = NS(code=None, poll=lambda: proc.code)
        with warm.lease(key, self.prev, store=store) as (item, _):
            item.owner = NS(proc=proc, cancelled=NS(is_set=lambda: False))
            item.stack.callback(setattr, proc, "code", 0)
            item.session = {"sessionId": self.acp}
            item.mark = self.mark
        self.assertIsNone(store.claim(self.follow))
        warm.drain()
        self.assertEqual(store.claim(self.follow), (self.acp, self.follow[-1:], 1))

    def test_one_shot(self):
        _key, store = self.scope()
        store.save(self.acp, self.mark, 1)
        self.assertEqual(
            self.scope()[1].claim(self.follow), (self.acp, self.follow[-1:], 1)
        )
        self.assertIsNone(store.claim(self.follow))
        self.assertNotIn(
            b"secret-",
            b"".join(f.read_bytes() for f in self.home.rglob("*") if f.is_file()),
        )
