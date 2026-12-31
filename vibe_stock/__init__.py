import threading
import time

from providers import register_provider
from providers.base import ProviderProfile

from .bridge import EXE, Client
from .capabilities import model_capabilities, select_effort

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


def _picker_catalog(force_refresh=False):
    # Catalog lookup is an early signal, not proof of a model selection.
    import os

    ids = catalog(force_refresh)
    if (ids and os.environ.get("HERMES_VIBE_PICKER_WARM") == "1"
            and os.environ.get("HERMES_VIBE_PREWARM", "1") == "1"):
        from . import warm
        from .bridge import prewarm

        try:
            if warm.needs_spare():
                prewarm()
        except (RuntimeError, OSError):
            pass  # Speculation must never prevent listing working models.
    return ids


class Stock(ProviderProfile):
    def supported_reasoning_efforts(self, model):
        return model_capabilities(model).reasoning

    def model_supports_vision(self, model):
        return model_capabilities(model).vision

    def build_api_kwargs_extras(self, *, model=None, reasoning_config=None, **context):
        from agent.reasoning_effort import requested_effort

        requested = requested_effort(reasoning_config)
        if (
            isinstance(reasoning_config, dict)
            and reasoning_config.get("enabled") is False
        ):
            requested = "none"
        target = select_effort(requested, self.supported_reasoning_efforts(model))
        return ({}, {"reasoning_effort": target}) if target else ({}, {})

    def create_client(self, **kwargs):
        import os

        if os.environ.get("HERMES_VIBE_PREWARM", "1") == "1":
            from . import warm
            from .bridge import prewarm

            if warm.needs_spare():
                prewarm()
        return Client(**kwargs)

    def fetch_models(self, **kwargs):
        return catalog()

    def get_model_context_length(self, model):
        return model_capabilities(model).context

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
    picker_catalog=_picker_catalog,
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
