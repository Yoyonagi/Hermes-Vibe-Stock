"""Billable stock /compact test. Uses only synthetic history and an isolated store."""

import argparse
import tempfile
import uuid
from pathlib import Path

import bench_vision
from vibe_stock import bridge, diagnostics, resume, warm


def prompt(item, text):
    it = item.rpc(
        "session/prompt",
        sessionId=item.session["sessionId"],
        prompt=[{"type": "text", "text": text}],
    )
    answer = []
    completed = False
    while True:
        try:
            event = next(it)
        except StopIteration as end:
            assert end.value.get("stopReason") == "end_turn"
            return "".join(answer).strip(), completed
        item.metrics.event(event)
        if event.get("sessionUpdate") == "agent_message_chunk":
            answer.append(event["content"]["text"])
        if (
            event.get("sessionUpdate") == "tool_call_update"
            and event.get("title") == "Compacted conversation history"
            and event.get("status") == "completed"
        ):
            completed = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    sid = uuid.uuid4().hex
    key = warm.digest(sid)
    secret = uuid.uuid4().hex[:12]
    text = (
        "Remember the exact project reference "
        + secret
        + " for the next turn. Respond only OK."
    )
    messages = [{"role": "user", "content": text}]
    with tempfile.TemporaryDirectory() as d:
        bench_vision.d = d
        store = resume.Store(Path(d) / "tickets", key)
        before = bench_vision.meter()
        with warm.lease(key, messages, sid=sid, store=store) as (item, _):
            owner = item.owner = bridge.Client(acp_cwd=d)
            owner.instructions = (
                "Synthetic reference retention test. Answer only as requested."
            )
            item.start(owner, [], 120, "mistral-5-0-flash", "low", bridge.select)
            answer, _ = prompt(item, text)
            after = bench_vision.meter()
            assert after > before and answer == "OK"
            item.mark = warm.checkpoint(messages, answer, [])
            _, done = prompt(
                item, "/compact Preserve the exact project reference for the next turn."
            )
            print("stock_compact_completed", done)
            assert done and bench_vision.meter() > after
        try:
            assert done and warm.idle.get(key) is item and owner.proc.poll() is None
            follow = messages + [
                {"role": "assistant", "content": answer},
                {
                    "role": "user",
                    "content": "What is my project reference? Return only its exact value.",
                },
            ]
            assert store.claim(follow) is None
            before = bench_vision.meter()
            with warm.lease(key, follow, sid=sid, store=store) as (same, tail):
                assert same is item and tail == follow[-1:]
                reply, _ = prompt(same, tail[0]["content"])
                print(
                    "same_child",
                    same.owner is owner,
                    "only_new_message",
                    len(tail) == 1,
                    "exact",
                    reply == secret,
                )
                assert reply == secret
            stats = diagnostics.snapshot(sid)
            print(
                "confirmed", stats["acp_compactions"], "warm_hits", stats["warm_hits"]
            )
            assert stats["acp_compactions"] == stats["warm_hits"] == 1
        finally:
            warm.drain()
            bench_vision.meter()


if __name__ == "__main__":
    main()
