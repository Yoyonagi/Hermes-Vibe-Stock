"""No inference: wire versions and actual Windows process lifetime."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

from vibe_stock import bridge


class Release(unittest.TestCase):
    def test_startup_breakdown(self):
        import bench_acp
        self.assertEqual(bench_acp.breakdown(10, 11, 14, 14.5, 15, 16), {
            "client_s":1, "lead_s":4, "connect_s":1, "total_s":5,
            "until_initialize_s":0.5, "session_s":0.5, "close_s":1,
        })

    def test_wire_versions(self):
        root = Path(__file__).parent
        for name in ("bridge.py", "handoff.py"):
            text = (root / "vibe_stock" / name).read_text(encoding="utf8")
            self.assertTrue('"version": "0.23.0"' in text, name)
        for folder, version in (("vibe_stock", "0.23.0"), ("desktop", "1.10.0")):
            lines = (root / folder / "plugin.yaml").read_text().splitlines()
            self.assertIn("version: " + version, lines)

    @unittest.skipUnless(os.name == "nt", "Windows Job objects")
    def test_launcher_exit_still_cleans_descendant(self):
        import ctypes as ct
        from ctypes import wintypes as w
        import queue
        import threading

        code = ("import subprocess,sys; p=subprocess.Popen([sys.executable,'-IS',"
                "'-c','import time;time.sleep(20)'],stdout=subprocess.DEVNULL);"
                "print(p.pid,flush=True)")
        proc = bridge._spawn([sys.executable, "-IS", "-c", code],
                             creationflags=subprocess.CREATE_NO_WINDOW,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.stdin.close)
        self.addCleanup(bridge._stop, proc)
        result = queue.Queue()
        threading.Thread(target=lambda: result.put(proc.stdout.readline()), daemon=True).start()
        pid = int(result.get(timeout=5))
        self.assertEqual(proc.wait(timeout=5), 0)
        win = ct.WinDLL("kernel32", use_last_error=True)
        win.OpenProcess.restype = w.HANDLE
        win.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        win.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        win.CloseHandle.argtypes = [w.HANDLE]
        child = win.OpenProcess(0x100000, False, pid)
        self.assertTrue(child)
        self.addCleanup(win.CloseHandle, child)
        self.assertEqual(win.WaitForSingleObject(child, 0), 258)
        bridge._stop(proc)
        self.assertEqual(win.WaitForSingleObject(child, 3000), 0)
