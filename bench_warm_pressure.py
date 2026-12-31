"""Offline synthetic lease pressure; no client, ACP, model or persisted state."""

import os
import statistics
import time
from unittest.mock import patch

from test_warm_pressure import turn
from vibe_stock import warm


def measure(adaptive, background, pace, rounds=16):
    histories = {}
    costs = []
    hits = 0
    closed = []

    def shutdown():
        time.sleep(0.010)
        closed.append(1)

    with patch.dict(
        os.environ,
        HERMES_VIBE_ADAPTIVE_WARM=str(int(adaptive)),
        HERMES_VIBE_ASYNC_RETIRE=str(int(background)),
    ):
        start = time.perf_counter()
        try:
            for i in range(rounds):
                for key in ("hot", "hot", "hot", f"a{i}", f"b{i}", f"c{i}"):
                    if pace:
                        time.sleep(pace)
                    before = time.perf_counter()
                    item = turn(key, histories.setdefault(key, []), cleanup=shutdown)
                    costs.append(1000 * (time.perf_counter() - before))
                    hits += item.metrics.counts["warm_hits"]
                    assert len(warm.idle) <= warm.LIMIT
        finally:
            warm.drain()
        elapsed = 1000 * (time.perf_counter() - start)
        assert len(closed) == len(costs) - hits and not warm.idle and not warm._latest
        p95 = statistics.quantiles(costs, n=20, method="inclusive")[-1]
        print(
            f"pace={pace * 1000:.0f}ms adaptive={adaptive} async={background} "
            f"hits={hits}/{len(costs)} closed={len(closed)} "
            f"mean={statistics.mean(costs):.2f}ms p95={p95:.2f}ms "
            f"wall_with_drain={elapsed:.0f}ms"
        )


if __name__ == "__main__":
    for delay in (0, 0.015):
        for retain in (False, True):
            for offload in (False, True):
                measure(retain, offload, delay)
