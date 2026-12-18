"""Standalone companion: Hermes skips model providers during CLI discovery."""

import json


def setup(parser):
    parser.add_argument("--threshold", type=int, default=20, choices=range(-1, 101),
                        metavar="PCT", help="Warn at or below 0–100%% remaining; -1 disables")


def show(args):
    from .panel import report

    print(json.dumps(report(threshold=None if args.threshold == -1 else args.threshold)))


def register(ctx):
    ctx.register_cli_command(name="vibe-panel", help="Read local Vibe diagnostics",
                             setup_fn=setup, handler_fn=show)
