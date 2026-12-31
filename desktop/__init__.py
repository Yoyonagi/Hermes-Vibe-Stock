"""Standalone companion: Hermes skips model providers during CLI discovery."""

import json
import os
from pathlib import Path


def _fail(message=None):
    # argparse messages may echo untrusted input into cli.exec's merged stream.
    print(json.dumps({"error": "Panel action unavailable"}))
    raise SystemExit(2) from None


def setup(parser):
    parser.error = _fail
    parser.allow_abbrev = False
    parser.add_argument("--threshold", type=int, default=20, choices=range(-1, 101),
                        metavar="PCT", help="Warn at or below 0–100%% remaining; -1 disables")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--set-option", nargs=2, action="append", metavar=("KEY", "VALUE"))
    actions.add_argument("--check-runtime", action="count", default=0)


def show(args):
    from .panel import _home, report, set_option

    try:
        root = _home(None)
        if args.set_option or args.check_runtime:
            # Hermes resolves --profile before plugin dispatch. Never infer a
            # writable default when the CLI did not bind a profile directory.
            if (not root.is_absolute() or not root.is_dir()
                    or root != Path(os.environ.get("HERMES_HOME", ""))
                    or len(args.set_option or []) + args.check_runtime != 1):
                raise ValueError
            if args.set_option:
                set_option(*args.set_option[0], home=root)
        result = report(root, threshold=None if args.threshold == -1 else args.threshold,
                        refresh=bool(args.check_runtime))
    except (OSError, ValueError):
        _fail()
    print(json.dumps(result))


def register(ctx):
    ctx.register_cli_command(name="vibe-panel", help="View Vibe diagnostics and manage profile preferences",
                             setup_fn=setup, handler_fn=show)