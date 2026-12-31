"""Manage Vibe Stock. Never edit credentials or select a default."""

import argparse
from contextlib import contextmanager
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import uuid
from pathlib import Path

VERSION = "3.2.10"
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "vibe_stock"


def hermes_home(home, env, windows):
    if env.get("HERMES_HOME"):
        return Path(env["HERMES_HOME"]).expanduser()
    if windows:
        return Path(env.get("LOCALAPPDATA") or home / "AppData/Local") / "hermes"
    return home / ".hermes"


def commands(venv, windows):
    folder = venv / ("Scripts" if windows else "bin")
    suffix = ".exe" if windows else ""
    return tuple(folder / (name + suffix) for name in ("python", "vibe-acp", "vibe"))


HOME = hermes_home(Path.home(), os.environ, os.name == "nt")
TARGET = HOME / "plugins/vibe-stock"


def default_venv():
    explicit = os.environ.get("HERMES_VIBE_VENV")
    if explicit:
        return Path(explicit).expanduser()
    if os.name != "nt" and Path("/opt/data").is_dir():
        return Path("/opt/data/tools/vibe-stock")
    return Path.home() / "Hermes/tools/vibe-stock"


VENV = default_venv()
PY, ACP, CLI = commands(VENV, os.name == "nt")
FILES = (
    "diagnostics.py",
    "isolation.py",
    "capabilities.py",
    "resume.py",
    "panel.py",
    "bridge.py",
    "warm.py",
    "handoff.py",
    "native_requests.py",
    "recovery.py",
    "__init__.py",
    "plugin.yaml",
)


def local_versions():
    if not PY.is_file():
        return None, platform.python_version()
    probe = """
import json, platform
from importlib.metadata import PackageNotFoundError, version
try:
    installed = version('mistral-vibe')
except PackageNotFoundError:
    installed = None
print(json.dumps([installed, platform.python_version()]))
"""
    return json.loads(
        subprocess.check_output([str(PY), "-IB", "-c", probe], text=True, timeout=10)
    )


def check_updates():
    try:
        from packaging.specifiers import SpecifierSet
        from packaging.version import Version
    except ImportError:
        try:
            from pip._vendor.packaging.specifiers import SpecifierSet
            from pip._vendor.packaging.version import Version
        except ImportError:
            raise SystemExit(
                "Use a Python with packaging or pip for --check-updates"
            ) from None

    try:
        url = "https://pypi.org/pypi/mistral-vibe/json"
        with urllib.request.urlopen(url, timeout=10) as response:
            info = json.load(response)["info"]
        if info["name"] != "mistral-vibe" or info["yanked"] is not False:
            raise ValueError("unexpected package or yanked release")
        latest = Version(info["version"])
        installed, python = local_versions()
        requires = info.get("requires_python")
        compatibility = "unknown"
        if requires is not None and not isinstance(requires, str):
            raise ValueError("invalid Requires-Python")
        if requires:
            compatibility = (
                "compatible" if python in SpecifierSet(requires) else "incompatible"
            )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        raise SystemExit(f"Update check failed: {exc}") from None

    pin = Version(VERSION)
    status = (
        "matches pin"
        if latest == pin
        else ("newer; unverified" if latest > pin else "older; unverified")
    )
    print(f"mistral-vibe installed: {installed or 'missing'}; provider pin: {pin}")
    if installed and installed != VERSION:
        print("Warning: installed CLI differs from the provider pin; unverified.")
    print(f"PyPI: {latest} ({status}); Requires-Python: {requires or 'unknown'}")
    print(f"{'Venv' if PY.is_file() else 'Host'} Python {python}: {compatibility}")
    print("Metadata only. No ACP or dependency tests. No changes made.")


def check():
    if not PY.is_file() or not ACP.is_file():
        raise SystemExit("Missing CLI. Run install.py --install or --repair-cli")
    version, _ = local_versions()
    if version != VERSION:
        raise SystemExit(
            "Expected Vibe "
            + VERSION
            + "; found "
            + (version or "missing")
            + ". Review before --repair-cli."
        )
    subprocess.run([str(PY), "-I", "-m", "pip", "check"], check=True)
    for name in FILES:
        if (
            not (TARGET / name).is_file()
            or (SRC / name).read_bytes() != (TARGET / name).read_bytes()
        ):
            raise SystemExit("Provider differs: " + name)
    print("Verified Vibe", version, "and provider files:", TARGET)


def _checked_files(folder):
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        raise ValueError("Not a local provider directory")
    if {entry.name for entry in folder.iterdir()} - set(FILES) - {"__pycache__"}:
        raise ValueError("Unexpected provider files; review local changes first")
    snapshot = {}
    for name in FILES:
        path = folder / name
        # Only known older installations/backups predate native ACP requests.
        if (name in ("native_requests.py", "recovery.py") and folder != SRC and not path.is_symlink()
                and not path.exists() and not (folder / "plugin.yaml").is_symlink()
                and (folder / "plugin.yaml").is_file()
                and re.search(rb"(?m)^version: 0\.(?:[0-9]|1[0-7])\.[0-9]+\r?$"
                              if name == "native_requests.py" else
                              rb"(?m)^version: 0\.(?:[0-9]|1[0-8])\.[0-9]+\r?$",
                              (folder / "plugin.yaml").read_bytes())):
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Invalid provider file: {name}")
        data = path.read_bytes()
        if name.endswith(".py"):
            compile(data, name, "exec")
        elif (
            "name: vibe-stock" not in data.decode().splitlines()
            or "kind: model-provider" not in data.decode().splitlines()
        ):
            raise ValueError("Wrong provider manifest")
        snapshot[name] = data
    return snapshot


def _panel_files(folder):
    desktop = folder / "desktop"
    for directory in (folder, desktop):
        if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
            raise ValueError("Invalid panel directory")
    allowed = {"panel.py", "plugin.yaml", "__init__.py", "desktop", "__pycache__"}
    if {p.name for p in folder.iterdir()} - allowed or {
        p.name for p in desktop.iterdir()
    } != {"plugin.js"}:
        raise ValueError("Unexpected companion files; review local changes first")
    result = {}
    for name in ("panel.py", "plugin.yaml", "__init__.py", "desktop/plugin.js"):
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid companion file")
        data = path.read_bytes()
        if name.endswith(".py"):
            compile(data, name, "exec")
        result[name] = data
    manifest = result["plugin.yaml"].decode().splitlines()
    if "name: vibe-panel" not in manifest or "kind: standalone" not in manifest:
        raise ValueError("Not a Vibe diagnostics panel")
    return result


def replace_panel(restore=None):
    target = HOME / "plugins/vibe-panel"
    source = {
        "panel.py": "vibe_stock/panel.py",
        "plugin.yaml": "desktop/plugin.yaml",
        "__init__.py": "desktop/__init__.py",
        "desktop/plugin.js": "desktop/plugin.js",
    }
    return _swap(
        target,
        "panel",
        restore,
        _panel_files,
        lambda: {name: (ROOT / file).read_bytes() for name, file in source.items()},
    )


def replace_provider(restore=None):
    return _swap(
        TARGET, "provider", restore, _checked_files, lambda: _checked_files(SRC)
    )


@contextmanager
def _installation_lock(*, recovering=False):
    backups = HOME / "vibe-stock-backups"
    if backups.is_symlink() or backups.is_junction():
        raise ValueError("Refusing redirected backup directory")
    backups.mkdir(mode=0o700, exist_ok=True)
    # This inode stays put across marker creation, stale recovery and unlink.
    # The kernel releases ownership on process exit; never guess from lock age.
    guard = backups / ".bundle-guard"
    if guard.is_symlink() or guard.is_junction() or (
        guard.exists() and (not guard.is_file() or guard.stat().st_nlink != 1)
    ):
        raise ValueError("Invalid installation guard")
    with guard.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise FileExistsError("Installer active or guard unavailable; retry later") from exc
        with _transaction_marker(backups / ".bundle-lock", recovering) as lock:
            yield lock


@contextmanager
def _transaction_marker(path, recovering):
    if recovering and (path.is_symlink() or path.is_junction() or not path.is_file()
                       or path.stat().st_nlink != 1):
        raise ValueError("Missing or redirected transaction lock; inspect backups manually")
    try:
        lock = path.open("rb" if recovering else "xb")
    except FileExistsError as exc:
        raise FileExistsError(
            f"Installation lock: {path}. After installers exit, use --recover-all ID "
            "for an interrupted bundle (ID in lock); otherwise inspect manually."
        ) from exc
    cleanup = not recovering
    try:
        yield lock
        cleanup = True
    finally:
        try:
            lock.close()
            if cleanup:
                path.unlink()
        except OSError:
            # Cleanup must not mask a committed rollback ID or swap failure.
            try:
                print(f"Stale installation lock: {path}. Remove only after all installers exit.",
                      file=sys.stderr)
            except (OSError, ValueError):
                pass


def _swap(target, kind, restore, check_files, read_source):
    with _installation_lock():
        return _swap_locked(target, kind, restore, check_files, read_source)


def _swap_locked(target, kind, restore, check_files, read_source):
    backups = HOME / "vibe-stock-backups"
    if restore is not None and not re.fullmatch(kind + r"-[0-9a-f]{32}", restore):
        raise ValueError("Expected a local plugin backup ID")
    for folder in (backups, target.parent):
        if folder.is_symlink() or folder.is_junction():
            raise ValueError("Refusing redirected plugin or backup directory")
    original = (
        None
        if kind == "panel" and not target.exists() and not target.is_symlink()
        else check_files(target)
    )
    requested = read_source() if restore is None else check_files(backups / restore)
    if requested == original:
        return None
    backups.mkdir(mode=0o700, exist_ok=True)
    backup = backups / (kind + "-" + uuid.uuid4().hex)
    with tempfile.TemporaryDirectory(dir=backups, prefix="stage-") as temp:
        stage = Path(temp) / "ready"
        stage.mkdir()
        for name, data in requested.items():
            (stage / name).parent.mkdir(exist_ok=True)
            (stage / name).write_bytes(data)
        if check_files(stage) != requested or (
            original is not None and check_files(target) != original
        ):
            raise RuntimeError("Provider changed during staging")
        if original is not None:
            target.rename(backup)
        else:
            target.parent.mkdir(exist_ok=True)
            if target.exists() or target.is_symlink():
                raise RuntimeError("Panel appeared during installation")
        try:
            if original is not None and check_files(backup) != original:
                raise RuntimeError("Plugin changed during backup; refusing replacement")
            stage.rename(target)
            if check_files(target) != requested:
                raise RuntimeError("Installed files failed verification")
        except BaseException:
            if target.exists() and not stage.exists():
                target.rename(stage)
            if original is not None:
                backup.rename(target)
            raise
    return backup if original is not None else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    for option in ("--check", "--install", "--repair-cli"):
        mode.add_argument(option, action="store_true")
    mode.add_argument(
        "--check-updates",
        action="store_true",
        help="Compare PyPI metadata with the CLI pin and Python; never install",
    )
    mode.add_argument(
        "--update-provider",
        action="store_true",
        help="Replace provider files only; save a local rollback ID",
    )
    mode.add_argument(
        "--rollback-provider",
        metavar="ID",
        help="Restore an earlier provider-only backup",
    )
    mode.add_argument(
        "--install-panel",
        action="store_true",
        help="Install or update the companion package and bundled Desktop renderer",
    )
    mode.add_argument(
        "--rollback-panel", metavar="ID", help="Restore a local companion backup"
    )
    mode.add_argument("--update-all", action="store_true",
                      help="Update existing runtime to pin, provider and installed panel together")
    mode.add_argument("--rollback-all", metavar="ID", help="Restore a verified bundle backup")
    mode.add_argument("--recover-all", metavar="ID",
                      help="Finalize a verified interrupted bundle swap; do not reinstall")
    p.add_argument("--wheelhouse", type=Path, help="Use only local wheels for --update-all")
    args = p.parse_args(argv)
    if args.wheelhouse is not None and not args.update_all:
        p.error("--wheelhouse requires --update-all")
    if args.update_all or args.rollback_all is not None or args.recover_all is not None:
        if sys.version_info < (3, 12):
            raise SystemExit("Use Python 3.12 or newer")
        from bundle_update import update

        saved = update(sys.modules[__name__], args.rollback_all, args.wheelhouse,
                       recover=args.recover_all)
        if saved:
            print("Verified bundle. Rollback ID:", saved)
            print("Reload vibe-stock and any installed Desktop panel.")
        else:
            print("Verified bundle. Already matches. No changes.")
        return
    if args.install_panel or args.rollback_panel is not None:
        if sys.version_info < (3, 12):
            raise SystemExit("Use Python 3.12 or newer")
        saved = replace_panel(args.rollback_panel)
        if saved:
            print("Panel rollback ID:", saved.name)
        print("Verified panel package. Enable vibe-panel, then reload Desktop plugins.")
        return
    if args.update_provider or args.rollback_provider is not None:
        if sys.version_info < (3, 12):
            raise SystemExit("Use Python 3.12 or newer")
        saved = replace_provider(args.rollback_provider)
        if saved:
            print("Verified provider files. Rollback ID:", saved.name)
            print("Reload vibe-stock before starting a new conversation.")
        else:
            print("Already matches. No changes.")
        return
    if args.check_updates:
        return check_updates()
    if args.install and TARGET.exists():
        raise SystemExit("Refusing to overwrite an existing plugin")
    if args.install or args.repair_cli:
        if sys.version_info < (3, 12):
            raise SystemExit("Use Python 3.12 or newer")
        if not PY.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
        subprocess.run(
            [
                str(PY),
                "-I",
                "-m",
                "pip",
                "install",
                "--only-binary=:all:",
                *(["--force-reinstall"] if args.repair_cli else []),
                "mistral-vibe==" + VERSION,
            ],
            check=True,
        )
    if args.install:
        cfg = VENV / "profile/config.toml"
        cfg.parent.mkdir(exist_ok=True)
        if not cfg.exists():
            with cfg.open("x", encoding="utf8") as fp:
                fp.write('enabled_tools = ["hermes_*", "mcp_hermes_*"]\n')
        import tomllib

        settings = tomllib.loads(cfg.read_text(encoding="utf8"))
        if settings.get("enabled_tools") != [
            "hermes_*",
            "mcp_hermes_*",
        ] or settings.get("mcp_servers"):
            raise SystemExit(
                "Existing isolated Vibe settings differ. "
                f"Review enabled_tools and mcp_servers in {cfg}"
            )
        TARGET.mkdir(parents=True)
        for name in FILES:
            shutil.copy2(SRC / name, TARGET / name)
        shutil.copy2(ROOT / "vibe_login.py", VENV / "vibe_login.py")
        print(
            "Set VIBE_HOME to",
            VENV / "profile",
            "and sign in with",
            CLI,
            "--setup; then run hermes plugins enable vibe-stock --no-allow-tool-override",
        )
    check()


if __name__ == "__main__":
    main()
