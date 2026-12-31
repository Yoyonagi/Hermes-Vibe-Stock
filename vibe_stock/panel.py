"""Local-only bridge between ACP turn accounting and the Desktop companion."""

import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path


def _read(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        data = json.loads(raw) if len(raw) <= 1024 * 1024 else None
        if isinstance(data, dict):
            return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _stamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Missing timezone")
    return stamp.timestamp()


def allowance(home, *, now=None, threshold=20):
    data = _read(Path(home) / "quota_cache.json")
    now = time.time() if now is None else now
    probe = _read(Path(home) / "vibe-stock-allowance.json")
    # The stock quota provider may only retain the monthly Vibe and API rows.
    probe_time = _fetched(probe, now)
    if probe_time > _fetched(data, now):
        data = probe
    monthly = _window(data, ("Vibe",), now, threshold)
    labels = ("Vibe weekly", "Vibe week")
    fallback = probe if monthly["state"] == "fresh" and probe_time and data is not probe else None
    monthly["weekly"] = _window(data, labels, now, threshold, fallback=fallback)
    return monthly


def _fetched(data, now):
    try:
        fetched = _stamp(data.get("fetched_at"))
        return fetched if fetched <= now else 0
    except (TypeError, ValueError, OverflowError, OSError):
        return 0


def _window(data, labels, now, threshold, *, fallback=None):
    unknown = {"state": "unavailable", "low": False, "remaining": None, "age": None}
    try:
        provider = data["providers"]["vibe"]
        windows = [w for w in provider["windows"] if isinstance(w, dict) and w.get("label") in labels]
        if not windows and fallback is not None:
            if not all(isinstance(row, dict) and isinstance(row.get("label"), str)
                       and row["label"].strip() for row in provider["windows"]):
                return unknown
            return _window(fallback, labels, now, threshold)
        if len(windows) != 1 or provider.get("unavailable_reason"):
            return unknown
        used = windows[0]["used_percent"]
        if type(used) not in (int, float) or not 0 <= used <= 100:
            return unknown
        age = now - _stamp(data["fetched_at"])
        reset = windows[0].get("reset_at")
        if age < 0:
            return unknown
        if (
            age > 900
            or data.get("stale")
            or provider.get("stale")
            or (reset is not None and _stamp(reset) <= now)
        ):
            return dict(unknown, state="stale", age=int(age))
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, OSError):
        return unknown
    remaining = 100 - used
    return {
        "state": "fresh",
        "low": type(threshold) is int and 0 <= remaining <= threshold <= 100,
        "remaining": remaining,
        "reset_at": datetime.fromisoformat(reset).isoformat() if reset else None,
        "age": int(age),
    }


FILE = "vibe-stock-panel.json"
FIELDS = (
    "turns",
    "errors",
    "hermes_compactions",
    "acp_compactions",
    "context_drops",
    "last_compacted",
    "warm_hits",
    "live_reuses",
    "disk_resumes",
    "cold_starts",
    "resume_fallbacks",
    "acp_prompts",
    "setup_samples",
    "setup_ms",
    "history_skipped",
    "expired_reads",
    "parked_batches",
    "delivered_reads",
    "first_events",
    "first_event_ms",
    "first_answers",
    "first_answer_ms",
    "last_input_tokens",
    "context_used",
    "context_size",
    "rate_output_tokens",
    "rate_elapsed_ms",
    "total_reports",
    "thought_reports",
    "input_reports",
    "output_reports",
    "cached_read_reports",
    "cached_write_reports",
    "first_chunks",
    "first_chunk_ms",
    "latency_ms",
    "usage_reports",
    "total_tokens",
    "thought_tokens",
    "input_tokens",
    "output_tokens",
    "cached_read_tokens",
    "cached_write_tokens",
)


def _counts(data):
    if not isinstance(data, dict):
        return {}
    return {
        k: data[k] for k in FIELDS if type(data.get(k)) is int and 0 <= data[k] < 2**53
    }


def _home(home):
    if home is None:
        home = os.environ.get("HERMES_HOME")
        if not home:
            try:
                from hermes_constants import get_hermes_home

                home = get_hermes_home()
            except ImportError:
                base = os.environ.get("LOCALAPPDATA" if os.name == "nt" else "HOME")
                home = Path(base, "hermes" if os.name == "nt" else ".hermes")
    return Path(home)


def publish(snapshot, home=None):
    """Best effort, latest completed session only. Never called by the reader."""
    tmp = None
    try:
        counts = _counts(snapshot)
        if not counts.get("turns"):
            return False
        root = _home(home)
        with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as out:
            tmp = Path(out.name)
            json.dump({"updated": int(time.time()), "counts": counts}, out)
        os.replace(tmp, root / FILE)
        return True
    except Exception:  # noqa: BLE001 — an optional diagnostic must never break a turn
        return False
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def report(home=None, threshold=20):
    root = _home(home)
    data = _read(root / FILE)
    updated = data.get("updated")
    return {
        "schema": "vibe-panel/1",
        "updated": updated
        if type(updated) is int and 0 < updated <= time.time()
        else None,
        "counts": _counts(data.get("counts")),
        "allowance": allowance(root, threshold=threshold),
    }
