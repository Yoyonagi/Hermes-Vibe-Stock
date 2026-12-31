"""Read subscription and budget without issuing an inference request."""

import argparse
import asyncio
import json
import math
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def _timestamp(value):
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except (ValueError, TypeError):
        return False


def _week(item):
    if not isinstance(item, dict) or item.get("name") != "week":
        return None
    used = item.get("usage_percentage")
    reset = item.get("resets_at")  # null until the next request starts a window
    if type(used) not in (int, float) or not 0 <= used <= 100:
        return None
    if reset is not None and not _timestamp(reset):
        return None
    return dict(name="week", usage_percentage=used, resets_at=reset)


def sanitize(data):
    result = {}
    for key in ("plan_name", "vibe_payg_enabled", "api_payg_enabled", "currency"):
        if key in data and isinstance(data[key], (str, bool, type(None))):
            result[key] = data[key]
    for key in ("api_budget", "vibe_budget"):
        raw = data.get(key)
        if raw is None and key in data:
            result[key] = None
        if not isinstance(raw, dict):
            continue
        budget = result[key] = {}
        for field in ("initial_budget", "usage_percentage", "used_budget", "remaining_budget"):
            value = raw.get(field)
            if type(value) is int or (type(value) is float and math.isfinite(value)):
                budget[field] = value
        for field in ("included", "payg_enabled"):
            if field in raw and isinstance(raw[field], (bool, type(None))):
                budget[field] = raw[field]
        if isinstance(raw.get("currency"), str):
            budget["currency"] = raw["currency"]
        if "reset_at" in raw and (raw["reset_at"] is None or _timestamp(raw["reset_at"])):
            budget["reset_at"] = raw["reset_at"]
        windows = raw.get("windows")
        if key == "vibe_budget" and isinstance(windows, list):
            budget["windows"] = [week for w in windows if (week := _week(w))]
    return result


def save_panel_cache(home, raw, fetched_at):
    """Export only Vibe windows, never account or API details, to an explicit profile."""
    budget = sanitize(raw).get("vibe_budget") or {}
    included = budget.get("included")
    if included is None:
        included = budget.get("initial_budget", 0) > 0
    windows = []
    if included and (raw["vibe_budget"].get("reset_at") is None or "reset_at" in budget):
        windows.append(dict(label="Vibe", used_percent=budget.get("usage_percentage"),
                            reset_at=budget.get("reset_at")))
        windows.extend(dict(label="Vibe weekly", used_percent=w["usage_percentage"],
                            reset_at=w["resets_at"]) for w in budget.get("windows", []))
    snapshot = {"fetched_at": fetched_at, "providers": {"vibe": {"windows": windows}}}
    with tempfile.NamedTemporaryFile(mode="w", dir=home, delete=False) as out:
        tmp = Path(out.name)
    try:
        tmp.write_text(json.dumps(snapshot, allow_nan=False), encoding="utf-8")
        os.replace(tmp, home / "vibe-stock-allowance.json")
    finally:
        tmp.unlink(missing_ok=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel-cache", type=Path, metavar="HERMES_HOME",
                        help="Also save a Vibe-only snapshot in this profile directory")
    args = parser.parse_args()
    if not os.environ.get("VIBE_HOME"):
        explicit = os.environ.get("HERMES_VIBE_VENV")
        if explicit:
            root = Path(explicit).expanduser()
        elif os.name != "nt" and Path("/opt/data").is_dir():
            root = Path("/opt/data/tools/vibe-stock")
        else:
            root = Path.home() / "Hermes/tools/vibe-stock"
        os.environ["VIBE_HOME"] = str(root / "profile")

    from vibe.core.config.default_orchestrator import build_default_orchestrator
    from vibe.core.config.harness_files import init_harness_files_manager
    from vibe.core.platform_auth import MistralPlatformHTTPClient
    from vibe.core.platform_auth._mistral import mistral_credentials


    init_harness_files_manager("user", "project")
    c = (await build_default_orchestrator()).config
    m = mistral_credentials(c)
    if not m:
        raise SystemExit("Vibe sign-in needed")
    async with MistralPlatformHTTPClient(
        base_url="https://api.mistral.ai/v1", credentials=m.credentials, timeout=10
    ) as client:
        for p in ("subscription", "budget"):
            r = await client.get("billing/" + p)
            if not r.is_success:
                raise SystemExit(str(r.status_code))
            raw = r.json()
            print(json.dumps(sanitize(raw)))
            if p == "budget" and args.panel_cache:
                save_panel_cache(args.panel_cache, raw, datetime.now(UTC).isoformat())


if __name__ == "__main__":
    asyncio.run(main())