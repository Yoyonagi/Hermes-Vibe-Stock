"""Exercise Hermes managed stream interruption against a real stock ACP child."""

import argparse
import tempfile
import time
import uuid
from types import SimpleNamespace

from agent.chat_completion_helpers import _StreamingCall
from gateway.session_context import _SESSION_ID

import bench_vision
from vibe_stock import bridge, warm


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--live",
        action="store_true",
        required=True,
        help="One billable Flash prompt; cancel on first streamed text",
    )
    p.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    with tempfile.TemporaryDirectory() as d:
        bench_vision.d = d
        bench_vision.meter()
        token = _SESSION_ID.set("stop-check-" + uuid.uuid4().hex)
        host = bridge.Client(acp_cwd=d)
        try:
            stream = host.chat.completions.create(
                model="mistral-5-0-flash",
                messages=[
                    {
                        "role": "user",
                        "content": "Explain the differences between eight types of cloud formations in a numbered list.",
                    }
                ],
                reasoning_effort="low",
                stream=True,
                timeout=60,
            )
            for chunk in stream:
                if chunk.choices and (
                    chunk.choices[0].delta.content
                    or chunk.choices[0].delta.reasoning_content
                ):
                    break
            else:
                raise RuntimeError("No stream event before completion")
            owner = stream.owner
            assert owner and owner.proc.poll() is None
            t = time.monotonic()
            _StreamingCall._close_managed_stream(
                SimpleNamespace(managed_stream_holder={"stream": stream})
            )
            owner.proc.wait(timeout=5)
            print(
                "stopped_ms",
                round((time.monotonic() - t) * 1000),
                "closed",
                stream.closed,
                "cancelled",
                owner.cancelled.is_set(),
                "bound",
                len(host.owners),
                "idle",
                len(warm.idle),
            )
            assert (
                stream.closed
                and owner.cancelled.is_set()
                and not host.owners
                and not warm.idle
            )
            assert next(stream, None) is None
        finally:
            host.cancel()
            warm.drain()
            _SESSION_ID.reset(token)
            bench_vision.meter()


if __name__ == "__main__":
    main()
