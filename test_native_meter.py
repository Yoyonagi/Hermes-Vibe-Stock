"""Exercise the installed Hermes gateway projection, not a local replica."""

from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

try:
    from agent.compaction import context_breakdown as breakdown
except ImportError:  # Hermes through 1.1.1
    from agent import context_breakdown as breakdown
from gateway import session_usage as gateway

from vibe_stock import bridge, warm


class NativeMeter(TestCase):
    def setUp(self):
        from vibe_stock import diagnostics

        self.enterContext(patch.dict(diagnostics._sessions, clear=True))
        self.enterContext(
            patch.object(
                breakdown,
                "compute_session_context_breakdown",
                breakdown.compute_session_context_breakdown,
            )
        )
        for name in ("usage_stats", "tui_usage"):
            self.enterContext(patch.object(gateway, name, getattr(gateway, name)))
        self.host = bridge.Client()
        self.addCleanup(self.host.close)
        self.comp = NS(
            last_prompt_tokens=430426, context_length=1048576, compression_count=2
        )
        self.agent = NS(
            client=self.host,
            session_id="chat-one",
            model="mistral-5-0-flash",
            provider="vibe-stock",
            session_api_calls=1,
            session_prompt_tokens=987654,
            session_input_tokens=900000,
            session_total_tokens=999999,
            context_compressor=self.comp,
        )

    def test_foreign_renderer_leaves_all_hooks_untouched(self):
        import hermes_cli
        self.enterContext(patch.object(hermes_cli, "__version__", "1.1.2"))
        stats, compute = gateway.usage_stats, breakdown.compute_session_context_breakdown
        with patch.object(gateway, "tui_usage", lambda stats: stats):
            bridge._connect_meter()
            self.assertIs(gateway.usage_stats, stats)
            self.assertIs(breakdown.compute_session_context_breakdown, compute)

    def turn(self, tokens=430426, compact=False, **extras):
        def stream(*args, **kwargs):
            if compact:
                yield {"sessionUpdate": "compaction_update", "status": "completed"}
            yield {"sessionUpdate": "usage_update", "used": 154300, "size": 400000}
            yield {
                "sessionUpdate": "agent_message_chunk",
                "content": {"text": "OK", "type": "text"},
            }
            return {
                "stopReason": "end_turn",
                "usage": {"inputTokens": tokens, "outputTokens": 2},
            }

        def start(item, *args, **kw):
            from unittest.mock import Mock

            item.h = Mock()
            item.h.end.return_value = []
            item.h.calls = []
            item.rpc = stream
            item.session = {"sessionId": "fake"}

        with (
            patch(
                "gateway.session_context._SESSION_ID",
                NS(get=lambda default: "chat-one"),
            ),
            patch.object(warm.Lease, "start", start),
            patch.object(bridge.resume, "scope", return_value=(None, None)),
            patch.object(bridge.panel, "publish"),
        ):
            r = self.host._create_chat_completion(
                model=self.agent.model,
                messages=[{"role": "user", "content": "fixture"}],
                reasoning_effort="low",
                **extras,
            )
            self.assertEqual(r.usage.prompt_tokens, tokens)

    def test_auxiliary_does_not_replace_main(self):
        from agent.auxiliary_client import _relay_aux_call_scope

        from vibe_stock import diagnostics

        self.turn()
        original = diagnostics.snapshot("chat-one")
        with _relay_aux_call_scope((), {"task": "title_generation"}):
            self.turn(13495)
        self.assertEqual(
            gateway.tui_usage(gateway.usage_stats(self.agent))["context_max"], 400000
        )
        self.assertEqual(diagnostics.snapshot("chat-one"), original)
        self.turn(
            13495,
            extra_body={
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "session_title"},
                }
            },
        )
        self.assertEqual(diagnostics.snapshot("chat-one"), original)

    def test_short_lived_request_client(self):
        self.turn()
        self.host.close()
        other = bridge.Client()
        self.addCleanup(other.close)
        self.agent.client = other
        self.assertEqual(
            gateway.tui_usage(gateway.usage_stats(self.agent))["context_used"], 154300
        )
        self.comp.last_prompt_tokens = 500
        self.assertEqual(
            gateway.tui_usage(gateway.usage_stats(self.agent))["context_used"], 500
        )

    def test_live_and_settled_frames(self):
        from gateway.session_results import execution_result
        from gateway.session_settlement_recovery import completion_payload

        self.turn()
        captured = {}
        frames = []
        token = execution_result.set(captured)
        try:
            gateway.publish_usage(
                NS(_publish_execution=lambda topic, data: frames.append((topic, data))),
                self.agent,
                record=True,
            )
        finally:
            execution_result.reset(token)
        self.assertEqual(frames[0][0], "session.usage")
        final = completion_payload(
            {"admission_id": "fixture", "request_id": "r"},
            {"outcome": "completed"},
            "OK",
            captured,
        )
        self.assertEqual(final["usage"]["context_used"], 154300)
        self.assertEqual(final["usage"], frames[0][1]["usage"])
        self.assertEqual(final["usage"]["context_max"], 400000)

    def test_stale_after_idle(self):
        self.turn()
        import time

        with patch.object(
            bridge.time, "monotonic", return_value=time.monotonic() + 86401
        ):
            self.assertEqual(
                gateway.tui_usage(gateway.usage_stats(self.agent))["context_used"],
                430426,
            )

    def test_confirmed_compaction_display_only(self):
        for compact, expected in [(False, 2), (True, 3), (False, 3)]:
            self.turn(compact=compact)
            stats = gateway.usage_stats(self.agent)
            self.assertEqual(gateway.tui_usage(stats)["compressions"], expected)
            self.assertEqual(stats["compression_count"], 2)
            self.assertEqual(self.comp.compression_count, 2)

    def test_previous_adapter_hot_upgrade(self):
        original = gateway.usage_stats

        def old(agent):
            return original(agent)

        vars(old)["_vibe_meter_v1"] = True
        original_render = gateway.tui_usage

        def legacy_render(stats):
            return original_render(stats)

        vars(gateway).update(usage_stats=old, tui_usage=legacy_render)
        self.turn()
        self.assertEqual(
            gateway.tui_usage(gateway.usage_stats(self.agent)).get("context_max"),
            400000,
        )

    @patch(
        "agent.system_prompt.build_system_prompt_parts",
        return_value={"stable": "fixture"},
    )
    def test_desktop_breakdown(self, _parts):
        original = breakdown.compute_session_context_breakdown(self.agent, [])
        self.turn()
        visible = breakdown.compute_session_context_breakdown(self.agent, [])
        self.assertEqual(
            (
                visible["context_used"],
                visible["context_max"],
                visible["context_percent"],
            ),
            (154300, 400000, 39),
        )
        for k in ("categories", "estimated_total", "prompt_cache"):
            self.assertEqual(visible[k], original[k])
        with patch.object(self.agent, "provider", "other"):
            self.assertEqual(
                breakdown.compute_session_context_breakdown(self.agent, []), original
            )

    def test_gateway_meter(self):
        self.turn()
        stats = gateway.usage_stats(self.agent)
        frame = gateway.usage_frame(stats)["usage"]
        self.assertEqual(
            (frame["context_used"], frame["context_max"], frame["context_percent"]),
            (154300, 400000, 39),
        )
        self.assertEqual((frame["prompt"], frame["total"]), (987654, 999999))
        self.assertEqual(self.comp.last_prompt_tokens, 430426)
        self.assertEqual(self.comp.context_length, 1048576)
        self.assertEqual(
            gateway.snapshot_usage(
                NS(sessions={}), NS(session_id="chat-one"), self.agent
            )["context_used"],
            154300,
        )

    def test_wire_and_projection_isolation(self):
        import json
        import os
        import pickle

        self.turn()
        original = gateway.usage_stats
        bridge._connect_meter()
        self.assertIs(gateway.usage_stats, original)
        stats = gateway.usage_stats(self.agent)
        self.assertEqual(stats["last_prompt_tokens"], 430426)
        self.assertEqual(stats["context_length"], 1048576)
        self.assertEqual(
            json.loads(json.dumps(gateway.usage_frame(stats)))["usage"]["context_used"],
            154300,
        )
        self.assertTrue(pickle.dumps(stats))
        self.assertEqual(stats.__reduce__(), (dict, (dict(stats),)))
        for attr, value in [
            ("session_id", "other"),
            ("provider", "other"),
            ("model", "other"),
            ("_fallback_activated", True),
        ]:
            with patch.object(self.agent, attr, value, create=True):
                self.assertEqual(
                    gateway.tui_usage(gateway.usage_stats(self.agent))["context_used"],
                    430426,
                )
        with patch.dict(os.environ, HERMES_VIBE_NATIVE_METER="0"):
            self.assertEqual(
                gateway.tui_usage(gateway.usage_stats(self.agent))["context_used"],
                430426,
            )
        self.host.cancel()
        self.assertEqual(
            gateway.tui_usage(gateway.usage_stats(self.agent))["context_used"], 430426
        )
