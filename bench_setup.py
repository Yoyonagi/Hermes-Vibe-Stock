"""Synthetic offline setup benchmarks. Run with the Hermes interpreter."""
from statistics import median
from timeit import repeat
from vibe_stock import warm, bridge

history = [{"role":"user", "content":"x"*4096} for _ in range(256)]
mark = warm.checkpoint(history,"answer",[])
follow = history + [{"role":"assistant","content":"answer"},{"role":"user","content":"next"}]
tools = [{"type":"function","function":{"name":f"tool_{i}"}} for i in range(250)]
result = [{"role":"tool","tool_call_id":"demo","content":"a"*524288}]
for name, fn in [
    ("valid",lambda: warm.delta(mark,follow)),
    ("edited answer",lambda: warm.delta(mark,history+[{"role":"assistant","content":"edit"},follow[-1]])),
    ("follow-up",lambda: bridge.prepare(follow[-1:],tools,continuation=True)),
    ("without catalog",lambda: bridge.prepare(follow[-1:],continuation=True)),
    ("tool envelope",lambda: bridge.prepare(result,tools,continuation=True)),
]:
    print(name, round(median(repeat(fn,number=10,repeat=7))*100,3),"ms")
