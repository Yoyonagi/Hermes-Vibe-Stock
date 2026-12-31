# Vibe Stock measurements

## 0.23 audit — Windows 11, stock 3.2.10, provider 0.22 RC1

Fresh processes, Flash (`mistral-5-0-flash`), low thinking, synthetic input,
no tool calls. CLI: `vibe --model mistral-5-0-flash --thinking low --max-turns 1
--time-limit 80 --output streaming --output-dir <temporary> -p <prompt>`.
Provider: `profile.create_client` through `client.events` with a fresh session
and no tools; no Desktop render or Python import time. Short prompt: `Reply
with exactly the two words: copper harbor`. Long prompt: `Project code: copper
harbor.` then 250 lines `Round {i}: check batch {3*i} and return no status.`
(i from 0), then `Reply with only the exact project code.` All six exact.

| Order | Input tokens | Output tokens | Answer observed (s) | Peak child RSS (MiB) |
|---|---:|---:|---:|---:|
| CLI short | 6648 | 18 | 5.43 | 265.3 |
| Provider short | 6184 | 4 | 6.91 | 260.2 |
| Provider short | 6178 | 22 | 5.87 | 260.3 |
| CLI short | 6646 | 20 | 5.35 | 267.5 |
| Provider long | 9429 | 53 | 6.51 | 260.7 |
| CLI long | 9903 | 19 | 5.39 | 273.0 |

CLI emits a full assistant message; provider measures the first answer chunk.
This is not a matched token-stream speed test. Native system context differs;
these figures do not isolate protocol overhead. Child RSS sampled every 120 ms
excludes the parent; no tracked child remained after drain. Each run increased
subscription usage, API usage remained zero and PAYG was disabled. The longer
input is one prompt, not a long conversation. See the 0.21 audit for warm reuse
and tool workloads; neither dimension was compared head-to-head here.


## 0.21 audit — 0.20 RC1 provider on Windows, Hermes 1.1.2 / stock 3.2.10

Live Flash, synthetic content only. One sample per condition; not a controlled
speed comparison. `bench_acp.py --live-conversation` seeds 50 exchanges and
checks recall on up to three billable prompts. All three exact; first answer
chunk after 7.03 s cold, 0.71 and 1.32 s warm (two warm hits, no disk resumes).
Includes client creation; excludes billing checks. Input tokens: 7239, 7322,
7400. Warm reuse is not evidence that the whole context is free.

Separate `--live --ticket` / `--follow` fresh processes with resume enabled:
10.71 and 9.33 s to answer, both exact, one disk resume without fallback.
`bench_read.py --live queued --pair` vs `--live parked --pair`, 47 tools:
37,878 vs 29,418 reported input tokens, two ACP prompts vs one. Both returned
the two fixture codes exactly. Summed turn times excluding the intervening
billing check were 12.97 and 13.05 s. No speed win established; keep parking
opt-in. Subscription usage increased, API usage stayed zero and PAYG was off.


## 0.20 development — Hermes 1.1.2 / stock 3.2.10 Windows

`bench_efficiency.py` on a local tool catalog: compact MCP response encoding
35,864 → 34,766 bytes (23 functions), 71,597 → 69,351 (44 functions), same
parsed schema. These are HTTP bytes, not model tokens. On 50 synthetic exchanges,
turning on compact history changed document + block bytes from 38,468 to 14,098
for four identical tool results and 13,715 to 13,867 for a single result.

Two cold Flash calls, no external tools, each had four synthetic fixture outputs
(A B A B), each output repeating `line test ` 600 times then a random key.
Asked for keys from call3 then call2: both exact. Reported input 11,265 tokens
without, 8,899 with reference encoding. Different fresh keys, one pair only;
not a billing estimate. Unique-output chats may see no savings.

`bench_efficiency.py --picker` with simulated warm catalog cache, three seconds
between picker and client, actual stock handshake, no prompt. Client construction
to ready 9.90 s off / 4.57 s on, picker took 0.006 s with prediction. One pair,
order and filesystem cache uncontrolled. Not a measurement of Desktop UI or TTFT.

`python -m unittest test_long_session` exercises 320 turns through the bridge
using synthetic ACP streams, two conversation IDs, model changes, host summaries,
compaction events, exact delivery and clean lease retirement. Not 320 live calls.

## 0.19 development

Development fixture based on 57a132d plus GIF preview and benchmark-only edits; not a benchmark of final integrated binaries. Vibe 3.2.10 / Hermes 1.1.2 Windows. `bench_vision.py --live --gif`: Flash/Nano/Flash first-frame color + second image, random reference, reversed colors exact; all three cold, initial test selection restored. `bench_read.py --live queued` vs `--live parked`: 47/47 offered tools, single real read, exact answer and reasoning callbacks matched on both turns. Queued request 14.402 s + continuation 1.400 s, 2 ACP prompts, 38,892 input / 30,208 reported cache reads. Parked 13.240 s + 1.208 s, 1 ACP prompt, 21,815 input / 6,656 reported cache reads. One pair, not evidence of lower cost or a general speedup. Host waits excluded. Keep queued as default.
`bench_warm_pressure.py`, synthetic 96 turns, 10 ms simulated shutdown and 15 ms spacing: default 32 hits, 7.04 ms mean foreground time; both switches enabled 45 hits, 0.67 ms. With no spacing, both switches still had 10.72 ms p95. These are not provider response times.

## 0.18 development: Windows 11 / Hermes 1.1.2

`bench_acp.py --startup --lead 3`, disk resume off, fresh interpreter per row, separate profiles, same development bridge, no inference. One observation each; load and cache state uncontrolled. No demonstrated prewarmed speedup across versions. Seconds from request (connect), from client construction (total), and separate teardown.

| Stock | Prewarm | Connect | Total | Close |
|---|---|---:|---:|---:|
| 3.2.10 | off | 9.46 | 12.46 | 3.01 |
| 3.2.4 | off | 10.36 | 13.36 | 1.92 |
| 3.2.4 | on | 7.70 | 10.86 | 1.98 |
| 3.2.10 | on | 7.77 | 10.82 | 3.02 |

## 0.17 development: startup latency

Windows 11, Hermes 1.1.1, Vibe 3.2.4. `bench_acp.py --startup` with
HERMES_VIBE_PREWARM=0, then 1, then 1 with `--lead 4`. Times in seconds:

|Mode|Client|Request through initialize|Session|Ready since start|Close|
|---|---:|---:|---:|---:|---:|
|Cold|1.953|6.983|1.112|10.048|1.399|
|Prewarm|2.132|3.280|0.977|6.389|1.139|
|Prewarm, request at 4s|2.019|1.085|1.025|6.111|1.146|

`bench_acp.py --live` (subscription required), Flash low, no artificial wait,
fresh processes, prewarm ON/OFF/OFF/ON. First answer measured from client
creation, not Python launch: 9.513/11.171/12.708/7.256 s. Title and fact 4/4,
exact 3/4 (first OFF missed exact). Median ON 8.385 vs OFF 11.939 seconds.
Small sample on a development build, before final cleanup-lock refactor.
Prewarming was already the default: this does not establish a version speedup.


## 0.16.0 candidate vs local 0.15.0 with Windows fixes

Windows, Hermes 1.1.1 Python 3.14.9. Run `python -B bench_setup.py` with
Hermes and this checkout on PYTHONPATH. Synthetic data only. Median of seven
ten-call batches per case on one machine; not model, billing or network latency.

| Operation | Baseline | Candidate |
| --- | ---: | ---: |
| 256 × 4096 characters, edited answer rejected | 4.893 ms | 0.003 ms |
| Same prefix, valid continuation | 4.901 ms | 5.340 ms |
| New text envelope with vs without 250 unused tool names, same candidate | 0.166 ms | 0.001 ms |

Valid matches still hash the full prefix. Do not infer a general speedup.
The 512 KiB tool envelope took 1.495 ms on baseline. It is now omitted only
on parked delivery (loopback test: zero prepare calls on the continuation).
`python -B bench_acp.py --startup` with HERMES_VIBE_PREWARM=0: one official
ask-mode handshake, 5.72 s connect / 7.20 s including setup, no model prompt.

## Stock ACP comparison: 0.6 vs 0.7 candidate

### 0.14.0 native continuity

`bench_compact.py --live`: exact random reference after stock /compact in the same child, one new message only. `bench_auto.py --live`: active context 140818 → 275859 → 154300 → 154320; same lease throughout, three hits, one drop, no explicit event. Automatic test checks continuity and acknowledgments, not recall. Both billable. Earlier versions below used different acceptance criteria.

### 0.13.0 native compaction and silent resets

Both checks are billable; do not include in test discovery. `bench_compact.py --live` issued stock `/compact` in a disposable session. One explicit compaction, process exit, no idle lease or resume ticket, exact synthetic reference on fresh Hermes history replay. `bench_auto.py --live` uses up to four turns with large repeated-word samples and requires a 400,000-token reported window. Before guard: 140813 → 275855 → 154306 active tokens, no event and the native session was reused. After guard: 140799 → 275824 → 154306 active, 430382 input on the last turn, zero explicit events, one context reset and no idle lease. The drop is observable, the internal cause is not.

### 0.12.0 interruption and replay

Use the Hermes interpreter as below. Each command is billable and expects pay-as-you-go off and API usage zero. Use a quiet account. `bench_stop.py --live` closed the managed stream after its first text chunk and observed process exit in 9 ms with no idle or bound leases. This is not a GUI click. `bench_history.py --live small` tested a short replay and warm follow-up. `bench_history.py --live large` reported 357,925 input tokens. `bench_recall.py --live large` reported 357,930 and retrieved an additional reference on a warm follow-up without mentioning it in the first answer. `bench_history.py --live boundary` reported 412,924 input and 6,073 active tokens, with exact codes and no reported ACP compaction. These synthetic histories use repeated words, not 400k of sustained active context. No claim about general model quality or native compaction.


### 0.10.0 batch and startup checks

Use `bench_read.py --live parked --pair` and `--live queued --pair` separately. Flash low, 47 tools: parked 9.002 + 1.572 s; queued 12.481 + 1.301 s. Both exact. These are one paired observation, not a speed ranking. The parked probe feeds results in reverse order. Host reads themselves are sequential in the probe.

Startup: leave an idle lease for a different synthetic session, bind a fresh session ID and run `bench_acp.handshake(3)` three times with prewarm enabled. Median wait after 3 s lead dropped from 4.505 to 1.479 s. This times actual session/new, no inference. At most one spare can coexist with idle sessions. Synthetic 5,000-message history: 20 warm lease/checkpoint iterations after one cold setup, median 6.680 to 5.585 ms. This improvement is local processing only.

### 0.9.0 single-read experiment

Use the Hermes interpreter and project PYTHONPATH as below. Run `python bench_read.py --live queued` and `python bench_read.py --live parked` separately. Both are billable; check both pools. Requires pay-as-you-go off and zero API usage. Uses the real collector with the stream supplied by the plugin, a temporary random fixture and the real Hermes executor restricted to that one file. Does not test Desktop UI. Only timings inside provider calls are counted, excluding intervening tool execution and billing probes.

Windows, stock 3.2.4, Flash low, 47 tool definitions. Provider seconds (tool request / continuation), in test order: parked 9.073 / 0.805, queued 13.816 / 5.861, parked 13.579 / 0.980, queued 11.566 / 1.058. All exact; separate answer and reasoning callbacks matched. Development samples, not identical builds: the second pair followed the atomic handoff fix. No general speedup claim.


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
