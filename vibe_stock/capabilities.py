"""Read Vibe 3.2.10 metadata only. ACP, never the cache, offers/selects IDs."""

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class Capabilities:
    reasoning: tuple[str, ...] | None = None
    context: int | None = None
    vision: bool | None = None


_DEFAULT = Capabilities(("low", "high", "max"), 1048576, True)
_FALLBACK = {
    "mistral-large-4-0": Capabilities(("low", "medium", "high"), 1048576, True),
    "mistral-5-0-flash": _DEFAULT,
    "mistral-5-0-nano": _DEFAULT,
    "zai-glm-5-3": Capabilities(_DEFAULT.reasoning, 1048576, False),
    "zai-glm-5-3-flash": _DEFAULT,
    "deepseek-v4-1-flash-1017": Capabilities(
        ("none", "low", "high", "max"), 1048576, True
    ),
    "mistral-medium-latest": Capabilities(("none", "high"), 262144, True),
    "zai-glm-5-3-flash-vibe-free": Capabilities(_DEFAULT.reasoning, 262144, True),
}


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _models():
    # Resolve at call time so bridge can import this module too. Never consult
    # the parent process's VIBE_HOME or launch Vibe to populate a missing cache.
    from .bridge import EXE

    path = EXE.parents[1] / "profile" / "model_catalog_cache.json"
    try:
        with path.open("rb") as stream:
            data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            return []
        cache = json.loads(data)
    except (OSError, ValueError, RecursionError):
        return []

    # Keys are opaque. Use one newest snapshot, not a union of old accounts.
    newest, models = -1, []
    for bucket in _mapping(cache).values():
        stamp = _mapping(bucket).get("stored_at_timestamp")
        rows = _mapping(_mapping(bucket).get("payload")).get("models")
        if type(stamp) is int and stamp > newest and isinstance(rows, list):
            newest, models = stamp, rows
    return models


def model_capabilities(model: str | None) -> Capabilities:
    if not model:
        return Capabilities()
    fallback = _FALLBACK.get(model, Capabilities())
    for row in _models():
        if _mapping(row).get("id") != model:
            continue
        if not isinstance(row.get("label"), str) or not row["label"].strip():
            continue
        context = row.get("max_context_length")
        vision = _mapping(row.get("capabilities")).get("vision")
        levels = _mapping(row.get("parameters")).get("reasoning")
        reasoning = fallback.reasoning
        if isinstance(levels, list):
            valid = [x for x in levels if isinstance(x, str) and x.strip()]
            if valid or not levels:  # [] explicitly declares no reasoning
                reasoning = tuple(dict.fromkeys(valid))
        return Capabilities(
            reasoning,
            context if type(context) is int and context > 0 else fallback.context,
            vision if isinstance(vision, bool) else fallback.vision,
        )
    return fallback


def select_effort(effort, levels):
    """Prefer exact matches. Vibe converts catalog 'none' to ACP 'off'."""
    if not effort or not levels:
        return None
    if effort in levels:
        return effort
    aliases = {
        "off": "none",
        "none": "off",
        "minimal": "low",
        "ultra": "max",
        "xhigh": "max",
    }
    target = aliases.get(effort, effort)
    if target not in levels and target in ("max", "medium"):
        target = "high"
    return target if target in levels else None
