"""Jalankan collector + build terhadap rantai tiruan (tanpa API key) untuk demo & pengujian.

    python scripts/simulate.py --hours 72 --out /tmp/sim

Hasil: /tmp/sim/data (data mentah) dan /tmp/sim/site (report HTML, data simulasi).
"""
import argparse
import os
import sys
import time as _time
import types

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=72)
    ap.add_argument("--out", default="/tmp/sim")
    ap.add_argument("--budget", type=int, default=900)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    os.environ["TM_DATA_DIR"] = os.path.join(a.out, "data")
    os.environ["TM_SITE_DIR"] = os.path.join(a.out, "site")

    from sim_chain import SimChain, SimToken, FakeRpc
    from monitor import collect, dex, rpc as rpcmod, store, build

    clock = {"t": (int(_time.time()) // 3600 - a.hours) * 3600}
    fake_time = types.SimpleNamespace(time=lambda: clock["t"], strftime=_time.strftime, sleep=lambda s: None)
    collect.time = fake_time
    build.time = fake_time
    store.time = fake_time

    chain = SimChain()
    t0 = clock["t"] - 1800
    tokens = [SimToken(chain, "SIMA", t0, 80, seed=11), SimToken(chain, "SIMB", t0 - 86400, 300, seed=22),
              SimToken(chain, "SIMC", t0 + 7200, 40, seed=33)]
    cfg = os.path.join(a.out, "config.yml")
    with open(cfg, "w") as f:
        f.write("tokens:\n" + "".join(f"  - mint: {t.mint}\n    label: {t.symbol}\n" for t in tokens))
        f.write(f"settings:\n  max_credits_per_run: {a.budget}\n  backfill_hours: 2\n")
    os.environ["TM_CONFIG"] = cfg
    fake = FakeRpc(chain, lambda: clock["t"])

    def fake_call(self, method, params, cost=None, hard=True):
        c = cost if cost is not None else rpcmod.COST.get(method, rpcmod.DEFAULT_COST)
        if hard and not self.meter.can_spend(c):
            raise rpcmod.BudgetExceeded(method)
        self.meter.charge(method, c)
        return fake.handle(method, params)

    rpcmod.Rpc.call = fake_call
    rpcmod.Rpc.__init__ = lambda self, meter, url=None, rps=8, timeout=30: (
        setattr(self, "meter", meter), setattr(self, "is_helius", True), setattr(self, "errors", 0),
        setattr(self, "url", "sim"), setattr(self, "error_samples", {}))[0]

    def fake_pairs(mints):
        out = {}
        for m in mints:
            tk = chain.tokens[m]
            if clock["t"] < tk.t0:
                out[m] = []
                continue
            h = clock["t"] // 3600 - 1
            st = next((s for s in tk.hour_stats if s[0] == h), [h, 0, 0, 0])
            price = tk.price_sol * chain.sol_usd
            out[m] = [{"baseToken": {"address": m, "symbol": tk.symbol, "name": tk.symbol + " (simulasi)"},
                       "quoteToken": {"address": "So11111111111111111111111111111111111111112", "symbol": "SOL"},
                       "pairAddress": tk.pool, "dexId": "pumpswap", "priceUsd": str(price),
                       "priceNative": str(tk.price_sol), "marketCap": price * tk.supply, "fdv": price * tk.supply,
                       "liquidity": {"usd": tk.res_sol * chain.sol_usd * 2}, "volume": {"h1": st[3]},
                       "txns": {"h1": {"buys": st[1], "sells": st[2]}}, "priceChange": {"h1": 0},
                       "pairCreatedAt": tk.t0 * 1000}]
        return out

    dex.pairs_for = fake_pairs
    dex.sol_price = lambda: chain.sol_usd

    for hour in range(a.hours):
        h0 = clock["t"] // 3600 * 3600
        for tk in tokens:
            if h0 >= tk.t0 - 3600:
                tk.simulate_hour(max(h0, tk.t0 + 60))
        clock["t"] = h0 + 3600 + 7 * 60  # cron menit ke-7
        collect.main()
    build.main()
    print("selesai ->", a.out)


if __name__ == "__main__":
    main()
