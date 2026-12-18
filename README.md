# Mistral Vibe (Stock ACP) — Windows / Hermes 1.0.6

Select the provider in a new Hermes chat, or `hermes chat --provider vibe-stock -m mistral-5-0-nano -q "Hello"`. Uses the official unmodified mistral-vibe 3.2.4 in `%USERPROFILE%\Hermes\tools\vibe-stock\Scripts`. Sign in from a new PowerShell window using the provider profile:

```powershell
$env:VIBE_HOME = "$HOME\Hermes\tools\vibe-stock\profile"
& "$HOME\Hermes\tools\vibe-stock\Scripts\vibe.exe" --setup
```

Close that window afterwards to avoid changing the standalone CLI environment. No inference API key is required. Vibe settings and logs live in the adjacent `profile` directory, separate from the standalone CLI. On this machine, Windows sign-in is shared. Never share that profile.

## Billing
From an empty directory created under this project, run `%USERPROFILE%\Hermes\tools\vibe-stock\Scripts\python.exe ..\usage.py` before and after a test. It uses Vibe's credential provider for read-only subscription and budget checks; no credentials printed. Check both PAYG flags. The plugin does not change or enforce billing settings. Stock sessions tested on Dec 18 charged Vibe, not API. Future classification is Mistral's decision. No direct API inference fallback in this provider; Hermes global fallback settings are independent.

## Operation (0.4.0)

Bound Hermes sessions reuse a private ACP process only for an exact matching history, current user or matching tool result, workspace, model, tools and effort. Concurrent calls cannot borrow a busy session. Three idle slots, 120 seconds idle lifetime, maximum 25 completions per lease. Closing a chat does not immediately evict idle leases. Unbound requests and edited history start cold. Normal cold starts replay Hermes context, including embedded images. Vibe uses its own prompt, logs and workspace privileges: trusted workspaces only. Ask mode requests are routed to Hermes with allow-once or cancel. Native Vibe actions are not sandboxed by Hermes. Model visibility follows session/new, not the larger bootstrap cache. Picker discovery is cached for five minutes. GLM 5.3 is text-only.

An authenticated loopback MCP endpoint lives with each lease. It queues requests only during a turn. Hermes dispatches them through its regular approval and execution pipeline. Up to four distinct read-only lookups may be batched. Other requests run alone. This is not arbitrary nested tool execution. Never use an ACP transcript as the source of a tool command.

## Install on Windows

Use Python 3.14 and Hermes 1.0.6. `python install.py --install` creates the dedicated venv and installs into HERMES_HOME or the default LocalAppData profile; refuses to overwrite a plugin. Follow the sign-in instructions it prints. `python install.py --check` verifies package version, dependencies and installed files. `--repair-cli` reinstalls the pinned requirement into the dedicated environment. Never distribute the venv or profile. The separate Quotas panel extension is local, not bundled. `hermes quota vibe` shows cached balances.

In the Hermes Python environment with this folder on PYTHONPATH run `python -m unittest discover` offline. `benchmark.py`, `isolation_check.py`, `smoke_models.py` are LIVE and consume Vibe allowance. Run from an empty trusted folder. For usage.py use the Vibe interpreter, not Hermes Python.

## Reliability and limits

The isolated profile uses `enabled_tools = ["hermes_*", "mcp_hermes_*"]` at the top of config.toml. ACP starts in a fresh empty directory, not the user project. The allowlist is checked before each prompt. This is not an OS sandbox; trust the install, profile, parent directories and managed policy. The provider does not change standalone settings. A dead idle agent is replaced before the next prompt. There is deliberately no mid-prompt retry. Closing a bound client sends session/cancel when possible and terminates the child. Already executed host actions cannot be undone. No native session is restored across restarts.

Offline `python -c "from test_reliability import measure; print(measure())"` exercises 75 synthetic turns with the real lease manager and prompt builder. Five identical runs per version: 3 cold starts, 94,422 UTF-8 bytes before vs 77,247 after. Not a measurement of inference costs, speed or model quality.

## 0.4 integration

- Vibe's public ACP thought updates go to Hermes reasoning fields and callbacks, including on tool turns. Plain answer text never substitutes for missing provider reasoning. No Hermes core patch. `test_routing.py` uses synthetic markers through the Hermes streaming collector and exercises client cancellation and stream closure from another thread.
- `Vibe ACP session totals` in agent.log shows numeric session metrics (latency in milliseconds, tokens, cache reads and detected compactions). In-memory totals expire by eviction after 128 distinct session keys or process exit. This is not an allowance estimate. Silent compaction may not be observable. After restart rely on Hermes history, not unchecked Vibe session IDs from deleted working directories.
- Optional `HERMES_VIBE_PREWARM=1` in the gateway environment starts at most one spare per loaded provider instance on client construction. Expires after 30 seconds; consumes memory but sends no dummy inference. In three trials per mode with six seconds lead, median time from connect to session/new was 4.581s cold and 1.184s prepared. Not a time-to-first-token benchmark. Leave unset to disable.
- `python install.py --check-updates` compares PyPI metadata and Python version with the CLI pin, without changing packages. POSIX path support is experimental, not a NAS deployment. Run `python -m unittest projects/vibe-stock/test_isolation.py` from the workspace with the Vibe interpreter for the stock config discovery check skipped under Hermes.

## Maintenance
Source: `vibe_stock/`; deployed copy: `%LOCALAPPDATA%\hermes\plugins\vibe-stock`. Copy just the .py files and plugin.yaml after validation. Run `hermes plugins validate projects/vibe-stock/vibe_stock` from the Hermes workspace. Run `test_stock.py` in the matching Hermes interpreter with its package root and dependencies on PYTHONPATH. `smoke_models.py` is a LIVE test and consumes allowance for every available model. After replacing files, disable then re-enable only this plugin with `hermes plugins enable vibe-stock --no-allow-tool-override` after `hermes plugins disable vibe-stock`. Verify a new session. This uses internal Hermes ACP and approval helpers, so rerun tests after updates. Disable with `hermes plugins disable vibe-stock`; no default changes needed.