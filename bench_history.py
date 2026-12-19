"""Synthetic history replay and follow-up. Explicit live flag; large subscription prompt."""

import argparse
import tempfile
import time
import uuid

from gateway.session_context import _SESSION_ID

import bench_vision
from vibe_stock import bridge, diagnostics, warm


def history(n, unseen=False):
    tags = [uuid.uuid4().hex[:8] for _ in range(3)]
    messages = [
        {
            "role": "system",
            "content": "Answer the current user from the supplied history. Return only the requested codes, separated by one space.",
        }
    ]
    for i in range(100):
        row = " green" * n
        if i == 0:
            row = "First code: " + tags[0] + "." + row
        if unseen and i == 35:
            tags.append(uuid.uuid4().hex[:8])
            row = "Cabinet reference: " + tags[-1] + "." + row
        if i == 50:
            row = "Middle code: " + tags[1] + "." + row
        if i == 99:
            row += " Last code: " + tags[2] + "."
        messages.extend(
            [
                {"role": "user", "content": row},
                {"role": "assistant", "content": "Noted."},
            ]
        )
    messages.append(
        {
            "role": "user",
            "content": "Give the first, middle and last codes in order, just three values.",
        }
    )
    return messages, tags


def main(*, unseen=False):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", choices=["small", "large", "boundary"], required=True)
    args = p.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    messages, tags = history(
        {"small": 150, "large": 3500, "boundary": 4050}[args.live], unseen
    )
    sid = "history-check-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory() as d:
        bench_vision.d = d
        token = _SESSION_ID.set(sid)
        host = bridge.Client(acp_cwd=d)
        try:
            for index in range(2):
                before = bench_vision.meter()
                t = time.monotonic()
                try:
                    r = host._create_chat_completion(
                        model="mistral-5-0-flash",
                        messages=messages,
                        reasoning_effort="low",
                        timeout=180,
                    )
                finally:
                    print("elapsed", round(time.monotonic() - t, 2))
                    after = bench_vision.meter()
                answer = r.choices[0].message.content.strip()
                stats = diagnostics.snapshot(sid)
                exact = answer == (tags[3] if index and unseen else " ".join(tags[:3]))
                print(
                    "exact",
                    exact,
                    "input",
                    r.usage.prompt_tokens,
                    {
                        k: stats.get(k)
                        for k in (
                            "context_used",
                            "context_size",
                            "acp_compactions",
                            "warm_hits",
                        )
                    },
                )
                if args.live == "boundary":
                    if not exact or after <= before:
                        raise RuntimeError("Boundary mismatch")
                    return
                if not exact or after <= before or (index == 0 and not warm.idle):
                    raise RuntimeError("Unexpected replay or meter result; no retry")
                messages.extend(
                    [
                        {"role": "assistant", "content": answer},
                        {
                            "role": "user",
                            "content": "What was the cabinet reference? Reply only its value."
                            if unseen
                            else "Repeat those codes reversed, last to first.",
                        },
                    ]
                )
                if not unseen:
                    tags.reverse()
            assert stats.get("warm_hits") == 1
        finally:
            warm.drain()
            host.close()
            _SESSION_ID.reset(token)


if __name__ == "__main__":
    main()
