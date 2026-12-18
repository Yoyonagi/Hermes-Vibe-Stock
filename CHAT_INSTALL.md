# Installing Hermes-Vibe-Stock from a chat

For headless NAS/container hosts where the owner has no monitor. Another Hermes
agent with shell access performs the install and relays only the one-time
sign-in link/code to its owner in their chat. This uses the official Vibe CLI,
not an API key. Keep the existing default provider unchanged.

## Rules for the installing agent

- Confirm with the owner before installing or signing in. Never request or log
  a password, OAuth token, keyring secret, or raw RPC error body.
- Use the profile in which the owner chats (`$HERMES_HOME`); do not edit another
  profile. Keep `~/.vibe` and the standalone CLI settings untouched.
- Do not run `smoke_models.py`, `benchmark.py`, `isolation_check.py`, or a
  broad model sweep during installation. They spend subscription allowance.
- Do not change billing settings, switch the default provider, enable PAYG, or
  add API-key fallback. If a step fails, stop and report the sanitized status.

## 1. Source

Clone the public repository into the persistent Hermes projects directory:

```sh
mkdir -p "$HOME/Hermes/projects"
git clone --depth 1 https://github.com/Yoyonagi/Hermes-Vibe-Stock.git "$HOME/Hermes/projects/vibe-stock"
```

The release contains source/tests only: no `.venv`, profile, credentials, or
conversation logs. Never ask for a GitHub token or password.

## 2. Preflight and install (non-interactive)

```sh
python3 --version          # 3.12 or newer
uname -m                   # Linux x86_64 or aarch64 (official Vibe wheels)
cd "$HOME/Hermes/projects/vibe-stock"
python3 install.py --install
```

This creates a dedicated Vibe venv at `$HOME/Hermes/tools/vibe-stock`
(`bin/vibe-acp`, `bin/vibe`, `bin/python` on POSIX), installs the pinned `mistral-vibe` wheel, writes the isolated profile
policy, and copies the plugin into `$HERMES_HOME/plugins/vibe-stock`. It does
not touch the default provider or sign in. pip can take several minutes; run it
as a background shell job and wait for completion rather than assuming success.
If `$HOME/Hermes/tools/vibe-stock` was overridden with `HERMES_VIBE_VENV`, use
the same value for the provider and login helper.

If `python3 install.py --check` fails, stop and report the sanitized message.
On a non-x86_64/aarch64 CPU, check PyPI first; the pinned release has only
manylinux x86_64/aarch64 and musllinux x86_64 wheels.

## 3. Device-code sign-in (relay link to owner)

The helper uses Vibe's own OIDC device flow and official credential store. It
prints only a short-lived URL and code, then waits; it never prints tokens.

```sh
VIBE_HOME="$HOME/Hermes/tools/vibe-stock/profile" \
  "$HOME/Hermes/tools/vibe-stock/bin/python" \
  "$HOME/Hermes/projects/vibe-stock/vibe_login.py"
```

Run this as a background shell process (not as an interactive TUI; no browser
runs on the NAS). Wait for lines beginning `OPEN_URL:` and `ENTER_CODE:`; send
those two lines to the owner in chat with a note: open the URL and enter the
code from any browser. Do not screen-share token files or logs. When the owner
authorizes, wait for `SIGNED_IN: yes` (exit 0). The helper can also be run
later from `$HOME/Hermes/tools/vibe-stock/vibe_login.py`; it defaults to that
profile. If the attempt expires (`SIGNED_IN: no`), ask before starting another.

Verify the account and allowances using Vibe's read-only usage probe:

```sh
cd "$HOME/Hermes/tools/vibe-stock"
VIBE_HOME="$HOME/Hermes/tools/vibe-stock/profile" \
  "$HOME/Hermes/projects/vibe-stock/usage.py"
```

Use the Vibe interpreter for `usage.py` (`bin/python`), not Hermes Python.
Confirm the plan is INDIVIDUAL and both PAYG flags are false. If API PAYG is
enabled, stop and tell the owner instead of changing billing settings.

## 4. Enable only this plugin

```sh
hermes plugins enable vibe-stock --no-allow-tool-override
hermes plugins show vibe-stock
```

On Hermes 1.0.4+ this hot-reloads the provider for new sessions in the profile
where the shell is running. If the command reports that a gateway restart is
needed, tell the owner; do not kill the gateway running this chat mid-turn.
`hermes auth status vibe-stock` should report logged in if available.

## 5. One cheap verification call

Use a disposable empty directory as the working directory and one short prompt
with at most one turn. It should cost a tiny fraction of one euro-cent of Vibe
allowance; API usage must remain unchanged.

```sh
SMOKE=$(mktemp -d)
cd "$SMOKE"
hermes chat --ignore-rules --provider vibe-stock -m mistral-5-0-nano \
  --max-turns 1 -q "Reply OK only. No tools. No file or terminal use."
rm -rf "$SMOKE"
```

Re-run the read-only usage probe. Report the before/after allowance numbers and
that API stayed at zero. If the call fails, stop and report the error summary;
do not enable fallback providers or retry repeatedly.

## 6. Use

Tell the owner to open a **new** chat in the same profile, open the model picker,
choose **Mistral Vibe (Stock ACP)**, then Nano (`mistral-5-0-nano`) or Flash
(`mistral-5-0-flash`). The default provider remains Codex/whatever was set
before. Reasoning appears in Hermes's reasoning panel/slot, not in the answer.

## Recovery

- Re-login later: rerun the `vibe_login.py` command in step 3 and relay the new
  code. Credentials and logs live only under `$HOME/Hermes/tools/vibe-stock`;
  do not copy or print them.
- If `bin/vibe-acp` or the version is wrong: `python3 install.py --check` from
  the source directory; `--repair-cli` reinstalls the pinned wheel.
- Keep the repository source and the tools venv across container restarts;
  transient `/tmp` or image layers are not persistent.