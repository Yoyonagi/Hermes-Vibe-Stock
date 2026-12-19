# Stock ACP comparison: 0.6 vs 0.7 candidate

Windows 11, Hermes 1.0.7, unmodified Vibe 3.2.4. Three fresh processes per build in A B B A A B order, medians. Small samples, not performance guarantees. No inference for startup or serialization. No overrides for prewarming or persistence. A is the installed 0.6 snapshot, not Git HEAD.

| Measurement | 0.6 | 0.7 | Reduction |
|---|---:|---:|---:|
| Client construction through session/new, no intentional lead | 7.063 s | 5.269 s | 25.4% |
| First reasoning text, 3 s after construction before request | 5.609 s | 2.259 s | 59.7% |
| First answer text, same lead | 6.137 s | 3.228 s | 47.4% |
| End of response, same lead | 6.257 s | 3.295 s | 47.3% |
| Text-only cold blocks, 50 pairs | 5,592 B | 5,193 B | 7.1% |
| Three copies of one 256 KiB attachment with history | 1,054,362 B | 354,807 B | 66.3% |
| Prepare those blocks, median of 31 per process | 3.481 ms | 1.166 ms | 66.5% |

Live: mistral-5-0-flash, low effort, synthetic title and profile recall. All six matched exactly. First answer runs in seconds: A 6.137/7.011/6.137; B 3.228/2.567/3.706. The timer starts at the provider request, not the user click. Startup overlaps client construction and time spent before the request. This is not a claim about raw decoding speed. ACP output tokens per elapsed request second were 19.02 vs 34.90 including reasoning; output lengths varied. Median input was 5756 vs 5790 tokens. No cachedReadTokens supplied; no cache savings claimed. Serialized blocks exclude system instructions and Vibe's own context. Duplicate-image data is synthetic bytes for transport only, not a vision-quality test.

## Reproduce

From an empty directory, use the active Hermes interpreter with `PYTHONPATH` containing the matching Hermes source and **one** checkout or snapshot directory containing `vibe_stock/` (semicolon on Windows). Run the same 0.7 `bench_acp.py` by absolute path using `python -P` so the target build wins. Check `version` on every result.

- No flags: offline replay. `--startup`: real ACP handshake only.
- `--live --lead 3`: one billable subscription request; `--live --tool` checks a request for a synthetic read, not execution. Check both balances with `usage.py` via the isolated Vibe Python before and after each run; stop on ambiguous billing. Never enable PAYG for testing.
- `--live --ticket <fresh UUID>` then, only on `exact: true`, repeat in a fresh process with `--follow` added. A successful resume should show `warm_hits: 1` and an exact answer. This counts history reuse, not a provider cache hit.
- Set `HERMES_VIBE_PREWARM=0` or `HERMES_VIBE_STOCK_RESUME=0` to disable each optimization independently. Do not mix values across a resume pair.
