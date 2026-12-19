"""Billable stock automatic compaction test. Up to four large synthetic turns at the native threshold."""

import argparse
import tempfile
import uuid

from gateway.session_context import _SESSION_ID

import bench_vision
from vibe_stock import bridge, diagnostics, warm


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", required=True, action="store_true")
    p.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    sid = "auto-check-" + uuid.uuid4().hex
    secret = uuid.uuid4().hex[:10]
    tok = _SESSION_ID.set(sid)
    with tempfile.TemporaryDirectory() as d:
        bench_vision.d = d
        host = bridge.Client(acp_cwd=d)
        messages = [
            {
                "role": "system",
                "content": "This is a synthetic conversation. Keep the project reference across turns. Respond exactly as requested.",
            }
        ]
        try:
            first = None
            for i in range(4):
                text = (
                    ("Project reference: " + secret + ". " if not i else "")
                    + "Sample "
                    + str(i)
                    + ":"
                    + (" green" * 135000 if i < 3 else "")
                    + "\nReply only OK."
                )
                messages.append({"role": "user", "content": text})
                before = bench_vision.meter()
                try:
                    r = host._create_chat_completion(
                        model="mistral-5-0-flash",
                        messages=messages,
                        tools=[],
                        reasoning_effort="low",
                        timeout=120,
                    )
                finally:
                    after = bench_vision.meter()
                stats = diagnostics.snapshot(sid)
                answer = r.choices[0].message.content.strip()
                messages.append({"role": "assistant", "content": answer})
                print(
                    "turn",
                    i,
                    "exact",
                    answer == "OK",
                    "input",
                    r.usage.prompt_tokens,
                    "active",
                    stats.get("context_used"),
                    "threshold",
                    stats.get("context_size"),
                    "events",
                    stats.get("acp_compactions"),
                    "idle",
                    len(warm.idle),
                )
                if (
                    after <= before
                    or stats.get("context_size") != 400000
                    or answer != "OK"
                ):
                    raise RuntimeError("Unexpected options, meter or answer; stopping")
                if i == 3:
                    assert stats.get("context_drops") or stats.get("acp_compactions")
                    assert (
                        stats.get("warm_hits") == 3
                        and next(iter(warm.idle.values())) is first
                    )
                    print(
                        "same_lease",
                        True,
                        "warm_hits",
                        stats["warm_hits"],
                        "drops",
                        stats.get("context_drops"),
                    )
                    return
                if i == 0:
                    first = next(iter(warm.idle.values()))
                if i < 2 and stats.get("context_used", 0) < (i + 1) * 120000:
                    raise RuntimeError("Active context did not grow; no retry")
                if not warm.idle:
                    raise RuntimeError("Unexpected cold replay; stopping")
            raise RuntimeError("No automatic compaction marker")
        finally:
            warm.drain()
            host.close()
            _SESSION_ID.reset(tok)


if __name__ == "__main__":
    main()
