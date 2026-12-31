import argparse
import json
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from agent.chat_completion_helpers import _StreamingCall
from gateway.session_context import _SESSION_ID
from model_tools import get_tool_definitions, handle_function_call
from run_agent import AIAgent

from install import PY, ROOT, VENV
from vibe_stock import diagnostics, profile, warm
from vibe_stock.handoff import Handoff

parser = argparse.ArgumentParser(
    description="Billable Flash read_file probe. Uses real local tool definitions and Vibe subscription."
)
parser.add_argument("--live", choices=["queued", "parked"], required=True)
parser.add_argument(
    "--pair", action="store_true", help="Two parallel file reads in one MCP batch"
)
opts = parser.parse_args()
mode = opts.live
os.environ["HERMES_VIBE_PARK_READS"] = "1" if mode == "parked" else "0"
if not __debug__:
    raise RuntimeError("Run without -O; safety checks required")
agent = AIAgent(
    provider=profile.name,
    model="mistral-5-0-flash",
    base_url=profile.base_url,
    api_key="external_process",
    api_mode="chat_completions",
    acp_command=profile.process_command,
    enabled_toolsets=[],
    quiet_mode=True,
)
thought = []
answer = []
agent.reasoning_callback = thought.append
agent.stream_delta_callback = answer.append

sid = "stock-check-" + str(uuid.uuid4())
_SESSION_ID.set(sid)
tools = get_tool_definitions(quiet_mode=True, skip_tool_search_assembly=True)
print("tools", len(tools), len(Handoff(tools).specs))
with tempfile.TemporaryDirectory(dir=os.getenv("TMPDIR")) as d:
    p = Path(d) / "fixture.txt"
    expected = uuid.uuid4().hex[:12]
    p.write_text(expected)
    c = profile.create_client(acp_cwd=d)
    msgs = [
        {
            "role": "system",
            "content": "Use only Hermes read_file once for this task. After receiving the result return only the code.",
        },
        {
            "role": "user",
            "content": "Call read_file with only path="
            + p.as_posix()
            + " and report the 12 character code inside.",
        },
    ]

    fixtures = {p: expected}
    if opts.pair:
        second = Path(d) / "second.txt"
        fixtures[second] = uuid.uuid4().hex[:12]
        second.write_text(fixtures[second])
        expected = " ".join(fixtures.values())
        msgs[0]["content"] = (
            "Use only Hermes read_file. Request both files concurrently in one batch using Promise.all. Return only the two codes in requested order, separated by one space."
        )
        msgs[1]["content"] = (
            f"Read {p.as_posix()} and {second.as_posix()} in parallel. Each read_file takes only path. Report their codes."
        )

    def turn():
        t = time.monotonic()
        r = c._create_chat_completion(
            model="mistral-5-0-flash",
            messages=msgs,
            tools=tools,
            timeout=90,
            reasoning_effort="low",
            stream=True,
        )
        call = _StreamingCall(agent, {"model": agent.model, "messages": msgs}, None)
        with patch.object(call, "_open_chat_stream", return_value=r):
            m = (
                call._call_chat_completions(call._start_stream_attempt())
                .choices[0]
                .message
            )
        print(
            "channels",
            "".join(thought) == (m.reasoning_content or ""),
            "".join(answer) == (m.content or ""),
        )
        assert "".join(thought) == (m.reasoning_content or "")
        assert "".join(answer) == (m.content or "")
        thought.clear()
        answer.clear()
        print(
            "seconds",
            round(time.monotonic() - t, 3),
            "reason chars",
            len(m.reasoning_content or ""),
            "calls",
            len(m.tool_calls or []),
            "warm",
            diagnostics.snapshot(sid).get("warm_hits"),
        )
        return m

    def meter():
        raw = subprocess.check_output(
            [str(PY), str(ROOT / "usage.py")],
            cwd=d,
            env=dict(os.environ, VIBE_HOME=str(VENV / "profile"), PYTHONPATH=""),
            text=True,
        )
        subscription, b = map(json.loads, raw.strip().splitlines())
        assert subscription["vibe_payg_enabled"] is False
        print(
            "usage",
            b["vibe_budget"]["usage_percentage"],
            b["api_budget"]["usage_percentage"],
        )
        assert (
            b["vibe_budget"]["usage_percentage"] < 99
            and b["api_budget"]["usage_percentage"] == 0
            and all(b[x]["payg_enabled"] is False for x in ("api_budget", "vibe_budget"))
        )
        return b["vibe_budget"]["usage_percentage"]

    try:
        a = meter()
        m = turn()
        held = any(x.parked is not None for x in warm.idle.values())
        print("parked", held)
        b = meter()
        assert (
            held == (mode == "parked")
            and b > a
            and len(m.tool_calls or []) == len(fixtures)
        )
        targets = {}
        records = []
        for call in m.tool_calls:
            f = call.function
            args = json.loads(f.arguments)
            assert f.name == "read_file" and set(args) == {"path"}
            target = Path(args["path"])
            assert (
                target in fixtures
                and target not in targets
                and call.id not in targets.values()
            )
            targets[target] = call.id
            records.append(
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": f.name, "arguments": f.arguments},
                }
            )
        msgs.append({"role": "assistant", "content": m.content, "tool_calls": records})
        order = list(targets)
        if held:
            order.reverse()
        for path in order:
            result = handle_function_call(
                "read_file",
                {"path": str(path)},
                session_id=sid,
                tool_call_id=targets[path],
                enabled_tools=["read_file"],
            )
            assert fixtures[path] in result
            msgs.append(
                {"role": "tool", "tool_call_id": targets[path], "content": result}
            )
        r = turn()
        stats = diagnostics.snapshot(sid)
        print("acp_prompts", stats["acp_prompts"], "input_tokens",
              stats["input_tokens"] if stats["input_reports"] else None,
              "reported_cache_read_tokens",
              stats["cached_read_tokens"] if stats["cached_read_reports"] else None)
        print("exact", r.content.strip() == expected)
        meter()
        assert r.content.strip() == expected
    finally:
        warm.drain()
