import json
import os

from monitor.parser import parse, normalize

FIX = json.load(open(os.path.join(os.path.dirname(__file__), "fixtures", "real_txs.json")))


def test_real_transactions():
    for case in FIX["cases"]:
        mint = case["mint"]
        pools = FIX["tokens"][mint]["pairs"]
        ev = parse(case["tx"], mint, pools, sol_price=200.0)
        exp = case["expect"]
        swaps = [e for e in ev if e["k"] == "s"]
        if exp is None:
            assert swaps == []
            continue
        assert len(swaps) == 1, (case["tx"]["sig"], ev)
        s = swaps[0]
        assert s["w"] == exp["wallet"]
        assert s["side"] == exp["side"]
        assert abs(s["sol"] - exp["sol_approx"]) / exp["sol_approx"] < 0.03, s
        assert abs(s["usd"] - s["sol"] * 200) < 1e-6
        if "payer" in exp:
            assert s["payer"] == exp["payer"]


def test_pool_detected_without_pairs():
    # Pool PumpSwap/bonding curve adalah PDA, jadi tetap terdeteksi tanpa daftar pair
    for case in FIX["cases"][:4]:
        ev = parse(case["tx"], case["mint"], [], sol_price=100.0)
        assert [e["w"] for e in ev if e["k"] == "s"] == [case["expect"]["wallet"]]


def test_transfer_between_wallets():
    mint = "MintAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    a = "6dpD9KLwfPBBSRUhNLCi794Buz2GSYU5R19XEJYgrnzS"
    b = "4W4vtBZuMqP8WjWXiU5nm556kG7fnvgTGoCW6xVpTKL6"
    tx = {"sig": "x", "slot": 1, "bt": 100, "err": None, "fee": 5000,
          "pre": {"0": 10_000_000, "1": 2_039_280, "2": 0}, "post": {"0": 7_955_720, "1": 2_039_280, "2": 2_039_280},
          "ptb": [[1, mint, a, "5000000", 6]], "qtb": [[1, mint, a, "3000000", 6], [2, mint, b, "2000000", 6]],
          "keys": {"0": [a, 1], "1": ["acc1", 0], "2": ["acc2", 0]}}
    ev = parse(tx, mint, [], 100.0)
    assert ev == [{"t": 100, "sig": "x", "slot": 1, "k": "x", "from": a, "to": b, "amt": 2.0}]


def test_normalize_raw_rpc_shape():
    raw = {"slot": 5, "blockTime": 9, "transaction": {"signatures": ["s"], "message": {
        "accountKeys": [{"pubkey": "A", "signer": True}, {"pubkey": "B", "signer": False}]}},
        "meta": {"err": None, "fee": 5000, "preBalances": [1, 2], "postBalances": [3, 4],
                 "preTokenBalances": [], "postTokenBalances": [
                     {"accountIndex": 1, "mint": "M", "owner": "A", "uiTokenAmount": {"amount": "7", "decimals": 0}}]}}
    n = normalize(raw)
    assert n["keys"] == {"0": ["A", 1], "1": ["B", 0]}
    assert n["qtb"] == [[1, "M", "A", "7", 0]] and n["pre"] == {"0": 1, "1": 2}
