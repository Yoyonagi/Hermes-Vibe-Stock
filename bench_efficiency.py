"""Local-only byte counters. --picker starts stock ACP for a prompt-free handshake."""
import argparse
import json
import os
import time
from unittest.mock import patch

from vibe_stock import bridge, profile
from vibe_stock.handoff import Handoff


def audit():
    from model_tools import get_tool_definitions
    from bench_acp import fixture

    for full in (False, True):
        tools = get_tool_definitions(quiet_mode=True, skip_tool_search_assembly=full)
        payload = {"jsonrpc": "2.0", "id": 1,
                   "result": {"tools": list(Handoff(tools).specs.values())}}
        old = json.dumps(payload).encode()
        compact = json.dumps(payload, separators=(",", ":")).encode()
        assert json.loads(old) == json.loads(compact)
        print("full", full, "tools", len(payload["result"]["tools"]),
              "MCP bytes", len(old), len(compact))
    for copies in (1, 4):
        history = fixture()
        history[-1:-1] = [{"role": "tool", "tool_call_id": str(i),
                           "content": "fixture " * 1024} for i in range(copies)]
        sizes = []
        for mode in ("0", "1"):
            with patch.dict(os.environ, HERMES_VIBE_COMPACT_HISTORY=mode):
                doc, blocks = bridge.prepare(history)
                sizes.append(len(doc.encode()) + len(json.dumps(blocks).encode()))
        print("copies", copies, "instructions + cold blocks bytes", *sizes)


def picker():
    import vibe_stock
    from bench_acp import handshake

    # Simulate the five-minute cache after an initial successful enumeration.
    # No stock model selection, credentials or profile settings are changed.
    with patch.object(vibe_stock, "_cache", (time.monotonic() + 300, list(profile.static_models))):
        for mode in ("0", "1"):
            with patch.dict(os.environ, HERMES_VIBE_PICKER_WARM=mode, HERMES_VIBE_PREWARM="1"):
                bridge.drain_spare()
                try:
                    start = time.monotonic()
                    assert profile.picker_catalog(False)
                    picker_s = time.monotonic() - start
                    time.sleep(3)
                    print("prediction", mode, "picker_s", round(picker_s, 3), handshake(0))
                finally:
                    bridge.drain_spare()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--picker", action="store_true")
    if parser.parse_args().picker:
        picker()
    else:
        audit()
