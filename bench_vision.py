import argparse
import base64
import io
import json
import os
import random
import subprocess
import tempfile
import uuid

from gateway.session_context import _SESSION_ID
from PIL import Image

from install import PY, ROOT, VENV
from vibe_stock import bridge, diagnostics, warm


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


def solid(color):
    out = io.BytesIO()
    Image.new("RGB", (192, 192), color).save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode("ascii")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Live paid ACP multimodal and model-switch probe with synthetic data"
    )
    parser.add_argument("--live", required=True, action="store_true")
    parser.add_argument("--gif", action="store_true", help="Use a two-frame GIF on the left")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions required")
    colors = random.SystemRandom().sample(
        ["red", "blue", "yellow", "black", "white"], 2
    )
    left, right = map(solid, colors)
    if args.gif:
        out = io.BytesIO()
        Image.new("RGB", (192, 192), colors[0]).save(
            out, "GIF", save_all=True, duration=100,
            append_images=[Image.new("RGB", (192, 192), colors[1])],
        )
        left = base64.b64encode(out.getvalue()).decode("ascii")
    secret = uuid.uuid4().hex[:8]
    sid = "vision-check-" + str(uuid.uuid4())
    token = _SESSION_ID.set(sid)
    flash = "mistral-5-0-flash"
    nano = "mistral-5-0-nano"
    history = [
        {"role": "system", "content": "Answer exactly as requested. No explanations."},
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Remember my reference {secret}. Name the two solid colors in order. Choose from red blue yellow black white. Reply only two lowercase words.",
                },
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/gif" if args.gif else "image/png",
                        "data": left,
                    },
                },
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64," + right},
                },
            ],
        },
    ]
    with tempfile.TemporaryDirectory(dir=os.getenv("TMPDIR")) as d:
        client = bridge.Client(acp_cwd=d)
        client.instructions = "ACP switch verification"
        with client.connect(40) as (state, _, __):
            opts = bridge.options(state)
            initial = (opts["model"]["currentValue"], opts["thinking"]["currentValue"])
        try:
            for model, query, expected in [
                (flash, None, " ".join(colors)),
                (nano, "What was my reference? Reply only its exact value.", secret),
                (
                    flash,
                    "Repeat the two colors in reverse order. Only two lowercase words.",
                    " ".join(reversed(colors)),
                ),
            ]:
                if query:
                    history.append({"role": "user", "content": query})
                before = meter()
                r = (
                    client._create_chat_completion(
                        model=model,
                        messages=history,
                        tools=[],
                        reasoning_effort="low",
                        timeout=90,
                    )
                    .choices[0]
                    .message
                )
                after = meter()
                ok = r.content.strip() == expected
                print(
                    model,
                    "exact",
                    ok,
                    "warm",
                    diagnostics.snapshot(sid).get("warm_hits"),
                )
                if after <= before or not ok:
                    raise RuntimeError("Meter or result mismatch; stop")
                history.append({"role": "assistant", "content": r.content})
        finally:
            warm.drain()
            _SESSION_ID.reset(token)
            with client.connect(40) as (state, call, __):
                bridge.select(state, call, *initial)
            print("Initial selection restored")
