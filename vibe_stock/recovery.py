"""Safe user guidance for official Vibe ACP errors; never echo provider text."""

import re
from datetime import datetime, timezone

# vibe.acp.exceptions. Prefer codes: messages may contain session IDs, paths,
# billing details or numbers that look like unrelated HTTP status codes.
GUIDANCE = {
    -32002: "Vibe session not found. Start a new session from the Hermes history.",
    -31011: "Session locked by another Vibe process. Close it there before retrying.",
    -31010: "A prompt is already running. Wait for it to finish before sending another.",
    -31013: "Vibe session connection ended. Check partial actions before starting a new session.",
    -31009: "Vibe sign-in check temporarily unavailable. Try again later.",
    -31004: "Vibe context too long. Start a shorter conversation or reduce the input.",
    -31006: "Vibe compaction failed. Check partial actions and start a shorter conversation.",
}


LEGACY_ERRORS = {
    "session not found": -32002,
    "session is open in another vibe process": -31011,
    "session locked": -31011,
    "compaction failed": -31006,
    "context too long": -31004,
}

_STAMP = (
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})"
)


def allowance(data, message):
    # Billing sometimes supplies only a sentence. Extract known labels and
    # absolute times, never the sentence, account details or a guessed window.
    text = message[:1024] if isinstance(message, str) else ""
    window = data.get("window")
    if isinstance(window, str):
        label = {"day": "daily ", "daily": "daily ", "week": "weekly ",
                 "weekly": "weekly ", "month": "monthly ", "monthly": "monthly "}.get(window.lower(), "")
    else:
        match = re.search(
            r"\b(daily|weekly|monthly)\s+(?:Vibe\s+)?(?:budget|allowance|quota|(?:usage\s+)?limit)\b",
            text, re.I,
        )
        label = match[1].lower() + " " if match else ""
    result = f"Vibe {label}allowance exhausted."
    stamp = data.get("resetAt", data.get("reset_at"))
    if stamp is None:
        match = re.search(rf"\bresets? (?:at |on )?({_STAMP})(?=$|[.,;\s])", text, re.I)
        stamp = match[1] if match else None
    if isinstance(stamp, str) and re.fullmatch(_STAMP, stamp):
        try:
            reset = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            result += f" Resets {reset.astimezone(timezone.utc):%Y-%m-%d %H:%M UTC}."
        except (ValueError, OverflowError):
            pass
    return result + " Check hermes quota vibe. No direct API retry."


def sign_in(exe):
    return (
        f"Set VIBE_HOME={exe.parents[1] / 'profile'} and run \"{exe}\" --setup. "
        "Choose Mistral sign-in, not an API key."
    )
