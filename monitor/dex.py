"""DexScreener (gratis, tanpa API key): harga, MC, likuiditas, volume & jumlah transaksi per jam."""
import time

import requests

from .solana import WSOL, USDC, USDT

API = "https://api.dexscreener.com"


def _get(url, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, timeout=20)
            if r.status_code == 200:
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(2 * (i + 1))
    return None


def pairs_for(mints):
    """{mint: [pair,...]} diurutkan likuiditas terbesar."""
    out = {m: [] for m in mints}
    for i in range(0, len(mints), 30):
        chunk = mints[i:i + 30]
        data = _get(f"{API}/tokens/v1/solana/{','.join(chunk)}") or []
        for p in data:
            m = (p.get("baseToken") or {}).get("address")
            if m in out:
                out[m].append(p)
    for m in out:
        out[m].sort(key=lambda p: -((p.get("liquidity") or {}).get("usd") or 0))
    return out


def sol_price():
    data = _get(f"{API}/tokens/v1/solana/{WSOL}") or []
    best = None
    for p in data:
        if (p.get("baseToken") or {}).get("address") != WSOL:
            continue
        if (p.get("quoteToken") or {}).get("address") not in (USDC, USDT):
            continue
        liq = (p.get("liquidity") or {}).get("usd") or 0
        if best is None or liq > best[0]:
            best = (liq, float(p.get("priceUsd") or 0))
    return best[1] if best else 0.0


def summarize(mint, pairs):
    """Ringkasan pasar dari semua pair token (volume & txns dijumlah, harga dari pair terlikuid)."""
    if not pairs:
        return None
    main = pairs[0]
    s = {
        "price": float(main.get("priceUsd") or 0),
        "mc": main.get("marketCap") or main.get("fdv") or 0,
        "fdv": main.get("fdv") or 0,
        "liq": sum((p.get("liquidity") or {}).get("usd") or 0 for p in pairs),
        "vol1h": sum((p.get("volume") or {}).get("h1") or 0 for p in pairs),
        "buys1h": sum(((p.get("txns") or {}).get("h1") or {}).get("buys") or 0 for p in pairs),
        "sells1h": sum(((p.get("txns") or {}).get("h1") or {}).get("sells") or 0 for p in pairs),
        "pc1h": (main.get("priceChange") or {}).get("h1"),
        # dipakai untuk mengisi celah kalau ada jadwal yang terlewat
        "vol6h": sum((p.get("volume") or {}).get("h6") or 0 for p in pairs),
        "vol24h": sum((p.get("volume") or {}).get("h24") or 0 for p in pairs),
        "buys6h": sum(((p.get("txns") or {}).get("h6") or {}).get("buys") or 0 for p in pairs),
        "sells6h": sum(((p.get("txns") or {}).get("h6") or {}).get("sells") or 0 for p in pairs),
        "buys24h": sum(((p.get("txns") or {}).get("h24") or {}).get("buys") or 0 for p in pairs),
        "sells24h": sum(((p.get("txns") or {}).get("h24") or {}).get("sells") or 0 for p in pairs),
    }
    quote_prices = {}
    for p in pairs:
        q = p.get("quoteToken") or {}
        try:
            pn = float(p.get("priceNative") or 0)
            pu = float(p.get("priceUsd") or 0)
            if pn > 0 and pu > 0 and q.get("address") not in (WSOL, USDC, USDT):
                quote_prices[q["address"]] = pu / pn
        except (TypeError, ValueError):
            pass
    info = {
        "symbol": (main.get("baseToken") or {}).get("symbol"),
        "name": (main.get("baseToken") or {}).get("name"),
        "image": (main.get("info") or {}).get("imageUrl"),
        "pair_created": (main.get("pairCreatedAt") or 0) // 1000,
        "pairs": [{"addr": p.get("pairAddress"), "dex": p.get("dexId"),
                   "quote": (p.get("quoteToken") or {}).get("symbol"),
                   "liq": (p.get("liquidity") or {}).get("usd") or 0} for p in pairs[:15]],
    }
    return s, quote_prices, info
