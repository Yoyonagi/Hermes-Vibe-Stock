import concurrent.futures

from gateway.session_context import _SESSION_ID

from vibe_stock import Client, warm


def chat(code):
    _SESSION_ID.set("test-" + code)
    msgs = []
    for q in [
        "Remember " + code + ". No tools, reply OK only.",
        "What is the code? Just the exact code.",
    ]:
        msgs.append({"role": "user", "content": q})
        a = (
            Client()
            .chat.completions.create(
                model="mistral-5-0-nano",
                messages=msgs,
                timeout=60,
                reasoning_effort="low",
            )
            .choices[0]
            .message.content
        )
        msgs.append({"role": "assistant", "content": a})
    return a.strip() == code


with concurrent.futures.ThreadPoolExecutor(2) as t:
    print(list(t.map(chat, ["CHERRY-502", "OCEAN-968"])))
print("turns", sorted(x.turns for x in warm.idle.values()))
warm.drain()
print("idle", len(warm.idle))
