"""Klien RPC Solana (Helius) dengan penghitung & pembatas kredit."""
import json
import os
import time
from datetime import datetime, timezone
import calendar

import requests

# Biaya kredit Helius (https://www.helius.dev/docs/billing/credits)
COST = {
    "getTokenAccounts": 10,  # DAS
    "getProgramAccounts": 10,
    "getTransactionsForAddress": 10,  # per 100 transaksi penuh, minimal 10
}
DEFAULT_COST = 1
PUBLIC_RPC = "https://solana-rpc.publicnode.com"


class BudgetExceeded(Exception):
    pass


class CreditMeter:
    """Mencatat kredit terpakai per bulan dan membagi jatah per jam."""

    def __init__(self, path, monthly_limit=1_000_000, reserve_pct=5, max_per_run=None, runs_per_hour=1):
        self.path = path
        self.monthly_limit = monthly_limit
        self.reserve_pct = reserve_pct
        self.max_per_run = max_per_run
        now = datetime.now(timezone.utc)
        self.month = now.strftime("%Y-%m")
        self.state = {"month": self.month, "used": 0, "runs": []}
        if os.path.exists(path):
            with open(path) as f:
                st = json.load(f)
            if st.get("month") == self.month:
                self.state = st
            else:
                self.state["previous"] = {"month": st.get("month"), "used": st.get("used", 0)}
        self.run_used = 0
        days = calendar.monthrange(now.year, now.month)[1]
        end = datetime(now.year, now.month, days, 23, 59, 59, tzinfo=timezone.utc)
        self.hours_left = max(1.0, (end - now).total_seconds() / 3600)
        usable = monthly_limit * (1 - reserve_pct / 100)
        self.remaining_month = max(0, usable - self.state["used"])
        self.runs_left = self.hours_left * max(1, runs_per_hour)
        budget = self.remaining_month / self.runs_left
        if max_per_run:
            budget = min(budget, max_per_run)
        self.run_budget = int(budget)
        self.by_method: dict = {}

    @property
    def run_left(self):
        return self.run_budget - self.run_used

    def charge(self, method, n=None):
        c = n if n is not None else COST.get(method, DEFAULT_COST)
        self.run_used += c
        self.by_method[method] = self.by_method.get(method, 0) + c

    def can_spend(self, n=1):
        return self.run_used + n <= self.run_budget

    def save(self, extra=None):
        self.state["used"] += self.run_used
        run = {"t": int(time.time()), "used": self.run_used, "budget": self.run_budget,
               "methods": self.by_method}
        if extra:
            run.update(extra)
        self.state["runs"] = (self.state.get("runs", []) + [run])[-24 * 35:]
        self.state["monthly_limit"] = self.monthly_limit
        self.state["reserve_pct"] = self.reserve_pct
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w") as f:
            json.dump(self.state, f, separators=(",", ":"))


class Rpc:
    def __init__(self, meter: CreditMeter, url=None, rps=8, timeout=30):
        key = os.environ.get("HELIUS_API_KEY", "").strip()
        if url:
            self.url = url
        elif key:
            self.url = f"https://mainnet.helius-rpc.com/?api-key={key}"
        else:
            self.url = os.environ.get("RPC_URL") or PUBLIC_RPC
        self.is_helius = "helius" in self.url
        self.meter = meter
        self.min_gap = 1.0 / rps
        self._last = 0.0
        self.timeout = timeout
        self.session = requests.Session()
        self.errors = 0
        self.error_samples = {}

    def call(self, method, params, cost=None, hard=True):
        c = cost if cost is not None else COST.get(method, DEFAULT_COST)
        if hard and not self.meter.can_spend(c):
            raise BudgetExceeded(method)
        for attempt in range(5):
            wait = self.min_gap - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            try:
                r = self.session.post(self.url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                                      timeout=self.timeout)
            except requests.RequestException:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                self._note(method, f"HTTP {r.status_code}")
                time.sleep(2.0 * (attempt + 1))
                continue
            self.meter.charge(method, c)
            try:
                j = r.json()
            except ValueError:
                self.errors += 1
                return None
            if "error" in j:
                self.errors += 1
                err = j["error"]
                self._note(method, str(err)[:200])
                raise RpcError(method, err)
            return j.get("result")
        self.errors += 1
        return None

    def _note(self, method, msg):
        e = self.error_samples.setdefault(method, {"n": 0, "msg": msg})
        e["n"] += 1
        e["msg"] = msg

    # --- helpers ---
    def signatures(self, address, limit=1000, before=None, until=None):
        opts = {"limit": limit}
        if before:
            opts["before"] = before
        if until:
            opts["until"] = until
        return self.call("getSignaturesForAddress", [address, opts]) or []

    def transaction(self, sig):
        return self.call("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1,
                                                  "commitment": "confirmed"}])

    def multiple_accounts(self, addrs):
        out = []
        for i in range(0, len(addrs), 100):
            res = self.call("getMultipleAccounts", [addrs[i:i + 100], {"encoding": "jsonParsed"}])
            out.extend((res or {}).get("value") or [None] * len(addrs[i:i + 100]))
        return out


class RpcError(Exception):
    def __init__(self, method, err):
        super().__init__(f"{method}: {err}")
        self.err = err
