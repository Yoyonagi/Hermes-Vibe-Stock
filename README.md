# Hermes Vibe Stock

Official, unmodified **Mistral Vibe 3.2.10** wired into Hermes as a model provider
over ACP. Keeps Hermes's conversation, tools, approvals and reasoning while using
the Vibe subscription. Source only — no credentials, profiles, virtual environments or logs are
committed.

0.23.0-rc1 targets Hermes 1.1.2 (Windows 11, Python 3.14). For full status, architecture notes and next steps for another agent, read
[`HANDOFF.md`](HANDOFF.md). Linux/NAS paths are
implemented and offline-tested; the chat-only NAS runbook is
[`CHAT_INSTALL.md`](CHAT_INSTALL.md) and was verified on the SFW NAS profile with 0.5.0, not 0.8.0.

## 0.19.0-rc1

- Distinguish locked, missing and ended sessions, sign-in outages, context overflow and compaction failures. Show validated allowance windows and reset timestamps when supplied. Grant an active native compaction at most one extra 120-second interval without resending the turn.
- Preview embedded GIFs as a labeled first-frame PNG. Pillow is required for GIFs only. Limits: 24 MiB encoded GIF, 16,777,216 canvas pixels. The original conversation remains intact.
- Add opt-in adaptive retention and asynchronous retirement. Defaults are unchanged. See README and BENCHMARK for limits and evidence.

`HERMES_VIBE_ADAPTIVE_WARM=1` gives a session with two consecutive live hits up to 240 seconds idle and one eviction reprieve. `HERMES_VIBE_ASYNC_RETIRE=1` allows a single background retirement under pool pressure, with no queue; saturation falls back to synchronous cleanup. Neither switch changes the three-idle limit or the 15-second parked limit. Neither is required for native Vibe image or context adaptation. The plugin follows ACP occupancy reports and does not change model capacity or replay rejected prompts.

## 0.20 efficiency controls

- `HERMES_VIBE_PICKER_WARM=1` opts into starting one dormant interpreter after
  a successful provider picker catalog lookup. This is a prediction, not a
  selection event. Mere browsing can use resources for 30 seconds; it does not
  send a prompt. Reuse requires the same process. `HERMES_VIBE_PREWARM=0` wins.
- `HERMES_VIBE_COMPACT_HISTORY=1` represents exact repeats of rendered tool
  outputs at least 512 characters long by the earlier history array index.
  Call IDs and order remain distinct. Hermes history stays intact. The model
  must resolve these references; disable for literal forensic replay. This
  separates resume scope and adds instructions even without repeat outputs.
- MCP JSON responses omit optional whitespace; no tools or constraints removed.

## Use

Open a **new** Hermes chat → model picker → **Mistral Vibe (Stock ACP)** →
`mistral-5-0-flash` or `mistral-5-0-nano`. Or from a terminal:

```sh
hermes chat --provider vibe-stock -m mistral-5-0-nano -q "Hello"
```

Visible reasoning is delivered to Hermes's reasoning field and callback (not
mixed into the answer). Default provider remains unchanged. Models exposed by
Vibe at session creation are authoritative; unknown/new models use safe
fallbacks. Context length, reasoning levels and vision follow Vibe's catalog
capabilities, with explicit checks before image turns and effort selection.

## Windows install

Requires Python 3.12+ and compatible Hermes ACP interfaces. An existing Hermes/Vibe profile is not
changed.

```powershell
python .\install.py --install
```

The installer creates `%USERPROFILE%\Hermes\tools\vibe-stock`, installs the
pinned official `mistral-vibe==3.2.10` wheel there, isolates its profile at
`.\profile`, installs the provider into `%LOCALAPPDATA%\hermes\plugins\vibe-stock`,
and copies `vibe_login.py`. It refuses to overwrite an existing plugin. Sign in
from a fresh PowerShell window with the provider profile:

```powershell
$env:VIBE_HOME = "$HOME\Hermes\tools\vibe-stock\profile"
& "$HOME\Hermes\tools\vibe-stock\Scripts\vibe.exe" --setup
```

Close that window afterwards. Never share or copy the profile.

For chat-only/NAS installs, see [`CHAT_INSTALL.md`](CHAT_INSTALL.md). The helper
`vibe_login.py` uses Vibe's official device-code flow, prints only a short-lived
URL/code for the owner, stores credentials through Vibe, and never prints
tokens. On Windows sign-in is shared; on Linux the profile isolates it.

## Billing

Restricted to the paid Vibe subscription. No direct HTTP/API inference fallback
is added. `usage.py` is a read-only probe (run it with the Vibe virtualenv
Python, not Hermes Python):

```sh
# POSIX/NAS (default persistent path when /opt/data exists)
VIBE_HOME=/opt/data/tools/vibe-stock/profile /opt/data/tools/vibe-stock/bin/python usage.py
```

On Windows use `%USERPROFILE%\Hermes\tools\vibe-stock\Scripts\python.exe usage.py`
after setting `VIBE_HOME` as above.

It prints plan, PAYG flags, budgets used/remaining and reset time. Tested
sessions on 18 Dec 2026 charged only the Vibe pool; API stayed 0. This is an
observed routing result, not a guarantee of future billing classification.
Check both PAYG flags and never enable API key fallback for this plugin.

## Local provider upgrades

Run `python verify.py` on a trusted checkout first. With provider sessions idle, run `python install.py --update-provider`. It stages and verifies just the provider, saves the previous directory under `HERMES_HOME/vibe-stock-backups`, and prints an ID. Restore with `python install.py --rollback-provider ID`. Ordinary swap errors attempt restoration; do not interrupt the two renames. No CLI, login profile, panel or default model changes. Reload with `hermes plugins disable vibe-stock` then `hermes plugins enable vibe-stock --no-allow-tool-override`. Check `hermes plugins show vibe-stock`. `python verify.py --installed` compares against the current checkout, not a rolled-back version.

## Startup and interrupted updates (0.21)

A local receive timeout during a quiet `session/new` gets one fresh process
attempt. This can add a second timeout window plus cleanup. A prompt, resume,
observed server request or update does not qualify. No automatic model switch.

If a 0.21 bundle installer was killed **after** swapping all files, close Vibe,
confirm the installer has stopped and keep the lock and both backups. Read the
first field (bundle ID) of `vibe-stock-backups/.bundle-lock` in the same Hermes
home. With the original checkout and paths, run `python install.py --recover-all
bundle-ID` using that ID, then `python install.py --check` for the installed
version. Recovery verifies the runtime and plugin files and finalizes rollback
metadata; it does not revert the update. A missing ID, partial swap, changed
files or older transaction needs manual inspection. Do not delete the lock to
force a retry. The empty `.bundle-guard` is persistent and normal.

## Bundle upgrade (existing installation)

Close all Vibe sessions first. Run from a trusted checkout using Python outside
that dedicated Vibe environment. `python install.py --update-all` verifies the
runtime, changes it only if the pin differs, updates the provider and updates the
panel if already installed. For local wheels add `--wheelhouse PATH`. Record
the printed ID. `python install.py --rollback-all bundle-ID` reverses the bundle.
Keep both the plugin backups and any sibling runtime backup. Reload the provider
and Desktop afterwards. Never interrupt a swap: ordinary exceptions trigger
restoration but a power loss or process kill is not transactional. The updater
leaves the login profile in place. Use separate environments per profile.

## Operation (0.23.0)

Panel 1.10 adds profile controls for client prewarming, predictive picker warmup, adaptive retention, background retirement and local read handoff. Environment variables take precedence. Check the stock Vibe pin against PyPI manually or opt into automatic checks. A newer release is unverified, never installed automatically.

Update both provider and panel. Changes apply on the next relevant operation;
they do not terminate existing sessions. Reset a preference to restore its default.
From the explicitly selected profile, `hermes vibe-panel --set-option reads auto`
enables adaptive reads; replace `auto` with `default` to reset. Settings live in
`vibe-stock-settings.json` in that profile. No authentication or model changes.
`hermes vibe-panel --check-runtime` requests metadata from PyPI, not inference.
The cache expires after 24 hours; failed checks back off for 15 minutes. The
comparison is with the tested pin, not a local installation scan. Automatic
checks are off by default. See BENCHMARK.md for CLI vs provider measurements.

Panel 1.9 shows the focused chat’s last completed provider turn: cold, warm, restored or failed, plus compaction, first visible answer latency and output per second of provider time when reported. This is not streaming generation speed or per-chat billing. Requires both provider and panel updates; older snapshots keep their existing totals. A tool-only or failed turn clears missing measurements instead of showing the preceding answer. A parked read can span two provider turns; the rate includes the earlier segment but excludes the intervening host wait.

```text
Hermes request -> session scope + transcript check
  matching live lease -> send tail or deliver validated parked results
  matching disk ticket -> new process + ACP resume -> send tail
  no match / rejected resume setup -> fresh session + full prompt
ACP tool requests -> local handoff -> Hermes approval and execution
```

A failed resume may fall back to a clean **session**, not a different model.
Never retry a submitted prompt. Edited assistant replies reject reuse before
hashing the long history; accepted continuations still check the full prefix.
Parked reads stay opt-in. Pending reads bypass redundant history construction,
not approval, result matching or workspace validation.

Panel 1.8 can display independent weekly and monthly allowance warnings. If the
host quota cache lacks weekly data, run `usage.py --panel-cache HERMES_HOME`
with the isolated Vibe Python and replace HERMES_HOME with the actual Hermes
profile directory. This writes a sanitized snapshot, not an automatic refresh.
An absent weekly window is not a zero balance. Native ACP questions require an
interactive Hermes form handler and an explicitly offered `clarify` on an automatic
tool turn. No extra Vibe tools are enabled. ACP withdrawals target only their
own pending approval; late grants cannot authorize a withdrawn request.

Panel 1.8 distinguishes live reuse from disk resume. Setup runs from lease
acquisition through preparation or parked delivery, not model generation.
A cold start may be the first message; a resume fallback counts a rejected
setup, not an additional user request. Messages skipped excludes tool payload
bytes and is not a reduction in billed tokens. Prompt attempts count calls
into the ACP prompt path, not network receipts. Missing counters on older
providers are unknown, not zero. The Desktop companion matches the focused stored chat against up to 16
pseudonymous snapshots. Missing or unmatched IDs show no chat metrics. The CLI
transports that bounded profile index; it contains hashes, not raw conversation
IDs or text. Allowances are still profile-level.


Vibe owns its working context. Completed native compactions and unexplained occupancy drops keep healthy sessions alive. Failed or unfinished compaction, cancellation, a changed Hermes transcript or a dead process still require recovery. Panel 1.8 shows the matching chat’s Vibe context in the status bar for five minutes after the latest turn (polls every minute). Hover for exact tokens. A confirmed compaction is marked on that turn; a drop alone is not proof. The companion is separate from the native meter.

On Hermes 1.0.7, 1.1.1 and 1.1.2, the provider also wraps `gateway.session_usage.usage_stats`, `tui_usage` and `agent.context_breakdown.compute_session_context_breakdown` in memory after a valid ACP occupancy report. Only matching Vibe turns get a different nested `usage` context display. The displayed compression count includes successful confirmed ACP compactions observed for this session in this process, never inferred drops. Auxiliary requests such as chat titles do not replace the main context sample. No Hermes files, compressor settings, raw prompt counts, or billing data are changed. This is a private integration, not a supported provider API. A serialized stats-only snapshot, different Hermes version, no occupancy, or a stale/mismatched chat falls back to the original meter. Launch with `HERMES_VIBE_NATIVE_METER=0` to disable. Restart the gateway to unload the in-memory wrappers completely.

`HERMES_VIBE_PARK_READS=auto` queues first and learns on the current live lease.
A matching successful local read within three seconds and 65,536 characters can
qualify a repeat for parking. Slow or uncertain results do not qualify. Use `0`
for the default queued behavior. Each mode has a separate reuse scope.

Experimental: `HERMES_VIBE_PARK_READS=1` in the launching environment holds the first read batch inside the existing ACP prompt. Unset it for normal queued batching. Up to four calls arriving within 75 ms can join: `read_file`, `search_files`, `skills_list`, `skill_view`, `web_search`, `web_extract`. Late requests after sealing are rejected. Only exact transcript and call matches receive text results, routed by ID even if returned out of order. Hermes still approves and executes tools; writes never park. The 15 s pending lease does not persist. Slow approvals, edits or expiry can force normal history replay. See BENCHMARK.md. No guarantee of lower cost or latency.

- Leading Hermes system/developer instructions become a native Vibe custom
  agent prompt (`system_prompt_id`). A private ACP additional directory holds
  only a generated `.vibe/agents/hermes-stock.toml` pointing at a unique file
  under the isolated profile’s `prompts/`. The working directory stays empty.
  The bridge checks both before each prompt and removes them on lease close.
  The next workspace open checks OS-backed leases and reclaims abandoned
  prompts and agent roots only when identity and contents can be verified.
  Unmarked older files and ambiguous or still-locked leases are left alone.
  Stock Vibe may also retain instructions in its own session logs.
- Built-in profile and memory sections travel as separate embedded ACP resources,
  as do cold history and tool results. Ordinary chat text goes directly to ACP;
  leading slash commands are quoted rather than executed by Vibe. No changes
  to the source memory files, Vibe runtime, or standalone client are needed.

- Bounded ACP sessions: up to 3 idle processes, 120 s idle TTL, 25 turns per
  lease plus one live-only turn for pending tool results at rollover. An exact transcript/workspace/model/tool/effort match reuses an idle
  session; dead, edited, Hermes-compacted or mismatched history starts fresh. Normal
  cold starts replay Hermes history, including images.
- Cross-process resume (disable with `HERMES_VIBE_STOCK_RESUME=0`): stores only
  hashed scope/transcript metadata, a random workspace token and the opaque stock ACP session ID in the
  private Hermes home, with one-shot claims and 24 h/64-row/25-turn limits.
  Any setup or validation failure falls back to a fresh session before the
  prompt. A prompt is never retried. Verified live: a completed session was
  resumed in a new process and answered with its earlier turn's code while
  sending only the new user message. Process startup still costs time.
- Native Vibe tool configuration uses a dedicated fresh empty ACP directory
  and strict `enabled_tools = ["hermes_*", "mcp_hermes_*"]`. Project overrides
  in the user's workspace cannot widen it. This is configuration isolation,
  not an OS sandbox. Trusted workspaces are still required.
- Hermes tools are requested through a per-lease loopback MCP handoff and run
  by Hermes with its normal approval flow. Up to four independent read-only
  calls can batch; other actions run alone. Unoffered, duplicate or
  incompatible requests are rejected. Vibe's permission prompts map to
  allow-once/cancel.
- `agent_thought_chunk` is forwarded to Hermes's reasoning slot/callback even
  around tool handoffs. `test_routing.py` verifies separation with synthetic
  markers through Hermes's real streaming collector. Do not apply the legacy
  HTTP thinking patch for this provider.
- `Client.close()` / `cancel()` propagate to bound sessions and streams;
  cross-thread stop is tested. No blind retry on errors.
- Recognized 401/403 expire, 429 rate-limit, temporary 5xx and quota errors
  give short sanitized messages. Current provider instance pauses the affected
  model for a bounded retry delay (30 s for 429, 10 s for transient outage, or
  structured retry hint). No raw RPC body is echoed; no automatic replay of a
  partially completed prompt.
- Each turn records first event and visible answer arrival separately, context
  occupancy, reported token/cache totals, compaction and errors. Output rate
  includes setup and reasoning, not just decoding. `hermes vibe-panel` exposes the
  latest snapshot plus read-only Vibe allowance freshness/low-threshold state.
  Install or update the companion with `python install.py --install-panel`. Run
  `hermes plugins enable vibe-panel --no-allow-tool-override` then Ctrl+K → Reload
  desktop plugins. To restore a previous package, use `python install.py --rollback-panel ID`
  and reload. Panel 1.3 distinguishes last prompt input from cumulative input and
  current ACP occupancy. None of these is a subscription balance.
- Prewarm (disable with `HERMES_VIBE_PREWARM=0`): starts at most one windowless
  spare on client creation, idle-expires after 30 s and sends no dummy prompt.
  A monotonic deadline prevents late checkout even if the timer is delayed.
  Only interpreter startup overlaps client setup. The trade-off is an extra
  process if the selected client is never used. See [measurements](BENCHMARK.md).
- The host's character counts separate multiline memory entries from subsequent
  instructions. Legacy blocks without trustworthy lengths stay contextual data.
  Cold history uses compact JSON and one attachment per identical image URL;
  native matches send the new turn without re-encoding prior images. ACP can
  resume its own sessions, not import arbitrary Hermes role arrays.

## Verification

```sh
python verify.py --installed
```

`verify.py` resolves the active Desktop Hermes install via `hermes --version`
and its matching `.project-root` marker (not simply the newest environment),
runs the full offline unittest suite under Hermes and the stock Vibe
interpreter, validates the plugin, then runs `install.py --check` (file parity,
pinned Vibe version, `pip check`). No live model prompts are sent. For another
Hermes environment pass `--python PATH_TO_HERMES_PYTHON`. Omitting
`--installed` runs source-only checks.

`python install.py --check-updates` queries PyPI metadata (read-only) and
reports whether a newer official Vibe release exists; it never upgrades.
`--repair-cli` force-reinstalls the pinned wheel. `benchmark.py`,
`smoke_models.py`, `isolation_check.py` and the live parts of `test_routing.py`
are opt-in tooling; do not run them in a chat install. Latest offline suite:
run the Python suites above and `node desktop/test_plugin.mjs` for the renderer contract.

## Chat-only / NAS install

See [`CHAT_INSTALL.md`](CHAT_INSTALL.md) for a runbook an agent can follow from
chat: install non-interactively, relay `OPEN_URL`/`ENTER_CODE` from
`vibe_login.py`, enable only `vibe-stock`, make one cheap verification call,
and report before/after allowances. Use a tagged release from the public repository. Never paste
GitHub or OAuth tokens into chat.

## Maintenance

Source lives in `vibe_stock/`; deploy a verified copy to
`%LOCALAPPDATA%\hermes\plugins\vibe-stock` (Windows) or
`$HERMES_HOME/plugins/vibe-stock` (POSIX). After replacing files, run:

```sh
hermes plugins disable vibe-stock
hermes plugins enable vibe-stock --no-allow-tool-override
```

and verify a **new** session. `hermes plugins validate <dir>` must pass. The
provider uses some internal Hermes helpers (ACP client/bridge, approval gate,
session context) and uses version-sensitive Hermes interfaces; run `verify.py` after
Hermes updates. Disable with `hermes plugins disable vibe-stock`. No Hermes
core patch is used. Recommended limits: keep it on Nano/Flash for daily use and
do not run broad live model sweeps; allowance is finite.
