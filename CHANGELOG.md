# Changelog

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