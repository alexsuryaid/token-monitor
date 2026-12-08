"""Pengumpul data berkala (default tiap 10 menit). Dijalankan oleh GitHub Actions: python -m monitor.collect

Urutan prioritas (supaya kredit Helius tidak jebol):
 1. Snapshot pasar (DexScreener, gratis) + top 20 holder + saldo wallet yang dilacak (murah, selalu jalan)
 2. Transaksi top holder/dev/sniper yang saldonya berubah (tepat sasaran)
 3. Transaksi baru token (diambil semua kalau kredit cukup, kalau tidak di-sampling merata)
 4. Pengayaan wallet: umur wallet (fresh), sumber dana (cluster)
 5. Deteksi dev/sniper/bundler (sekali per token)
"""
import os
import sys
import time
import traceback

import yaml

from . import dex, store
from .parser import parse, normalize, KNOWN_POOL_AUTHORITIES
from .rpc import Rpc, CreditMeter, BudgetExceeded, RpcError
from .solana import ata_address, is_on_curve, TOKEN_PROGRAM

DEFAULTS = {
    "monthly_credit_limit": 1_000_000,
    "credit_reserve_pct": 10,
    "max_credits_per_run": 1000,
    "runs_per_hour": 6,
    "backfill_hours": 6,
    "max_sig_pages": 5,
    "holder_history_txs": 25,
    "enrich_wallets_per_run": 15,
    "fresh_min_usd": 100,
    "fresh_max_age_hours": 24,
    "retail_max_usd": 500,
    "whale_min_usd": 5000,
    "keep_days": 60,
    "report_days": 7,
    "holder_count_every_hours": 6,
    "holder_count_max_pages": 5,
    "sniper_seconds": 30,
    "creation_scan_pages": 15,
    "max_tracked_wallets": 150,
    "rps": 5,
}


def load_config(path="config.yml"):
    with open(path) as f:
        cfg = yaml.safe_load(f) or {}
    settings = {**DEFAULTS, **(cfg.get("settings") or {})}
    tokens = []
    seen = set()
    for t in cfg.get("tokens") or []:
        if isinstance(t, str):
            t = {"mint": t}
        m = (t.get("mint") or "").strip()
        if not m or m in seen or t.get("enabled") is False:
            continue
        if m.startswith("0x"):
            print(f"[lewati] {m}: hanya Solana yang didukung")
            continue
        seen.add(m)
        tokens.append(t)
    if len(tokens) > 10:
        print("[peringatan] lebih dari 10 token, hanya 10 pertama yang dipakai")
        tokens = tokens[:10]
    return tokens, settings


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class TokenJob:
    def __init__(self, cfg, settings, rpc: Rpc, now, sol_usd, market):
        self.cfg = cfg
        self.mint = cfg["mint"]
        self.s = settings
        self.rpc = rpc
        self.now = now
        self.sol = sol_usd
        self.market = market  # (summary, quote_prices, info) or None
        self.state = store.load_json(store.token_state_path(self.mint), {})
        self.state.setdefault("mint", self.mint)
        self.state.setdefault("acct_cursor", {})
        self.state.setdefault("tracked", {})  # wallet -> role list
        self.events = []
        self.fetched = set()
        self.cov = {"sigs": 0, "fetched": 0, "targeted": 0, "sampled": False}
        self.diag = {"tx_err": 0, "tx_null": 0, "no_event": 0, "err_msg": None, "no_event_sigs": []}
        self.snapshot = None
        self.notes = []

    # ---------- util ----------
    @property
    def pool_owners(self):
        info = self.state.get("info") or {}
        return [p["addr"] for p in info.get("pairs", []) if p.get("addr")]

    @property
    def quote_prices(self):
        return self.market[1] if self.market else {}

    def price(self):
        return self.market[0]["price"] if self.market else 0.0

    def track(self, wallet, role):
        roles = self.state["tracked"].setdefault(wallet, [])
        if role not in roles:
            roles.append(role)

    def fetch_and_parse(self, sigs, targeted=False):
        n = 0
        for sig in sigs:
            if sig in self.fetched:
                continue
            try:
                tx = self.rpc.transaction(sig)
            except BudgetExceeded:
                raise
            except RpcError as e:
                log("  tx error", sig[:10], e)
                self.diag["tx_err"] += 1
                self.diag["err_msg"] = str(e)[:300]
                continue
            self.fetched.add(sig)
            n += 1
            if not tx:
                self.diag["tx_null"] += 1
                continue
            try:
                evs = parse(tx, self.mint, self.pool_owners, self.sol, self.quote_prices)
            except Exception as e:  # format transaksi tak terduga: lewati, catat
                self.diag["tx_err"] += 1
                self.diag["err_msg"] = f"parse: {e!r}"[:300]
                continue
            if not evs:
                self.diag["no_event"] += 1
                if len(self.diag["no_event_sigs"]) < 5 and not (tx.get("meta") or {}).get("err"):
                    self.diag["no_event_sigs"].append(sig)
            for ev in evs:
                if ev["k"] == "s" and ev["usd"] is None:
                    ev["usd"] = ev["amt"] * self.price()
                    ev["sol"] = ev["usd"] / self.sol if self.sol else 0
                if targeted:
                    ev["tg"] = 1
                self.events.append(ev)
        return n

    # ---------- 0. metadata ----------
    def ensure_meta(self):
        st = self.state
        if self.market:
            st["info"] = {**(st.get("info") or {}), **self.market[2]}
            # simpan semua pair yang pernah terlihat (untuk deteksi pool)
        if "decimals" not in st or "token_program" not in st:
            res = self.rpc.call("getAccountInfo", [self.mint, {"encoding": "jsonParsed"}])
            v = (res or {}).get("value") or {}
            st["token_program"] = v.get("owner") or TOKEN_PROGRAM
            info = (((v.get("data") or {}).get("parsed") or {}).get("info") or {})
            st["decimals"] = info.get("decimals", 6)
            st["mint_authority"] = info.get("mintAuthority")
            st["freeze_authority"] = info.get("freezeAuthority")
        if self.cfg.get("dev"):
            st.setdefault("dev", {})["wallet"] = self.cfg["dev"]
            st["dev"]["manual"] = True
            self.track(self.cfg["dev"], "dev")
        if self.cfg.get("label"):
            st.setdefault("info", {})["label"] = self.cfg["label"]

    # ---------- 1. snapshot ----------
    def take_snapshot(self):
        st = self.state
        dec = st.get("decimals", 6)
        sup = self.rpc.call("getTokenSupply", [self.mint])
        supply = float(((sup or {}).get("value") or {}).get("uiAmountString") or 0)
        largest = self.rpc.call("getTokenLargestAccounts", [self.mint]) or {}
        accs = (largest.get("value") or [])
        infos = self.rpc.multiple_accounts([a["address"] for a in accs]) if accs else []
        top, lp = {}, {}
        top_accounts = {}
        for a, info in zip(accs, infos):
            amt = float(a.get("uiAmountString") or 0)
            owner = ((((info or {}).get("data") or {}).get("parsed") or {}).get("info") or {}).get("owner")
            if not owner or amt <= 0:
                continue
            bucket = lp if (owner in self.pool_owners or owner in KNOWN_POOL_AUTHORITIES) else top
            bucket[owner] = bucket.get(owner, 0) + amt
            top_accounts.setdefault(owner, a["address"])
        for w in top:
            self.track(w, "top")
        st["top_accounts"] = {**st.get("top_accounts", {}), **top_accounts}

        # saldo semua wallet yang dilacak (top lama, dev, sniper, bundler, cluster) via ATA, 1 kredit/100 akun
        tracked = self.limit_tracked()
        prog = st.get("token_program", TOKEN_PROGRAM)
        atas = {}
        for w in tracked:
            atas[w] = st.get("top_accounts", {}).get(w) or ata_address(w, self.mint, prog)
        bal = {}
        if atas:
            vals = self.rpc.multiple_accounts(list(atas.values()))
            for (w, _a), v in zip(atas.items(), vals):
                info = (((v or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
                ta = (info.get("tokenAmount") or {})
                bal[w] = float(ta.get("uiAmountString") or 0) if v else 0.0
        for w, amt in top.items():
            bal[w] = max(bal.get(w, 0), amt)

        holders = None
        every = int(self.s["holder_count_every_hours"] or 0)
        if every and self.rpc.is_helius:
            last = st.get("holders_at", 0)
            if self.now - last >= every * 3600 - 600:
                holders = self.count_holders()
                if holders is not None:
                    st["holders_at"] = self.now
                    st["holders_last"] = holders
        snap = {"t": self.now, "supply": supply, "dec": dec, "sol": self.sol,
                "top": sorted([[w, round(a, 6)] for w, a in top.items()], key=lambda x: -x[1]),
                "lp": sorted([[w, round(a, 6)] for w, a in lp.items()], key=lambda x: -x[1]),
                "bal": {w: round(a, 6) for w, a in bal.items()}}
        if holders is not None:
            snap["holders"] = holders
        if self.market:
            snap.update(self.market[0])
        self.snapshot = snap
        return snap

    def limit_tracked(self):
        st = self.state
        tracked = st["tracked"]
        cap = int(self.s["max_tracked_wallets"])
        if len(tracked) > cap:
            keep_roles = {"dev", "sniper", "bundler"}
            special = [w for w, r in tracked.items() if keep_roles & set(r)]
            others = [w for w in tracked if w not in special]
            last_seen = st.get("last_top_seen", {})
            others.sort(key=lambda w: -last_seen.get(w, 0))
            keep = set(special[:cap]) | set(others[:max(0, cap - len(special))])
            st["tracked"] = {w: r for w, r in tracked.items() if w in keep}
        return list(st["tracked"].keys())

    def count_holders(self):
        """Hitung holder lewat DAS getTokenAccounts (10 kredit/halaman 1000 akun)."""
        owners = set()
        cursor = None
        pages = int(self.s["holder_count_max_pages"])
        for i in range(pages):
            params = {"mint": self.mint, "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            try:
                res = self.rpc.call("getTokenAccounts", params)
            except (RpcError, BudgetExceeded):
                return None
            items = (res or {}).get("token_accounts") or []
            for it in items:
                if float(it.get("amount") or 0) > 0:
                    owners.add(it.get("owner"))
            cursor = (res or {}).get("cursor")
            if not cursor or len(items) < 1000:
                return len(owners)
        return -len(owners)  # negatif = minimal sekian (halaman habis)

    # ---------- 2. transaksi wallet tertarget ----------
    def targeted_sigs(self, prev_bal):
        """Signature baru dari akun token wallet penting yang saldonya berubah."""
        st = self.state
        cur = self.snapshot["bal"]
        prog = st.get("token_program", TOKEN_PROGRAM)
        changed = []
        for w, amt in cur.items():
            before = prev_bal.get(w)
            if before is None or abs(before - amt) > 1e-9:
                changed.append(w)
        # urutkan: dev/sniper/bundler lalu saldo terbesar
        roles = st["tracked"]
        changed.sort(key=lambda w: (0 if {"dev", "sniper", "bundler"} & set(roles.get(w, [])) else 1, -cur.get(w, 0)))
        sigs = []
        for w in changed[:40]:
            acct = st.get("top_accounts", {}).get(w) or ata_address(w, self.mint, prog)
            cursor = st["acct_cursor"].get(acct)
            limit = 100 if cursor else int(self.s["holder_history_txs"])
            try:
                res = self.rpc.signatures(acct, limit=limit, until=cursor)
            except BudgetExceeded:
                break
            except RpcError:
                continue
            if res:
                st["acct_cursor"][acct] = res[0]["signature"]
            sigs.extend(r["signature"] for r in res if not r.get("err"))
        return sigs

    # ---------- 3. transaksi token ----------
    def new_token_sigs(self):
        st = self.state
        addrs = [self.mint] + self.pool_owners[:2]
        cutoff = self.now - int(self.s["backfill_hours"]) * 3600
        out = {}
        pages_cap = int(self.s["max_sig_pages"])
        for addr in addrs:
            cursor = st.setdefault("sig_cursor", {}).get(addr)
            before = None
            newest = None
            for _ in range(pages_cap):
                res = self.rpc.signatures(addr, limit=1000, before=before, until=cursor)
                if not res:
                    break
                if newest is None:
                    newest = res[0]["signature"]
                stop = False
                for r in res:
                    if not cursor and (r.get("blockTime") or 0) < cutoff:
                        stop = True
                        break
                    if not r.get("err"):
                        out[r["signature"]] = r.get("blockTime") or 0
                if stop or len(res) < 1000:
                    break
                before = res[-1]["signature"]
            if newest:
                st["sig_cursor"][addr] = newest
        return out

    # ---------- 4. pengayaan wallet ----------
    def enrich(self, wallets_db, budget_wallets):
        """Umur wallet & sumber dana untuk wallet penting yang belum dicek."""
        st = self.state
        cand = []
        for w in self.snapshot["top"]:
            cand.append(w[0])
        for w, roles in st["tracked"].items():
            if {"dev", "sniper", "bundler"} & set(roles):
                cand.append(w)
        min_usd = float(self.s["fresh_min_usd"])
        for ev in sorted([e for e in self.events if e["k"] == "s" and e["side"] == 1], key=lambda e: -(e["usd"] or 0)):
            if (ev["usd"] or 0) >= min_usd:
                cand.append(ev["w"])
        done = 0
        for w in dict.fromkeys(cand):
            if done >= budget_wallets:
                break
            if w in wallets_db and wallets_db[w].get("checked"):
                continue
            try:
                info = wallet_profile(self.rpc, w, wallets_db)
            except BudgetExceeded:
                break
            wallets_db[w] = info
            done += 1
        return done

    # ---------- 5. dev / sniper / bundler ----------
    def detect_creation(self):
        st = self.state
        cr = st.setdefault("creation", {"status": "scan"})
        if cr["status"] != "scan":
            return
        pages = 0
        before = cr.get("before")
        last_page = None
        while pages < 3:  # maks 3 halaman per jalan
            if cr.get("pages", 0) >= int(self.s["creation_scan_pages"]):
                cr["status"] = "unreachable"
                self.notes.append("Transaksi pembuatan token terlalu jauh; set dev manual di config.yml")
                return
            res = self.rpc.signatures(self.mint, limit=1000, before=before)
            pages += 1
            cr["pages"] = cr.get("pages", 0) + 1
            if not res:
                break
            last_page = res
            before = res[-1]["signature"]
            cr["before"] = before
            if len(res) < 1000:
                break
        else:
            return  # lanjut di jalan berikutnya
        if not last_page:
            # halaman sebelumnya pas 1000 dan berikutnya kosong: signature terakhir = pembuatan token
            if not before:
                cr["status"] = "unreachable"
                return
            t = normalize(self.rpc.transaction(before))
            last_page = [{"signature": before, "blockTime": (t or {}).get("bt"), "slot": (t or {}).get("slot"), "err": None}]
        first = last_page[-1]
        t0, slot0 = first.get("blockTime") or 0, first.get("slot")
        cr.update({"sig": first["signature"], "t": t0, "slot": slot0, "status": "done"})
        tx = self.rpc.transaction(first["signature"])
        n = normalize(tx)
        if n and not st.get("dev", {}).get("manual"):
            dev = n["keys"].get("0", [None])[0]
            if dev:
                st["dev"] = {"wallet": dev}
                self.track(dev, "dev")
        early = [r for r in reversed(last_page) if not r.get("err") and (r.get("blockTime") or 0) <= t0 + int(self.s["sniper_seconds"])]
        dev = (st.get("dev") or {}).get("wallet")
        snipers, bundlers = {}, {}
        for r in early[:60]:
            t = tx if r["signature"] == first["signature"] else self.rpc.transaction(r["signature"])
            for ev in parse(t, self.mint, self.pool_owners, self.sol, self.quote_prices):
                if ev["k"] != "s" or ev["side"] != 1 or ev["w"] == dev:
                    continue
                bucket = bundlers if ev["slot"] == slot0 else snipers
                b = bucket.setdefault(ev["w"], {"amt": 0, "t": ev["t"]})
                b["amt"] += ev["amt"]
        cr["snipers"] = snipers
        cr["bundlers"] = bundlers
        for w in snipers:
            self.track(w, "sniper")
        for w in bundlers:
            self.track(w, "bundler")

    # ---------- run ----------
    def run(self, share, wallets_db, enrich_n):
        st = self.state
        prev = store.load_json(store.p("tokens", self.mint, "last_bal.json"), {})
        self.ensure_meta()
        self.take_snapshot()
        start_used = self.rpc.meter.run_used
        try:
            # dev/sniper sekali saja, dibatasi
            if st.get("creation", {}).get("status", "scan") == "scan" and self.rpc.meter.run_left > 200:
                self.detect_creation()
            tsigs = self.targeted_sigs(prev) if prev else []
            self.cov["targeted"] = self.fetch_and_parse(tsigs[: max(0, share // 3)], targeted=True)
            sigs = self.new_token_sigs()
            todo = [s for s in sorted(sigs, key=lambda s: -sigs[s]) if s not in self.fetched]
            self.cov["sigs"] = len(sigs)
            left = share - (self.rpc.meter.run_used - start_used)
            if len(todo) > left > 0:
                step = len(todo) / left
                todo = [todo[int(i * step)] for i in range(int(left))]
                self.cov["sampled"] = True
            elif left <= 0:
                self.cov["sampled"] = bool(todo)
                todo = []
            self.cov["fetched"] = self.fetch_and_parse(todo)
        except BudgetExceeded:
            self.cov["sampled"] = True
            self.notes.append("Jatah kredit jam ini habis, sebagian transaksi dilewati")
        try:
            self.enrich(wallets_db, enrich_n)
        except BudgetExceeded:
            pass
        self.snapshot["cov"] = self.cov
        if self.notes:
            self.snapshot["notes"] = self.notes
        self.save()

    def save(self):
        st = self.state
        now = self.now
        for w, _a in self.snapshot["top"]:
            st.setdefault("last_top_seen", {})[w] = now
        st["updated"] = now
        # duplikat lintas jam (mis. riwayat holder baru) dibuang saat build report
        fresh = self.events
        by_day = {}
        for ev in fresh:
            for k in ("usd", "sol", "amt", "post"):
                if isinstance(ev.get(k), float):
                    ev[k] = round(ev[k], 6)
            by_day.setdefault(store.events_path(self.mint, ev["t"] or now), []).append(ev)
        for path, rows in by_day.items():
            store.append_jsonl(path, sorted(rows, key=lambda e: e["t"] or 0))
        store.append_jsonl(store.snapshots_path(self.mint, now), [self.snapshot])
        store.save_json(store.p("tokens", self.mint, "last_bal.json"), self.snapshot["bal"])
        store.save_json(store.token_state_path(self.mint), st)
        store.prune(self.mint, int(self.s["keep_days"]))


def wallet_profile(rpc: Rpc, w, wallets_db):
    """Umur wallet (dari transaksi tertua dalam 100 terakhir) + funder pertama."""
    res = rpc.signatures(w, limit=100)
    info = {"checked": int(time.time())}
    if len(res) < 100 and res:
        oldest = res[-1]
        info["first"] = oldest.get("blockTime")
        info["ntx"] = len(res)
        tx = normalize(rpc.transaction(oldest["signature"]))
        if tx:
            funder = None
            best = 0
            idx = {v[0]: int(k) for k, v in tx["keys"].items()}
            if w in idx:
                for addr, i in idx.items():
                    if addr == w:
                        continue
                    d = (tx["pre"].get(str(i)) or 0) - (tx["post"].get(str(i)) or 0)
                    if d > best:
                        best, funder = d, addr
            if funder:
                info["funder"] = funder
                info["fund_sol"] = round(best / 1e9, 4)
                f = wallets_db.get("_svc", {}).get(funder)
                if f is None:
                    fs = rpc.signatures(funder, limit=1000)
                    f = 1 if len(fs) >= 1000 else 0
                    wallets_db.setdefault("_svc", {})[funder] = f
                if f:
                    info["funder_svc"] = 1
    else:
        info["ntx"] = len(res)  # >=100 = wallet lama/aktif
    return info


def main():
    t_start = time.time()
    tokens, s = load_config(os.environ.get("TM_CONFIG", "config.yml"))
    meter = CreditMeter(store.p("credits.json"), int(s["monthly_credit_limit"]), float(s["credit_reserve_pct"]),
                        int(s["max_credits_per_run"]), int(s["runs_per_hour"]))
    rpc = Rpc(meter, rps=float(s["rps"]))
    if not rpc.is_helius:
        log("PERINGATAN: HELIUS_API_KEY tidak ada, memakai RPC publik (lambat & terbatas)")
        meter.run_budget = min(meter.run_budget, 400)
    now = int(time.time()) // 60 * 60
    log(f"{len(tokens)} token, jatah kredit jalan ini {meter.run_budget} (sisa bulan ~{int(meter.remaining_month)})")
    if not tokens:
        log("config.yml belum berisi token")
    sol = dex.sol_price()
    markets = dex.pairs_for([t["mint"] for t in tokens]) if tokens else {}
    wallets_db = store.load_json(store.p("wallets.json"), {})

    n = max(1, len(tokens))
    enrich_n = max(0, int(s["enrich_wallets_per_run"]) // n + 1)
    results = []
    for i, t in enumerate(tokens):
        remaining_tokens = n - i
        share = int(max(0, meter.run_left - 6 * remaining_tokens) * 0.9 / remaining_tokens)
        mkt = dex.summarize(t["mint"], markets.get(t["mint"]) or [])
        job = TokenJob(t, s, rpc, now, sol, mkt)
        try:
            job.run(share, wallets_db, enrich_n)
            results.append((t["mint"], "ok", job.cov, job.diag))
            log(f"{(job.state.get('info') or {}).get('symbol') or t['mint'][:6]}: sig {job.cov['sigs']}, "
                f"diambil {job.cov['fetched']}+{job.cov['targeted']}, event {len(job.events)}")
        except Exception as e:  # satu token gagal tidak menghentikan yang lain
            traceback.print_exc()
            results.append((t["mint"], "error", str(e)[:200]))
    store.save_json(store.p("wallets.json"), wallets_db)
    meter.save({"tokens": len(tokens), "sec": int(time.time() - t_start), "sol": sol,
                "rpc": "helius" if rpc.is_helius else "public"})
    store.save_json(store.p("last_run.json"), {"t": now, "results": results, "rpc_errors": rpc.errors,
                                               "rpc_error_samples": rpc.error_samples})
    log(f"selesai: kredit terpakai {meter.run_used}/{meter.run_budget}, bulan ini {meter.state['used']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
