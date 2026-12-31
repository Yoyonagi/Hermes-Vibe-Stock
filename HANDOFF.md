# HANDOFF — Hermes Vibe Stock

Living notes for the next agent (or the owner) picking up this project.
Update this file when the architecture, deployment, or next steps change.
Do not put credentials, tokens, profiles, or personal data from the Hermes
state in this repository. Current target: **Hermes 1.1.2 / Windows 11**, with
Linux/NAS paths tested separately on an older release.

## Current working version: 0.23.0-rc1 / panel 1.10.0

See README for opt-in picker prediction, history references and auto parking.
Use `bench_efficiency.py` for payload counts and `--picker` for real handshake
measurements. Test `--update-all` and `--rollback-all` on disposable installations.
Verify actual Desktop focus switches before stable promotion. Below: older notes.

Recovery, GIF previews, opt-in retention and pressure retirement: see README. Compare `bench_warm_pressure.py` (synthetic only) and `bench_read.py` (live). Use `bench_vision.py --live --gif` to exercise first-frame previews. Below are 0.18 verification notes.

Tested with unmodified Vibe 3.2.10 in a separate environment. A resume ticket
recreates its private empty cwd by random token, never adopts an existing path.
For live cross-process tests explicitly set HERMES_VIBE_STOCK_RESUME=1 in both
processes, check exact transcript and disk_resumes=1, not just warm_hits.
Live Flash passed exact cross-process recall and queued Hermes read_file with
separate reasoning and answer callbacks. Desktop forms, withdrawal and status
bar remain manual checks. No change to production profiles. The following
older observations are historical.

Native context: check `test_native_meter.py` on 1.1.1. Account for per-request clients, not just agent.client. Recheck renderer, cross-process settlement and plugin loading after Hermes upgrades.

The former reset heuristic is now telemetry only (`context_drops`). Retain the same ACP session on successful Vibe compaction with a matching Hermes transcript. The stock Hermes compressor reads usage.prompt_tokens; never substitute ACP occupancy. Panel 1.8 matches chat metrics by focus; allowance remains profile-wide.

Stock automatic context reduction can be silent. The reset heuristic requires a drop of at least 8192 tokens and a quarter of the comparison baseline (previous occupancy at the same window, or input at/above the window). Do not label these confirmed compactions.

Windows: verify Desktop buttons manually before promoting parked reads. Headless AIAgent with a fresh profile denied an ACP permission; zero tools executed. Stock 3.2.4 sends just toolCallId for main-agent approvals: correlate to tool_call and tool_call_update inside the same session/prompt. Keep raw output out of the approval request. Never treat prompt input as a compaction event. See BENCHMARK.md for the synthetic checks.

Use `check_controls.py --check-options` with Hermes Python in a quiet profile. It temporarily changes stock session options and restores the starting selection. `bench_vision.py --live` is billable and sends synthetic images through Flash, Nano and Flash with exact answer checks. Both scripts expect the project and Hermes source on PYTHONPATH. A successful option check is not an inference test for every effort. The model catalog limit and ACP runtime occupancy denominator can differ; never infer billed usage from either.

Parked reads are experimental and opt-in. Before broadening coverage, test Desktop denial and Stop, slow approvals and model-specific behavior. Two-file Flash streaming and four-way loopback routing passed. Do not equate one ACP prompt with one billed model call.

Windows Hermes 1.0.7, stock Vibe 3.2.4. See README and CHANGELOG for current defaults. Prewarm and resume are on by default. SFW NAS baseline before this release: Hermes 1.0.7 with provider 0.14.0. `test_gateway_decisions.py` uses the real pending gate with an isolated notifier and simulated clock. Desktop separately reads `compute_session_context_breakdown`, overriding the usage frame. Test both. Remaining checks: Desktop approval/deny, Stop and panel rendering, real long chats and a separate NAS upgrade. The notes below are historical, not deployment instructions.

## Historical snapshot (2026-12-18)

- Repository: `Yoyonagi/Hermes-Vibe-Stock` (**public**, `main`). v0.5.0 is
  published at commit `5d81adc` with GitHub release
  https://github.com/Yoyonagi/Hermes-Vibe-Stock/releases/tag/v0.5.0 (source
  archive only). Local checkout: `%USERPROFILE%\Hermes\projects\vibe-stock`.
  v0.4.0 baseline was `37f9427`.
- Runtime on this PC: official unmodified `mistral-vibe==3.2.4` in
  `%USERPROFILE%\Hermes\tools\vibe-stock`, profile in its `profile/` sibling.
- Installed provider: `%LOCALAPPDATA%\hermes\plugins\vibe-stock` (v0.5.0,
  enabled). Default provider is still **openai-codex**, not Vibe.
- CLI companion: `%LOCALAPPDATA%\hermes\plugins\vibe-panel` (enabled) and
  Desktop half `%LOCALAPPDATA%\hermes\desktop-plugins\vibe-panel` (reconciled,
  enabled); Desktop UI reload/visual check still needs a human.
- NAS: separate QNAP Container Station Hermes instance (Debian 13, x86_64,
  Hermes 1.0.4, Python 3.14.9, uid 10000, no sudo, `/opt/data` persistent).
  Vibe Stock v0.5.0 **is installed, signed in and verified there** in the
  SFW profile: public repo cloned to `/opt/data/projects/vibe-stock`, official
  Vibe in `/opt/data/tools/vibe-stock`, provider enabled/hot-loaded in
  `/opt/data/profiles/sfw/plugins/vibe-stock`. Device sign-in returned
  `SIGNED_IN: yes`; one cheap Nano test returned `42` for 17+25 with 0 tool
  calls; allowance probe showed plan INDIVIDUAL, both PAYG flags false and API
  usage 0.0%. Default model/provider was not changed by the install (the SFW
  profile was already on opencode-go/deepseek before the install). See
  `CHAT_INSTALL.md`.
- Current allowance snapshot (read-only probe, total since first tests):
  Vibe ~€254.90 / €255 left (last probe 0.040823% used on NAS ≈ €0.104 total); API
  €25.50 / €25.50 left (0.0% used); plan INDIVIDUAL; both PAYG flags false;
  reset 2027-01-17 01:00 Europe/Paris. Total is tiny but non-zero; ask before
  live sweeps. Do not spend further allowance on this handoff.

## What this project is

A Hermes model provider that speaks to the official Mistral Vibe CLI over ACP
and keeps Hermes as the agent: Hermes owns the model picker, conversation,
memory, tools/approvals and transcript; Vibe supplies its subscription-backed
models and reasoning. The owner's goal is to use the **Vibe allowance**
(€255 pool) rather than the API pool (€25.50), get **Mistral 5 Flash / Nano**
with visible reasoning, and keep the default Hermes provider and standalone
`~/.vibe` settings untouched.

Working UX: open a **new** Hermes chat → model picker → **Mistral Vibe (Stock
ACP)** → `mistral-5-0-flash` or `mistral-5-0-nano`, or
`hermes chat --provider vibe-stock -m mistral-5-0-nano -q "..."`.

## Owner guardrails

- Budget-conscious: never run broad live model sweeps or `smoke_models.py`
  during maintenance. Use offline tests; ask before spending allowance.
- Default provider must stay unchanged; no automatic API/HTTP fallback and no
  changing PAYG/billing settings. If API usage rises, stop and report.
- Never print, commit, copy, or paste credentials, tokens, profile files,
  keyrings or raw RPC error bodies. Use `usage.py` / `hermes quota` only.
- Do not edit `%USERPROFILE%\.vibe` (standalone Vibe). Use the isolated
  profile under the tools venv. Do not patch the official Vibe executable or
  Hermes core to make features work.
- Keep the old `mistral-vibe` HTTP plugin separate; it is not this provider.
- Prefer direct verified work over speculation; communicate plainly and shortly.

## Repository map

```
vibe_stock/
  __init__.py       provider profile, dynamic capabilities/reasoning/vision,
                    model catalog (ACP authoritative), optional prewarm
  bridge.py         ACP subprocess client: spawn/initialize/session, streaming,
                    cancellation, handoff, metrics, error translation
  warm.py           bounded in-process idle leases + transcript validation
  resume.py         opt-in SQLite one-shot cross-process tickets (hashed)
  handoff.py        per-lease loopback MCP server: only queues/batches requests
  isolation.py      private empty ACP cwd + strict enabled_tools profile policy
  capabilities.py   safe reading + validation of isolated Vibe catalog
  diagnostics.py    process-local numeric turn metrics (bounded, salted keys)
  panel.py          allowance/status, diagnostics, profile preferences and opt-in PyPI checks
  plugin.yaml       provider manifest (v0.5.0)
desktop/            standalone `vibe-panel` CLI/Desktop companion
verify.py           offline test/validation/parity runner
install.py          venv + pinned Vibe install, provider copy, model policy
vibe_login.py       device-code helper for chat-only/NAS sign-in
usage.py            read-only Vibe/API allowance probe
benchmark.py, smoke_models.py, isolation_check.py  live/opt-in tools
test_*.py           offline regression suites
CHAT_INSTALL.md     agent runbook for headless/NAS installation from chat
CHANGELOG.md        release history
```

On Windows the installed copy is separate from source; always run
`python verify.py --installed` after editing and copy/reload correctly.

## Hard architecture decisions (do not regress)

1. **Stock CLI only.** Launch the official `vibe-acp` 3.2.4. No custom Vibe
   runtime, no patching site-packages, no direct Mistral HTTP API path.
2. **Billing separation.** Only the paid Vibe profile signed in via official
   Vibe; never set API keys or enable API PAYG as a fallback. Observed tests
   charged Vibe 100% and API 0%, but billing classification remains Mistral's.
3. **Hermes owns tools and approvals.** Vibe sees a scoped loopback MCP server
   (`mcp_hermes`). It only queues requests; Hermes's ordinary executor and
   approval gate run them. Maximum 4 distinct read-only lookups per batch;
   other actions must be alone; unoffered/duplicate/incompatible calls reject.
   Named/required `tool_choice` is enforced before dispatch and answer text.
4. **ACP session reuse is strict.** Same in-process idle lease only on exact
   workspace/model/effort/tools/choice + prior transcript hash + correct
   assistant/tool result match. Max 3 idle leases, 120 s TTL, 25 turns, one
   spare process prewarm only if `HERMES_VIBE_PREWARM=1`. Dead/edited/compacted
   sessions are closed and cold-replayed. No mid-prompt retry.
5. **Cross-process resume is opt-in.** `HERMES_VIBE_STOCK_RESUME=1` stores only
   opaque stock ACP session IDs + SHA-256 scope/transcript hashes in a private
   SQLite file under `HERMES_HOME/vibe-stock-resume/`. One-shot `DELETE
   RETURNING` claim before validation; 24 h, 64 rows, 25 turns. Never restore a
   failed/compacted/claimed ticket; fallback before prompt only.
6. **Reasoning goes to the Hermes reasoning slot.** Forward
   `agent_thought_chunk` to Hermes's reasoning callback/`reasoning_content`
   (not into answer `content`). Keep forwarding late thoughts even after an
   MCP request queues. Tests use synthetic markers through Hermes's real
   streaming collector; no Hermes core patch and no legacy HTTP thinking fix.
7. **Workspace isolation is config isolation, not a sandbox.** ACP runs in a
   fresh empty sibling directory under the private tool venv; profile
   `config.toml` must have `enabled_tools = ["hermes_*", "mcp_hermes_*"]` and
   no `mcp_servers`. Project `config.toml` cannot widen it. Trust workspace and
   install/profile policy.
8. **Cancellation and failures are bounded.** `Client.cancel()` propagates to
   bound children; closing a managed stream triggers cancel from another
   thread. `failure()` hides raw RPC bodies and gives sanitized guidance for
   auth, quota, 403, 429, transient 5xx, context-full. Current provider
   instance pauses the affected model (30 s 429, 10 s transient unless Retry-
   After hint; max 86400 s). No prompt replay after a failure.

## What happened by version

- **v0.1.0** — initial stock ACP provider, isolated Vibe profile, picker,
  streaming, vision tested on Nano, real Hermes tool calls via MCP, quota
  display. Replaced fragile text/XML tool parsing with scoped MCP handoff.
- **v0.2.0** — warm-session mechanism, batch reads, reasoning levels, approval
  mapping and regression tests. Live gateway skill lookup went 25 s → 12 s in
  one measured run; direct follow-up 6.45 s → 0.77 s. Do not treat the 0.77 s
  as a current guarantee.
- **v0.3.0** — independent review fixes (named/required tools, edited tool
  args, repair reinstall), disabled redundant native tools via profile
  allowlist, dead-process checks, cancellation propagation, stricter history
  validation; 75-turn synthetic prompt bytes 94,422 → 77,247 (18.19%) across
  five runs. Private GitHub repo created; commit `795cb92`.
- **v0.4.0** — fixed late thoughts after MCP queue, real Hermes streaming
  collector routing, cross-thread cancel, ACP isolation with fresh empty cwd,
  diagnostics, optional prewarm, CLI update check, POSIX paths; commit
  `37f9427`. Live Nano returned 141 reasoning chars separate from answer;
  Flash DB proof 1,050 reasoning chars / 3-char answer. Prewarm median
  connect→session/new 4.581 s → 1.184 s (3 trials, 6 s lead) — not TTFT.
- **v0.5.0 (current)** — opt-in cross-process resume, dynamic capability
  catalog, `vibe-panel` diagnostics/Desktop pane + low-allowance indicator,
  sanitized error/retry pause, `verify.py --installed`, portability override
  `HERMES_VIBE_VENV`, `vibe_login.py` device-code helper, `CHAT_INSTALL.md`
  runbook. Live tests on this PC: Nano arithmetic answer 42 with 1,661
  reasoning chars in DB; Flash previous test 1,050 reasoning chars; resume
  live test saved a one-shot ticket, new process got `reuse=True` and answered
  `PERSIST-627`; `hermes vibe-panel` returned fresh allowance and counts. A
  first resume test showed cold replay because effort differed (`None` vs
  `low`), not a bug; use identical effort/model/tools for resume.

## Verification actually performed (and limits)

- Last `python verify.py --installed`: **78 Hermes tests, 1 skipped** (the
  stock-interpreter skip), stock Vibe interpreter **4/4 isolation** tests,
  Hermes plugin validation passed with advisory private-import warnings,
  `install.py --check` passed (Vibe 3.2.4 and installed files match).
- Node: `node --check desktop/plugin.js` and `desktop/test_plugin.mjs` passed
  (mocked Desktop SDK contract). `python -B -m unittest test_panel` = 6 tests.
- Plugin validation warnings are expected: internal imports (`_effective_timeout`,
  `_render_message_content`, approval gate, `_SESSION_ID`, OpenAI bridge
  helpers) may break on Hermes upgrades. Always rerun verify after updating Hermes.
- **Not visually verified:** Desktop diagnostics pane after Ctrl+K reload; CLI
  `hermes vibe-panel` output was verified directly. **Not manually clicked:**
  interactive allow/deny approval in Desktop and Stop button (unit/synthetic
  collector + peer-cancel tests pass). **Not tested:** actual NAS install,
  long multi-hour coding sessions, silent ACP auto-compaction detection,
  cross-restart resume with a prompt that requires native tool state.
  The Desktop `.hermes-package.json` was reconciled via
  `hermes_cli.desktop_plugin_halves.reconcile_desktop_halves`; if the pane
  doesn't appear, use Ctrl+K → Reload desktop plugins (or restart Desktop).

## Diagnostics / quota commands

```sh
hermes quota vibe                 # cached UI render; may be a few minutes old
hermes quota refresh              # explicit provider refresh; spends no model usage
hermes vibe-panel --threshold 20  # read-only JSON latest snapshot + allowance
python install.py --check         # installed file parity + pip check
python install.py --check-updates # read-only PyPI version/pin check
python install.py --repair-cli    # force reinstall pinned wheel (offline to Vibe usage)
```

`vibe-panel` is read-only: it reads `HERMES_HOME/quota_cache.json` and the
exported `HERMES_HOME/vibe-stock-panel.json`; it never refreshes quota or calls
a provider. Stale >15 min, expired reset window, or unavailable data never
warns. The warning is informational only; there is no hard spending cap.

## Next steps (priority order)

1. **Validate the candidate before rollout.** Run `python -B verify.py`,
   `node desktop/test_plugin.mjs`, then the opt-in prompt-free startup check
   in BENCHMARK.md. The checkout is not the installed build. Preserve existing
   files and use the installer only when idle and approved. Recheck both the
   provider and companion. Do not mix the following historical records with
   the current verification results.
2. **Owner-visible Windows checks:** have the owner press Ctrl+K → Reload
   desktop plugins; confirm the **Vibe diagnostics** pane renders and the
   low-allowance warning threshold changes. If needed, restart Hermes Desktop
   only (not a core patch). Try one interactive approval/deny and Desktop Stop
   when convenient, reading only sanitized logs.
3. **NAS chat-only install (done):** public clone, `install.py --install`,
   `hermes plugins enable vibe-stock`, device sign-in (`SIGNED_IN: yes`),
   read-only allowance probe (INDIVIDUAL, both PAYG false, API 0.0%), and ONE
   cheap Nano check returning `42` all passed on the SFW agent. `/opt/data`
   is persistent; `$HOME` there can be a stale non-Linux path, so keep using
   explicit `/opt/data/...` paths (`install.py` now defaults to
   `/opt/data/tools/vibe-stock` when `/opt/data` exists). Do not run live
   sweeps; the NAS agent and owner can use Nano/Flash in a new chat now.
4. **Spend control and real-world soak:** use Flash/Nano naturally for a few
   days before adding more features. Look at actual token/latency/allowance
   deltas, compaction behavior and whether prewarm helps; avoid live benchmark
   sweeps. Do not enable `HERMES_VIBE_PREWARM=1` or `_RESUME=1` by default
   without measuring and deciding with the owner.
5. **Later improvements only if needed:** true integrated reasoning-off effort
   mapping check for every model; stronger native-tool isolation (if stock Vibe
   ignores allowlists, stop and report rather than patching); graceful migration
   of the panel installer into `install.py`; optional session persistence beyond
   current one-shot tickets only after live multi-turn evidence.

## Rollback and recovery

- To disable the provider: `hermes plugins disable vibe-stock`; existing chats
  keep working on their selected model/provider. Enable with
  `hermes plugins enable vibe-stock --no-allow-tool-override`.
- Source rollback for v0.4 is commit `37f9427` (copy `vibe_stock/*.py`,
  `vibe_stock/plugin.yaml` to the installed provider, then disable/enable).
  Keep the Vibe sign-in profile and `~/.vibe` intact.
- If the Vibe CLI is missing or wrong: `python install.py --check` then
  `python install.py --repair-cli` (force reinstall). Never run `pip install`
  over the profile or copy credentials into the repository.
- Re-login later: run `vibe_login.py` with Vibe venv Python and the profile
  env; it prints only URL/code. Delete only a corrupted ticket DB under
  `HERMES_HOME/vibe-stock-resume/` when the provider is stopped — not the
  credentials/profile.

## Open decisions for the owner

- Enable prewarm/resume by default after measurements, or keep opt-in?
- Is the Desktop diagnostics pane worth keeping as a separate `vibe-panel`
  plugin, or should it be folded into the provider installer later?

## Implementation gotchas learned here

- Mistral tool-call IDs from Hermes can be rewritten to a non-Mistral format;
  the bridge normalizes/handles ACP IDs and validates exact ID/name/args hashes.
  Do not loosen `warm.delta` matching to "make reuse show up."
- The reasoning field was already separately stored in early v0.4 tests; the
  real late-thought bug was after an MCP request queued (`h.calls` non-empty).
  Keep `agent_thought_chunk` passing regardless of `h.calls`.
- Vibe 3.2.4 `ResumeSessionResponse` omits `sessionId`; `resume.open_session`
  injects it after checking `configOptions` and capability. Do not switch to
  `session/load` (replays history updates to the client).
- Built-in reader `hermes plugins show vibe-stock` reports version from
  `plugin.yaml`; bump it for every release so source/installed parity is meaningful.
- Windows tests need the Hermes bundled/venv Python and explicit `PYTHONPATH`
  (Hermes workspace + venv site-packages + project). Running the system Python
  alone misses Hermes helpers; the stock Vibe venv Python is for isolation and
  live Vibe tools, not Hermes unit tests.
- Shell cwd can drift between calls; use absolute paths or `cd` at the start of
  every command, especially Git Bash `git -C` versus `cd ... && git`.
- Keep all tests deterministic/offline; synthetic markers and mocks are fine.
  Never call real Vibe for unit tests or repeat live runs during verification.
