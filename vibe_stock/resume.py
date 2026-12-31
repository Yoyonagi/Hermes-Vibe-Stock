"""One-use pointers into stock Vibe's own history. Trust the private Hermes home."""

import os
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID

from . import warm
from .isolation import valid_token

TTL = 24 * 3600
LIMIT = 64
ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, OverflowError)


def scope(sid, profile, cwd, model, effort, tools, choice):
    """Use the same isolation boundaries for live and persisted leases."""
    if not isinstance(sid, str) or not sid.strip():
        return None, None
    from hermes_constants import get_hermes_home

    try:
        home = Path(get_hermes_home()).resolve()
        workspace = Path(cwd or os.getcwd()).resolve()
        enabled = os.environ.get("HERMES_VIBE_STOCK_RESUME", "1") == "1"
        key = warm.digest(
            [
                "native-doc-v3-refs" if os.environ.get("HERMES_VIBE_COMPACT_HISTORY") == "1"
                else "native-doc-v3",
                home,
                Path(profile).resolve(),
                workspace,
                sid,
                model,
                effort,
                tools,
                choice,
                enabled,
            ]
        )
        return key, Store(home / "vibe-stock-resume", key) if enabled else None
    except ERRORS:
        return None, None


class SessionId(str):
    """Keep the local workspace token off the wire and bound to the live ID."""

    def __new__(cls, value, token):
        instance = super().__new__(cls, value)
        instance.token = token
        return instance


def open_session(call, initialized, cwd, servers, resume_id=None):
    params = {"cwd": str(cwd), "mcpServers": servers or []}
    if resume_id is None:
        result = call("session/new", **params)
        acp = SessionId(result["sessionId"], cwd.name.removeprefix("acp-"))
        return dict(result, sessionId=acp)
    caps = initialized.get("agentCapabilities", {}).get("sessionCapabilities", {})
    if not isinstance(caps.get("resume"), dict):
        raise RuntimeError("ACP session resume unavailable")  # noqa: TRY004
    result = call("session/resume", sessionId=resume_id, **params)
    # Vibe 3.2.10 ResumeSessionResponse omits sessionId; unlike session/load,
    # this method never replays history as client-visible updates.
    if result.get("sessionId", resume_id) != resume_id or not result.get(
        "configOptions"
    ):
        raise RuntimeError("Invalid ACP resume response")
    return dict(result, sessionId=resume_id)


def valid(acp, mark, turns):
    n, prefix, answer, ids, signatures = mark
    return (
        isinstance(acp, str)
        and str(UUID(acp)) == acp
        and type(turns) is int
        and 0 < turns < 25
        and type(n) is int
        and n > 0
        and all(type(x) is bytes and len(x) == 32 for x in (prefix, answer, signatures))
        and (ids is None or type(ids) is bytes and len(ids) == 32)
    )


class Store:
    def __init__(self, directory, key):
        self.directory = directory
        self.key = key

    @contextmanager
    def _transaction(self):
        directory = self.directory
        directory.mkdir(mode=0o700, exist_ok=True)
        path = directory / "v1.sqlite3"
        if directory.is_symlink() or directory.is_junction() or path.is_symlink():
            raise ValueError("unsafe resume path")
        if os.name != "nt":
            try:
                directory.chmod(0o700)
                st = directory.stat()
            except OSError:
                raise ValueError("cannot secure resume directory") from None
            if st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise ValueError("non-private resume directory")
        with closing(sqlite3.connect(path, timeout=0.25)) as db, db:
            # WAL + FULL sync makes the committed claim deletion survive a
            # crash; rollback-journal recovery could resurrect a consumed row.
            mode = db.execute("PRAGMA journal_mode=WAL").fetchone()
            if not mode or str(mode[0]).lower() != "wal":
                raise ValueError("durable claims unavailable")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA wal_autocheckpoint=16")
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS tickets (
                scope BLOB PRIMARY KEY, created INTEGER, acp TEXT UNIQUE, turns INTEGER,
                n INTEGER, prefix BLOB, answer BLOB, ids BLOB, signatures BLOB) STRICT""")
            if "token" not in {col[1] for col in db.execute("PRAGMA table_info(tickets)")}:
                db.execute("ALTER TABLE tickets ADD COLUMN token TEXT")
            now = int(time.time())
            db.execute(
                "DELETE FROM tickets WHERE created NOT BETWEEN ? AND ?",
                (now - TTL + 1, now),
            )
            yield db, now

    def save(self, acp, mark, turns):
        try:
            if not valid(acp, mark, turns):
                return
            with self._transaction() as (db, now):
                db.execute(
                    "INSERT OR REPLACE INTO tickets VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (self.key, now, acp, turns, *mark, getattr(acp, "token", None)),
                )
                db.execute(
                    """DELETE FROM tickets WHERE rowid IN
                    (SELECT rowid FROM tickets ORDER BY created DESC, rowid DESC LIMIT -1 OFFSET ?)""",
                    (LIMIT,),
                )
        except ERRORS:
            pass  # Cache unavailable: never fail a completed turn.

    def claim(self, messages):
        try:
            with self._transaction() as (db, _):
                row = db.execute(
                    """DELETE FROM tickets WHERE scope=?
                    RETURNING acp, turns, n, prefix, answer, ids, signatures, token""",
                    (self.key,),
                ).fetchone()
            # Commit the deletion BEFORE validation or ACP I/O. Never put it back.
            if (
                row
                and valid(row[0], row[2:-1], row[1])
                and (row[-1] is None or valid_token(row[-1]))
                and warm.summary_marker(messages) is None
            ):
                tail = warm.delta(row[2:-1], messages)
                if tail:
                    return SessionId(row[0], row[-1]), tail, row[1]
        except (KeyError, *ERRORS):
            pass
        return None