"""Install the model provider only. Never edit credentials or select a default."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

VERSION = "3.2.4"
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
    args = p.parse_args(argv)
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
