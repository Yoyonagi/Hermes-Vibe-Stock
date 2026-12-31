"""Run with Hermes Python -P, PYTHONPATH=<Hermes root>;<provider checkout>.
Default: local synthetic replay. --startup: official ACP session without prompts.
--live: one subscription prompt; --follow: additional prompt on saved session.
Never print transcripts, responses, raw errors or session IDs.
"""

import argparse
import base64
import json
import statistics
import time
from pathlib import Path

from vibe_stock import bridge as b
from vibe_stock import profile

clock = time.perf_counter


def fixture(vision=False):
    messages = [{"role": "system", "content": "Answer briefly."}]
    for i in range(50):
        messages.extend(
            [
                {"role": "user", "content": f"Question {i}?"},
                {"role": "assistant", "content": f"Answer {i}."},
            ]
        )
    if vision:
        data = base64.b64encode(bytes(range(256)) * 1024).decode()
        image = {"type": "image_url", "image_url": "data:image/png;base64," + data}
        messages.append({"role": "user", "content": [image, image, image]})
    else:
        messages.append({"role": "user", "content": "Summarize."})
    return messages


def replay(vision, n):
    messages = fixture(vision)
    samples = []
    for _ in range(n + 1):
        t = clock()
        _, blocks = b.prepare(messages)
        samples.append((clock() - t) * 1000)
    return {
        "prepare_ms": statistics.median(samples[1:]),
        "block_bytes": len(
            json.dumps(blocks, ensure_ascii=False, separators=(",", ":")).encode()
        ),
        "images": sum(x["type"] == "image" for x in blocks),
    }


def breakdown(start, client, request, initialized, ready, closed):
    return dict(client_s=client-start, lead_s=request-start, connect_s=ready-request,
                total_s=ready-start, until_initialize_s=initialized-request,
                session_s=ready-initialized, close_s=closed-ready)


def handshake(lead):
    # Instrument the benchmark process only; never record payloads or session IDs.
    from unittest.mock import patch
    opening = b.resume.open_session
    stamps = []

    def timed_open(*args, **kwargs):
        stamps.append(clock())
        return opening(*args, **kwargs)

    start = clock()
    client = profile.create_client(acp_cwd=None)
    created = clock()
    client.instructions = "Synthetic ACP startup measurement."
    if lead:
        time.sleep(max(0, lead - (clock() - start)))
    with patch.object(b.resume, "open_session", timed_open):
        request = clock()
        with client.connect(45) as (session, _, __):
            ready = clock()
            assert session["modes"]["currentModeId"] == "ask"
        closed = clock()
    return breakdown(start, created, request, stamps[0], ready, closed)


def conversation(turn, code):
    """Stop on any wrong answer, never publish model text or fixture values."""
    messages = fixture()
    messages[1]["content"] = f"Remember project code {code}."
    messages[2]["content"] = "Noted."
    report = []
    for question in ("What was the project code?", "Repeat the code.",
                     "What code did I give at the start?"):
        messages[-1]["content"] = question + " Reply with only the exact code."
        answer, first, elapsed, usage = turn(messages)
        exact = answer == code
        report.append({"exact": exact, "answer_s": first, "total_s": elapsed,
                       "input_tokens": usage.get("inputTokens"),
                       "output_tokens": usage.get("outputTokens")})
        if not exact:
            break
        messages.extend([{"role": "assistant", "content": answer},
                         {"role": "user", "content": ""}])
    return report


def allowance(raw):
    subscription, budgets = map(json.loads, raw.strip().splitlines())
    vibe, api = budgets["vibe_budget"], budgets["api_budget"]
    if (subscription["vibe_payg_enabled"] is not False
            or subscription.get("api_payg_enabled", False) is not False
            or any(row["payg_enabled"] is not False for row in (vibe, api))
            or api["usage_percentage"] != 0 or not 0 <= vibe["usage_percentage"] < 99):
        raise RuntimeError("Unexpected billing state; stopped")
    return vibe["usage_percentage"]


def live_conversation():
    import os
    import subprocess
    from uuid import uuid4
    from gateway.session_context import _SESSION_ID
    from install import PY, ROOT, VENV

    def meter():
        return allowance(subprocess.check_output(
            [str(PY), str(ROOT / "usage.py")], cwd=ROOT, timeout=40,
            env=dict(os.environ, VIBE_HOME=str(VENV / "profile"), PYTHONPATH=""),
            text=True, stderr=subprocess.DEVNULL))

    previous = meter()
    sid = "conversation-bench-" + str(uuid4())
    token = _SESSION_ID.set(sid)

    def turn(messages):
        nonlocal previous
        parts, first, usage = [], None, {}
        start = clock()
        client = profile.create_client(acp_cwd=None)
        for event in client.events("mistral-5-0-flash", messages, "low", 90, [], None,
                                   stream_tool_text=True):
            if event["sessionUpdate"] == "agent_message_chunk":
                content = event.get("content")
                if isinstance(content, dict) and content.get("text"):
                    if first is None:
                        first = clock() - start
                    parts.append(content["text"])
            elif event["sessionUpdate"] == "done":
                usage = event["result"].get("usage") or {}
        elapsed = clock() - start
        current = meter()
        if current <= previous:
            raise RuntimeError("No subscription change; stopped")
        previous = current
        return "".join(parts).strip(), first, elapsed, usage

    try:
        report = conversation(turn, uuid4().hex[:10])
        stats = b.diagnostics.snapshot(sid)
        return {"turns": report, "warm_hits": stats.get("warm_hits", 0),
                "disk_resumes": stats.get("disk_resumes", 0)}
    finally:
        _SESSION_ID.reset(token)
        b.warm.drain()


def live(args):
    from uuid import UUID, uuid4

    from gateway.session_context import _SESSION_ID

    sid = "vibe-bench-" + str(UUID(args.ticket) if args.ticket else uuid4())
    token = _SESSION_ID.set(sid)
    sep = "═" * 46
    fact = "Favorite color: indigo."
    system = f"Always begin with Captain. Answer in English.\n\n{sep}\nUSER PROFILE (who the user is) [1% — {len(fact)}/8,000 chars]\n{sep}\n{fact}\n\nUse one short line."
    messages = [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": "What is my favorite color? Reply exactly as two words: title then color.",
        },
    ]
    if args.follow:
        messages.extend(
            [
                {"role": "assistant", "content": "Captain indigo"},
                {"role": "user", "content": "Repeat your last answer exactly."},
            ]
        )
    tools = []
    if args.tool:
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "read_fixture",
                    "description": "Read the synthetic fixture by number.",
                    "parameters": {
                        "type": "object",
                        "properties": {"number": {"type": "integer"}},
                        "required": ["number"],
                    },
                },
            }
        ]
        messages[-1]["content"] = (
            "Call read_fixture once for number 42. Do not invent a result."
        )
    answer = []
    first = None
    thought = None
    usage = {}
    tool_ok = None
    started = clock()
    client = profile.create_client(acp_cwd=None)
    created = clock()
    if args.lead:
        time.sleep(args.lead)
    t = clock()
    try:
        for event in client.events(
            args.model,
            messages,
            "low",
            90,
            tools,
            "required" if tools else None,
            stream_tool_text=True,
        ):
            kind = event["sessionUpdate"]
            content = event.get("content")
            text = content.get("text", "") if isinstance(content, dict) else ""
            if kind == "agent_message_chunk" and text and not tools:
                first = first or clock() - t
                answer.append(text)
            if kind == "agent_thought_chunk" and text:
                thought = thought or clock() - t
            if kind == "done":
                usage = event["result"].get("usage") or {}
                calls = event["handoff"]
                if tools:
                    tool_ok = (
                        len(calls) == 1
                        and calls[0].function.name == "read_fixture"
                        and json.loads(calls[0].function.arguments) == {"number": 42}
                    )
        elapsed = clock() - t
        text = "".join(answer).strip()
        counts = b.diagnostics.snapshot(sid)
        return {
            "client_s": created - started,
            "lead_s": t - started,
            "answer_from_start_s": None if first is None else first + (t - started),
            "answer_s": first,
            "thought_s": thought,
            "total_s": elapsed,
            "title": text.startswith("Captain") if not tools else None,
            "memory": "indigo" in text.lower() if not tools else None,
            "exact": text == "Captain indigo",
            "tool_call": tool_ok,
            "tokens_per_total_s": usage["outputTokens"] / elapsed
            if "outputTokens" in usage
            else None,
            "usage": {
                k: usage.get(k)
                for k in ("cachedReadTokens", "inputTokens", "outputTokens")
            },
            "warm_hits": counts.get("warm_hits"),
            "disk_resumes": counts.get("disk_resumes"),
            "resume_fallbacks": counts.get("resume_fallbacks"),
        }
    finally:
        b.warm.drain()
        _SESSION_ID.reset(token)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--startup", action="store_true")
    modes.add_argument("--live", action="store_true")
    modes.add_argument("--live-conversation", action="store_true",
                       help="Up to three billable Flash turns on synthetic history")
    p.add_argument("--lead", type=float, default=0)
    p.add_argument("--model", default="mistral-5-0-flash")
    p.add_argument("--ticket")
    p.add_argument("--follow", action="store_true")
    p.add_argument("--tool", action="store_true")
    args = p.parse_args()
    if args.follow and (not args.ticket or args.tool):
        p.error("follow requires a matching --ticket and no --tool")
    if args.live_conversation:
        if args.ticket or args.tool or args.lead or args.model != "mistral-5-0-flash":
            p.error("--live-conversation accepts no overrides")
        result = live_conversation()
    elif args.live:
        result = live(args)
    elif args.startup:
        result = handshake(args.lead)
    else:
        result = {"text": replay(False, 31), "duplicates": replay(True, 31)}
    result["version"] = next(
        x.split(":")[1].strip()
        for x in Path(b.__file__).with_name("plugin.yaml").read_text().splitlines()
        if x.startswith("version:")
    )
    print(json.dumps(result))


if __name__ == "__main__":
    main()
