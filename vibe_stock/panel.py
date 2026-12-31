"""Local-only bridge between ACP turn accounting and the Desktop companion."""

import json
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path


def _read(path, *, strict=False):
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        data = json.loads(raw) if len(raw) <= 1024 * 1024 else None
        if isinstance(data, dict):
            return data
        if strict:
            raise ValueError("Invalid settings")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError) as exc:
        if strict:
            if isinstance(exc, OSError):
                raise
            raise ValueError("Invalid settings") from None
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
    "last_cold_starts",
    "last_live_reuses",
    "last_disk_resumes",
    "last_errors",
    "last_latency_ms",
    "last_first_answer_ms",
    "last_rate_elapsed_ms",
    "last_rate_output_tokens",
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
        try:
            from hermes_constants import get_hermes_home
        except ImportError:
            home = os.environ.get("HERMES_HOME")
            if not home:
                base = os.environ.get("LOCALAPPDATA" if os.name == "nt" else "HOME")
                home = Path(base, "hermes" if os.name == "nt" else ".hermes")
        else:
            home = get_hermes_home()  # Includes context-local profile overrides.
    return Path(home)


# cli.exec truncates merged output at 48,000 characters. Keep room for
# diagnostics on stderr even with every counter present at maximum width.
_SESSION_LIMIT = 16
_publish_lock = threading.Lock()


def _index(data):
    rows = data.get("sessions")
    if not isinstance(rows, dict):
        return {}
    result = {}
    now = time.time()
    for key, row in list(rows.items())[-_SESSION_LIMIT:]:
        if not re.fullmatch("[0-9a-f]{64}", key) or not isinstance(row, dict):
            continue
        updated = row.get("updated")
        counts = _counts(row.get("counts"))
        if type(updated) is int and 0 < updated <= now and counts.get("turns"):
            result[key] = {"updated": updated, "counts": counts}
    return result


@contextmanager
def _locked(path):
    if path.is_symlink():
        raise OSError("Invalid lock")
    # A stable sibling survives replacement of the JSON file. Never unlink
    # it: concurrent writers must all lock the same inode. Close releases
    # the kernel lock even after a crash. Bound waits for optional metrics.
    with _publish_lock, path.open("a+b") as stream:
        deadline = time.monotonic() + 1.0
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError from None
                time.sleep(0.01)
        yield


def _atomic_write(path, data):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            json.dump(data, out)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def publish(snapshot, home=None):
    """Serialize index updates across processes without blocking readers."""
    try:
        root = _home(home)
        with _locked(root / (FILE + ".lock")):
            return _publish(snapshot, root)
    except Exception:  # noqa: BLE001 — optional diagnostics
        return False


def _publish(snapshot, root):
    counts = _counts(snapshot)
    if not counts.get("turns"):
        return False
    sessions = _index(_read(root / FILE))
    row = {"updated": int(time.time()), "counts": counts}
    key = getattr(snapshot, "panel_key", None)
    if isinstance(key, str) and re.fullmatch("[0-9a-f]{64}", key):
        sessions.pop(key, None)
        sessions[key] = row
        if len(sessions) > _SESSION_LIMIT:
            del sessions[next(iter(sessions))]
    _atomic_write(root / FILE, dict(row, sessions=sessions))
    return True


_OPTIONS = {
    "prewarm": ("HERMES_VIBE_PREWARM", "1"),
    "picker": ("HERMES_VIBE_PICKER_WARM", "0"),
    "adaptive": ("HERMES_VIBE_ADAPTIVE_WARM", "0"),
    "retire": ("HERMES_VIBE_ASYNC_RETIRE", "0"),
    "reads": ("HERMES_VIBE_PARK_READS", "0"),
}
_SETTINGS = "vibe-stock-settings.json"


def _valid(key, value):
    return key in _OPTIONS and (value in ("0", "1") or (key == "reads" and value == "auto"))


def _effective(key, saved):
    name, default = _OPTIONS[key]
    value = os.environ.get(name)
    if value is not None:
        return {"value": value if _valid(key, value) else "0", "source": "env"}
    if _valid(key, saved.get(key)):
        return {"value": saved[key], "source": "profile"}
    return {"value": default, "source": "default"}


def preference(key):
    return _effective(key, _saved(_home(None)))["value"]


def _saved(root, *, strict=False):
    path = root / _SETTINGS
    if path.is_symlink():
        return {}
    return {k: v for k, v in _read(path, strict=strict).items() if _valid(k, v)}


def set_option(key, value, home=None):
    if key not in _OPTIONS or (value != "default" and not _valid(key, value)):
        raise ValueError("Invalid option")
    root = _home(home)
    path = root / _SETTINGS
    with _locked(root / (_SETTINGS + ".lock")):
        if path.is_symlink():
            raise OSError("Invalid settings path")
        saved = _saved(root, strict=True)
        if value == "default":
            saved.pop(key, None)
        else:
            saved[key] = value
        _atomic_write(path, saved)


def report(home=None, threshold=20, *, refresh=False):
    root = _home(home)
    data = _read(root / FILE)
    saved = _saved(root)
    updated = data.get("updated")
    return {
        "schema": "vibe-panel/1",
        "runtime": runtime_report(root, refresh=refresh),
        "settings": {key: _effective(key, saved) for key in _OPTIONS},
        "sessions": _index(data),
        "updated": updated
        if type(updated) is int and 0 < updated <= time.time()
        else None,
        "counts": _counts(data.get("counts")),
        "allowance": allowance(root, threshold=threshold),
    }


_RUNTIME_PIN = "3.2.10"


def _runtime_version(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){2}", value):
        return tuple(map(int, value.split(".")))
    return None


def _runtime_latest():
    # Direct TLS: no proxy credentials, cookies, netrc lookup or redirect handler.
    from http.client import HTTPException, HTTPSConnection

    try:
        client = HTTPSConnection("pypi.org", timeout=4)
        try:
            client.request("GET", "/pypi/mistral-vibe/json")
            response = client.getresponse()
            if response.status != 200:
                return None
            limit = 4 * 1024 * 1024
            raw = response.read(limit + 1)
            if len(raw) > limit:
                return None
            version = json.loads(raw)["info"]["version"]
            return version if _runtime_version(version) else None
        finally:
            client.close()
    except (HTTPException, OSError, ValueError, RecursionError, KeyError, TypeError):
        return None


def _runtime_cached(path, now):
    import stat

    try:
        meta = path.lstat()
        if stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and meta.st_size <= 512:
            with path.open("rb") as stream:
                data = json.loads(stream.read(513))
            checked, latest = data["checked"], data["latest"]
            if type(checked) is int and 0 < checked <= now:
                if latest is None or _runtime_version(latest):
                    return latest, checked
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None, None


def _runtime_save(path, latest, checked):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", delete=False) as out:
            tmp = Path(out.name)
            out.write(json.dumps({"latest": latest, "checked": checked}).encode())
        os.replace(tmp, path)
    except OSError:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def runtime_report(home=None, refresh=False):
    """Report availability, not compatibility. Only explicit checks contact PyPI."""
    path = _home(home) / "vibe-stock-runtime.json"
    now = int(time.time())
    latest, checked = _runtime_cached(path, now)
    # Manual refresh bypasses the daily TTL, but not a failed check's cooldown.
    if refresh is True and (checked is None or latest is not None or now - checked >= 900):
        latest = _runtime_latest()
        checked = now = int(time.time())
        _runtime_save(path, latest, checked)
    if checked is None:
        state = "unchecked"
    elif now - checked >= (900 if latest is None else 86400):
        state = "stale"
    elif latest is None:
        state = "unavailable"
    else:
        state = "newer" if _runtime_version(latest) > _runtime_version(_RUNTIME_PIN) else "current"
    return {"pin": _RUNTIME_PIN, "latest": latest, "state": state, "checked": checked}
