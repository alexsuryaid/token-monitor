"""Mengubah transaksi Solana menjadi event swap (buy/sell) dan transfer untuk satu mint.

Prinsip:
- Pemilik akun token yang bukan wallet biasa (PDA: pool, vault, program) dianggap sisi pool.
- Nilai swap diambil dari aliran quote (SOL/WSOL/USDC/USDT/quote pair) di sisi pool kalau jelas,
  kalau tidak dari aliran SOL wallet itu sendiri (sudah dikoreksi fee & sewa akun),
  dan terakhir dari harga pasar saat data diambil.
"""
from .solana import WSOL, STABLES, is_on_curve

# authority/vault owner AMM yang umum (selain alamat pair dari DexScreener)
KNOWN_POOL_AUTHORITIES = {
    "5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1",  # Raydium AMM v4
    "GpMZbSM2GgvTKHJirzeGfMFoaZ8UR2X7F4v8vHTvxFbL",  # Raydium CPMM
    "WLHv2UAZm6z4KyaaELi5pjdbJh6RESMva1Rnn8pJVVh",   # Raydium LaunchLab
}

LAMPORTS = 1_000_000_000


def normalize(tx):
    """Terima hasil getTransaction (jsonParsed / json) atau format ringkas fixture -> format ringkas."""
    if tx is None:
        return None
    if "sig" in tx and "keys" in tx:
        return tx
    meta = tx.get("meta") or {}
    msg = tx["transaction"]["message"]
    raw_keys = msg["accountKeys"]
    keys = {}
    if raw_keys and isinstance(raw_keys[0], dict):
        for i, k in enumerate(raw_keys):
            keys[str(i)] = [k["pubkey"], 1 if k.get("signer") else 0]
    else:
        n_sign = (msg.get("header") or {}).get("numRequiredSignatures", 1)
        allk = list(raw_keys)
        la = meta.get("loadedAddresses") or {}
        allk += la.get("writable", []) + la.get("readonly", [])
        for i, k in enumerate(allk):
            keys[str(i)] = [k, 1 if i < n_sign else 0]

    def tb(x):
        return [x["accountIndex"], x["mint"], x.get("owner"), x["uiTokenAmount"]["amount"],
                x["uiTokenAmount"]["decimals"]]

    return {
        "sig": tx["transaction"]["signatures"][0],
        "slot": tx.get("slot"),
        "bt": tx.get("blockTime"),
        "err": meta.get("err"),
        "fee": meta.get("fee", 0),
        "pre": {str(i): v for i, v in enumerate(meta.get("preBalances") or [])},
        "post": {str(i): v for i, v in enumerate(meta.get("postBalances") or [])},
        "ptb": [tb(x) for x in meta.get("preTokenBalances") or []],
        "qtb": [tb(x) for x in meta.get("postTokenBalances") or []],
        "keys": keys,
    }


def _lam_delta(tx, idx):
    k = str(idx)
    return (tx["post"].get(k) or 0) - (tx["pre"].get(k) or 0)


def parse(tx, mint, pool_owners=(), sol_price=0.0, quote_prices=None):
    """Kembalikan list event untuk `mint`. Event:
    swap:     {"k":"s","t","sig","slot","w","side"(1 beli/-1 jual),"amt","usd","sol","src","post","payer"}
    transfer: {"k":"x","t","sig","slot","from","to","amt"}
    """
    tx = normalize(tx)
    if not tx or tx.get("err"):
        return []
    quote_prices = dict(quote_prices or {})
    for s in STABLES:
        quote_prices.setdefault(s, 1.0)
    quote_prices[WSOL] = sol_price
    pool_owners = set(pool_owners)

    # saldo token per akun (index) : [mint, owner, pre, post, dec]
    acc = {}
    for row, slot in ((tx["ptb"], 2), (tx["qtb"], 3)):
        for i, m, owner, amount, dec in row:
            a = acc.setdefault(i, [m, owner, 0, 0, dec])
            a[slot] = int(amount)
            if owner:
                a[1] = owner
    dec = next((a[4] for a in acc.values() if a[0] == mint), None)
    if dec is None:
        return []

    delta = {}
    post_bal = {}
    for i, (m, owner, pre, post, _d) in acc.items():
        if m != mint or not owner:
            continue
        delta[owner] = delta.get(owner, 0) + (post - pre)
        post_bal[owner] = post_bal.get(owner, 0) + post
    if not any(delta.values()):
        return []

    known = pool_owners | KNOWN_POOL_AUTHORITIES
    known_delta = sum(d for o, d in delta.items() if o in known)

    def is_pool(o):
        if o in known:
            return True
        if is_on_curve(o):
            return False
        # PDA: kalau ada pool yang dikenal di tx ini, PDA yang arahnya berlawanan dengan pool
        # adalah wallet pintar/bot (trader), bukan pool
        if known_delta:
            return (delta.get(o, 0) > 0) == (known_delta > 0)
        return True

    key_idx = {v[0]: int(k) for k, v in tx["keys"].items()}
    payer = tx["keys"].get("0", [None])[0]

    traders = {o: d for o, d in delta.items() if d and not is_pool(o)}
    pool_delta = sum(d for o, d in delta.items() if is_pool(o))

    # aliran quote di sisi pool (USD & SOL)
    pool_usd = 0.0
    pool_sol = 0.0
    pool_set = {o for o in delta if is_pool(o)}
    for i, (m, owner, pre, post, d) in acc.items():
        if owner in pool_set and m != mint and m in quote_prices:
            amt = (post - pre) / 10 ** d
            pool_usd += amt * quote_prices[m]
            if m == WSOL:
                pool_sol += amt
    for o in pool_set:
        if o in key_idx:
            lam = _lam_delta(tx, key_idx[o]) / LAMPORTS
            pool_sol += lam
            pool_usd += lam * sol_price

    def own_flow(w):
        """USD & SOL yang masuk (+) / keluar (-) dari wallet w, dikoreksi fee & sewa akun token."""
        sol = 0.0
        usd = 0.0
        if w in key_idx:
            sol += _lam_delta(tx, key_idx[w]) / LAMPORTS
        if w == payer:
            sol += tx["fee"] / LAMPORTS
        for i, (m, owner, pre, post, d) in acc.items():
            if owner != w:
                continue
            sol += _lam_delta(tx, i) / LAMPORTS  # sewa akun / WSOL (lamports)
            if m in STABLES:
                usd += (post - pre) / 10 ** d
            elif m != mint and m != WSOL and m in quote_prices:
                usd += (post - pre) / 10 ** d * quote_prices[m]
        return usd + sol * sol_price, sol

    events = []
    scale = 10 ** dec
    base = {"t": tx["bt"], "sig": tx["sig"], "slot": tx["slot"]}
    tr_items = sorted(traders.items(), key=lambda kv: -abs(kv[1]))
    same_dir = tr_items and (all(d > 0 for _, d in tr_items) or all(d < 0 for _, d in tr_items))
    tr_sum = sum(d for _, d in tr_items)
    pool_matches = (pool_delta != 0 and same_dir and abs(pool_delta + tr_sum) <= max(1, abs(tr_sum) * 0.02)
                    and abs(pool_usd) > 0)

    if pool_matches:
        for w, d in tr_items:
            share = d / tr_sum
            events.append({**base, "k": "s", "w": w, "side": 1 if d > 0 else -1, "amt": abs(d) / scale,
                           "usd": abs(pool_usd) * share, "sol": abs(pool_sol) * share, "src": "pool",
                           "post": post_bal.get(w, 0) / scale, "payer": payer})
        return events

    # tanpa pool yang cocok: swap via own flow atau transfer antar wallet
    pending_pos = []
    pending_neg = []
    for w, d in tr_items:
        usd, sol = own_flow(w)
        side = 1 if d > 0 else -1
        # beli -> uang keluar (usd < 0); jual -> uang masuk (usd > 0)
        min_usd = 0.01
        if pool_delta != 0 and ((side == 1 and usd < -min_usd) or (side == -1 and usd > min_usd)):
            events.append({**base, "k": "s", "w": w, "side": side, "amt": abs(d) / scale, "usd": abs(usd),
                           "sol": abs(sol), "src": "own", "post": post_bal.get(w, 0) / scale, "payer": payer})
        elif pool_delta != 0 and abs(pool_delta) >= abs(d) * 0.5:
            events.append({**base, "k": "s", "w": w, "side": side, "amt": abs(d) / scale, "usd": None,
                           "sol": None, "src": "price", "post": post_bal.get(w, 0) / scale, "payer": payer})
        else:
            (pending_pos if d > 0 else pending_neg).append([w, abs(d)])
    # pasangkan transfer
    for neg in pending_neg:
        for pos in pending_pos:
            if neg[1] <= 0:
                break
            if pos[1] <= 0:
                continue
            amt = min(neg[1], pos[1])
            events.append({**base, "k": "x", "from": neg[0], "to": pos[0], "amt": amt / scale})
            neg[1] -= amt
            pos[1] -= amt
    return events
