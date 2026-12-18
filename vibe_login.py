"""Device-code sign-in for the Vibe profile used by Hermes.

Run with the Vibe interpreter; print only URL/code, never tokens. Intended for
chat-only installations where the agent can relay credentials to the owner.
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path


def _default_root():
    explicit = os.environ.get("HERMES_VIBE_VENV")
    if explicit:
        return Path(explicit).expanduser()
    if os.name != "nt" and Path("/opt/data").is_dir():
        return Path("/opt/data/tools/vibe-stock")
    return Path.home() / "Hermes/tools/vibe-stock"


def _prepare_environment(profile=None):
    if profile is not None:
        os.environ["VIBE_HOME"] = str(profile)
    elif not os.environ.get("VIBE_HOME"):
        os.environ["VIBE_HOME"] = str(_default_root() / "profile")
    # Device flow avoids a local browser callback; POSIX headless default too.
    os.environ["VIBE_CLI_OIDC_FLOW"] = "device"
    if os.name == "nt":
        os.environ.setdefault("VIBE_CLI_OIDC_ENABLED", "1")


async def run_login(service, *, print_fn=print):
    attempt = await service.start(flow="device")
    fields = (attempt.verification_uri, attempt.user_code)
    for _ in range(200):
        fields = (attempt.verification_uri, attempt.user_code)
        if all(fields) or attempt.status in ("failed", "cancelled", "completed"):
            break
        await asyncio.sleep(0.05)
    if all(fields):
        url, code = fields
        print_fn("OPEN_URL: " + url)
        print_fn("ENTER_CODE: " + code)
        if attempt.verification_uri_complete:
            print_fn("COMPLETE_URL: " + attempt.verification_uri_complete)
        print_fn(
            "WAITING: approve this sign-in in your browser. Do not share the code."
        )
        sys.stdout.flush()
    if attempt.task is not None:
        await attempt.task
    if attempt.status == "completed":
        print_fn("SIGNED_IN: yes")
        return 0
    safe = "/".join(str(x) for x in (attempt.error_type, attempt.error_reason) if x)
    print_fn("SIGNED_IN: no" + ((" (" + safe + ")") if safe else ""))
    return 1


async def _run(profile=None):
    _prepare_environment(profile)
    from vibe.setup.auth._oidc_service import OidcService

    return await run_login(OidcService.from_env(require_flag=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        type=Path,
        help="Profile directory; defaults to the provider's isolated profile",
    )
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run(args.profile))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
