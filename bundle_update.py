"""Offline-capable update transaction for a trusted checkout and dedicated venv."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from contextlib import ExitStack
from pathlib import Path

# Leave profile, login helpers, local data and all other siblings in place.
RUNTIME = (
    ("pyvenv.cfg", "Scripts", "Lib", "Include", "share")
    if os.name == "nt"
    else ("pyvenv.cfg", "bin", "lib", "lib64", "include", "share")
)


def _local(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError(f"Redirected update path: {path}")
    return path


def _run(*args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PIP_")}
    env.update(
        NETRC=os.devnull,
        PIP_CONFIG_FILE=os.devnull,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        PIP_NO_INPUT="1",
        PIP_KEYRING_PROVIDER="disabled",
    )
    return subprocess.check_output(args, timeout=300, env=env, text=True).strip()


def _verify(app, folder):
    python, acp, cli = app.commands(folder, os.name == "nt")
    if not all(p.is_file() for p in (python, acp, cli, folder / "pyvenv.cfg")):
        raise ValueError("Missing Vibe runtime; use --install or --repair-cli")
    version = _run(
        python,
        "-IB",
        "-c",
        "from importlib.metadata import version; print(version('mistral-vibe'))",
    )
    _run(python, "-IB", "-m", "pip", "check")
    return version


def _build(app, folder, wheels, source=None):
    # Console scripts embed absolute paths. Rebuild at destination from the
    # exact wheel set verified in staging; never relocate generated launchers.
    flags = ["--without-scm-ignore-files"] if sys.version_info >= (3, 13) else []
    _run(sys.executable, "-I", "-m", "venv", *flags, folder)
    python = app.commands(folder, os.name == "nt")[0]
    pip = (python, "-IB", "-m", "pip")
    package = "mistral-vibe==" + app.VERSION
    if source is not None:
        _run(
            *pip, "download", "--only-binary=:all:", "--dest", wheels, *source, package
        )
    _run(
        *pip,
        "install",
        "--no-index",
        "--find-links",
        wheels,
        "--only-binary=:all:",
        package,
    )
    if _verify(app, folder) != app.VERSION:
        raise RuntimeError("Wrong Vibe version")


def _runtime_hash(folder):
    digest = hashlib.sha256()

    def visit(path):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        if path.is_symlink():
            digest.update(b"link" + os.fsencode(os.readlink(path)))
        elif _local(path).is_dir():
            for child in sorted(path.iterdir()):
                visit(child)
        elif path.is_file():
            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
        else:
            raise ValueError("Unexpected runtime entry")

    for name in RUNTIME:
        if os.path.lexists(folder / name):
            visit(folder / name)
    return digest.hexdigest()


def _hash(files):
    return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}


def _move(stack, src, dst):
    if os.path.lexists(dst):
        raise RuntimeError(f"Unexpected destination: {dst}")
    src.rename(dst)
    stack.callback(dst.rename, src)


def _stash(folder, dest):
    for name in RUNTIME:
        if os.path.lexists(folder / name):
            (folder / name).rename(dest / name)


def update(app, restore=None, wheelhouse=None, *, recover=None):
    if recover is not None and (restore is not None or wheelhouse is not None
                                or not re.fullmatch(r"bundle-[0-9a-f]{32}", recover)):
        raise ValueError("Expected a local recovery ID only")
    if restore is not None and not re.fullmatch(r"bundle-[0-9a-f]{32}", restore):
        raise ValueError("Expected a local bundle backup ID")
    _local(app.HOME)
    _local(app.VENV.absolute().parent)
    backups = _local(app.HOME / "vibe-stock-backups")
    plugins = _local(app.HOME / "plugins")
    venv = _local(app.VENV.absolute())
    if Path(sys.prefix).resolve().is_relative_to(venv.resolve()):
        raise ValueError("Run with a Python outside the Vibe runtime")
    if not venv.is_dir() or any(
        p.resolve().is_relative_to(venv.resolve())
        or venv.resolve().is_relative_to(p.resolve())
        for p in (plugins, backups)
    ):
        raise ValueError("Expected a separate existing Vibe environment")
    for name in RUNTIME:
        if name != "lib64":
            _local(venv / name)
    with app._installation_lock(recovering=recover is not None) as lock:
        if recover is not None:
            try:
                return _recover(app, recover, backups, plugins, venv, lock)
            except (OSError, ValueError, SyntaxError, KeyError, TypeError) as exc:
                raise ValueError(f"Incomplete or changed bundle {recover}: {exc}. "
                                 "Keep the lock and backups; inspect manually before retrying.") from exc
        return _transaction(app, restore, wheelhouse, backups, plugins, venv, lock)


def _seal(ident, payload, venv):
    return f"{ident} {hashlib.sha256(payload).hexdigest()} {_runtime_hash(venv)}".encode()


def _recover(app, ident, backups, plugins, venv, lock):
    saved = _local(backups / ident)
    pending = _local(saved / "pending.json")
    final = _local(saved / "bundle.json")
    if pending.exists() == final.exists():
        raise ValueError("Expected exactly one rollback record")
    metadata = pending if pending.exists() else final
    if not metadata.is_file() or metadata.stat().st_nlink != 1:
        raise ValueError("Invalid rollback record")
    payload = metadata.read_bytes()
    if lock.read() != _seal(ident, payload, venv):
        raise ValueError("Transaction, metadata or installed runtime mismatch")
    record = json.loads(payload)
    if record["path"] != str(venv.resolve()):
        raise ValueError("Different Vibe environment")
    checks = {"vibe-stock": app._checked_files}
    if _local(plugins / "vibe-panel").exists():
        checks["vibe-panel"] = app._panel_files
    for folder, field in ((plugins, "installed"), (saved, "files")):
        if {k: _hash(check(folder / k)) for k, check in checks.items()} != record[field]:
            raise ValueError(f"Plugin mismatch in {folder}")
    if record["version"] != record["pin"]:
        runtime = _local(venv.parent / ("." + ident))
        if _runtime_hash(runtime) != record["runtime"]:
            raise ValueError("Runtime backup changed")
    if pending.exists():
        _publish(pending, payload)
    return ident


class _Stage(tempfile.TemporaryDirectory):
    def __exit__(self, exc_type, exc, tb):
        # The undo stack has already committed or unwound. A locked probe
        # must not hide a successful transaction ID or the original error.
        try:
            self.cleanup()
        except OSError:
            print(f"Staging cleanup incomplete: {self.name}", file=sys.stderr)
        return False


def _publish(pending, payload):
    final = pending.with_name("bundle.json")
    if os.path.lexists(final) or _local(pending).read_bytes() != payload:
        raise ValueError("Rollback metadata changed")
    pending.rename(final)


def _transaction(app, restore, wheelhouse, backups, plugins, venv, lock):
    ident = "bundle-" + uuid.uuid4().hex
    saved = backups / ident
    runtime = venv.parent / ("." + ident)
    checks = {"vibe-stock": app._checked_files}
    if _local(plugins / "vibe-panel").exists():
        checks["vibe-panel"] = app._panel_files
    original = {key: check(plugins / key) for key, check in checks.items()}
    old_version = _verify(app, venv)
    before = {key: _hash(data) for key, data in original.items()}
    record = {"path": str(venv.resolve()), "version": old_version, "files": before}
    if restore:
        prior = _local(backups / restore)
        meta = json.loads(_local(prior / "bundle.json").read_text(encoding="utf8"))
        if (
            meta["path"] != record["path"]
            or meta["installed"] != before
            or meta["pin"] != old_version
        ):
            raise ValueError("Installation changed since backup")
        requested = {key: check(prior / key) for key, check in checks.items()}
        if {k: _hash(v) for k, v in requested.items()} != meta["files"]:
            raise ValueError("Plugin backup changed")
        pin = meta["version"]
        source = _local(venv.parent / ("." + restore))
        if pin != old_version and _runtime_hash(source) != meta["runtime"]:
            raise ValueError("Runtime backup changed")
    else:
        pin = app.VERSION
        requested = {"vibe-stock": app._checked_files(app.SRC)}
        if "vibe-panel" in checks:
            desktop = _local(app.ROOT / "desktop")
            requested["vibe-panel"] = {
                "panel.py": requested["vibe-stock"]["panel.py"],
                "plugin.yaml": _local(desktop / "plugin.yaml").read_bytes(),
                "__init__.py": _local(desktop / "__init__.py").read_bytes(),
                "desktop/plugin.js": _local(desktop / "plugin.js").read_bytes(),
            }
    if requested == original and pin == old_version:
        return None
    record.update(pin=pin, installed={k: _hash(v) for k, v in requested.items()})
    with _Stage(dir=backups) as tmp:
        stage = Path(tmp)
        for key, files in requested.items():
            for name, data in files.items():
                path = stage / key / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            if checks[key](stage / key) != files:
                raise RuntimeError("Invalid staged plugin")
        wheels = stage / "wheels"
        if pin != old_version and not restore:
            options = (
                []
                if wheelhouse is None
                else ["--no-index", "--find-links", wheelhouse.resolve(strict=True)]
            )
            _build(app, stage / "probe", wheels, options)
        saved.mkdir(mode=0o700)
        if pin != old_version:
            record["runtime"] = _runtime_hash(venv)
        pending = saved / "pending.json"
        payload = json.dumps(record).encode()
        with pending.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if _local(pending).read_bytes() != payload:
            raise RuntimeError("Invalid pending rollback record")
        with ExitStack() as undo:
            if pin != old_version:
                runtime.mkdir(mode=0o700)
                for name in RUNTIME:
                    if os.path.lexists(venv / name):
                        _move(undo, venv / name, runtime / name)
                if _runtime_hash(runtime) != record["runtime"]:
                    raise RuntimeError("Runtime changed during staging")
                if restore:
                    for name in RUNTIME:
                        if os.path.lexists(source / name):
                            _move(undo, source / name, venv / name)
                    if (
                        _runtime_hash(venv) != meta["runtime"]
                        or _verify(app, venv) != pin
                    ):
                        raise RuntimeError("Invalid restored runtime")
                else:
                    failed = runtime / "failed"
                    failed.mkdir()
                    undo.callback(_stash, venv, failed)
                    _build(app, venv, wheels)
            # Bind the rollback record and verified destination runtime to this
            # transaction before touching plugins. Recovery runs no target code.
            lock.write(_seal(ident, payload, venv))
            lock.flush()
            os.fsync(lock.fileno())
            for key, check in checks.items():
                target = plugins / key
                _move(undo, target, saved / key)
                if check(saved / key) != original[key]:
                    raise RuntimeError("Plugin changed during staging")
                _move(undo, stage / key, target)
                if check(target) != requested[key]:
                    raise RuntimeError("Installed plugin verification failed")
            _publish(pending, payload)
            undo.pop_all()
    return ident
