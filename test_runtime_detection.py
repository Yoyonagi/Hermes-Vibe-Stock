"""Offline coverage of the profile-scoped runtime update check."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vibe_stock import panel


class RuntimeDetection(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clock = self.enterContext(patch('time.time', return_value=1800000000))
        self.https = self.enterContext(patch('http.client.HTTPSConnection'))
        self.client = self.https.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200

    def test_passive(self):
        self.assertTrue(hasattr(panel, 'runtime_report'))
        self.assertEqual(panel.runtime_report(self.home), {
            'pin': '3.2.10', 'latest': None, 'state': 'unchecked', 'checked': None,
        })
        self.https.assert_not_called()
        self.assertEqual(list(self.home.iterdir()), [])

    def version(self, value):
        self.response.read.return_value = json.dumps({'info': {'version': value}}).encode()

    def test_numeric_comparison_and_fixed_request(self):
        for version, state in [('3.2.9', 'current'), ('3.2.10', 'current'), ('3.10.0', 'newer')]:
            with self.subTest(version=version):
                self.version(version)
                report = panel.runtime_report(self.home, refresh=True)
                self.assertEqual(report, {'pin': '3.2.10', 'latest': version,
                                          'checked': self.clock(), 'state': state})
                self.assertEqual(self.https.call_args.args, ('pypi.org',))
                self.assertTrue(0 < self.https.call_args.kwargs['timeout'] <= 5)
                self.client.request.assert_called_with('GET', '/pypi/mistral-vibe/json')
                self.client.close.assert_called()

    def test_untrusted_response(self):
        for status, raw in [(302, b'{"info":{"version":"9.0.0"}}'), (200, b'[]'),
                            (200, b'{"info":{"version":"3.4.0rc1"}}'), (200, b'bad')]:
            with self.subTest(raw=raw), tempfile.TemporaryDirectory() as home:
                self.response.status = status
                self.response.read.return_value = raw
                self.client.reset_mock()
                result = panel.runtime_report(home, refresh=True)
                self.assertEqual(result['state'], 'unavailable')
                self.assertIsNone(result['latest'])
                self.client.request.assert_called_once()

    def test_scoped_cache_and_expiry(self):
        self.version('3.2.11')
        fresh = panel.runtime_report(self.home, refresh=True)
        self.clock.return_value += 86399
        self.assertEqual(panel.runtime_report(self.home), fresh)
        with tempfile.TemporaryDirectory() as other:
            self.assertEqual(panel.runtime_report(other)['state'], 'unchecked')
        self.clock.return_value += 1
        self.assertEqual(panel.runtime_report(self.home), dict(fresh, state='stale'))
        self.https.assert_called_once()

    def test_failure_backoff(self):
        self.client.request.side_effect = TimeoutError('private marker')
        failed = panel.runtime_report(self.home, refresh=True)
        self.assertEqual(failed, {'pin': '3.2.10', 'latest': None, 'checked': self.clock(),
                                  'state': 'unavailable'})
        self.clock.return_value += 899
        self.assertEqual(panel.runtime_report(self.home, refresh=True), failed)
        self.https.assert_called_once()
        self.assertNotIn('private marker', next(self.home.iterdir()).read_text())
        self.clock.return_value += 1
        self.assertEqual(panel.runtime_report(self.home)['state'], 'stale')
        self.client.request.side_effect = None
        self.version('4.0.0')
        self.assertEqual(panel.runtime_report(self.home, refresh=True)['state'], 'newer')

    def test_bad_cache(self):
        cache = self.home / 'vibe-stock-runtime.json'
        for checked, version in [(True, '4.0.0'), (self.clock() + 1, '4.0.0'),
                                 (self.clock(), 'private marker')]:
            cache.write_text(json.dumps({'checked': checked, 'latest': version}))
            self.assertEqual(panel.runtime_report(self.home)['state'], 'unchecked')
        self.https.assert_not_called()

    def test_replace_failure_keeps_previous_cache(self):
        self.version('3.2.10')
        saved = panel.runtime_report(self.home, refresh=True)
        self.version('4.0.0')
        with patch('os.replace', side_effect=PermissionError):
            self.assertEqual(panel.runtime_report(self.home, refresh=True)['state'], 'newer')
        self.assertEqual(panel.runtime_report(self.home), saved)
        self.assertEqual(len(list(self.home.iterdir())), 1)
