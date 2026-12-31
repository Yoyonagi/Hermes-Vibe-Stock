"""Prompt-local handling of stock ACP interactive requests."""

import threading
import uuid

from .bridge import ApprovalContext


class NativeApprovals(ApprovalContext):
    fields = (*ApprovalContext.fields, "tool_name", "effect_kind", "approval_reason")

    @staticmethod
    def details(call):
        # Never pass arbitrary metadata, content, status or output to the gate.
        clean = {k: call.get(k) for k in (*ApprovalContext.fields, "toolCallId")}
        meta = call.get("_meta")
        if isinstance(meta, dict):
            for k in ("tool_name", "effect_kind", "approval_reason"):
                if isinstance(meta.get(k), str):
                    clean[k] = meta[k]
        return clean

    def observe(self, update):
        super().observe(dict(self.details(update), sessionUpdate=update.get("sessionUpdate"),
                             status=update.get("status")))

    def decide(self, params, approve, cancelled):
        call = params.get("toolCall")
        if not isinstance(call, dict):
            return {"outcome": "cancelled"}
        options = params.get("options")
        # Stock also classifies outside-workspace grants as allow_once.
        if isinstance(options, list) and any(
            isinstance(o, dict)
            and o.get("kind") == "allow_once"
            and isinstance(o.get("optionId"), str)
            and o["optionId"].startswith(("allow_", "reject_"))
            and o["optionId"] != "allow_once"
            for o in options
        ):
            options = []
        return super().decide(dict(params, toolCall=self.details(call), options=options), approve, cancelled)


class Requests:
    """The pipe reader can withdraw requests while the turn thread is in Hermes."""

    def __init__(self, stopped):
        self.stopped = stopped
        self.lock = threading.Lock()
        self.pending = {}

    def observe(self, packet):
        method = packet.get("method")
        if method == "$/cancel_request" and "id" not in packet:
            params = packet.get("params")
            key = params.get("requestId") if isinstance(params, dict) else None
            with self.lock:
                if type(key) in (str, int) and key in self.pending:
                    self.pending[key].set()
        elif method in ("session/request_permission", "elicitation/create") and "id" in packet:
            key = packet["id"]
            with self.lock:
                if type(key) not in (str, int) or key in self.pending:
                    raise ValueError("Invalid or duplicate ACP request ID")
                self.pending[key] = threading.Event()

    def close(self):
        with self.lock:
            for event in self.pending.values():
                event.set()

    def reply(self, packet, handler, send):
        key = packet["id"]
        with self.lock:
            event = self.pending.setdefault(key, threading.Event())
        try:
            if not event.is_set() and not self.stopped.is_set():
                result = handler(event)
        except BaseException:
            with self.lock:
                self.pending.pop(key)
            raise
        # Withdrawal and the entire response write share one commit boundary.
        with self.lock:
            try:
                if event.is_set() or self.stopped.is_set():
                    send(id=key, error={"code": -32800, "message": "Request cancelled"})
                else:
                    send(id=key, result=result)
            finally:
                self.pending.pop(key)

    def approve(self, event, name, description):
        from approval import gate

        # A fresh key prevents coalescing with another pending card. Never
        # withdraw by FIFO, session alone, redacted display text or ACP id.
        rule = f"{name}:{uuid.uuid4().hex}"
        session = gate.get_current_session_key()
        done = threading.Event()

        def watch():
            while not done.wait(0.05):
                if not (event.is_set() or self.stopped.is_set()):
                    continue
                for card in gate.list_gateway_approvals(session):
                    if card.get("pattern_key") == "plugin_rule:" + rule:
                        gate.withdraw_gateway_approval(session, card["request_id"], "ACP request withdrawn")
                        return

        if event.is_set() or self.stopped.is_set():
            return False
        if session and hasattr(gate, "withdraw_gateway_approval") and hasattr(gate, "list_gateway_approvals"):
            threading.Thread(target=watch, daemon=True).start()
        try:
            result = gate.request_tool_approval(name, description, rule_key=rule)
            return result.get("approved") is True and not event.is_set()
        finally:
            done.set()



def form_available(owner):
    # Never look up an agent by session id or retain a callback on a warm client.
    if getattr(owner, "clarify_offered", False) is not True:
        return False
    try:
        from approval import context
        from tools.mcp.elicitation import current_form_asker

        return callable(current_form_asker()) and not context._no_user_can_answer()
    except (ImportError, AttributeError):
        return False


def clarify(owner, data, event):
    decline = {"action": "decline"}
    schema = data.get("requestedSchema")
    if (data.get("mode") != "form" or "url" in data or "requestId" in data
            or not isinstance(schema, dict) or schema.get("type", "object") != "object"
            or not form_available(owner)):
        return decline
    props = schema.get("properties")
    required = schema.get("required", [])
    if (not isinstance(props, dict) or not 1 <= len(props) <= 10
            or not isinstance(required, list) or not all(isinstance(k, str) and k in props for k in required)):
        return decline
    for key, field in props.items():
        if (not isinstance(field, dict) or field.get("type") not in ("string", "array")
                or "default" in field or "format" in field or not isinstance(key, str)
                or key not in {f"q{i}{suffix}" for i in range(5) for suffix in ("", "_other")}):
            return decline
    try:
        from approval import context, preapproved
        from tools.mcp.elicitation import ask_form, current_form_asker

        if preapproved.refuse(context.get_current_session_key(default=""),
                              kind="connector request", target="Vibe clarification"):
            return decline

        def ended():
            return event.is_set() or owner.cancelled.is_set()

        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            return decline
        if schema.get("description"):
            message += "\n" + schema["description"]
        outcome = ask_form(current_form_asker(), "Vibe", message, schema, ended)
        if ended() or outcome.action == "cancel":
            return {"action": "cancel"}
        if outcome.action == "accept" and outcome.content:
            return {"action": "accept", "content": outcome.content}
    except Exception:
        # No fallback to a global prompt, URL, inferred answer or approval.
        pass
    return decline
