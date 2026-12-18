"""Install the model provider only. Never edit credentials or select a default."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

VERSION = "3.2.4"
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "vibe_stock"
HOME = Path(
    os.environ.get("HERMES_HOME") or Path(os.environ["LOCALAPPDATA"]) / "hermes"
)
TARGET = HOME / "plugins/vibe-stock"
VENV = Path.home() / "Hermes/tools/vibe-stock"
PY = VENV / "Scripts/python.exe"
FILES = ("bridge.py", "warm.py", "handoff.py", "__init__.py", "plugin.yaml")


def check():
    if not PY.is_file() or not (PY.parent / "vibe-acp.exe").is_file():
        raise SystemExit("Missing CLI. Run install.py --install or --repair-cli")
    version = subprocess.check_output(
        [
            str(PY),
            "-I",
            "-c",
            'from importlib.metadata import version;print(version("mistral-vibe"))',
        ],
        text=True,
    ).strip()
    if version != VERSION:
        raise SystemExit(
            "Expected Vibe "
            + VERSION
            + "; found "
            + version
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


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    for option in ("--check", "--install", "--repair-cli"):
        mode.add_argument(option, action="store_true")
    args = p.parse_args()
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

        if tomllib.loads(cfg.read_text(encoding="utf8")).get("enabled_tools") != [
            "hermes_*",
            "mcp_hermes_*",
        ]:
            raise SystemExit(
                "Existing isolated Vibe settings differ. Review enabled_tools in "
                + str(cfg)
            )
        TARGET.mkdir(parents=True)
        for name in FILES:
            shutil.copy2(SRC / name, TARGET / name)
        print(
            "Sign in with",
            PY.parent / "vibe.exe",
            "--setup; then run hermes plugins enable vibe-stock --no-allow-tool-override",
        )
    check()
