"""One-command compatibility sweep. Does not launch model inference or run live benchmarks."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from install import HOME, PY, ROOT, SRC


def resolve(root, home):
    root = root.resolve(strict=True)
    for marker in (home / "installs").glob("*/inputs/.project-root"):
        if Path(marker.read_text(encoding="utf8").strip()).resolve() != root:
            continue
        base = marker.parents[1]
        venv = Path(
            json.loads((base / "facts.json").read_text(encoding="utf8"))["packages"][
                "venv"
            ]["environment"]
        ).resolve(strict=True)
        if not venv.is_relative_to(base.resolve() / "environments"):
            raise SystemExit("Unexpected external venv; pass --python explicitly")
        exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if exe.is_file():
            return exe
    raise SystemExit(
        "No matching Desktop environment. Pass --python with a Hermes interpreter."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, help="Hermes Python interpreter")
    parser.add_argument(
        "--installed",
        action="store_true",
        help="Also compare deployed files and dependencies",
    )
    args = parser.parse_args()
    version = subprocess.check_output(["hermes", "--version"], text=True, timeout=30)
    print(version.splitlines()[0], flush=True)
    path = next(
        (
            x.split(":", 1)[1].strip()
            for x in version.splitlines()
            if x.startswith("Install directory:")
        ),
        None,
    )
    if not path:
        raise SystemExit("Hermes did not report installation path")
    root = Path(path).resolve(strict=True)
    exe = args.python or resolve(root, HOME)
    env = dict(
        os.environ,
        PYTHONPATH=os.pathsep.join(map(str, [root, ROOT])),
        PYTHONUTF8="1",
        HERMES_VIBE_PREWARM="0",
    )
    with tempfile.TemporaryDirectory() as work:
        for command in (
            [str(exe), "-B", "-m", "unittest", "discover", "-s", str(ROOT)],
            [str(PY), "-B", "-m", "unittest", "test_isolation"],
        ):
            child = env.copy()
            if command[0] == str(PY):
                child["PYTHONPATH"] = str(ROOT)
            subprocess.run(command, env=child, cwd=work, timeout=160, check=True)
    subprocess.run(["hermes", "plugins", "validate", str(SRC)], check=True, timeout=80)
    if args.installed:
        subprocess.run(
            [sys.executable, str(ROOT / "install.py"), "--check"],
            check=True,
            timeout=60,
        )
    print("Verification complete. No live model prompts.")


if __name__ == "__main__":
    main()
