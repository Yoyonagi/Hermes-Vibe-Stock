"""Per-turn Streamable HTTP MCP. Queue requests only; execution stays in Hermes."""

import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.acp_openai_bridge import build_openai_tool_call, tool_specs_from_openai_tools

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


class Handoff:
    def __init__(self, tools):
        self.specs = {
            spec["name"]: {
                "name": spec["name"],
                "description": spec["description"][:800],
                "inputSchema": spec["parameters"],
            }
            for spec in tool_specs_from_openai_tools(tools)
            if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", spec["name"])
        }
        self.calls = []
        self.servers = []
        self.lock = threading.Lock()

        self.begin()

    def begin(self):
        with self.lock:
            self.calls = []
            self.seen = set()
            self.active = True

    def end(self):
        with self.lock:
            self.active = False
            return list(self.calls)

    def reply(self, method, params):
        if method == "initialize":
            v = params.get("protocolVersion")
            return {
                "protocolVersion": v
                if v in ("2025-03-26", "2025-06-18", "2025-11-25")
                else "2025-11-25",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "hermes", "version": "0.4.0"},
                "instructions": "These functions request execution by Hermes. Batch up to four independent read-only lookups. Other actions must be requested alone. Then stop.",
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": list(self.specs.values())}
        if method != "tools/call":
            return None
        name = params.get("name")
        args = params.get("arguments", {})
        with self.lock:
            ok = (
                isinstance(name, str)
                and name in self.specs
                and isinstance(args, dict)
                and self.active
                and len(self.calls) < 4
                and (
                    not self.calls
                    or (name in READS and self.calls[0].function.name in READS)
                )
                and (name, json.dumps(args, sort_keys=True)) not in self.seen
            )
            if ok:
                self.seen.add((name, json.dumps(args, sort_keys=True)))
                self.calls.append(
                    build_openai_tool_call(
                        call_id="".join(
                            secrets.choice(
                                "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
                            )
                            for _ in range(9)
                        ),
                        name=name,
                        arguments=json.dumps(args),
                    )
                )
        text = (
            "Request queued for Hermes approval and execution. End this turn now; no further actions."
            if ok
            else "Not offered, invalid, or duplicate or incompatible batch. Stop."
        )
        return {"isError": not ok, "content": [{"type": "text", "text": text}]}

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
                    request = json.loads(self.rfile.read(n))
                    if (
                        not isinstance(request, dict)
                        or request.get("jsonrpc") != "2.0"
                        or not isinstance(request.get("params", {}), dict)
                    ):
                        return self.send_error(400)
                    if "id" not in request:
                        self.send_response(202)
                        self.end_headers()
                        return
                    result = owner.reply(
                        request.get("method"), request.get("params", {})
                    )
                except (ValueError, TypeError, TimeoutError):
                    return self.send_error(400)
                obj = {"jsonrpc": "2.0", "id": request["id"]}
                if result is None:
                    obj["error"] = {"code": -32601, "message": "Unsupported method"}
                else:
                    obj["result"] = result
                body = json.dumps(obj).encode()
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
        if self.servers:
            self.http.shutdown()
            self.http.server_close()
            self.thread.join(1)
