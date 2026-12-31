import argparse
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import UTC
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Panel(unittest.TestCase):
    def test_two_processes_publish_without_lost_update(self):
        import subprocess
        import sys
        import time
        script = """
import runpy, sys, time
from pathlib import Path
home, key = Path(sys.argv[2]), sys.argv[3]
publish = runpy.run_path(sys.argv[1])["publish"]
class Snapshot(dict):
    panel_key = key * 64
original = publish.__globals__["_read"]
def read(path):
    data = original(path)
    time.sleep(0.35)
    return data
publish.__globals__["_read"] = read
(home / key).touch()
while not (home / 'start').exists():
    time.sleep(.01)
assert publish(Snapshot(turns=1), home)
"""
        workers = [subprocess.Popen([sys.executable, "-IB", "-c", script,
                    ROOT / "vibe_stock/panel.py", self.home, key]) for key in "ab"]
        try:
            deadline = time.monotonic() + 10
            while not all((self.home / key).exists() for key in "ab"):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.01)
            (self.home / "start").touch()
            self.assertEqual([p.wait(10) for p in workers], [0, 0])
            self.assertEqual(set(self.panel.report(self.home)["sessions"]), {k * 64 for k in "ab"})
        finally:
            for p in workers:
                if p.poll() is None:
                    p.kill()
                    p.wait()

    def test_setup_counts_only(self):
        expected = dict(live_reuses=4, disk_resumes=2, cold_starts=1, setup_ms=350,
                        setup_samples=7, history_skipped=44, expired_reads=0,
                        resume_fallbacks=1, acp_prompts=5)
        self.assertEqual(self.panel._counts(dict(expected, prompt="PRIVATE")), expected)

    def test_batch_counts_only(self):
        self.assertEqual(
            self.panel._counts(
                {"parked_batches": 2, "delivered_reads": 5, "tool_args": "private"}
            ),
            {"parked_batches": 2, "delivered_reads": 5},
        )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.panel = load("panel", "vibe_stock/panel.py")
        self.path = self.home / "quota_cache.json"
        self.window = {"label": "Vibe", "used_percent": 80}
        self.provider = {
            "windows": [{"label": "API", "used_percent": 100}, self.window]
        }
        self.data = {
            "fetched_at": "2026-01-01T00:00:00Z",
            "providers": {"vibe": self.provider},
        }

    def read(self, age=0, threshold=20):
        self.path.write_text(json.dumps(self.data))
        return self.panel.allowance(
            self.home, now=1767225600 + age, threshold=threshold
        )

    def test_only_vibe_and_inclusive_threshold(self):
        self.assertTrue(self.read()["low"])
        self.assertFalse(self.read(threshold=19)["low"])
        self.window["used_percent"] = 100
        self.assertFalse(self.read(threshold=None)["low"])
        self.assertTrue(self.read(threshold=0)["low"])
        self.assertEqual(self.read()["remaining"], 0)

    def test_week_and_month_expire_independently(self):
        self.window.update(used_percent=31, reset_at="2026-02-01T00:00:00Z")
        week = dict(label="Vibe weekly", used_percent=95, reset_at="2026-01-01T00:01:00Z")
        self.provider["windows"].append(week)
        result = self.read()
        self.assertEqual(result.get("reset_at"), "2026-02-01T00:00:00+00:00")
        self.assertFalse(result["low"])
        self.assertTrue(result["weekly"]["low"])
        self.assertEqual(result["weekly"]["remaining"], 5)
        self.assertFalse(self.read(threshold=-1)["weekly"]["low"])
        self.assertEqual(self.read(60)["weekly"]["state"], "stale")
        self.assertEqual(self.read(60)["remaining"], 69)
        self.provider["windows"].append(week)
        self.assertFalse(self.read()["weekly"]["low"])

    def test_explicit_probe_snapshot_supplies_week_without_modifying_quota_cache(self):
        import usage

        self.read()
        original = self.path.read_bytes()
        week = dict(name="week", usage_percentage=95, resets_at=None, private="SECRET")
        raw = dict(vibe_budget=dict(included=True, usage_percentage=11, windows=[week]),
                   api_budget=dict(usage_percentage=100), email="SECRET")
        usage.save_panel_cache(self.home, raw, "2026-01-01T00:00:01Z")
        report = self.panel.allowance(self.home, now=1767225602)
        self.assertEqual(report["remaining"], 89)
        self.assertTrue(report["weekly"]["low"])
        self.assertIsNone(report["weekly"]["reset_at"])
        self.assertEqual(self.path.read_bytes(), original)
        cached = (self.home / "vibe-stock-allowance.json").read_text()
        self.assertNotIn("SECRET", cached)
        self.assertNotIn("api_budget", cached)
        self.data["fetched_at"] = "2026-01-01T00:00:02Z"
        self.assertTrue(self.read(3)["weekly"]["low"])
        self.provider["unavailable_reason"] = "no-data"
        self.assertFalse(self.read(3)["weekly"]["low"])
        self.provider.pop("unavailable_reason")
        self.data["fetched_at"] = "2026-01-01T00:00:00Z"
        self.assertFalse(self.read(902)["weekly"]["low"])
        raw["vibe_budget"]["included"] = False
        usage.save_panel_cache(self.home, raw, "2026-01-01T00:00:02Z")
        self.assertIsNone(self.read(3)["remaining"])
        self.assertFalse(self.read(3)["weekly"]["low"])

    def test_older_probe_only_fills_omitted_week(self):
        week = dict(label="Vibe weekly", used_percent=95)
        self.provider["windows"].append(week)
        (self.home / "vibe-stock-allowance.json").write_text(json.dumps(self.data))
        self.data["fetched_at"] = "2026-01-01T00:00:01Z"
        self.provider["windows"] = [self.window]
        self.assertTrue(self.read(2)["weekly"]["low"])
        for rows in ([dict(week, used_percent=None)], [dict(week, reset_at="invalid")],
                     [None], [{"used_percent": 95}], [week, dict(week, label="Vibe week")]):
            with self.subTest(rows=rows):
                self.provider["windows"] = [self.window, *rows]
                self.assertEqual(self.read(2)["weekly"]["state"], "unavailable")

    def test_expiry(self):
        self.assertTrue(self.read(899)["low"])
        self.assertEqual(self.read(901)["state"], "stale")
        self.assertFalse(self.read(901)["low"])
        self.assertFalse(self.read(-10)["low"])
        self.window["reset_at"] = "2026-01-01T00:01:00+00:00"
        self.assertFalse(self.read(61)["low"])
        self.data["fetched_at"] = "not a date"
        self.assertFalse(self.read()["low"])

    def test_bad_cache(self):
        for raw in (None, b"{", b"[]", b"null"):
            if raw:
                self.path.write_bytes(raw)
            self.assertEqual(self.panel.allowance(self.home)["state"], "unavailable")
        for bad in (-1, 101, True, None, "99", float("nan")):
            self.window["used_percent"] = bad
            self.assertIsNone(self.read()["remaining"])
        self.window["used_percent"] = 99
        self.provider["unavailable_reason"] = "secret"
        self.assertNotIn("secret", str(self.read()))
        self.assertFalse(self.read()["low"])
        self.provider.pop("unavailable_reason")
        self.window["label"] = "API"
        self.assertIsNone(self.read()["remaining"])

    def test_status_counts(self):
        diag = load("diagnostics", "vibe_stock/diagnostics.py")
        t = diag.Turn("panel-status")
        t.event({"sessionUpdate": "compaction_update", "status": "completed"})
        t.event({"sessionUpdate": "usage_update", "used": 20, "size": 100})
        t.finish(False)
        self.assertTrue(self.panel.publish(diag.snapshot("panel-status"), self.home))
        self.assertEqual(self.panel.report(self.home)["counts"]["last_compacted"], 1)
        diag.Turn("panel-status").finish(False)
        self.assertNotIn("context_used", diag.snapshot("panel-status"))

    def test_last_prompt_is_not_active_context_or_total(self):
        diag = load("diagnostics", "vibe_stock/diagnostics.py")
        for amount in [200, 357930]:
            turn = diag.Turn("isolated")
            turn.event({"sessionUpdate": "usage_update", "used": 6008, "size": 400000})
            turn.usage({"inputTokens": amount})
            turn.finish(False)
        self.assertTrue(self.panel.publish(diag.snapshot("isolated"), self.home))
        counts = self.panel.report(self.home)["counts"]
        self.assertEqual(counts["last_input_tokens"], 357930)
        self.assertEqual(counts["input_tokens"], 358130)
        self.assertEqual(counts["context_used"], 6008)
        missing = diag.Turn("isolated")
        missing.finish(True)
        self.assertNotIn("last_input_tokens", diag.snapshot("isolated"))

    def test_desktop_metrics(self):
        import shutil
        import subprocess

        if not shutil.which("node"):
            self.skipTest("Node required for desktop rendering")
        diag = load("diagnostics", "vibe_stock/diagnostics.py")
        with patch.object(diag, "clock", side_effect=[0, 0.125, 1, 2]):
            turn = diag.Turn("SECRET")
            turn.event({"sessionUpdate": "usage_update", "used": 20, "size": 80})
            turn.event(
                {"sessionUpdate": "agent_message_chunk", "content": {"text": "x"}}
            )
            turn.usage({"outputTokens": 15, "cachedReadTokens": 0})
            turn.finish(False)
        self.assertTrue(self.panel.publish(diag.snapshot("SECRET"), self.home))
        report = self.panel.report(self.home)
        script = """
        const source = require('fs').readFileSync(process.argv[1], 'utf8');
        const report = JSON.parse(process.argv[2]);
        const render = new Function('jsx', 'useReport',
          source.slice(source.indexOf('const fields'), source.indexOf('export default')) +
          'return Pane({});');
        function rows() {
          const pane = render((type, props)=>({type,...props}), ()=>({query:{}, report, month:{}, week:{}}));
          return Object.fromEntries(pane.children.filter(x=>x.type==='div')
            .map(x=>[x.children[0],x.children[1].children]));
        }
        const full = rows();
        report.counts = {turns:1,usage_reports:1,cached_read_tokens:0,rate_elapsed_ms:0};
        console.log(JSON.stringify([full, rows()]));
        """
        full, legacy = json.loads(
            subprocess.check_output(
                [
                    "node",
                    "-e",
                    script,
                    str(ROOT / "desktop/plugin.js"),
                    json.dumps(report),
                ]
            )
        )
        self.assertEqual(full["Mean first event"], "125 ms")
        self.assertEqual(full["Mean first answer"], "1000 ms")
        self.assertEqual(full["ACP context"], "20 / 80 tokens (25.0%)")
        self.assertEqual(full["Output / turn time"], "7.5 tokens/s")
        self.assertEqual(full["Cache read (tokens)"], 0)
        self.assertEqual(full["Input"], "—")
        for label in (
            "Output / turn time",
            "Cache read (tokens)",
            "ACP context",
            "Mean first answer",
        ):
            self.assertEqual(legacy[label], "—")

    def test_conversation_index(self):
        import hashlib
        diag = load("diagnostics", "vibe_stock/diagnostics.py")
        for sid in ("private-a", "private-b", "private-a"):
            diag.Turn(sid).finish(False)
            self.assertTrue(self.panel.publish(diag.snapshot(sid), self.home))
        report = self.panel.report(self.home)
        self.assertNotIn("private-", self.panel_file().read_text() + json.dumps(report))
        for sid, turns in (("private-a", 2), ("private-b", 1)):
            key = hashlib.sha256(("vibe-panel:" + sid).encode()).hexdigest()
            self.assertEqual(report.get("sessions", {}).get(key, {}).get("counts", {}).get("turns"), turns)
        for i in range(20):
            sid = f"private-{i}"
            diag.Turn(sid).finish(False)
            self.panel.publish(diag.snapshot(sid), self.home)
        report = self.panel.report(self.home)
        self.assertEqual(len(report["sessions"]), 16)
        self.assertNotIn(key, report["sessions"])
        self.assertLess(len(json.dumps(report)), 48000)

    def test_latest_session_export(self):
        diag = load("diagnostics", "vibe_stock/diagnostics.py")
        turn = diag.Turn("SECRET")
        turn.usage({"totalTokens": 12})
        turn.finish(False)
        counts = diag.snapshot("SECRET")
        counts.update(prompt="SECRET", sid=123, input_tokens=True, errors=-1)
        self.assertTrue(self.panel.publish(counts, self.home))
        self.assertNotIn("SECRET", self.panel_file().read_text())
        before = self.panel_file().read_bytes()
        report = self.panel.report(self.home)
        self.assertEqual(self.panel_file().read_bytes(), before)
        self.assertEqual(report["counts"]["turns"], 1)
        self.assertEqual(report["counts"]["total_tokens"], 12)
        for field in ("sid", "input_tokens", "errors", "prompt"):
            self.assertNotIn(field, report["counts"])
        self.panel_file().write_text('{"counts":{"private":123,"turns":"SECRET"}}')
        self.assertEqual(self.panel.report(self.home)["counts"], {})
        with patch("os.replace", side_effect=PermissionError):
            self.assertFalse(self.panel.publish(counts, self.home))
        lock = self.home / (self.panel.FILE + ".lock")
        self.assertEqual(set(self.home.iterdir()), {self.panel_file(), lock})
        self.assertEqual(lock.read_bytes(), b"")

    def panel_file(self):
        return self.home / "vibe-stock-panel.json"

    def test_cli(self):
        import sys
        from types import SimpleNamespace

        companion = load("vibe_panel", "desktop/__init__.py")
        command = {}
        companion.register(SimpleNamespace(register_cli_command=command.update))
        parser = argparse.ArgumentParser()
        command["setup_fn"](parser)
        self.read()
        output = io.StringIO()
        with (
            patch.dict(sys.modules, {"vibe_panel.panel": self.panel}),
            patch.object(self.panel, "_home", return_value=self.home),
            patch("time.time", return_value=1767225600),
            contextlib.redirect_stdout(output),
        ):
            command["handler_fn"](parser.parse_args(["--threshold", "19"]))
        result = json.loads(output.getvalue())
        self.assertEqual(result["schema"], "vibe-panel/1")
        self.assertFalse(result["allowance"]["low"])
        self.assertEqual(result["allowance"]["remaining"], 20)

    def test_real_installed_commands_in_subprocess(self):
        import os
        import shutil
        import subprocess
        import sys

        target = self.home / "plugins/vibe_panel"
        target.mkdir(parents=True)
        (self.home / "plugins/__init__.py").write_text("")
        for name in ("__init__.py", "plugin.yaml"):
            shutil.copy2(ROOT / "desktop" / name, target / name)
        shutil.copy2(ROOT / "vibe_stock/panel.py", target / "panel.py")
        from datetime import datetime

        self.data["fetched_at"] = datetime.now(UTC).isoformat()
        self.path.write_text(json.dumps(self.data))
        probe = (
            "import argparse, os, sys; sys.path.insert(0, os.environ['PYTHONPATH']); import plugins;"
            "from plugins.vibe_panel import setup, show; p = argparse.ArgumentParser();"
            "setup(p); show(p.parse_args([]))"
        )
        env = {
            **os.environ,
            "HERMES_HOME": str(self.home),
            "PYTHONPATH": str(self.home),
            "PYTHONDONTWRITEBYTECODE": "1",
        }

        def execute():
            return subprocess.run(
                [sys.executable, "-I", "-B", "-c", probe],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        result = execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertTrue(value["allowance"]["low"])
        self.assertEqual(value["counts"], {})
        self.assertTrue(self.panel.publish({"turns": 2, "sid": "PRIVATE"}, self.home))
        result = execute()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["counts"], {"turns": 2})
