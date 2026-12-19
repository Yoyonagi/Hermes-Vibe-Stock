"""Opt-in stock ACP settings check. Changes model options temporarily; no inference."""

import argparse

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check-options", action="store_true", required=True)
    p.parse_args()
    if not __debug__:
        raise RuntimeError("Run without -O")
    from vibe_stock import bridge as b
    from vibe_stock import profile

    c = b.Client()
    c.instructions = "Synthetic ACP controls check."
    with c.connect(100) as (session, rpc, _):
        state = dict(session)

        def current(key):
            return b.options(state)[key]["currentValue"]

        def call(method, **kw):
            assert method == "session/set_config_option"
            res = rpc(method, **kw)
            state.update(res)
            return res

        start = current("model"), current("thinking")
        assert current("mode") == "ask"
        print("initial", start)
        checked = []
        try:
            for m in b.values(b.options(state)["model"]):
                b.select(state, call, m, None)
                original = current("thinking")
                out = []
                try:
                    for lev in profile.supported_reasoning_efforts(m):
                        config = (
                            {"enabled": False}
                            if lev == "none"
                            else {"enabled": True, "effort": lev}
                        )
                        target = profile.build_api_kwargs_extras(
                            model=m, reasoning_config=config
                        )[1]["reasoning_effort"]
                        b.select(state, call, m, target)
                        assert (
                            current("thinking") == ("off" if lev == "none" else lev)
                            and current("model") == m
                            and current("mode") == "ask"
                        )
                        out.append(current("thinking"))
                        checked.append((m, lev))
                finally:
                    b.select(state, call, m, original)
                print(m, out)
        finally:
            b.select(state, call, *start)
            print("restored", start == (current("model"), current("thinking")))
        print("verified", len(checked))
