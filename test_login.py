import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, main

import vibe_login


class Fake:
    def __init__(self, status="completed"):
        self.attempt = SimpleNamespace(
            task=None,
            status=status,
            verification_uri="https://example.test/device",
            user_code="ABCD-EFGH",
            verification_uri_complete=None,
            error_type="storage_error" if status == "failed" else None,
            error_reason="unavailable" if status == "failed" else None,
        )
        self.flow = None

    async def start(self, *, flow):
        self.flow = flow
        return self.attempt


class Login(IsolatedAsyncioTestCase):
    async def test_device_only(self):
        fake = Fake()
        lines = []
        self.assertEqual(await vibe_login.run_login(fake, print_fn=lines.append), 0)
        self.assertEqual(fake.flow, "device")
        self.assertEqual(
            lines,
            [
                "OPEN_URL: https://example.test/device",
                "ENTER_CODE: ABCD-EFGH",
                "WAITING: approve this sign-in in your browser. Do not share the code.",
                "SIGNED_IN: yes",
            ],
        )

    async def test_failure_is_private_summary(self):
        lines = []
        self.assertEqual(
            await vibe_login.run_login(Fake("failed"), print_fn=lines.append), 1
        )
        self.assertEqual(lines[-1], "SIGNED_IN: no (storage_error/unavailable)")

    async def test_profile_environment(self):
        old = {
            k: os.environ.get(k)
            for k in ("VIBE_HOME", "VIBE_CLI_OIDC_FLOW", "VIBE_CLI_OIDC_ENABLED")
        }
        try:
            os.environ.pop("VIBE_HOME", None)
            os.environ.pop("VIBE_CLI_OIDC_FLOW", None)
            vibe_login._prepare_environment()
            self.assertEqual(os.environ["VIBE_CLI_OIDC_FLOW"], "device")
            self.assertTrue(os.environ["VIBE_HOME"].endswith("profile"))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


if __name__ == "__main__":
    main()
