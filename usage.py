import asyncio
import os
from pathlib import Path

if not os.environ.get("VIBE_HOME"):
    explicit = os.environ.get("HERMES_VIBE_VENV")
    if explicit:
        root = Path(explicit).expanduser()
    elif os.name != "nt" and Path("/opt/data").is_dir():
        root = Path("/opt/data/tools/vibe-stock")
    else:
        root = Path.home() / "Hermes/tools/vibe-stock"
    os.environ["VIBE_HOME"] = str(root / "profile")
import json

from vibe.core.config.default_orchestrator import build_default_orchestrator
from vibe.core.config.harness_files import init_harness_files_manager
from vibe.core.platform_auth import MistralPlatformHTTPClient
from vibe.core.platform_auth._mistral import mistral_credentials


async def main():
    init_harness_files_manager("user", "project")
    c = (await build_default_orchestrator()).config
    m = mistral_credentials(c)
    if not m:
        raise SystemExit("Vibe sign-in needed")
    async with MistralPlatformHTTPClient(
        base_url="https://api.mistral.ai/v1", credentials=m.credentials, timeout=10
    ) as client:
        for p in ("subscription", "budget"):
            r = await client.get("billing/" + p)
            if not r.is_success:
                raise SystemExit(str(r.status_code))
            d = r.json()
            print(
                json.dumps(
                    {
                        k: v
                        if not isinstance(v, dict)
                        else {
                            a: b
                            for a, b in v.items()
                            if a
                            in (
                                "initial_budget",
                                "usage_percentage",
                                "reset_at",
                                "payg_enabled",
                                "currency",
                                "used_budget",
                                "remaining_budget",
                            )
                        }
                        for k, v in d.items()
                        if k
                        in (
                            "plan_name",
                            "vibe_payg_enabled",
                            "api_payg_enabled",
                            "api_budget",
                            "vibe_budget",
                            "currency",
                        )
                    }
                )
            )


asyncio.run(main())
