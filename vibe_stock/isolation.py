"""Keep stock ACP project discovery out of the Hermes workspace.

This limits config discovery, not OS permissions. The dedicated Vibe install,
its profile, and managed policy must be trusted.
"""

import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


def check_workspace(profile: Path, cwd: Path) -> None:
    """Recheck before session/new and each prompt, including warm turns."""
    if (
        cwd.parent != profile.parent
        or cwd.is_symlink()
        or cwd.is_junction()
        or not cwd.is_dir()
        or any(cwd.iterdir())
    ):
        raise RuntimeError("Expected an empty private Vibe ACP directory")
    config = profile / "config.toml"
    try:
        with config.open("rb") as stream:
            settings = tomllib.load(stream)
    except (OSError, ValueError):
        raise RuntimeError(f"Cannot load isolated Vibe policy: {config}") from None
    if settings.get("enabled_tools") != ["hermes_*", "mcp_hermes_*"] or settings.get(
        "mcp_servers"
    ):
        raise RuntimeError(
            f"Expected Hermes-only enabled_tools and no profile MCP servers: {config}"
        )


@contextmanager
def isolated_workspace(profile: Path) -> Iterator[Path]:
    """Use for both Popen and session/new, through child shutdown."""
    if not profile.is_absolute() or not profile.is_dir():
        raise RuntimeError("Missing absolute Vibe profile directory")
    with TemporaryDirectory(prefix="acp-", dir=profile.parent) as directory:
        cwd = Path(directory)
        check_workspace(profile, cwd)
        yield cwd
