import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from vibe_stock import resume, warm


def turn(key, history, *, parked=False, store=None, cleanup=None):
    with warm.lease(key, history, store=store) as (item, tail):
        if not tail:
            proc = SimpleNamespace(status=None)
            proc.poll = lambda: proc.status
            item.owner = SimpleNamespace(proc=proc, cancelled=threading.Event())
            item.stack.callback(setattr, proc, "status", 0)
            if cleanup:
                item.stack.callback(cleanup)
            item.session = {"sessionId": key}
        if parked:
            item.h = Mock()
            item.owner.cancel = item.owner.cancelled.set
            item.parked = (None, None)
        item.mark = warm.checkpoint(history, "ok", [])
    history.extend(
        [{"role": "assistant", "content": "ok"}, {"role": "user", "content": "next"}]
    )
    return item


class Pressure(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ, HERMES_VIBE_ADAPTIVE_WARM="0", HERMES_VIBE_ASYNC_RETIRE="0"
            )
        )
        self.addCleanup(warm.drain)

    def test_hot_grace_is_opt_in_bounded_and_not_for_parked(self):
        for mode, expected in [("0", 120), ("1", 240)]:
            os.environ["HERMES_VIBE_ADAPTIVE_WARM"] = mode
            history = []
            for i in range(5):
                item = turn(mode, history)
                self.assertEqual(item.timer.interval, expected if i >= 2 else 120)
            self.assertEqual(turn(mode, history, parked=True).timer.interval, 15)

    def test_hot_gets_one_second_chance_not_permanent_residency(self):
        os.environ["HERMES_VIBE_ADAPTIVE_WARM"] = "1"
        history = []
        for _ in range(3):
            turn("hot", history)
        for key in "abc":
            turn(key, [])
        self.assertEqual(set(warm.idle), {"hot", "b", "c"})
        turn("d", [])
        self.assertEqual(set(warm.idle), {"b", "c", "d"})

    def test_one_worker_backpressure_and_drain(self):
        os.environ["HERMES_VIBE_ASYNC_RETIRE"] = "1"
        entered, release, done = (threading.Event() for _ in range(3))

        def slow():
            entered.set()
            release.wait(2)
            done.set()

        turn("a", [], cleanup=slow)
        caller = threading.current_thread()
        callers = []
        turn("b", [], cleanup=lambda: callers.append(threading.current_thread()))
        turn("c", [])
        try:
            turn("d", [])
            self.assertTrue(entered.wait(1))
            self.assertFalse(done.is_set())
            turn("e", [])
            self.assertEqual(callers, [caller])
            drain = threading.Thread(target=warm.drain)
            drain.start()
            drain.join(0.05)
            self.assertTrue(drain.is_alive())
        finally:
            release.set()
        drain.join(2)
        self.assertFalse(drain.is_alive())
        self.assertTrue(done.is_set())
        self.assertFalse(warm.idle)

    def test_new_claim_suppresses_retiring_ticket(self):
        os.environ["HERMES_VIBE_ASYNC_RETIRE"] = "1"
        store = Mock(key="a")
        store.claim.return_value = None
        release = threading.Event()
        turn("a", [], store=store, cleanup=lambda: release.wait(2))
        try:
            for k in "bcd":
                turn(k, [])
            with warm.lease("a", [], store=store):
                pass
        finally:
            release.set()
            warm.drain()
        store.save.assert_not_called()

    def test_out_of_order_completion_cannot_replace_newer_session(self):
        os.environ["HERMES_VIBE_ASYNC_RETIRE"] = "1"
        store = Mock(key="a")
        store.claim.return_value = None
        with warm.lease("a", [], store=store) as (first, _):
            first.mark = warm.checkpoint([], "stale", [])
            first.owner = Mock()
            first.owner.proc.poll.return_value = None
            second = turn("a", [], store=store)
        self.assertIs(warm.idle["a"], second)
        store.save.assert_not_called()
        warm.drain()
        store.save.assert_called_once_with("a", second.mark, 1)

    def test_drain_releases_parked_without_waiting_for_worker(self):
        os.environ["HERMES_VIBE_ASYNC_RETIRE"] = "1"
        release = threading.Event()
        turn("slow", [], cleanup=lambda: release.wait(3))
        waiter = turn("park", [], parked=True)
        turn("a", [])
        turn("b", [])
        drain = threading.Thread(target=warm.drain)
        drain.start()
        try:
            self.assertTrue(waiter.owner.cancelled.wait(1))
        finally:
            release.set()
            drain.join(2)

    def test_worker_start_failure_falls_back_to_caller(self):
        os.environ["HERMES_VIBE_ASYNC_RETIRE"] = "1"
        closed = []
        for key in "abc":
            turn(key, [], cleanup=lambda: closed.append(threading.current_thread()))
        start = threading.Thread.start

        def fail_worker(thread):
            if isinstance(thread, threading.Timer):
                return start(thread)
            raise RuntimeError("no threads")

        with patch.object(threading.Thread, "start", fail_worker):
            turn("d", [])
        self.assertEqual(closed, [threading.current_thread()])
        self.assertEqual(set(warm.idle), set("bcd"))

    def test_real_ticket_survives_only_for_latest_generation(self):
        os.environ["HERMES_VIBE_ASYNC_RETIRE"] = "1"
        directory = self.enterContext(tempfile.TemporaryDirectory())
        key = warm.digest("test")
        store = resume.Store(Path(directory), key)
        release = threading.Event()
        history = [{"role": "user", "content": "start"}]
        old = turn(key, history.copy(), store=store, cleanup=lambda: release.wait(3))
        old.session["sessionId"] = str(uuid4())
        try:
            for k in "abc":
                turn(k, [])
            current = turn(key, history, store=store)
            current.session["sessionId"] = str(uuid4())
            warm.expire(key, current, current.turns)
            current.timer.cancel()
        finally:
            release.set()
            warm.drain()
        self.assertEqual(store.claim(history), (current.session["sessionId"], history[-1:], 1))
        self.assertIsNone(store.claim(history))
