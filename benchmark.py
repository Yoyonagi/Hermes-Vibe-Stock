import time

from gateway.session_context import _SESSION_ID

from vibe_stock import Client, warm

_SESSION_ID.set("isolated-benchmark")
msgs = []
for prompt in [
    "No tools. Remember test token TULIP-823. Reply only OK.",
    "Return only the test token from the prior message.",
]:
    msgs.append({"role": "user", "content": prompt})
    start = time.perf_counter()
    r = Client().chat.completions.create(
        model="mistral-5-0-flash", messages=msgs, reasoning_effort="low", timeout=50
    )
    text = r.choices[0].message.content
    print(
        round(time.perf_counter() - start, 2),
        text[:50],
        [x.turns for x in warm.idle.values()],
        flush=True,
    )
    msgs.append({"role": "assistant", "content": text})
assert text.strip() == "TULIP-823" and next(iter(warm.idle.values())).turns == 2
warm.drain()
