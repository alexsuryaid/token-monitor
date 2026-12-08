"""Membangun situs report statis: python -m monitor.build  -> folder site/

Hitungan yang butuh seluruh riwayat (PnL rata-rata, cluster, fresh wallet) dihitung di sini.
Hitungan per periode (1j/12j/24j/custom) dihitung di browser dari data per jam.
"""
import json
import os
import shutil
import time

from . import store
from .collect import load_config

SITE = os.environ.get("TM_SITE_DIR", "site")
WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


class Idx:
    def __init__(self):
        self.list = []
        self.map = {}

    def __call__(self, w):
        if w is None:
            return -1
        i = self.map.get(w)
        if i is None:
            i = self.map[w] = len(self.list)
            self.list.append(w)
        return i


def dedupe(events):
    seen = set()
    out = []
    for e in sorted(events, key=lambda e: (e.get("t") or 0, e["sig"])):
        key = (e["sig"], e["k"], e.get("w") or e.get("from"), e.get("to"))
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
    return out


def price_at(snaps, t):
    best = None
    for s in snaps:
        if s["t"] <= t + 1800:
            best = s
        else:
            break
    return (best or (snaps[0] if snaps else {})).get("price") or 0


def positions(events, snaps, bal_now, price_now):
    pos = {}
    for e in events:
        if e["k"] == "s":
            p = pos.setdefault(e["w"], {"b": 0, "bt": 0.0, "bu": 0.0, "s": 0, "st": 0.0, "su": 0.0, "r": 0.0,
                                        "q": 0.0, "c": 0.0, "rcv": 0, "first": e["t"]})
            usd = e.get("usd") or 0
            if e["side"] == 1:
                p["b"] += 1
                p["bt"] += e["amt"]
                p["bu"] += usd
                p["q"] += e["amt"]
                p["c"] += usd
            else:
                p["s"] += 1
                p["st"] += e["amt"]
                p["su"] += usd
                if p["q"] > 0:
                    sold = min(e["amt"], p["q"])
                    part = p["c"] * sold / p["q"]
                    # jual melebihi catatan beli: bagian tanpa catatan dianggap modal rata-rata
                    p["r"] += usd * sold / e["amt"] - part
                    p["c"] -= part
                    p["q"] -= sold
        elif e["k"] == "x":
            px = price_at(snaps, e["t"] or 0)
            src = pos.get(e["from"])
            if src and src["q"] > 0:
                moved = min(e["amt"], src["q"])
                src["c"] -= src["c"] * moved / src["q"]
                src["q"] -= moved
            d = pos.setdefault(e["to"], {"b": 0, "bt": 0.0, "bu": 0.0, "s": 0, "st": 0.0, "su": 0.0, "r": 0.0,
                                         "q": 0.0, "c": 0.0, "rcv": 0, "first": e["t"]})
            d["rcv"] += 1
            d["q"] += e["amt"]
            d["c"] += e["amt"] * px
    out = {}
    for w, p in pos.items():
        avg = p["c"] / p["q"] if p["q"] > 1e-9 else (p["bu"] / p["bt"] if p["bt"] else 0)
        bal = bal_now.get(w)
        r = {"b": p["b"], "bt": round(p["bt"], 4), "bu": round(p["bu"], 2), "s": p["s"], "st": round(p["st"], 4),
             "su": round(p["su"], 2), "r": round(p["r"], 2), "avg": avg, "rcv": p["rcv"]}
        if bal is not None:
            r["u"] = round(bal * (price_now - avg), 2) if avg else None
            r["inc"] = 1 if bal > p["q"] * 1.02 + 1e-6 else 0
        out[w] = r
    return out


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def clusters(nodes, events, wallets):
    nodes = set(nodes)
    uf = UF()
    reasons = {}

    def link(a, b, why):
        uf.union(a, b)
        reasons.setdefault(frozenset((a, b)), set()).add(why)

    by_funder = {}
    for w in nodes:
        info = wallets.get(w) or {}
        f = info.get("funder")
        if f and not info.get("funder_svc"):
            by_funder.setdefault(f, []).append(w)
            if f in nodes:
                link(f, w, "didanai holder lain")
    for f, ws in by_funder.items():
        for w in ws[1:]:
            link(ws[0], w, "sumber dana SOL sama")
    senders = {}
    payer_count = {}
    for e in events:
        if e["k"] == "s" and e.get("payer") and e["payer"] != e["w"]:
            payer_count.setdefault(e["payer"], set()).add(e["w"])
    for e in events:
        if e["k"] == "x":
            if e["from"] in nodes and e["to"] in nodes:
                link(e["from"], e["to"], "saling transfer token")
            if e["to"] in nodes:
                senders.setdefault(e["from"], set()).add(e["to"])
        elif e["k"] == "s" and e.get("payer") and e["payer"] != e["w"] and e["w"] in nodes:
            if len(payer_count.get(e["payer"], ())) <= 20:  # relayer umum diabaikan
                link(e["payer"], e["w"], "dibelikan/dibayari wallet lain")
    for s, ws in senders.items():
        ws = [w for w in ws if w in nodes]
        for w in ws[1:]:
            link(ws[0], w, "terima token dari pengirim sama")
    groups = {}
    for w in nodes:
        groups.setdefault(uf.find(w), []).append(w)
    out = []
    for root, ws in groups.items():
        if len(ws) < 2:
            continue
        why = set()
        allm = {x for x in uf.p if uf.find(x) == root}
        for pair, r in reasons.items():
            if pair <= allm:
                why |= r
        out.append({"m": ws, "why": sorted(why), "via": sorted(allm - set(ws))[:5]})
    out.sort(key=lambda c: -len(c["m"]))
    return out


def build_token(mint, settings, wallets_db, now):
    st = store.load_json(store.token_state_path(mint), None)
    if not st:
        return None
    report_since = now - int(settings["report_days"]) * 86400
    snaps = store.read_range(mint, "snapshots", report_since)
    all_events = dedupe(store.read_range(mint, "events", 0))
    if not snaps:
        return None
    last = snaps[-1]
    price_now = last.get("price") or 0
    bal_now = dict(last.get("bal") or {})
    for w, a in last.get("top") or []:
        bal_now[w] = a
    pos = positions(all_events, snaps, bal_now, price_now)

    W = Idx()
    roles = {}
    for w, r in (st.get("tracked") or {}).items():
        roles[w] = [x for x in r if x != "top"]

    # fresh wallet
    fresh_age = float(settings["fresh_max_age_hours"]) * 3600
    first_buy = {}
    for e in all_events:
        if e["k"] == "s" and e["side"] == 1 and e["w"] not in first_buy:
            first_buy[e["w"]] = e["t"]
    wallets = {}
    for w, info in wallets_db.items():
        if w.startswith("_"):
            continue
        wallets[w] = dict(info)
        if info.get("first") and w in first_buy and first_buy[w] - info["first"] < fresh_age:
            wallets[w]["fresh"] = 1

    # cluster: top 20 saat ini + dev/sniper/bundler + fresh buyer di jendela report
    nodes = [w for w, _ in last.get("top") or []]
    nodes += [w for w, r in roles.items() if r]
    nodes += [e["w"] for e in all_events if e["k"] == "s" and e["t"] >= report_since and wallets.get(e["w"], {}).get("fresh")]
    cl = clusters(set(nodes), all_events, wallets)

    ev_rows, tx_rows, ev_sigs, tx_sigs = [], [], [], []
    for e in all_events:
        if (e.get("t") or 0) < report_since:
            continue
        if e["k"] == "s":
            ev_rows.append([e["t"], W(e["w"]), e["side"], round(e["amt"], 4), round(e.get("usd") or 0, 2),
                            round(e.get("post") or 0, 4), W(e["payer"]) if e.get("payer") and e["payer"] != e["w"] else -1,
                            1 if e.get("src") == "price" else 0])
            ev_sigs.append(e["sig"])
        else:
            tx_rows.append([e["t"], W(e["from"]), W(e["to"]), round(e["amt"], 4)])
            tx_sigs.append(e["sig"])

    # snapshot 24 jam terakhir disimpan lengkap (tiap ~10 menit), lebih lama dari itu cukup 1 per jam
    recent_cut = now - 86400
    thinned, seen_h = [], set()
    for s in reversed(snaps):
        if s["t"] >= recent_cut:
            thinned.append(s)
            continue
        h = s["t"] // 3600
        if h in seen_h:
            continue
        seen_h.add(h)
        thinned.append(s)
    snaps = list(reversed(thinned))
    snap_rows = []
    for s in snaps:
        snap_rows.append({
            "t": s["t"], "p": s.get("price"), "mc": s.get("mc"), "liq": s.get("liq"), "v": s.get("vol1h"),
            "nb": s.get("buys1h"), "ns": s.get("sells1h"),
            "v6": s.get("vol6h"), "v24": s.get("vol24h"), "nb6": s.get("buys6h"), "ns6": s.get("sells6h"),
            "nb24": s.get("buys24h"), "ns24": s.get("sells24h"), "sup": s.get("supply"), "h": s.get("holders"),
            "top": [[W(w), a] for w, a in s.get("top") or []],
            "lp": sum(a for _, a in s.get("lp") or []),
            "bal": {str(W(w)): a for w, a in (s.get("bal") or {}).items() if a > 0},
            "cov": s.get("cov"), "sol": s.get("sol"), "notes": s.get("notes"),
        })

    keep = set(W.list)
    out_pos = {str(W(w)): p for w, p in pos.items() if w in keep}
    out_wal = {}
    for w in list(W.list):
        info = wallets.get(w)
        if info:
            r = {k: v for k, v in info.items() if k in ("first", "ntx", "fund_sol", "funder_svc", "fresh")}
            if info.get("funder"):
                r["f"] = W(info["funder"])
            out_wal[str(W(w))] = r
    cr = st.get("creation") or {}
    data = {
        "mint": mint,
        "info": st.get("info") or {},
        "decimals": st.get("decimals"),
        "mint_authority": st.get("mint_authority"),
        "freeze_authority": st.get("freeze_authority"),
        "creation": {"t": cr.get("t"), "sig": cr.get("sig"), "status": cr.get("status")},
        "roles": {str(W(w)): r for w, r in roles.items() if r},
        "snaps": snap_rows,
        "ev": ev_rows,
        "tx": tx_rows,
        "pos": out_pos,
        "wal": out_wal,
        "cl": [{"m": [W(w) for w in c["m"]], "why": c["why"], "via": [W(w) for w in c["via"]]} for c in cl],
        "W": W.list,
        "built": now,
    }
    return data, {"ev": ev_sigs, "tx": tx_sigs}


def main():
    tokens, s = load_config(os.environ.get("TM_CONFIG", "config.yml"))
    now = int(time.time())
    wallets_db = store.load_json(store.p("wallets.json"), {})
    os.makedirs(os.path.join(SITE, "data"), exist_ok=True)
    index = {"tokens": [], "built": now,
             "settings": {k: s[k] for k in ("retail_max_usd", "whale_min_usd", "fresh_min_usd", "report_days",
                                           "monthly_credit_limit", "credit_reserve_pct")},
             "credits": store.load_json(store.p("credits.json"), {}),
             "last_run": store.load_json(store.p("last_run.json"), {})}
    index["credits"]["runs"] = (index["credits"].get("runs") or [])[-48:]
    for t in tokens:
        res = build_token(t["mint"], s, wallets_db, now)
        if not res:
            index["tokens"].append({"mint": t["mint"], "pending": True, "label": t.get("label")})
            continue
        d, sigs = res
        path = os.path.join(SITE, "data", t["mint"] + ".json")
        with open(path, "w") as f:
            json.dump(d, f, separators=(",", ":"))
        with open(os.path.join(SITE, "data", t["mint"] + ".sig.json"), "w") as f:
            json.dump(sigs, f, separators=(",", ":"))
        last = d["snaps"][-1]
        index["tokens"].append({"mint": t["mint"], "symbol": d["info"].get("label") or d["info"].get("symbol"),
                                "name": d["info"].get("name"), "image": d["info"].get("image"),
                                "price": last.get("p"), "mc": last.get("mc"), "size": os.path.getsize(path)})
    with open(os.path.join(SITE, "data", "index.json"), "w") as f:
        json.dump(index, f, separators=(",", ":"))
    for name in os.listdir(WEB):
        shutil.copy(os.path.join(WEB, name), os.path.join(SITE, name))
    # cegah browser memakai CSS/JS lama setelah tampilan diperbarui
    idx = os.path.join(SITE, "index.html")
    with open(idx) as f:
        html = f.read()
    for asset in ("style.css", "app.js"):
        html = html.replace(f'"{asset}"', f'"{asset}?v={now}"')
    with open(idx, "w") as f:
        f.write(html)
    print(f"site/ dibangun: {len(index['tokens'])} token")


if __name__ == "__main__":
    main()
