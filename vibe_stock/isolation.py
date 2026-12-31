"""Keep stock ACP project discovery out of the Hermes workspace.

This limits config discovery, not OS permissions. The dedicated Vibe install,
its profile, and managed policy must be trusted.
"""

import os
import re
import secrets
import stat
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager, suppress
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


class _Workspace(TemporaryDirectory):
    def cleanup(self):
        try:
            super().cleanup()
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32:
                raise
        # Closing a Windows job initiates asynchronous descendant teardown.
        # Retry ONLY removal of the now-empty leaf, never recursive deletion.
        _release(self.name)


def _release(path, identity=None):
    for delay in (0, 0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.40, 0.50, 0.60):
        if delay:
            time.sleep(delay)
        if identity is not None and _identity(path, True) != identity:
            raise RuntimeError("Private Vibe workspace changed")
        try:
            os.rmdir(path)
            return
        except FileNotFoundError:
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) != 32 or delay == 0.60:
                raise


def valid_token(token):
    return isinstance(token, str) and re.fullmatch(r"[0-9a-f]{32}", token) is not None


@contextmanager
def session_workspace(profile: Path, token=None) -> Iterator[Path]:
    """Recreate only an exclusive empty leaf, never adopt an existing path."""
    if not profile.is_absolute() or not profile.is_dir():
        raise RuntimeError("Missing absolute Vibe profile directory")
    if token is None:
        token = secrets.token_hex(16)
    if not valid_token(token):
        raise ValueError("Invalid Vibe workspace token")
    cwd = profile.parent / f"acp-{token}"
    cwd.mkdir(mode=0o700)
    identity = _identity(cwd, True)
    try:
        check_workspace(profile, cwd)
        _recover(profile)
        yield cwd
    finally:
        _release(cwd, identity)


@contextmanager
def isolated_workspace(profile: Path) -> Iterator[Path]:
    """Use for both Popen and session/new, through child shutdown."""
    if not profile.is_absolute() or not profile.is_dir():
        raise RuntimeError("Missing absolute Vibe profile directory")
    with _Workspace(prefix="acp-", dir=profile.parent) as directory:
        cwd = Path(directory)
        check_workspace(profile, cwd)
        _recover(profile)
        yield cwd


def _lock(stream):
    """The OS releases this exclusive lease even after os._exit()."""
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _paths(profile, token):
    folder = profile.parent / f"acp-hermes-{token}"
    local = folder / ".vibe"
    agents = local / "agents"
    return (
        folder,
        local,
        agents,
        agents / "hermes-stock.toml",
        profile / "prompts" / f"hermes-{token}.md",
    )


def _settings(doc):
    return f'system_prompt_id = "{doc.stem}"\n'.encode()


def _identity(path, directory=False):
    info = path.lstat()
    valid = (
        stat.S_ISDIR(info.st_mode)
        if directory
        else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    )
    if (
        not valid
        or not info.st_ino
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise OSError("Unsafe private Vibe path")
    return f"{info.st_dev}:{info.st_ino}\n".encode()


def _remove(paths, owned):
    # Validate the entire remaining prefix before deleting anything. Reverse
    # creation order makes an interrupted cleanup retryable without recursion.
    _identity(paths[-1].parent, True)
    remaining = []
    for i, expected in enumerate(owned):
        path = paths[i]
        try:
            actual = _identity(path, i < 3)
        except FileNotFoundError:
            break
        if actual != expected:
            raise OSError("Private Vibe lease changed")
        remaining.append(path)
    for i, path in enumerate(remaining[:3]):
        if list(path.iterdir()) != remaining[i + 1 : i + 2]:
            raise OSError("Unexpected private Vibe configuration")
    if len(remaining) >= 4:
        settings = _settings(paths[-1])
        with paths[3].open("rb") as stream:
            if stream.read(len(settings) + 1) != settings:
                raise OSError("Private Vibe agent changed")
    for path in reversed(remaining[3:]):
        path.unlink()
    for path in reversed(remaining[:3]):
        path.rmdir()


def _recover(profile):
    for marker in profile.iterdir():
        match = re.fullmatch(r"\.hermes-stock-([0-9a-f]{32})\.lease", marker.name)
        if not match:
            continue
        # Any contention, unknown lock status or unverifiable ownership: leave it.
        with suppress(OSError):
            identity = _identity(marker)
            with marker.open("r+b") as stream:
                _lock(stream)
                if not os.path.samestat(os.fstat(stream.fileno()), marker.lstat()):
                    continue
                record = stream.read(1024)
                if not re.fullmatch(rb"([0-9]+:[0-9]+\n){2,6}", record):
                    continue
                header, *owned = record.splitlines(keepends=True)
                if header != identity:
                    continue
                _remove(_paths(profile, match[1]), owned)
            if _identity(marker) == identity:
                marker.unlink()


@contextmanager
def agent_doc(profile, text):
    """One read-only-by-contract additional ACP root; never the real project."""
    data = text.encode("utf-8")
    if len(data) > 1024 * 1024:
        raise ValueError("Hermes instructions exceed the Vibe document budget")
    if not profile.is_absolute() or not profile.is_dir():
        raise RuntimeError("Missing absolute Vibe profile directory")
    prompts = profile / "prompts"
    prompts.mkdir(mode=0o700, exist_ok=True)
    if prompts.is_symlink() or prompts.is_junction():
        raise RuntimeError("Unexpected redirected prompt directory")
    _recover(profile)
    token = secrets.token_hex(16)
    marker = profile / f".hermes-stock-{token}.lease"
    paths = _paths(profile, token)
    folder, local, agents, agent, doc = paths
    settings = _settings(doc)
    with marker.open("x+b", buffering=0) as stream:
        _lock(stream)
        identity = _identity(marker)
        if stream.write(identity) != len(identity):
            raise OSError("Incomplete private Vibe lease")
        owned = []

        def register(path, directory=False):
            entry = _identity(path, directory)
            owned.append(entry)
            if stream.write(entry) != len(entry):
                raise OSError("Incomplete private Vibe lease")

        def check():
            for parent, child in ((folder, local), (local, agents), (agents, agent)):
                if (
                    parent.is_symlink()
                    or parent.is_junction()
                    or list(parent.iterdir()) != [child]
                ):
                    raise RuntimeError("Unexpected private Vibe configuration")
            if prompts.is_symlink() or prompts.is_junction():
                raise RuntimeError("Redirected Vibe prompt directory")
            for path, expected in ((agent, settings), (doc, data)):
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or path.stat().st_size != len(expected)
                    or path.read_bytes() != expected
                ):
                    raise RuntimeError("Private Vibe instructions changed")
            return folder

        try:
            for path in paths[:3]:
                path.mkdir(mode=0o700)
                register(path, True)
                if path == folder:
                    check_workspace(profile, folder)
            # Register exclusive creations before writing any private bytes.
            for path, content in ((agent, settings), (doc, data)):
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "wb") as out:
                    register(path)
                    out.write(content)
            yield check
        finally:
            _remove(paths, owned)
            stream.close()
            with suppress(OSError):
                if _identity(marker) == identity:
                    marker.unlink()
