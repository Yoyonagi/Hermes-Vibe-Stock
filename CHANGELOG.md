# Changelog

## 0.23.0-rc1

Panel 1.10 adds profile controls for client prewarming, predictive picker warmup, adaptive retention, background retirement and local read handoff. Environment variables take precedence. Check the stock Vibe pin against PyPI manually or opt into automatic checks. A newer release is unverified, never installed automatically.

## 0.22.0-rc1

Panel 1.9 shows the focused chat’s last completed provider turn: cold, warm, restored or failed, plus compaction, first visible answer latency and output per second of provider time when reported. This is not streaming generation speed or per-chat billing. Requires both provider and panel updates; older snapshots keep their existing totals.

## 0.21.0-rc1

- Retry a quiet local ACP session/new receive timeout once on a fresh process, before any prompt. No prompt or action replay. Startup may take two timeout windows plus cleanup.
- Prepare rollback metadata before swapping and support explicit recovery of a completed swap interrupted before finalization. Partial swaps still require manual inspection.
- Add a three-turn live conversation benchmark with subscription checks. No change to tool schemas, model defaults or the stock 3.2.10 pin.

## 0.20.0-rc1

- Add opt-in picker prediction, repeated-output references and adaptive local read parking.
- Compact MCP JSON without removing schema constraints. Add 320-turn offline stress coverage.
- Panel 1.8 selects focused-chat diagnostics; hide unmatched conversation metrics.
- Add `--update-all` and `--rollback-all` for the dedicated runtime, provider and existing panel.

## 0.19.0-rc1

- Distinguish locked, missing and ended sessions, sign-in outages, context overflow and compaction failures. Show validated allowance windows and reset timestamps when supplied. Grant an active native compaction at most one extra 120-second interval without resending the turn.
- Preview embedded GIFs as a labeled first-frame PNG. Pillow is required for GIFs only. Limits: 24 MiB encoded GIF, 16,777,216 canvas pixels. The original conversation remains intact.
- Add opt-in adaptive retention and asynchronous retirement. Defaults are unchanged. See README and BENCHMARK for limits and evidence.


## 0.18.0-rc1

- Restore the matching isolated working directory for one-shot disk resumes.
- Handle richer approvals, targeted cancellations and scoped ACP forms.
- Add optional weekly allowance snapshots and warnings in panel 1.7.

- Pin the official Vibe 3.2.10 client. See BENCHMARK.md for startup measurements.
- Support the relocated context breakdown in Hermes 1.1.2; exercise split answers around reasoning through the streaming collector.

## 0.17.0 — candidate

- Retire dead or expired spares even if the expiry timer stalls. Avoid waiting for old process cleanup while holding the spare lock.
- Retry Windows directory removal only on sharing violations after child exit; access denied still fails. No recursive deletion on retries.
- Split startup benchmark into client construction, ACP initialization, session creation and shutdown. Report first answer from client creation as well as request time.

## 0.16.0

- Cancelled or closed owners cannot satisfy idle lease checks. Drop the new lease cleanly when its cleanup timer fails to start. Reject malformed empty answers.
- Keep the Windows child tree contained through launcher exit. Add an OS-level regression test.
- Skip unused parked prompt envelopes and redundant continuation tool catalogs. Reject invalid tails before hashing long prefixes.
- Panel 1.6 separates live reuse, disk resumes, setup fallbacks, cold starts, prompt attempts and setup time. Check gateway compatibility before attaching a Desktop meter on Hermes 1.1.1.

## 0.15.0

- Pause the ACP model timeout while the Hermes approval gate waits. Reject expired parked reads after transcript matching; parked mode remains opt-in.
- Isolate Hermes auxiliary requests from the chat meter, diagnostics and warm session. Include confirmed ACP compactions in the display only.

- Use ACP active context in matching native Hermes 1.0.7 gateway usage frames. Keep raw counters and compressor state separate. Live verification: 6,620 / 400,000 active, 6,600 prompt tokens on a single isolated Flash turn. Windows Desktop 1.0.7 status bar verified separately: 15.6k/400k (4%) for 15,566 active and 15,526 prompt tokens. Category estimates remain Hermes estimates.

## 0.14.0

- Preserve successful native compactions and report silent context reductions without forcing a replay. Interrupted and failed compactions remain ineligible for reuse.
- Panel 1.5 shows recent active context and a confirmed compaction marker beside allowance warnings. No changes to token accounting.
- Parked MCP reads now propagate top-level Hermes errors without changing the returned content.

## 0.13.0

- Retire native sessions when a substantial active-context drop occurs without an explicit compaction notice. Panel 1.4 counts these separately.
- Add opt-in stock `/compact` and multi-turn threshold checks.

## 0.12.0

- Resolve ID-only ACP permissions against current-prompt tool metadata. Reject unknown, terminal, repeated or conflicting decisions; never copy tool output into the permission description.
- Release abandoned parked reads on host close or a same-conversation scope change. Other conversations remain untouched.
- Install, update and roll back the companion package independently. Panel 1.3.0 distinguishes last prompt input from cumulative usage and active context.
- Billable opt-in managed Stop and synthetic history/recall probes.

## 0.11.1

- Diagnostics companion 1.2.0: session reuse percentage, parked batch and delivered read counts, and a distinct ACP context label. Only aggregate counts exported.

## 0.11.0

- Handle embedded base64 image sources and ACP-style image blocks in addition to URL data blocks. Reject malformed or remote sources and known unsupported vision models before cold session setup.
- Preserve explicit reasoning-off requests on models offering off. Reject stale explicit off selections rather than silently retaining high effort.
- One unambiguous allow-once decision per ACP permission request. Deny malformed requests, late decisions after cancellation and gate timeouts.
- Staged provider-only updates, verified backups and rollback. New control matrix and opt-in vision/switch probes.

## 0.10.0

- An unrelated idle chat no longer suppresses prewarming. Reuse the compaction flag only after exact prefix verification; do not write resume tickets for compacted history.
- Opt-in parked read batches (up to four). Atomic validation and per-call routing, priority over idle sessions under pool pressure, and whole-prompt provider throughput reporting.
- `bench_read.py --live parked --pair` verifies two random files with reversed result delivery. Billable.

## 0.9.0

- Opt-in MCP read_file continuation over one stock ACP prompt. Pending requests are scoped to one lease, bounded and never saved to resume tickets. Read results are validated before delivery; cancellation releases the HTTP handler.
- Added real loopback tests and a billable `bench_read.py` streaming comparison. Default queued batching remains unchanged.

## 0.8.0

- Snapshot tool schemas per handoff, cache up to 512 successful schema fingerprints, reject duplicate function names. Arguments still undergo validation on every request.
- Allow one extra live turn for matching pending results at the 25-turn boundary. Keep persisted limits unchanged. Malformed tool-call history invalidates reuse.
- Clarify MCP discovery and transport. Explicit restrictions still apply. Flash sometimes returns no call with “No other tools”; check actual calls rather than assuming success.

## 0.6.0–0.7.0

- Native Hermes prompts, separate profile and memory resources, default prewarm and session resume, latency diagnostics and attachment deduplication.

## 0.5.0

- Cross-process opt-in ACP resume with durable one-shot tickets, hashed scope/history checks, 24 h / 64 row retention and cold-replay fallback before prompting. No prompt replay.
- Capability-driven reasoning effort, context length and vision checks from the isolated Vibe catalog, with ACP model authority.
- Sanitized redacted error handling and per-model transient retry pause; sanitized `failure`/`init` behavior for 401/403, 402/quota, 429, 5xx, invalid requests and malformed RPC errors.
- Diagnostics: process-local turn metrics, persisted last-snapshot `vibe-panel` companion and optional Desktop pane with read-only low-allowance warning at a configurable threshold.
- `hermes vibe-panel`, `verify.py --installed`, portability env override `HERMES_VIBE_VENV`, `vibe_login.py` device-flow helper and `CHAT_INSTALL.md` runbook for chat-only/NAS installs.
- More offline tests (78 Hermes tests, 4 Vibe isolation tests, 6 panel tests) and a Node contract test for the Desktop plugin.

## 0.4.0 — 37f9427

Separate reasoning delivery, interruption forwarding, ACP workspace isolation, optional interpreter prewarming, compaction detection, numeric session totals and CLI version checks.

## 0.3.0 — 795cb92

First private release of the source. Windows ACP transport, scoped MCP handoff, bounded warm sessions, image support, offline checks and installer.
