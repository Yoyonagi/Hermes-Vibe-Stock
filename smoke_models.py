from vibe_stock import Client

c = Client()
for model in c.list_models():
    try:
        a = c.chat.completions.create(
            model=model,
            messages=[
                {"role": "user", "content": "Do not use tools. Reply only: READY"}
            ],
            timeout=60,
            reasoning_effort="low",
        )
        print(
            model, a.choices[0].message.content[:50], a.usage.total_tokens, flush=True
        )
    except (ValueError, RuntimeError, OSError) as e:
        print(model, type(e).__name__, str(e)[:160], flush=True)
