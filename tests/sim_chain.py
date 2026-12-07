"""Rantai Solana tiruan untuk menguji collector ujung ke ujung tanpa API key.

Mensimulasikan: AMM constant-product, dev + sniper + bundler saat launch, whale yang mencicil jual,
cluster wallet dengan funder yang sama, fresh wallet, retail acak, transfer antar wallet.
"""
import hashlib
import random

from monitor.solana import b58encode, is_on_curve, ata_address, find_program_address, WSOL, TOKEN_PROGRAM

LAMP = 1_000_000_000


def rand_wallet(rng):
    while True:
        a = b58encode(bytes(rng.getrandbits(8) for _ in range(32)))
        if is_on_curve(a):
            return a


def pda(seed):
    return find_program_address([hashlib.sha256(seed.encode()).digest()], TOKEN_PROGRAM)


class SimToken:
    def __init__(self, chain, symbol, t0, sol_liq=80.0, supply=1_000_000_000, seed=1):
        self.chain = chain
        self.rng = random.Random(seed)
        self.symbol = symbol
        self.mint = rand_wallet(self.rng)[:-4] + "pump" if False else rand_wallet(self.rng)
        self.pool = pda("pool" + symbol)
        self.vault_tok = pda("vt" + symbol)
        self.vault_sol = pda("vs" + symbol)
        self.dec = 6
        self.supply = supply
        self.res_tok = supply * 0.8
        self.res_sol = sol_liq
        self.bal = {}  # wallet -> token
        self.sigs = []  # (sig, slot, t)
        self.acct_sigs = {}  # token account -> list sig
        self.t0 = t0
        self.hour_stats = []
        self.dev = rand_wallet(self.rng)
        self.whales = [rand_wallet(self.rng) for _ in range(4)]
        self.cluster_funder = rand_wallet(self.rng)
        self.cluster = [rand_wallet(self.rng) for _ in range(6)]
        self.retail = [rand_wallet(self.rng) for _ in range(250)]
        self.snipers = [rand_wallet(self.rng) for _ in range(3)]
        self.bundlers = [rand_wallet(self.rng) for _ in range(3)]
        self.mid = [rand_wallet(self.rng) for _ in range(30)]
        for w in self.cluster:
            chain.fund(self.cluster_funder, w, t0 + 600)
        for w in [self.dev] + self.whales + self.retail + self.snipers + self.bundlers + self.mid:
            chain.fund(chain.exchange, w, t0 - self.rng.randint(5, 400) * 86400)
        self.bal[self.pool] = self.res_tok
        self.bal_dev_init = supply * 0.2
        chain.tokens[self.mint] = self
        # launch: dev beli di tx pembuatan, bundler di slot yang sama, sniper beberapa detik kemudian
        slot0 = chain.slot_at(t0)
        self.creation_sig = self.swap(self.dev, 1, 3.0, t0, slot=slot0, create=True)
        for w in self.bundlers:
            self.swap(w, 1, 1.5, t0, slot=slot0)
        for i, w in enumerate(self.snipers):
            self.swap(w, 1, 2.0, t0 + 3 + i * 5)

    @property
    def price_sol(self):
        return self.res_sol / self.res_tok

    def ata(self, w):
        if w == self.pool:
            return self.vault_tok
        a = self.chain.ata_cache.get((w, self.mint))
        if a is None:
            a = self.chain.ata_cache[(w, self.mint)] = ata_address(w, self.mint, TOKEN_PROGRAM)
            self.chain.ata_owner[a] = (self, w)
        return a

    def swap(self, w, side, sol_amt=None, t=0, slot=None, tok_amt=None, create=False, payer=None):
        k = self.res_sol * self.res_tok
        if side == 1:
            new_sol = self.res_sol + sol_amt
            tok = self.res_tok - k / new_sol
        else:
            tok = min(tok_amt, self.bal.get(w, 0))
            if tok <= 0:
                return None
            new_sol = k / (self.res_tok + tok)
            sol_amt = self.res_sol - new_sol
        pre_w = self.bal.get(w, 0)
        pre_p = self.res_tok
        self.res_sol = new_sol
        self.res_tok = pre_p - tok if side == 1 else pre_p + tok
        self.bal[w] = pre_w + (tok if side == 1 else -tok)
        self.bal[self.pool] = self.res_tok
        sig = self.chain.new_sig()
        slot = slot or self.chain.slot_at(t)
        payer = payer or w
        keys = {"0": [payer, 1]}
        pre, post = {}, {}
        lam_w_pre = self.chain.lamports.get(w, 5 * LAMP)
        lam_w_post = lam_w_pre - int(sol_amt * LAMP) * side - (5000 if payer == w else 0)
        idx = 0
        if payer != w:
            pre["0"] = self.chain.lamports.get(payer, 5 * LAMP)
            post["0"] = pre["0"] - 5000
            idx = 1
            keys["1"] = [w, 1]
        pre[str(idx)] = lam_w_pre
        post[str(idx)] = lam_w_post
        self.chain.lamports[w] = lam_w_post
        keys[str(idx + 1)] = [self.pool, 0]
        keys[str(idx + 2)] = [self.ata(w), 0]
        keys[str(idx + 3)] = [self.vault_sol, 0]
        keys[str(idx + 4)] = [self.vault_tok, 0]
        a_ata, a_vs, a_vt = idx + 2, idx + 3, idx + 4
        for i in (idx + 1, a_ata, a_vs, a_vt):
            pre.setdefault(str(i), 2_039_280)
            post.setdefault(str(i), 2_039_280)
        sc = 10 ** self.dec
        ptb = [[a_vt, self.mint, self.pool, str(int(pre_p * sc)), self.dec],
               [a_vs, WSOL, self.pool, str(int((self.res_sol - (sol_amt if side == 1 else -sol_amt)) * LAMP)), 9]]
        qtb = [[a_vt, self.mint, self.pool, str(int(self.res_tok * sc)), self.dec],
               [a_vs, WSOL, self.pool, str(int(self.res_sol * LAMP)), 9]]
        if pre_w > 0:
            ptb.append([a_ata, self.mint, w, str(int(pre_w * sc)), self.dec])
        qtb.append([a_ata, self.mint, w, str(int(self.bal[w] * sc)), self.dec])
        tx = {"sig": sig, "slot": slot, "bt": t, "err": None, "fee": 5000, "pre": pre, "post": post,
              "ptb": ptb, "qtb": qtb, "keys": keys}
        self.chain.txs[sig] = tx
        self.sigs.append((sig, slot, t))
        self.acct_sigs.setdefault(self.ata(w), []).append((sig, slot, t))
        self.chain.wallet_sigs.setdefault(w, []).append((sig, slot, t))
        self.stats(t, side, sol_amt)
        return sig

    def transfer(self, a, b, amt, t):
        amt = min(amt, self.bal.get(a, 0))
        if amt <= 0:
            return
        sig = self.chain.new_sig()
        sc = 10 ** self.dec
        pa, pb = self.bal.get(a, 0), self.bal.get(b, 0)
        self.bal[a] = pa - amt
        self.bal[b] = pb + amt
        tx = {"sig": sig, "slot": self.chain.slot_at(t), "bt": t, "err": None, "fee": 5000,
              "pre": {"0": 5 * LAMP, "1": 2_039_280, "2": 2_039_280 if pb else 0},
              "post": {"0": 5 * LAMP - 5000 - (0 if pb else 2_039_280), "1": 2_039_280, "2": 2_039_280},
              "ptb": [[1, self.mint, a, str(int(pa * sc)), self.dec]] + ([[2, self.mint, b, str(int(pb * sc)), self.dec]] if pb else []),
              "qtb": [[1, self.mint, a, str(int(self.bal[a] * sc)), self.dec], [2, self.mint, b, str(int(self.bal[b] * sc)), self.dec]],
              "keys": {"0": [a, 1], "1": [self.ata(a), 0], "2": [self.ata(b), 0]}}
        self.chain.txs[sig] = tx
        self.sigs.append((sig, tx["slot"], t))
        self.acct_sigs.setdefault(self.ata(a), []).append((sig, tx["slot"], t))
        self.acct_sigs.setdefault(self.ata(b), []).append((sig, tx["slot"], t))

    def stats(self, t, side, sol_amt):
        h = t // 3600
        if not self.hour_stats or self.hour_stats[-1][0] != h:
            self.hour_stats.append([h, 0, 0, 0.0])
        st = self.hour_stats[-1]
        st[1 if side == 1 else 2] += 1
        st[3] += sol_amt * self.chain.sol_usd

    # skenario per jam
    def simulate_hour(self, h0):
        r = self.rng
        hour_idx = (h0 - self.t0) // 3600
        n = r.randint(30, 160)
        for _ in range(n):
            t = h0 + r.randint(0, 3599)
            x = r.random()
            if x < 0.55:
                w = r.choice(self.retail)
                if r.random() < 0.6 or self.bal.get(w, 0) <= 0:
                    self.swap(w, 1, r.uniform(0.02, 2.0), t)
                else:
                    self.swap(w, -1, t=t, tok_amt=self.bal[w] * r.choice([0.3, 0.5, 1.0]))
            elif x < 0.8:
                w = r.choice(self.mid)
                if r.random() < 0.55 or self.bal.get(w, 0) <= 0:
                    self.swap(w, 1, r.uniform(3, 25), t)
                else:
                    self.swap(w, -1, t=t, tok_amt=self.bal[w] * 0.5)
            elif x < 0.9:
                # cluster akumulasi pelan, dibayari funder
                w = r.choice(self.cluster)
                self.swap(w, 1, r.uniform(1, 6), t, payer=self.cluster_funder if r.random() < 0.3 else None)
            else:
                # fresh wallet: dibuat & langsung beli
                w = rand_wallet(r)
                self.chain.fund(self.chain.fresh_funder if r.random() < 0.5 else self.chain.exchange, w, t - 120)
                self.swap(w, 1, r.uniform(0.6, 8), t)
        # whale: 2 akumulasi, 1 mencicil jual mulai jam ke-24, dev jual di jam ke-40
        if hour_idx < 30:
            self.swap(self.whales[0], 1, r.uniform(20, 60), h0 + 1200)
            self.swap(self.whales[1], 1, r.uniform(10, 40), h0 + 2400)
        if hour_idx >= 24 and self.bal.get(self.whales[0], 0) > 0:
            self.swap(self.whales[0], -1, t=h0 + 1800, tok_amt=self.bal[self.whales[0]] * 0.15)
        if hour_idx == 40:
            self.swap(self.dev, -1, t=h0 + 900, tok_amt=self.bal[self.dev] * 0.7)
        if hour_idx % 9 == 5:
            self.transfer(self.whales[2] if self.bal.get(self.whales[2]) else self.mid[0], self.cluster[0], 1e6, h0 + 3000)
        if hour_idx == 2:
            self.swap(self.whales[2], 1, 40, h0 + 100)
            self.swap(self.whales[3], 1, 30, h0 + 200)


class SimChain:
    def __init__(self, seed=7, sol_usd=200.0):
        self.rng = random.Random(seed)
        self.n = 0
        self.txs = {}
        self.tokens = {}
        self.lamports = {}
        self.wallet_sigs = {}
        self.ata_cache = {}
        self.ata_owner = {}
        self.sol_usd = sol_usd
        self.exchange = rand_wallet(self.rng)
        self.fresh_funder = rand_wallet(self.rng)
        for _ in range(1200):  # exchange = alamat ramai
            self.wallet_sigs.setdefault(self.exchange, []).append((self.new_sig(), 1, 1))

    def new_sig(self):
        self.n += 1
        return b58encode(hashlib.sha512(str(self.n).encode()).digest())

    def slot_at(self, t):
        return int(t * 2.5)

    def fund(self, src, w, t):
        sig = self.new_sig()
        amt = int(self.rng.uniform(1, 30) * LAMP)
        self.txs[sig] = {"sig": sig, "slot": self.slot_at(t), "bt": t, "err": None, "fee": 5000,
                         "pre": {"0": 10_000 * LAMP, "1": 0}, "post": {"0": 10_000 * LAMP - amt - 5000, "1": amt},
                         "ptb": [], "qtb": [], "keys": {"0": [src, 1], "1": [w, 0]}}
        self.wallet_sigs.setdefault(w, []).append((sig, self.slot_at(t), t))
        self.wallet_sigs.setdefault(src, []).append((sig, self.slot_at(t), t))
        self.lamports[w] = amt


class FakeRpc:
    """Meniru Rpc.call untuk method yang dipakai collector."""

    def __init__(self, chain: SimChain, now_fn):
        self.chain = chain
        self.now = now_fn

    def visible(self, lst):
        now = self.now()
        return sorted([x for x in lst if x[2] <= now], key=lambda x: (-x[1], x[0]))

    def handle(self, method, params):
        ch = self.chain
        if method == "getSignaturesForAddress":
            addr, opts = params[0], params[1] if len(params) > 1 else {}
            src = None
            for tk in ch.tokens.values():
                if addr == tk.mint or addr == tk.pool:
                    src = tk.sigs
                elif addr in tk.acct_sigs:
                    src = tk.acct_sigs[addr]
            if src is None:
                src = ch.wallet_sigs.get(addr, [])
            lst = self.visible(src)
            out = []
            started = opts.get("before") is None
            for sig, slot, t in lst:
                if not started:
                    if sig == opts["before"]:
                        started = True
                    continue
                if sig == opts.get("until"):
                    break
                out.append({"signature": sig, "slot": slot, "blockTime": t, "err": None})
                if len(out) >= opts.get("limit", 1000):
                    break
            return out
        if method == "getTransaction":
            return ch.txs.get(params[0])
        tk = None
        for t in ch.tokens.values():
            if (isinstance(params, dict) and params.get("mint") == t.mint) or (isinstance(params, list) and params and params[0] == t.mint):
                tk = t
        if method == "getAccountInfo":
            return {"value": {"owner": TOKEN_PROGRAM, "data": {"parsed": {"info": {"decimals": tk.dec, "mintAuthority": None, "freezeAuthority": None}}}}}
        if method == "getTokenSupply":
            return {"value": {"uiAmountString": str(tk.supply)}}
        if method == "getTokenLargestAccounts":
            items = sorted([(a, w) for w, a in tk.bal.items() if a > 0], reverse=True)[:20]
            return {"value": [{"address": tk.ata(w), "uiAmountString": str(a)} for a, w in items]}
        if method == "getMultipleAccounts":
            out = []
            vt = {t.vault_tok: t for t in ch.tokens.values()}
            for addr in params[0]:
                found = None
                if addr in vt:
                    t, w = vt[addr], vt[addr].pool
                else:
                    t, w = ch.ata_owner.get(addr, (None, None))
                if t is not None and t.bal.get(w, 0) > 0:
                    found = {"data": {"parsed": {"info": {"owner": w, "tokenAmount": {"uiAmountString": str(t.bal[w])}}}}}
                out.append(found)
            return {"value": out}
        if method == "getTokenAccounts":
            holders = [w for w, a in tk.bal.items() if a > 0]
            return {"token_accounts": [{"owner": w, "amount": tk.bal[w]} for w in holders], "cursor": None}
        raise ValueError(method)
