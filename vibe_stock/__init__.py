import threading
import time

from providers import register_provider
from providers.base import ProviderProfile

from .bridge import EXE, Client

_lock = threading.Lock()
_cache = (0, [])


def catalog(force_refresh=False):
    global _cache
    with _lock:
        if force_refresh or time.monotonic() >= _cache[0]:
            try:
                cwd = EXE.parents[1] / "catalog-workspace"
                cwd.mkdir(exist_ok=True)
                ids = Client(acp_cwd=cwd).list_models()
            except (RuntimeError, ValueError, OSError, KeyError):
                return _cache[1] or None
            _cache = (time.monotonic() + 300, ids)
        return list(_cache[1])


class Stock(ProviderProfile):
    def supported_reasoning_efforts(self, model):
        if model == "mistral-large-4-0":
            return ("low", "medium", "high")
        if model == "deepseek-v4-1-flash-1017":
            return ("none", "low", "high", "max")
        if model in self.static_models:
            return ("low", "high", "max")
        return None

    def build_api_kwargs_extras(self, *, model=None, reasoning_config=None, **context):
        from agent.reasoning_effort import requested_effort

        target = requested_effort(reasoning_config)
        levels = self.supported_reasoning_efforts(model) or ()
        if not target:
            return {}, {}
        target = {"minimal": "low", "ultra": "max", "xhigh": "max"}.get(target, target)
        if target not in levels and target in ("max", "medium"):
            target = "high"
        return ({}, {"reasoning_effort": target}) if target in levels else ({}, {})

    def create_client(self, **kwargs):
        import os

        if os.environ.get("HERMES_VIBE_PREWARM") == "1":
            from . import warm
            from .bridge import prewarm

            with warm.lock:
                cold = not warm.idle
            if cold:
                prewarm()
        return Client(**kwargs)

    def fetch_models(self, **kwargs):
        return catalog()

    def get_model_context_length(self, model):
        if model in ("mistral-medium-latest", "zai-glm-5-3-flash-vibe-free"):
            return 262144
        return 1048576 if model in self.static_models else None

    def invalidate_catalog_cache(self):
        global _cache
        _cache = (0, [])


profile = Stock(
    name="vibe-stock",
    display_name="Mistral Vibe (Stock ACP)",
    api_mode="chat_completions",
    auth_type="external_process",
    base_url="acp://vibe-stock",
    env_vars=(),
    process_command=str(EXE),
    supports_streaming=True,
    supports_vision=True,
    picker_catalog=catalog,
    static_models=(
        "mistral-large-4-0",
        "mistral-5-0-flash",
        "mistral-5-0-nano",
        "zai-glm-5-3",
        "zai-glm-5-3-flash",
        "deepseek-v4-1-flash-1017",
    ),
)
register_provider(profile)
