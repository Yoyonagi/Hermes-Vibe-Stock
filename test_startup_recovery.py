"""Offline ACP startup recovery: real RPC loop, scripted pipes and deadlines."""

import io
import json
import queue
from contextlib import contextmanager
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from vibe_stock import bridge


INIT = {"id": 1, "result": {"agentCapabilities": {"sessionCapabilities": {"resume": {}}}}}
NEW = {"id": 2, "result": {"sessionId": "fresh"}}


class StartupRecovery(TestCase):
    @contextmanager
    def scripted(self, *scripts):
        host = self.host = bridge.Client()
        self.sent = []
        self.waits = []
        self.after_stop = lambda: None

        @contextmanager
        def transport(**kwargs):
            index = len(self.sent)
            self.assertFalse(host._active_processes)
            self.sent.append([])
            proc = Mock(stdin=io.StringIO(), stdout=io.StringIO())
            proc.poll.return_value = None
            inbox = Mock()
            packets = iter(scripts[index])

            def receive(timeout):
                self.waits.append(timeout)
                packet = next(packets)
                if isinstance(packet, type):
                    raise packet
                return packet

            inbox.get.side_effect = receive
            with patch.object(bridge.queue, "SimpleQueue", return_value=inbox):
                try:
                    yield Path(f"acp-{index}"), proc
                finally:
                    self.assertTrue(proc.stdin.closed and proc.stdout.closed)
                    self.assertNotIn(proc, host._active_processes)
                    self.after_stop()

        def record(text, *, file, flush):
            self.sent[-1].append(json.loads(text))

        with (
            patch.object(bridge, "transport", transport),
            patch.object(bridge, "child_env", return_value={"VIBE_HOME": "fixture"}),
            patch.object(bridge, "check_workspace"),
            patch.object(bridge, "print", record, create=True),
            patch.object(bridge, "_stop"),
        ):
            try:
                yield host
            finally:
                host.close()

    def test_new_timeout_reopens_once_before_prompt(self):
        with self.scripted([INIT, queue.Empty], [INIT, NEW, {"id": 3, "result": "ok"}]) as host:
            with host.connect(5) as (session, call, _):
                self.assertEqual(session["sessionId"].token, "1")
                self.assertEqual(call("session/prompt", sessionId="fresh", prompt=[]), "ok")
        self.assertEqual([[p["method"] for p in attempt] for attempt in self.sent], [
            ["initialize", "session/new"], ["initialize", "session/new", "session/prompt"],
        ])
        self.assertTrue(all(0 < wait <= 5 for wait in self.waits))

    def test_second_timeout_is_final(self):
        with self.scripted([INIT, queue.Empty], [INIT, queue.Empty]) as host:
            with self.assertRaisesRegex(TimeoutError, "session/new"), host.connect(5):
                self.fail("unexpected session")
        self.assertEqual(len(self.sent), 2)

    def test_cancel_or_close_during_teardown_prevents_respawn(self):
        for action in ("cancel", "close"):
            with self.subTest(action=action), self.scripted([INIT, queue.Empty]) as host:
                self.after_stop = getattr(host, action)
                with self.assertRaisesRegex(RuntimeError, "Cancelled|closed"), host.connect(5):
                    self.fail("unexpected session")
                self.assertEqual(len(self.sent), 1)

    def test_no_retry_after_request_or_action(self):
        for packet in (
            {"method": "fs/read_text_file", "id": 88},
            {"method": "session/request_permission", "params": {}, "id": 89},
            {"method": "session/update", "params": {"update": {"sessionUpdate": "tool_call"}}},
        ):
            with self.subTest(packet=packet), self.scripted([INIT, packet, queue.Empty]) as host:
                with self.assertRaisesRegex(TimeoutError, "session/new"), host.connect(5):
                    self.fail("unexpected session")
                self.assertEqual(len(self.sent), 1)

    def test_external_mcp_is_not_replayed(self):
        servers = [{"type": "http", "name": "external", "url": "https://example.invalid/mcp"}]
        with self.scripted([INIT, queue.Empty]) as host:
            with self.assertRaises(TimeoutError), host.connect(5, servers):
                self.fail("unexpected session")
            self.assertEqual(len(self.sent), 1)

    def test_only_local_new_deadline_can_retry(self):
        for script, error, resume_id in (
            ([queue.Empty], TimeoutError, None),
            ([INIT, TimeoutError], TimeoutError, None),
            ([INIT, None], RuntimeError, None),
            ([INIT, {"id": 2, "error": {"message": "session/new timeout"}}], RuntimeError, None),
            ([INIT, queue.Empty], TimeoutError, bridge.resume.SessionId("old", "token")),
        ):
            with self.subTest(script=script), self.scripted(script) as host:
                with self.assertRaises(error), host.connect(5, resume_id=resume_id):
                    self.fail("unexpected session")
                self.assertEqual(len(self.sent), 1)

    def test_no_retry_after_yield_even_for_new(self):
        for method in ("session/prompt", "session/set_mode", "session/new"):
            with self.subTest(method=method), self.scripted([INIT, NEW, queue.Empty]) as host:
                with self.assertRaisesRegex(TimeoutError, method), host.connect(5) as (_, call, __):
                    call(method, sessionId="fresh")
                self.assertEqual(len(self.sent), 1)
                self.assertEqual(len(self.sent[0]), 3)

    def test_native_retry_bypasses_spare_and_keeps_local_handoff(self):
        servers = [{"type": "http", "url": "http://127.0.0.1:12345/mcp", "name": "hermes"}]
        with (
            self.scripted([INIT, queue.Empty], [INIT, NEW]) as host,
            patch.object(bridge, "take_spare", return_value=None) as spare,
            patch.object(bridge, "agent_doc") as doc,
        ):
            host.instructions = "fixture"
            doc.return_value.__enter__.return_value.return_value = Path("doc")
            with host.connect(5, servers):
                spare.assert_called_once_with()
                self.assertEqual(doc.call_count, 2)
                for attempt in self.sent:
                    self.assertEqual(attempt[1]["params"]["mcpServers"], servers)
