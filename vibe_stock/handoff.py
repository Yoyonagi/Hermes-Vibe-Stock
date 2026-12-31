"""Per-turn Streamable HTTP MCP. Queue requests only; execution stays in Hermes."""

import hashlib
import json
import re
import secrets
import string
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.acp_openai_bridge import build_openai_tool_call, tool_specs_from_openai_tools
from jsonschema import Draft202012Validator
from referencing import Registry

READS = frozenset(
    (
        "skill_view",
        "skills_list",
        "read_file",
        "search_files",
        "web_search",
        "web_extract",
    )
)


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return obj


def _invalid_constant(value):
    raise ValueError("Non-finite JSON number")


# Retain fingerprints only, never schemas, descriptions or per-turn validators.
_checked = {}
_check_lock = threading.Lock()


def _snapshot(schema):
    encoded = json.dumps(schema, allow_nan=False, sort_keys=True).encode()
    snapshot = json.loads(encoded)
    if snapshot != schema:
        raise ValueError("Not a JSON schema object")
    key = hashlib.sha256(encoded).digest()
    with _check_lock:
        if key in _checked:
            return snapshot
    Draft202012Validator.check_schema(snapshot)
    with _check_lock:
        if len(_checked) >= 512:
            _checked.pop(next(iter(_checked)))
        _checked[key] = None
    return snapshot


def _read_failed(message, *, strict=False):
    if message.get("is_error"):
        return True
    body = message["content"]
    if not body.lstrip().startswith("{"):
        return False
    try:
        envelope = json.loads(body)
    except (ValueError, RecursionError):
        return strict
    return isinstance(envelope, dict) and bool(envelope.get("error"))


class ExpiredRead(ValueError):
    """The HTTP waiter timed out before its validated results arrived."""


class PendingRead:
    def __init__(self, call_id):
        self.call_id = call_id
        self.ready = threading.Event()
        self.full = threading.Event()
        self.results = {}


class Handoff:
    batch_window = 0.075

    def __init__(self, tools):
        self.specs = {}
        self._validators = {}
        seen_names = set()
        for spec in tool_specs_from_openai_tools(tools):
            name, schema = spec["name"], spec["parameters"]
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
                continue
            if name in seen_names:
                # Ambiguous target: never let ordering choose a weaker schema.
                self.specs.pop(name, None)
                self._validators.pop(name, None)
                continue
            seen_names.add(name)
            if not isinstance(schema, dict):
                continue
            try:
                schema = _snapshot(schema)
                # An empty registry prevents remote reference lookups.
                validator = Draft202012Validator(schema, registry=Registry())
            except Exception:  # noqa: BLE001, S112 - skip unsupported external schemas
                continue  # Never fall back to an unconstrained tool.
            description = spec["description"]
            self.specs[name] = {
                "name": name,
                "description": description[:800]
                if isinstance(description, str)
                else "",
                "inputSchema": schema,
            }
            self._validators[name] = validator
        self.servers = []
        self.lock = threading.Lock()
        self.pending = self.park_notify = None

        self.begin()

    def begin(self, *, notify=None, park_name=None):
        with self.lock:
            if self.pending is not None:
                raise RuntimeError("Pending read not resolved")
            self._expired = None
            self.park_notify = notify
            self._park_name = park_name
            self._turn = object()
            self.calls = []
            self.seen = set()
            self._failed = False
            self.active = True

    def end(self):
        with self.lock:
            if not self.active and self.pending is None:
                return []
            self.active = False
            return list(self.calls)

    def reply(self, method, params):
        return self._reply(method, params, self._turn)

    def _reply(self, method, params, turn):
        if method == "initialize":
            v = params.get("protocolVersion")
            return {
                "protocolVersion": v
                if v in ("2025-03-26", "2025-06-18", "2025-11-25")
                else "2025-11-25",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "hermes", "version": "0.21.0"},
                "instructions": "These functions request execution by Hermes. Batch up to four independent read-only lookups. Other actions must be requested alone. Then stop.",
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": list(self.specs.values())}
        if method != "tools/call":
            return None
        pending = None
        with self.lock:
            error = self._queue(params) if turn is self._turn else "Expired turn. Stop."
            # Never park a later call after acknowledging the first as queued.
            if (
                not error
                and len(self.calls) == 1
                and self._park_name not in (None, self.calls[0].function.name)
            ):
                self.park_notify = None
            if not error and self.park_notify and self.calls[-1].function.name in READS:
                call_id = self.calls[-1].id
                first = self.pending is None
                if first:
                    self.pending = PendingRead(call_id)
                pending = self.pending
                if len(self.calls) == 4:
                    pending.full.set()
        if pending:
            if first:
                # Coalesce simultaneous HTTP requests without holding the queue lock.
                pending.full.wait(self.batch_window)
                with self.lock:
                    if self.pending is pending:
                        self.active = False
                        self.park_notify(pending)
            pending.ready.wait(20)
            with self.lock:
                if self.pending is pending:
                    self._expired = pending
                    self.pending = None
                    pending.ready.set()
                if call_id in pending.results:
                    return pending.results[call_id]
            error = "Hermes read cancelled or expired. Stop."

        text = error or (
            "Request queued for Hermes approval and execution. End this turn now; no further actions."
        )
        return {"isError": bool(error), "content": [{"type": "text", "text": text}]}

    def deliver(self, token, messages):
        if isinstance(messages, dict):
            messages = [messages]
        with self.lock:
            expired = token is not None and token is self._expired
            if not expired and (
                token is None or token is not self.pending or self.active
            ):
                raise ValueError("Invalid read batch")
            expected = {call.id for call in self.calls}
            results = {}
            for message in messages:
                call_id = message.get("tool_call_id")
                if (
                    message.get("role") != "tool"
                    or not isinstance(call_id, str)
                    or call_id not in expected
                    or call_id in results
                    or not isinstance(message.get("content"), str)
                ):
                    raise ValueError("Invalid read result")
                results[call_id] = {
                    "isError": _read_failed(message),
                    "content": [{"type": "text", "text": message["content"]}],
                }
            if len(results) != len(self.calls):
                raise ValueError("Incomplete read batch")
            if expired:
                raise ExpiredRead("Read waiter expired")
            token.results = results
            # Continue this ACP prompt atomically, retaining its duplicate filter.
            self.pending = self.park_notify = None
            self._turn = object()
            self.calls = []
            self.active = True
            token.ready.set()

    def abort(self):
        with self.lock:
            self._expired = None
            self.active = False
            if self.pending is not None:
                self.pending.full.set()
                self.pending.ready.set()
                self.pending = None

    def _queue(self, params):
        if not self.active or self._failed:
            return "No active turn. Stop."
        if not isinstance(params, dict):
            return "Invalid tool request. Stop."
        name = params.get("name")
        if not isinstance(name, str) or name not in self.specs:
            return "Tool not offered. Stop."
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            return "Expected an arguments object. Stop."
        try:
            payload = json.dumps(
                args, sort_keys=True, allow_nan=False, ensure_ascii=False
            )
            # Direct callers can supply non-string keys or tuples that JSON silently changes.
            decoded = json.loads(payload.encode("utf-8"))
            if decoded != args or not self._validators[name].is_valid(decoded):
                return "Arguments do not match tool schema. Stop."
        except Exception:  # noqa: BLE001 - validation libraries may raise on external schemas
            # Malformed values and unresolved schema references must fail closed.
            return "Cannot validate arguments. Stop."
        key = (name, payload)
        if key in self.seen:
            return "Duplicate request already queued. Stop."
        if len(self.calls) >= 4:
            return "Read batch full. Stop."
        if self.calls and (
            name not in READS or self.calls[0].function.name not in READS
        ):
            return "Only read-only lookups can batch. Stop."
        try:
            alphabet = string.ascii_letters + string.digits
            call = build_openai_tool_call(
                call_id="".join(secrets.choice(alphabet) for _ in range(9)),
                name=name,
                arguments=payload,
            )
        except Exception:  # noqa: BLE001 - fail closed across adapter versions
            # Keep previously accepted reads, but don't retry a broken adapter.
            self._failed = True
            return "Cannot queue tool request. Stop."
        self.calls.append(call)
        self.seen.add(key)

    def __enter__(self):
        if not self.specs:
            return self
        owner = self
        token = "Bearer " + secrets.token_urlsafe(32)

        class Handler(BaseHTTPRequestHandler):
            timeout = 5

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_error(405)

            def do_POST(self):
                # A warm lease may start another turn while we read the body.
                turn = owner._turn
                if (
                    self.path != "/mcp"
                    or self.headers.get("Host") != host
                    or self.headers.get("Origin")
                    or not secrets.compare_digest(
                        self.headers.get("Authorization", "").encode(), token.encode()
                    )
                ):
                    return self.send_error(403)
                try:
                    n = int(self.headers.get("Content-Length", 0))
                    if not 0 < n <= 1048576:
                        return self.send_error(413)
                    body = self.rfile.read(n)
                    if len(body) != n:
                        return self.send_error(400)
                    request = json.loads(
                        body.decode("utf-8"),
                        object_pairs_hook=_unique_object,
                        parse_constant=_invalid_constant,
                    )
                    if (
                        not isinstance(request, dict)
                        or ("id" in request and type(request["id"]) not in (str, int))
                        or request.get("jsonrpc") != "2.0"
                        or not isinstance(request.get("params", {}), dict)
                    ):
                        return self.send_error(400)
                    if "id" not in request:
                        self.send_response(202)
                        self.end_headers()
                        return
                    result = owner._reply(
                        request.get("method"), request.get("params", {}), turn
                    )
                except (ValueError, TypeError, TimeoutError, RecursionError):
                    return self.send_error(400)
                obj = {"jsonrpc": "2.0", "id": request["id"]}
                if result is None:
                    obj["error"] = {"code": -32601, "message": "Unsupported method"}
                else:
                    obj["result"] = result
                body = json.dumps(obj, separators=(",", ":")).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        host = "127.0.0.1:" + str(self.http.server_port)
        self.servers = [
            {
                "type": "http",
                "url": "http://" + host + "/mcp",
                "name": "hermes",
                "headers": [{"name": "Authorization", "value": token}],
            }
        ]
        self.thread = threading.Thread(
            target=self.http.serve_forever, args=(0.05,), daemon=True
        )
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.abort()
        if self.servers:
            self.http.shutdown()
            self.http.server_close()
            self.thread.join(1)
