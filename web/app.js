/* Token Monitor: semua angka periode dihitung di browser dari snapshot berkala. */
"use strict";

const COLORS = ["#4dabff", "#ff8a3d", "#1de9b6", "#ffd54f", "#ff5fa2", "#69f0ae", "#b388ff", "#ff6e6e"];
const GRAY = "#5b6270";
const BUY = "#00e676", SELL = "#ff5252";
const TZ = "Asia/Jakarta";

const S = {
  index: null,
  tokens: {},        // mint -> data
  sigs: {},          // mint -> {ev, tx}
  tab: "overview",
  hours: 24,
  range: null,       // {from, to} detik
  charts: [],
  holderMode: "line",
};

// ---------- format ----------
const nf = (n, d = 2) => (n == null || isNaN(n)) ? "–" : Number(n).toLocaleString("id-ID", { maximumFractionDigits: d, minimumFractionDigits: 0 });
function usd(n, signed = false) {
  if (n == null || isNaN(n)) return "–";
  const a = Math.abs(n), s = n < 0 ? "-" : (signed && n > 0 ? "+" : "");
  if (a >= 1e9) return s + "$" + nf(a / 1e9, 2) + "B";
  if (a >= 1e6) return s + "$" + nf(a / 1e6, 2) + "M";
  if (a >= 1e3) return s + "$" + nf(a / 1e3, 1) + "K";
  return s + "$" + nf(a, a < 1 ? 4 : 0);
}
function sub(n) { return String(n).split("").map(c => "₀₁₂₃₄₅₆₇₈₉"[c]).join(""); }
function priceFmt(p) {
  if (!p) return "–";
  if (p >= 0.01) return "$" + nf(p, p >= 1 ? 4 : 5);
  const s = p.toExponential(3); // 6.840e-6
  const [mant, exp] = s.split("e");
  const zeros = -parseInt(exp, 10) - 1;
  const digits = mant.replace(".", "").replace(/0+$/, "").slice(0, 4);
  return zeros >= 3 ? "$0.0" + sub(zeros) + digits : "$" + p.toFixed(zeros + 4);
}
const tok = n => n == null ? "–" : (Math.abs(n) >= 1e9 ? nf(n / 1e9, 2) + "B" : Math.abs(n) >= 1e6 ? nf(n / 1e6, 2) + "M" : Math.abs(n) >= 1e3 ? nf(n / 1e3, 1) + "K" : nf(n, 2));
const pct = (n, d = 2) => n == null || !isFinite(n) ? "–" : nf(n, d) + "%";
const spct = (n, d = 1) => n == null || !isFinite(n) ? "–" : (n > 0 ? "+" : "") + nf(n, d) + "%";
const pp = (n, d = 2) => n == null || !isFinite(n) ? "–" : (n > 0 ? "+" : "") + nf(n, d) + " pp";
const cls = n => n > 0 ? "up" : n < 0 ? "down" : "";
const short = a => a ? a.slice(0, 4) + "…" + a.slice(-4) : "?";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function tfmt(t, withDate = true) {
  const d = new Date(t * 1000);
  const o = withDate ? { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: TZ } : { hour: "2-digit", minute: "2-digit", timeZone: TZ };
  return d.toLocaleString("id-ID", o).replace(".", ":");
}
function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 3600) return Math.max(1, Math.round(s / 60)) + " menit lalu";
  if (s < 86400) return Math.round(s / 3600) + " jam lalu";
  return Math.round(s / 86400) + " hari lalu";
}
function age(sec) {
  if (sec == null) return "–";
  if (sec < 3600) return Math.round(sec / 60) + " mnt";
  if (sec < 86400) return Math.round(sec / 3600) + " jam";
  return Math.round(sec / 86400) + " hari";
}

// ---------- data ----------
async function getJSON(url) {
  const r = await fetch(url + (url.includes("?") ? "&" : "?") + "v=" + Math.floor(Date.now() / 60000), { cache: "no-store" });
  if (!r.ok) throw new Error(url + " " + r.status);
  return r.json();
}
async function loadIndex() {
  S.index = await getJSON("data/index.json");
}
async function loadToken(mint, force = false) {
  if (S.tokens[mint] && !force) return S.tokens[mint];
  const d = await getJSON(`data/${mint}.json`);
  prepare(d);
  S.tokens[mint] = d;
  return d;
}
async function loadSigs(mint) {
  if (!S.sigs[mint]) S.sigs[mint] = await getJSON(`data/${mint}.sig.json`).catch(() => ({ ev: [], tx: [] }));
  return S.sigs[mint];
}

function prepare(d) {
  d.roleOf = {};
  for (const [wi, r] of Object.entries(d.roles || {})) d.roleOf[wi] = r;
  d.clusterOf = {};
  (d.cl || []).forEach((c, i) => c.m.forEach(wi => d.clusterOf[wi] = i + 1));
  d.snaps.sort((a, b) => a.t - b.t);
  let lastH = null, prevT = null;
  for (const s of d.snaps) {
    // bobot volume: angka DexScreener adalah 1 jam terakhir, snapshot bisa tiap 10 menit
    // celah > 1 jam (jadwal terlewat) diisi dari angka 6 jam / 24 jam DexScreener
    const gap = prevT == null ? 3600 : s.t - prevT;
    s.gap = gap;
    const pick = (v1, v6, v24) => gap <= 3900 || v6 == null ? (v1 || 0) * Math.min(gap, 3600) / 3600
      : gap <= 6 * 3600 + 300 || v24 == null ? v6 * Math.min(gap, 6 * 3600) / (6 * 3600) : v24 * Math.min(gap, 86400) / 86400;
    s.vw = pick(s.v, s.v6, s.v24); s.nbw = pick(s.nb, s.nb6, s.nb24); s.nsw = pick(s.ns, s.ns6, s.ns24);
    prevT = s.t;
    if (s.h != null) lastH = s.h; else s.h = lastH;
    s.balMap = {};
    for (const [wi, a] of Object.entries(s.bal || {})) s.balMap[wi] = a;
    for (const [wi, a] of s.top || []) s.balMap[wi] = Math.max(s.balMap[wi] || 0, a);
    s.top20 = (s.top || []).reduce((x, y) => x + y[1], 0);
    s.top10 = (s.top || []).slice(0, 10).reduce((x, y) => x + y[1], 0);
  }
  d.ev.sort((a, b) => a[0] - b[0]);
}

// ---------- periode ----------
function periodBounds(d) {
  const last = d.snaps.length ? d.snaps[d.snaps.length - 1].t : Date.now() / 1000;
  if (S.range) return [S.range.from, Math.min(S.range.to, last + 1)];
  return [last - S.hours * 3600, last];
}
function snapAt(d, t) {
  let best = null;
  for (const s of d.snaps) { if (s.t <= t + 60) best = s; else break; }
  return best || d.snaps[0];
}
function balOf(s, wi) {
  if (!s) return undefined;
  const v = s.balMap[wi];
  if (v !== undefined) return v;
  // tidak dilacak saat itu: kalau bukan top 20 dan sudah dilacak setelahnya, anggap tak diketahui
  return undefined;
}

function computePeriod(d) {
  const [t0, t1] = periodBounds(d);
  const s0 = snapAt(d, t0), s1 = snapAt(d, t1);
  const set = S.index.settings;
  const supply = s1.sup || s0.sup || 1;
  const inSnaps = d.snaps.filter(s => s.t > t0 && s.t <= t1 + 60);
  const r = { t0, t1, s0, s1, supply, inSnaps };
  r.vol = inSnaps.reduce((a, s) => a + s.vw, 0);
  r.nb = Math.round(inSnaps.reduce((a, s) => a + s.nbw, 0));
  r.ns = Math.round(inSnaps.reduce((a, s) => a + s.nsw, 0));
  r.gaps = inSnaps.filter(s => s.gap > 25 * 60);
  r.cov = inSnaps.reduce((a, s) => { const c = s.cov || {}; a.sigs += c.sigs || 0; a.f += (c.fetched || 0); a.sampled = a.sampled || c.sampled; return a; }, { sigs: 0, f: 0, sampled: false });
  // swap (sampel) di periode
  const ev = d.ev.filter(e => e[0] > t0 && e[0] <= t1 + 3600 && e[0] <= t1 + 59 * 60);
  r.ev = ev;
  let bu = 0, su = 0; const buyers = new Set(), sellers = new Set();
  const sizes = { retail: [0, 0, 0, 0], mid: [0, 0, 0, 0], whale: [0, 0, 0, 0] }; // [buyUsd, sellUsd, nb, ns]
  const net = {};
  for (const e of ev) {
    const [t, wi, side, amt, u, post] = e;
    const sz = u >= set.whale_min_usd ? "whale" : u >= set.retail_max_usd ? "mid" : "retail";
    if (side === 1) { bu += u; buyers.add(wi); sizes[sz][0] += u; sizes[sz][2]++; }
    else { su += u; sellers.add(wi); sizes[sz][1] += u; sizes[sz][3]++; }
    const n = net[wi] || (net[wi] = { wi, bu: 0, su: 0, bt: 0, st: 0, nb: 0, ns: 0, first: null, last: null });
    if (side === 1) { n.bu += u; n.bt += amt; n.nb++; } else { n.su += u; n.st += amt; n.ns++; }
    if (!n.first) n.first = e;
    n.last = e;
  }
  r.bu = bu; r.su = su; r.buyers = buyers.size; r.sellers = sellers.size; r.sizes = sizes; r.net = net;
  // label trader
  for (const n of Object.values(net)) {
    const pre = n.first[5] - (n.first[2] === 1 ? n.first[3] : -n.first[3]);
    const post = n.last[5];
    n.post = post;
    n.label = pre <= 1e-9 && n.nb ? "Baru" : post <= 1e-9 && n.ns ? "Keluar total" : (n.bu - n.su) >= 0 ? "Tambah posisi" : "Jual sebagian";
  }
  // holder
  r.h0 = s0.h, r.h1 = s1.h;
  r.top20_0 = s0.top20 / (s0.sup || supply) * 100; r.top20_1 = s1.top20 / supply * 100;
  r.top10_0 = s0.top10 / (s0.sup || supply) * 100; r.top10_1 = s1.top10 / supply * 100;
  // sinyal
  const big = sizes.mid[0] + sizes.whale[0], bigS = sizes.mid[1] + sizes.whale[1];
  const ratio = (a, b) => (a + b) > 0 ? (a - b) / (a + b) : 0;
  const pNet = ratio(bu, su), pUniq = ratio(buyers.size, sellers.size), pBig = ratio(big, bigS);
  let pHold = 0;
  if (r.h0 > 0 && r.h1 > 0) pHold = Math.max(-1, Math.min(1, (r.h1 - r.h0) / r.h0 * 10));
  r.score = Math.round((0.5 * pNet + 0.2 * pUniq + 0.3 * pBig) * 90 + pHold * 10);
  r.parts = { pNet, pUniq, pBig, pHold };
  r.signal = signalLabel(r.score, ev.length);
  // top 20 di akhir periode
  r.holders = holderRows(d, s0, s1, supply);
  r.exited = (s0.top || []).filter(([wi]) => !(s1.top || []).some(x => x[0] === wi)).map(([wi, a]) => ({ wi, a0: a, a1: balOf(s1, String(wi)) }));
  r.roles = roleRows(d, s0, s1, ev, supply);
  r.fresh = freshRows(d, ev);
  r.clusters = clusterRows(d, s0, s1, supply);
  r.alerts = alerts(d, r);
  return r;
}

function signalLabel(score, n) {
  if (n < 3) return { t: "Data kurang", c: "neu" };
  if (score >= 40) return { t: "Akumulasi kuat", c: "acc2" };
  if (score >= 15) return { t: "Akumulasi", c: "acc1" };
  if (score > -15) return { t: "Netral", c: "neu" };
  if (score > -40) return { t: "Distribusi", c: "dis1" };
  return { t: "Distribusi kuat", c: "dis2" };
}

function holderRows(d, s0, s1, supply) {
  const rows = [];
  (s1.top || []).forEach(([wi, a1], i) => {
    const k = String(wi);
    let a0 = balOf(s0, k);
    const inTop0 = (s0.top || []).some(x => x[0] === wi);
    let st;
    if (a0 === undefined) st = inTop0 ? "?" : "Baru";
    else if (a0 <= 1e-9) st = "Baru";
    else {
      const ch = (a1 - a0) / a0;
      st = ch > 0.02 ? "Akumulasi" : ch < -0.02 ? "Distribusi" : "Tetap";
    }
    rows.push({ rank: i + 1, wi, k, a0, a1, p1: a1 / supply * 100, p0: a0 != null ? a0 / (s0.sup || supply) * 100 : null, st, pos: d.pos[k] });
  });
  return rows;
}

function roleRows(d, s0, s1, ev, supply) {
  const out = [];
  for (const [k, roles] of Object.entries(d.roleOf)) {
    const wi = +k;
    const a0 = balOf(s0, k), a1 = balOf(s1, k);
    const mine = ev.filter(e => e[1] === wi);
    out.push({ wi, k, roles, a0, a1, p1: (a1 || 0) / supply * 100, nb: mine.filter(e => e[2] === 1).length, ns: mine.filter(e => e[2] === -1).length,
      su: mine.filter(e => e[2] === -1).reduce((a, e) => a + e[4], 0), bu: mine.filter(e => e[2] === 1).reduce((a, e) => a + e[4], 0) });
  }
  const order = { dev: 0, bundler: 1, sniper: 2 };
  out.sort((a, b) => (order[a.roles[0]] ?? 9) - (order[b.roles[0]] ?? 9) || (b.a1 || 0) - (a.a1 || 0));
  return out;
}

function freshRows(d, ev) {
  const m = {};
  for (const e of ev) {
    const w = d.wal[e[1]];
    if (!w || !w.fresh || e[2] !== 1) continue;
    const r = m[e[1]] || (m[e[1]] = { wi: e[1], usd: 0, amt: 0, t: e[0], w });
    r.usd += e[4]; r.amt += e[3];
  }
  return Object.values(m).filter(r => r.usd >= S.index.settings.fresh_min_usd).sort((a, b) => b.usd - a.usd);
}

function clusterRows(d, s0, s1, supply) {
  return (d.cl || []).map((c, i) => {
    let a0 = 0, a1 = 0, known0 = true;
    for (const wi of c.m) {
      const b1 = balOf(s1, String(wi)), b0 = balOf(s0, String(wi));
      a1 += b1 || 0;
      if (b0 === undefined) known0 = false; else a0 += b0;
    }
    const p1 = a1 / supply * 100, p0 = known0 ? a0 / supply * 100 : null;
    const ch = p0 == null ? null : p1 - p0;
    return { id: i + 1, c, p1, p0, ch, st: ch == null ? "–" : ch > 0.05 ? "Akumulasi" : ch < -0.05 ? "Distribusi" : "Tetap" };
  }).filter(r => r.p1 > 0.01 || (r.p0 || 0) > 0.01).sort((a, b) => b.p1 - a.p1);
}

function alerts(d, r) {
  const A = [];
  const sym = d.info.label || d.info.symbol || short(d.mint);
  const W = wi => d.W[wi];
  const add = (lvl, msg) => A.push({ lvl, msg, sym, mint: d.mint });
  const { s0, s1 } = r;
  const pc = s0.p ? (s1.p - s0.p) / s0.p * 100 : null;
  if (pc != null && pc <= -30) add("high", `Harga turun ${spct(pc)} dalam periode ini`);
  if (pc != null && pc >= 50) add("med", `Harga naik ${spct(pc)} dalam periode ini`);
  const lc = s0.liq ? (s1.liq - s0.liq) / s0.liq * 100 : null;
  if (lc != null && lc <= -20) add("high", `Likuiditas turun ${spct(lc)} (${usd(s0.liq)} → ${usd(s1.liq)})`);
  for (const x of r.roles) {
    if (x.a0 != null && x.a1 != null && x.a0 > 0 && x.a1 < x.a0 * 0.98) {
      const lvl = x.roles.includes("dev") ? "high" : "med";
      add(lvl, `${x.roles.map(t => t.toUpperCase()).join("/")} ${short(W(x.wi))} mengurangi ${pct((1 - x.a1 / x.a0) * 100, 0)} saldonya (${tok(x.a0)} → ${tok(x.a1)})`);
    }
  }
  for (const h of r.holders) {
    if (h.st === "Distribusi" && h.a0 && (h.a0 - h.a1) / h.a0 >= 0.2) add("med", `Top holder #${h.rank} ${short(W(h.wi))} menjual ${pct((h.a0 - h.a1) / h.a0 * 100, 0)} posisinya (sekarang ${pct(h.p1)} supply)`);
    if (h.st === "Baru" && h.p1 >= 1) add("med", `Holder baru masuk top 20: ${short(W(h.wi))} dengan ${pct(h.p1)} supply`);
  }
  for (const x of r.exited) if (x.a1 !== undefined && x.a1 <= 1e-9) add("med", `${short(W(x.wi))} keluar total dari top 20 (sebelumnya ${tok(x.a0)} token)`);
  const dTop = r.top20_1 - r.top20_0;
  if (isFinite(dTop) && Math.abs(dTop) >= 3) add(dTop < 0 ? "med" : "info", `Konsentrasi top 20 ${dTop > 0 ? "naik" : "turun"} ${pp(dTop)} (${pct(r.top20_0)} → ${pct(r.top20_1)})`);
  for (const c of r.clusters) if (c.ch != null && Math.abs(c.ch) >= 0.5) add(c.ch < 0 ? "med" : "info", `Cluster #${c.id} (${c.c.m.length} wallet) ${c.ch > 0 ? "akumulasi" : "distribusi"} ${pp(c.ch)} supply, sekarang ${pct(c.p1)}`);
  const whales = r.ev.filter(e => e[4] >= S.index.settings.whale_min_usd);
  if (whales.length) {
    const wb = whales.filter(e => e[2] === 1), ws = whales.filter(e => e[2] === -1);
    const sum = a => a.reduce((x, e) => x + e[4], 0);
    const big = whales.slice().sort((a, b) => b[4] - a[4])[0];
    add(sum(ws) > sum(wb) ? "med" : "info", `${whales.length} transaksi whale: ${wb.length} beli ${usd(sum(wb))}, ${ws.length} jual ${usd(sum(ws))}. Terbesar ${short(W(big[1]))} ${big[2] === 1 ? "beli" : "jual"} ${usd(big[4])} (${tfmt(big[0])})`);
  }
  if (r.fresh.length >= 5) add("med", `${r.fresh.length} fresh wallet beli total ${usd(r.fresh.reduce((a, x) => a + x.usd, 0))}`);
  if (r.cov.sigs > 0 && r.cov.f / r.cov.sigs < 0.5) add("info", `Cakupan data ${pct(r.cov.f / r.cov.sigs * 100, 0)} dari transaksi (sampling karena batas kredit)`);
  const order = { high: 0, med: 1, info: 2 };
  return A.sort((a, b) => order[a.lvl] - order[b.lvl]);
}

// ---------- render umum ----------
function destroyCharts() { S.charts.forEach(c => c.destroy()); S.charts = []; }
function tagsFor(d, wi, extra = {}) {
  const k = String(wi);
  let h = "";
  for (const r of d.roleOf[k] || []) h += `<span class="tag ${r}">${r.toUpperCase()}</span>`;
  const w = d.wal[k];
  if (w && w.fresh) h += `<span class="tag fresh">FRESH</span>`;
  if (d.clusterOf[k]) h += `<span class="tag cl">CL#${d.clusterOf[k]}</span>`;
  const p = d.pos[k];
  if (p && p.rcv) h += `<span class="tag rcv" title="Dapat token lewat transfer">📨</span>`;
  if (extra.inc) h += `<span class="tag inc" title="Riwayat tidak lengkap">⚠</span>`;
  return h;
}
function walletCell(d, wi, extra) {
  const a = d.W[wi];
  return `<span class="mono">${short(a)}</span>${tagsFor(d, wi, extra)}`;
}

function renderHeader() {
  const ix = S.index;
  const lr = ix.last_run || {};
  const last = lr.t || ix.built;
  document.getElementById("meta").innerHTML =
    `Update terakhir ${tfmt(last)} WIB (${ago(last)}) · ${ix.tokens.length} token · jadwal tiap 10 menit (bisa telat beberapa menit)`;
  const c = ix.credits || {};
  const lim = c.monthly_limit || ix.settings.monthly_credit_limit;
  const used = c.used || 0;
  const pctUsed = used / lim * 100;
  const runs = c.runs || [];
  const lastRun = runs[runs.length - 1] || {};
  const days = new Date().getUTCDate();
  const proj = used / Math.max(1, days) * 30;
  const k = pctUsed > 90 ? "crit" : pctUsed > 70 ? "warn" : "";
  document.getElementById("credits").innerHTML =
    `Kredit Helius ${c.month || ""}: <b>${nf(used, 0)}</b> / ${nf(lim, 0)} (${pct(pctUsed, 1)})${lastRun.rpc === "public" ? " · <b>mode RPC publik</b>" : ""}
     <div class="bar ${k}"><i style="width:${Math.min(100, pctUsed)}%"></i></div>
     <span class="muted">Jalan terakhir ${nf(lastRun.used || 0, 0)} kredit (jatah ${nf(lastRun.budget || 0, 0)}) · proyeksi sebulan ~${nf(proj, 0)}</span>`;
}

function renderTabs() {
  const el = document.getElementById("tabs");
  let h = `<button data-tab="overview" class="${S.tab === "overview" ? "on" : ""}">Overview</button>`;
  for (const t of S.index.tokens) {
    const img = t.image ? `<img src="${esc(t.image)}" alt="">` : "";
    h += `<button data-tab="${t.mint}" class="${S.tab === t.mint ? "on" : ""}">${img || `<span class="dot" style="background:${COLORS[S.index.tokens.indexOf(t) % 8]}"></span>`}${esc(t.symbol || t.label || short(t.mint))}${t.pending ? ' <span class="pill">menunggu</span>' : ""}</button>`;
  }
  el.innerHTML = h;
}

function periodText(r) {
  return `Periode: ${tfmt(r.t0)} → ${tfmt(r.t1)} WIB (${nf((r.t1 - r.t0) / 3600, 1)} jam)`;
}

async function render() {
  destroyCharts();
  renderTabs();
  const view = document.getElementById("view");
  try {
    if (S.tab === "overview") await renderOverview(view);
    else await renderToken(view, S.tab);
  } catch (e) {
    console.error(e);
    view.innerHTML = `<div class="empty">Gagal memuat: ${esc(e.message)}</div>`;
  }
}

// ---------- overview ----------
async function renderOverview(view) {
  view.innerHTML = `<div class="empty">Memuat semua token…</div>`;
  const rows = [];
  const allAlerts = [];
  for (const t of S.index.tokens) {
    if (t.pending) { rows.push({ t, pending: true }); continue; }
    const d = await loadToken(t.mint);
    const r = computePeriod(d);
    rows.push({ t, d, r });
    allAlerts.push(...r.alerts);
  }
  const any = rows.find(x => x.r);
  document.getElementById("periodLabel").textContent = any ? periodText(any.r) : "";
  let h = `<section class="card"><h2>Ringkasan semua token</h2><p class="sub">Klik baris untuk membuka tab token. Volume & jumlah transaksi dari DexScreener (lengkap); net flow, pembeli/penjual unik & sinyal dari transaksi yang diambil (lihat kolom cakupan).</p><div class="scroll"><table>
  <tr><th>Token</th><th>Harga</th><th>Δ harga</th><th>MC</th><th>Likuiditas</th><th>Volume</th><th>Buy / Sell</th><th>Net flow</th><th>Pembeli / Penjual</th><th>Holder</th><th>Top 20</th><th>Sinyal</th><th>Alert</th><th>Cakupan</th></tr>`;
  for (const x of rows) {
    if (x.pending) { h += `<tr><td>${esc(x.t.label || short(x.t.mint))}</td><td colspan="13" class="l muted">Menunggu data pertama dari GitHub Actions</td></tr>`; continue; }
    const { d, r } = x;
    const pc = r.s0.p ? (r.s1.p - r.s0.p) / r.s0.p * 100 : null;
    const hc = r.h0 && r.h1 ? r.h1 - r.h0 : null;
    const cov = r.cov.sigs ? r.cov.f / r.cov.sigs * 100 : null;
    const hi = r.alerts.filter(a => a.lvl === "high").length, md = r.alerts.filter(a => a.lvl === "med").length;
    h += `<tr class="click" data-go="${d.mint}"><td>${esc(d.info.label || d.info.symbol)}</td><td>${priceFmt(r.s1.p)}</td><td class="${cls(pc)}">${spct(pc)}</td>
      <td>${usd(r.s1.mc)}</td><td>${usd(r.s1.liq)}</td><td>${usd(r.vol)}</td><td>${nf(r.nb, 0)} / ${nf(r.ns, 0)}</td>
      <td class="${cls(r.bu - r.su)}">${usd(r.bu - r.su, true)}</td><td>${r.buyers} / ${r.sellers}</td>
      <td>${r.h1 ? nf(Math.abs(r.h1), 0) + (r.h1 < 0 ? "+" : "") : "–"} ${hc ? `<span class="${cls(hc)}">(${hc > 0 ? "+" : ""}${nf(hc, 0)})</span>` : ""}</td>
      <td>${pct(r.top20_1, 1)} <span class="${cls(r.top20_1 - r.top20_0)}">${pp(r.top20_1 - r.top20_0, 1)}</span></td>
      <td><span class="badge ${r.signal.c}">${r.signal.t} ${r.ev.length >= 3 ? `(${r.score > 0 ? "+" : ""}${r.score})` : ""}</span></td>
      <td>${hi ? `<span class="down">${hi} tinggi</span> ` : ""}${md ? `${md} sedang` : hi ? "" : "–"}</td><td>${cov == null ? "–" : pct(Math.min(100, cov), 0)}</td></tr>`;
  }
  const ok = rows.filter(x => x.r);
  const T = ok.reduce((a, { r }) => { a.bu += r.bu; a.su += r.su; a.vol += r.vol; a.nb += r.nb; a.ns += r.ns; return a; }, { bu: 0, su: 0, vol: 0, nb: 0, ns: 0 });
  const tNet = T.bu - T.su;
  h += `<tr class="total"><td>Total ${ok.length} token</td><td></td><td></td><td>${usd(ok.reduce((a, x) => a + (x.r.s1.mc || 0), 0))}</td><td>${usd(ok.reduce((a, x) => a + (x.r.s1.liq || 0), 0))}</td><td>${usd(T.vol)}</td><td>${nf(T.nb, 0)} / ${nf(T.ns, 0)}</td><td class="${cls(tNet)}">${usd(tNet, true)}</td><td colspan="6"></td></tr>`;
  h += `</table></div></section>`;
  h = h.replace('<section class="card"><h2>Ringkasan semua token</h2>', `<div class="kpis">
    ${kpi("Total net flow (sampel)", usd(tNet, true), `beli ${usd(T.bu)} · jual ${usd(T.su)}`, tNet)}
    ${kpi("Total beli (sampel)", usd(T.bu), "semua token")}
    ${kpi("Total jual (sampel)", usd(T.su), "semua token")}
    ${kpi("Total volume (DexScreener)", usd(T.vol), `${nf(T.nb, 0)} buy / ${nf(T.ns, 0)} sell`)}
    ${kpi("Token naik / turun", `${ok.filter(x => x.r.s1.p > x.r.s0.p).length} / ${ok.filter(x => x.r.s1.p < x.r.s0.p).length}`, "harga di periode ini")}
  </div><section class="card"><h2>Ringkasan semua token</h2>`);
  h += `<section class="card"><h2>Alert semua token</h2><p class="sub">Diurutkan dari yang paling penting.</p>${alertList(allAlerts, true)}</section>`;
  h += `<section class="card"><h2>Perubahan harga (indeks, awal periode = 100)</h2><p class="sub">Supaya token dengan harga berbeda bisa dibandingkan dalam satu grafik.</p><div class="chart"><canvas id="ovPrice"></canvas></div><div class="legend" id="ovLegend"></div></section>`;
  view.innerHTML = h;
  view.querySelectorAll("[data-go]").forEach(tr => tr.onclick = () => { S.tab = tr.dataset.go; render(); });
  // semua token di-grid waktu yang sama supaya tooltip menampilkan semua nilai di titik mana pun
  const series = rows.filter(x => x.r).map(x => {
    const base = x.r.s0.p || (x.r.inSnaps[0] || {}).p;
    const pts = [x.r.s0, ...x.r.inSnaps.filter(s => s !== x.r.s0)].filter(s => s.p && base).map(s => [s.t, s.p / base * 100]);
    return { label: x.d.info.label || x.d.info.symbol, pts };
  });
  const grid = [...new Set(series.flatMap(s => s.pts.map(p => p[0])))].sort((a, b) => a - b);
  const ds = series.map((sr, i) => {
    let j = 0, last = null;
    const data = grid.map(t => {
      while (j < sr.pts.length && sr.pts[j][0] <= t) last = sr.pts[j++][1];
      return { x: t * 1000, y: last };
    });
    return { label: sr.label, data, borderColor: COLORS[i % 8], backgroundColor: COLORS[i % 8], borderDash: i >= 8 ? [6, 4] : undefined, spanGaps: true };
  });

  lineChart("ovPrice", ds, { yFmt: v => nf(v, 0), legend: "ovLegend", x: any ? [any.r.s0.t * 1000, any.r.t1 * 1000] : null });
}

function alertList(list, withToken = false) {
  if (!list.length) return `<div class="empty">Tidak ada alert di periode ini.</div>`;
  const label = { high: "Tinggi", med: "Sedang", info: "Info" };
  return `<div class="alerts">${list.map(a => `<div class="alert ${a.lvl}"><span class="ic">${label[a.lvl]}</span><span>${withToken ? `<span class="tk">${esc(a.sym)}</span>` : ""}${esc(a.msg)}</span></div>`).join("")}</div>`;
}

// ---------- tab token ----------
async function renderToken(view, mint) {
  const meta = S.index.tokens.find(t => t.mint === mint);
  if (meta && meta.pending) {
    view.innerHTML = `<section class="card"><h2>${esc(meta.label || short(mint))}</h2><p class="sub">Token ini baru ditambahkan. Data muncul setelah GitHub Actions jalan berikutnya (maksimal sekitar 1 jam).</p></section>`;
    return;
  }
  view.innerHTML = `<div class="empty">Memuat…</div>`;
  const d = await loadToken(mint);
  const r = computePeriod(d);
  document.getElementById("periodLabel").textContent = periodText(r);
  const info = d.info;
  const pc = r.s0.p ? (r.s1.p - r.s0.p) / r.s0.p * 100 : null;
  const mcc = r.s0.mc ? (r.s1.mc - r.s0.mc) / r.s0.mc * 100 : null;
  const lc = r.s0.liq ? (r.s1.liq - r.s0.liq) / r.s0.liq * 100 : null;
  const hc = r.h0 && r.h1 ? r.h1 - r.h0 : null;
  const cr = d.creation || {};
  const covPct = r.cov.sigs ? Math.min(100, r.cov.f / r.cov.sigs * 100) : null;
  let h = `<div class="tokhead">${info.image ? `<img src="${esc(info.image)}" alt="">` : ""}
    <div><h2>${esc(info.label || info.symbol)} <span class="muted" style="font-size:14px;font-weight:400">${esc(info.name || "")}</span></h2>
    <div class="addr" title="Klik untuk menyalin" data-copy="${d.mint}">${d.mint}</div></div>
    <div class="links" style="margin-left:auto">
      <a href="https://dexscreener.com/solana/${d.mint}" target="_blank" rel="noopener">DexScreener</a>
      <a href="https://app.bubblemaps.io/sol/token/${d.mint}" target="_blank" rel="noopener">Bubblemaps</a>
      <a href="https://solscan.io/token/${d.mint}" target="_blank" rel="noopener">Solscan</a>
      <span class="pill">${cr.t ? "Umur " + age(Date.now() / 1000 - cr.t) : info.pair_created ? "Pair " + age(Date.now() / 1000 - info.pair_created) : ""}</span>
      ${d.mint_authority ? '<span class="pill down">Mint authority aktif</span>' : ""}${d.freeze_authority ? '<span class="pill down">Freeze authority aktif</span>' : ""}
    </div></div>`;
  h += `<div class="kpis">
    ${kpi("Harga", priceFmt(r.s1.p), spct(pc), pc)}
    ${kpi("Market cap", usd(r.s1.mc), spct(mcc), mcc)}
    ${kpi("Likuiditas", usd(r.s1.liq), spct(lc), lc)}
    ${kpi("Volume (DexScreener)", usd(r.vol), r.s1.liq ? "Vol/Liq " + nf(r.vol / r.s1.liq, 2) + "x" : "")}
    ${kpi("Jumlah buy / sell", `${nf(r.nb, 0)} / ${nf(r.ns, 0)}`, r.nb + r.ns ? pct(r.nb / (r.nb + r.ns) * 100, 0) + " buy" : "")}
    ${kpi("Net flow (sampel)", usd(r.bu - r.su, true), `beli ${usd(r.bu)} · jual ${usd(r.su)}`, r.bu - r.su)}
    ${kpi("Pembeli / penjual unik", `${r.buyers} / ${r.sellers}`, "dari transaksi yang diambil")}
    ${kpi("Holder", r.h1 ? nf(Math.abs(r.h1), 0) + (r.h1 < 0 ? "+" : "") : "–", hc != null ? (hc > 0 ? "+" : "") + nf(hc, 0) + " di periode ini" : "dihitung tiap 6 jam", hc)}
    ${kpi("Top 10 / Top 20", `${pct(r.top10_1, 1)} / ${pct(r.top20_1, 1)}`, `top 20 ${pp(r.top20_1 - r.top20_0, 2)}`, -(r.top20_1 - r.top20_0))}
    ${kpi("Cakupan data", covPct == null ? "–" : pct(covPct, 0), `${nf(r.cov.f, 0)} dari ${nf(r.cov.sigs, 0)} transaksi diambil`)}
  </div>`;
  const P = r.parts;
  h += `<section class="card"><h2>Sinyal periode ini</h2><p class="sub">Skor −100 s/d +100: net flow 50%, selisih pembeli vs penjual unik 20%, arah transaksi menengah+whale 30%, ditambah bobot kecil perubahan jumlah holder.</p>
    <div class="signal"><div><div class="score ${cls(r.score)}">${r.ev.length >= 3 ? (r.score > 0 ? "+" : "") + r.score : "–"}</div><span class="badge ${r.signal.c}">${r.signal.t}</span></div>
    <div class="parts">
      <div class="part">Net flow<b class="${cls(P.pNet)}">${spct(P.pNet * 100, 0)}</b></div>
      <div class="part">Pembeli vs penjual unik<b class="${cls(P.pUniq)}">${spct(P.pUniq * 100, 0)}</b></div>
      <div class="part">Menengah + whale<b class="${cls(P.pBig)}">${spct(P.pBig * 100, 0)}</b></div>
      <div class="part">Perubahan holder<b class="${cls(P.pHold)}">${spct(P.pHold * 100, 0)}</b></div>
    </div></div></section>`;
  h += `<section class="card"><h2>Alert</h2>${alertList(r.alerts)}</section>`;
  h += `<div class="grid2"><section class="card"><h2>Harga</h2><p class="sub">Tiap snapshot (±10 menit), sesuai periode.</p><div class="chart"><canvas id="cPrice"></canvas></div></section>
        <section class="card"><h2>Beli vs jual (sampel)</h2><p class="sub">Batang atas = beli, bawah = jual, garis = net flow.</p><div class="chart"><canvas id="cFlow"></canvas></div><div class="legend"><span><i style="background:${BUY}"></i>Beli</span><span><i style="background:${SELL}"></i>Jual</span><span><i style="background:#e9ebef"></i>Net flow</span></div></section></div>`;
  h += `<section class="card"><div class="head-row"><div><h2>Kepemilikan top 20 dari waktu ke waktu</h2><p class="sub">% supply tiap holder top 20 (posisi akhir periode). Klik nama di legenda untuk menyembunyikan, klik baris tabel untuk detail wallet.</p></div>
        <div class="seg toggle" id="holderMode"><button data-m="line" class="${S.holderMode === "line" ? "on" : ""}">Per holder</button><button data-m="stack" class="${S.holderMode === "stack" ? "on" : ""}">Stacked</button><button data-m="total" class="${S.holderMode === "total" ? "on" : ""}">Total top 10/20</button></div></div>
        <div class="chart tall"><canvas id="cHold"></canvas></div><div class="legend" id="holdLegend"></div></section>`;
  h += `<section class="card"><h2>Top 20 holder</h2><p class="sub">Status = perubahan saldo antara awal & akhir periode (dari snapshot tiap 10 menit, akurat). PnL memakai harga rata-rata dari transaksi yang tercatat sejak monitoring dimulai; ⚠ = riwayat beli belum lengkap.</p><div class="scroll">${holderTable(d, r)}</div>
        ${r.exited.length ? `<p class="sub" style="margin-top:10px">Keluar dari top 20 di periode ini: ${r.exited.map(x => `<span class="mono">${short(d.W[x.wi])}</span> (${tok(x.a0)} → ${x.a1 == null ? "?" : tok(x.a1)})`).join(", ")}</p>` : ""}</section>`;
  h += `<div class="grid2"><section class="card"><h2>Top pembeli bersih</h2><p class="sub">Label: Baru, Tambah posisi, Jual sebagian, Keluar total.</p>${traderTable(d, r, 1)}</section>
        <section class="card"><h2>Top penjual bersih</h2><p class="sub">&nbsp;</p>${traderTable(d, r, -1)}</section></div>`;
  h += `<div class="grid2"><section class="card"><h2>Ukuran transaksi</h2><p class="sub">Retail &lt; ${usd(S.index.settings.retail_max_usd)}, whale ≥ ${usd(S.index.settings.whale_min_usd)}.</p>${sizeTable(r)}</section>
        <section class="card"><h2>Dev, sniper & bundler</h2><p class="sub">${cr.status === "done" ? `Terdeteksi dari transaksi pembuatan token (${tfmt(cr.t)}). Sniper = beli ≤ 30 detik setelah launch, bundler = beli di blok yang sama.` : cr.status === "unreachable" ? "Transaksi pembuatan token terlalu jauh di belakang. Isi `dev:` di config.yml kalau tahu wallet dev." : "Sedang dicari (bertahap supaya hemat kredit)."}</p>${roleTable(d, r)}</section></div>`;
  h += `<div class="grid2"><section class="card"><h2>Cluster wallet</h2><p class="sub">Dikelompokkan dari sumber dana SOL yang sama, didanai holder lain, saling transfer token, menerima dari pengirim sama, atau dibelikan wallet lain. Funder yang mirip exchange (≥ 1000 transaksi) diabaikan.</p>${clusterTable(d, r)}</section>
        <section class="card"><h2>Fresh wallet</h2><p class="sub">Wallet berumur &lt; 24 jam saat beli, total beli ≥ ${usd(S.index.settings.fresh_min_usd)} di periode ini.</p>${freshTable(d, r)}</section></div>`;
  h += `<section class="card"><h2>Kualitas data per snapshot</h2><p class="sub">Kalau transaksi baru lebih banyak dari jatah kredit, transaksi diambil sebagian secara merata (sampling). Volume & jumlah buy/sell tetap lengkap dari DexScreener; saldo holder selalu akurat.</p><div class="chart" style="height:180px"><canvas id="cCov"></canvas></div>
        ${r.gaps.length ? `<p class="sub">⚠ ${r.gaps.length} celah jadwal di periode ini (GitHub tidak menjalankan workflow tepat waktu), total ${nf(r.gaps.reduce((a, s) => a + s.gap, 0) / 3600, 1)} jam. Transaksi di celah tetap diambil saat jalan berikutnya; garis grafik diputus di celah. Volume celah diisi dari angka 6 jam/24 jam DexScreener.</p>` : ""}
        ${r.inSnaps.filter(s => s.notes).map(s => `<p class="sub">${tfmt(s.t)}: ${esc(s.notes.join("; "))}</p>`).join("")}</section>`;
  view.innerHTML = h;
  view.querySelectorAll("[data-copy]").forEach(e => e.onclick = () => navigator.clipboard && navigator.clipboard.writeText(e.dataset.copy));
  view.querySelectorAll("#holderMode button").forEach(b => b.onclick = () => { S.holderMode = b.dataset.m; render(); });
  drawTokenCharts(d, r);
}

function kpi(l, v, sub, sign) {
  return `<div class="kpi"><div class="l">${l}</div><div class="v">${v}</div><div class="d ${sign != null ? cls(sign) : ""}">${sub || "&nbsp;"}</div></div>`;
}

function holderTable(d, r) {
  if (!r.holders.length) return `<div class="empty">Belum ada data holder.</div>`;
  const supply = r.supply;
  let h = `<table><tr><th>#</th><th class="l">Wallet</th><th>% supply</th><th>Δ periode</th><th>Status</th><th>Buy</th><th>Avg buy</th><th>MC avg buy</th><th>Sell</th><th>Avg sell</th><th>Realized</th><th>Unrealized</th><th>Total PnL</th></tr>`;
  for (const x of r.holders) {
    const p = x.pos || {};
    const dp = x.p0 != null ? x.p1 - x.p0 : null;
    const stc = { Akumulasi: "st-acc", Distribusi: "st-dis", Baru: "st-new" }[x.st] || "muted";
    const avgSell = p.st ? p.su / p.st : null;
    const tot = (p.r || 0) + (p.u || 0);
    h += `<tr class="click" data-w="${x.wi}"><td>${x.rank}</td><td class="l">${walletCell(d, x.wi, { inc: p.inc })}</td><td>${pct(x.p1)}</td>
      <td class="${cls(dp)}">${dp == null ? "–" : pp(dp)}</td><td class="${stc}">${x.st}</td>
      <td>${p.b ? `${p.b}× ${usd(p.bu)}` : "–"}</td><td>${p.avg ? priceFmt(p.avg) : "–"}</td><td>${p.avg ? usd(p.avg * supply) : "–"}</td>
      <td>${p.s ? `${p.s}× ${usd(p.su)}` : "–"}</td><td>${avgSell ? priceFmt(avgSell) : "–"}</td>
      <td class="${cls(p.r)}">${p.b || p.s ? usd(p.r, true) : "–"}</td><td class="${cls(p.u)}">${p.u != null && p.avg ? usd(p.u, true) : "–"}</td>
      <td class="${cls(tot)}">${p.b || p.s || p.rcv ? usd(tot, true) : "–"}</td></tr>`;
  }
  return h + `</table>`;
}

function traderTable(d, r, side) {
  const arr = Object.values(r.net).map(n => ({ ...n, netu: n.bu - n.su })).filter(n => side === 1 ? n.netu > 0 : n.netu < 0)
    .sort((a, b) => side === 1 ? b.netu - a.netu : a.netu - b.netu).slice(0, 8);
  if (!arr.length) return `<div class="empty">Tidak ada.</div>`;
  let h = `<table><tr><th class="l">Wallet</th><th>Net</th><th>Beli</th><th>Jual</th><th>Saldo</th><th>Label</th></tr>`;
  for (const n of arr) h += `<tr class="click" data-w="${n.wi}"><td class="l">${walletCell(d, n.wi)}</td><td class="${cls(n.netu)}">${usd(n.netu, true)}</td><td>${n.nb ? n.nb + "× " + usd(n.bu) : "–"}</td><td>${n.ns ? n.ns + "× " + usd(n.su) : "–"}</td><td>${pct(n.post / r.supply * 100, 3)}</td><td>${n.label}</td></tr>`;
  return h + `</table>`;
}

function sizeTable(r) {
  const z = r.sizes;
  const tot = Object.values(z).reduce((a, x) => a + x[0] + x[1], 0) || 1;
  let h = `<table class="sizes"><tr><th>Kelas</th><th>Beli</th><th>Jual</th><th>Net</th><th class="l">Proporsi</th></tr>`;
  for (const [k, lbl] of [["retail", "Retail"], ["mid", "Menengah"], ["whale", "Whale"]]) {
    const x = z[k];
    h += `<tr><td>${lbl}</td><td>${x[2]}× ${usd(x[0])}</td><td>${x[3]}× ${usd(x[1])}</td><td class="${cls(x[0] - x[1])}">${usd(x[0] - x[1], true)}</td>
      <td class="l"><div class="hbar" title="beli ${usd(x[0])} / jual ${usd(x[1])}"><i style="width:${x[0] / tot * 100}%;background:${BUY}"></i><i style="width:${x[1] / tot * 100}%;background:${SELL}"></i></div></td></tr>`;
  }
  return h + `</table>`;
}

function roleTable(d, r) {
  if (!r.roles.length) return `<div class="empty">Belum ada dev/sniper/bundler yang terdeteksi.</div>`;
  let h = `<div class="scroll"><table><tr><th class="l">Wallet</th><th>Saldo awal</th><th>Saldo akhir</th><th>% supply</th><th>Beli / jual (periode)</th></tr>`;
  for (const x of r.roles.slice(0, 25)) {
    const ch = x.a0 != null && x.a1 != null ? x.a1 - x.a0 : null;
    h += `<tr class="click" data-w="${x.wi}"><td class="l">${walletCell(d, x.wi)}</td><td>${x.a0 == null ? "–" : tok(x.a0)}</td><td class="${cls(ch)}">${x.a1 == null ? "–" : tok(x.a1)}</td><td>${pct(x.p1, 3)}</td>
      <td>${x.nb ? `<span class="up">${x.nb}× ${usd(x.bu)}</span>` : "–"} / ${x.ns ? `<span class="down">${x.ns}× ${usd(x.su)}</span>` : "–"}</td></tr>`;
  }
  return h + `</table></div>`;
}

function clusterTable(d, r) {
  if (!r.clusters.length) return `<div class="empty">Tidak ada cluster yang memegang token.</div>`;
  let h = `<div class="scroll"><table><tr><th>#</th><th>Wallet</th><th>% supply</th><th>Δ periode</th><th>Status</th><th class="l">Alasan</th></tr>`;
  for (const c of r.clusters.slice(0, 12)) {
    const stc = { Akumulasi: "st-acc", Distribusi: "st-dis" }[c.st] || "muted";
    h += `<tr class="click" data-cl="${c.id}"><td>${c.id}</td><td>${c.c.m.length}</td><td>${pct(c.p1, 2)}</td><td class="${cls(c.ch)}">${c.ch == null ? "–" : pp(c.ch)}</td><td class="${stc}">${c.st}</td><td class="l muted">${esc(c.c.why.join(", "))}</td></tr>
      <tr><td></td><td colspan="5" class="l">${c.c.m.slice(0, 12).map(wi => `<span class="mono click" data-w="${wi}" style="cursor:pointer;margin-right:10px">${short(d.W[wi])}</span>`).join("")}${c.c.m.length > 12 ? ` <span class="muted">+${c.c.m.length - 12} lagi</span>` : ""}</td></tr>`;
  }
  return h + `</table></div>`;
}

function freshTable(d, r) {
  if (!r.fresh.length) return `<div class="empty">Tidak ada fresh wallet yang beli di periode ini.</div>`;
  let h = `<div class="scroll"><table><tr><th class="l">Wallet</th><th>Beli</th><th>Umur saat beli</th><th class="l">Sumber dana</th></tr>`;
  for (const x of r.fresh.slice(0, 15)) {
    const f = x.w.f != null && x.w.f >= 0 ? d.W[x.w.f] : null;
    h += `<tr class="click" data-w="${x.wi}"><td class="l">${walletCell(d, x.wi)}</td><td>${usd(x.usd)}</td><td>${x.w.first ? age(x.t - x.w.first) : "–"}</td><td class="l">${f ? `<span class="mono">${short(f)}</span>${x.w.funder_svc ? ' <span class="muted">(exchange/layanan)</span>' : ""} ${x.w.fund_sol ? nf(x.w.fund_sol, 2) + " SOL" : ""}` : "–"}</td></tr>`;
  }
  return h + `</table></div>`;
}

// ---------- chart ----------
function baseOpts(yFmt) {
  return {
    responsive: true, maintainAspectRatio: false, animation: false, parsing: true,
    interaction: { mode: "index", intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: { backgroundColor: "#0b0d10", borderColor: "#2a2f39", borderWidth: 1, titleColor: "#e9ebef", bodyColor: "#c9ced6",
        filter: it => it.parsed.y != null, itemSort: (a, b) => b.parsed.y - a.parsed.y,
        callbacks: { title: items => items.length ? tfmt(items[0].parsed.x / 1000) + " WIB" : "", label: c => ` ${c.dataset.label}: ${yFmt(c.parsed.y)}` } },
    },
    scales: {
      x: { type: "linear", grid: { color: "#20242c" }, ticks: { color: "#8b93a1", maxTicksLimit: 8, callback: v => tfmt(v / 1000, S.hours > 24 || !!S.range) } },
      y: { grid: { color: "#20242c" }, ticks: { color: "#8b93a1", callback: v => yFmt(v) } },
    },
    elements: { point: { radius: 0, hoverRadius: 4 }, line: { borderWidth: 2, tension: 0.15 } },
  };
}
// sisipkan titik kosong di celah > 25 menit supaya garis putus (jadwal terlewat terlihat jelas)
function withGaps(points) {
  const out = [];
  for (let i = 0; i < points.length; i++) {
    if (i && points[i].x - points[i - 1].x > 25 * 60 * 1000) out.push({ x: (points[i].x + points[i - 1].x) / 2, y: null });
    out.push(points[i]);
  }
  return out;
}
function lineChart(id, datasets, { yFmt = v => v, legend = null, stacked = false, x: opts_x = null } = {}) {
  const el = document.getElementById(id);
  if (!el || !window.Chart) return null;
  const opts = baseOpts(yFmt);
  if (stacked) { opts.scales.y.stacked = true; }
  datasets.forEach(ds => { ds.fill = stacked ? (ds.fill ?? "stack") : false; ds.pointRadius = 0; if (!ds.keepSpan) { ds.data = withGaps(ds.data); ds.spanGaps = false; } });
  if (opts_x) { opts.scales.x.min = opts_x[0]; opts.scales.x.max = opts_x[1]; }
  const ch = new Chart(el, { type: "line", data: { datasets }, options: opts });
  S.charts.push(ch);
  if (legend) {
    const lg = document.getElementById(legend);
    lg.innerHTML = datasets.map((ds, i) => `<span data-i="${i}"><i style="${ds.borderDash ? `background:repeating-linear-gradient(90deg,${ds.borderColor} 0 4px,transparent 4px 6px)` : `background:${ds.borderColor}`}"></i>${esc(ds.label)}</span>`).join("");
    lg.querySelectorAll("span").forEach(sp => sp.onclick = () => {
      const i = +sp.dataset.i; const vis = ch.isDatasetVisible(i); ch.setDatasetVisibility(i, !vis); sp.classList.toggle("off", vis); ch.update();
    });
  }
  return ch;
}

function drawTokenCharts(d, r) {
  if (!window.Chart) return;
  const snaps = [r.s0, ...r.inSnaps.filter(s => s !== r.s0)];
  const X = [r.s0.t * 1000, r.s1.t * 1000];
  lineChart("cPrice", [{ label: "Harga", data: snaps.filter(s => s.p).map(s => ({ x: s.t * 1000, y: s.p })), borderColor: COLORS[0] }], { yFmt: priceFmt, x: X });

  // flow per jam dari sampel
  const bins = {};
  const BIN = (r.t1 - r.t0) <= 6 * 3600 ? 600 : 3600;  // periode pendek: per 10 menit
  for (const e of r.ev) {
    const hb = Math.floor((e[0] - 1) / BIN) * BIN + BIN;
    const b = bins[hb] || (bins[hb] = [0, 0]);
    if (e[2] === 1) b[0] += e[4]; else b[1] += e[4];
  }
  const keys = Object.keys(bins).map(Number).sort((a, b) => a - b);
  const fo = baseOpts(v => usd(v));
  fo.scales.x.offset = true;
  const fl = new Chart(document.getElementById("cFlow"), {
    data: { datasets: [
      { type: "bar", label: "Beli", data: keys.map(k => ({ x: k * 1000, y: bins[k][0] })), backgroundColor: BUY, borderRadius: 3, barPercentage: 0.9, categoryPercentage: 0.9 },
      { type: "bar", label: "Jual", data: keys.map(k => ({ x: k * 1000, y: -bins[k][1] })), backgroundColor: SELL, borderRadius: 3, barPercentage: 0.9, categoryPercentage: 0.9 },
      { type: "line", label: "Net flow", data: keys.map(k => ({ x: k * 1000, y: bins[k][0] - bins[k][1] })), borderColor: "#e9ebef", borderWidth: 2, pointRadius: 2 },
    ] }, options: { ...fo, scales: { ...fo.scales, x: { ...fo.scales.x, stacked: true }, y: { ...fo.scales.y, stacked: false } } },
  });
  S.charts.push(fl);

  // kepemilikan top 20
  const sup = r.supply;
  const holders = r.holders;
  if (S.holderMode === "total") {
    lineChart("cHold", [
      { label: "Top 10", data: snaps.map(s => ({ x: s.t * 1000, y: s.top10 / (s.sup || sup) * 100 })), borderColor: COLORS[0] },
      { label: "Top 20", data: snaps.map(s => ({ x: s.t * 1000, y: s.top20 / (s.sup || sup) * 100 })), borderColor: COLORS[1] },
    ], { yFmt: v => pct(v, 2), legend: "holdLegend", x: X });
  } else if (S.holderMode === "stack") {
    const groups = [];
    holders.slice(0, 5).forEach((x, i) => groups.push({ label: `#${x.rank} ${short(d.W[x.wi])}`, ws: [x.k], c: COLORS[i] }));
    groups.push({ label: "#6–10", ws: holders.slice(5, 10).map(x => x.k), c: COLORS[5] });
    groups.push({ label: "#11–20", ws: holders.slice(10, 20).map(x => x.k), c: COLORS[6] });
    const ds = groups.filter(g => g.ws.length).map((g, i) => ({
      label: g.label, borderColor: g.c, backgroundColor: g.c + "cc", fill: i === 0 ? "origin" : "-1", borderWidth: 1,
      data: snaps.map(s => ({ x: s.t * 1000, y: g.ws.reduce((a, k) => a + (s.balMap[k] || 0), 0) / (s.sup || sup) * 100 })),
    }));
    lineChart("cHold", ds, { yFmt: v => pct(v, 2), legend: "holdLegend", stacked: true, x: X });
  } else {
    const ds = holders.map((x, i) => ({
      label: `#${x.rank} ${short(d.W[x.wi])}`,
      borderColor: i < 8 ? COLORS[i] : GRAY, borderWidth: i < 8 ? 2 : 1,
      data: snaps.map(s => { const b = s.balMap[x.k]; return { x: s.t * 1000, y: b === undefined ? null : b / (s.sup || sup) * 100 }; }),
      spanGaps: true,
    }));
    lineChart("cHold", ds, { yFmt: v => pct(v, 3), legend: "holdLegend", x: X });
  }

  // cakupan
  const cs = r.inSnaps.filter(s => s.cov);
  const co = baseOpts(v => nf(v, 0));
  co.plugins.legend = { display: true, labels: { color: "#9aa1ad", boxWidth: 10 } };
  const cc = new Chart(document.getElementById("cCov"), {
    data: { datasets: [
      { type: "bar", label: "Transaksi baru", data: cs.map(s => ({ x: s.t * 1000, y: s.cov.sigs })), backgroundColor: "#3a4150", borderRadius: 3 },
      { type: "bar", label: "Diambil detailnya", data: cs.map(s => ({ x: s.t * 1000, y: s.cov.fetched })), backgroundColor: COLORS[0], borderRadius: 3 },
    ] }, options: { ...co, scales: { ...co.scales, x: { ...co.scales.x, offset: true } } },
  });
  S.charts.push(cc);
}

// ---------- detail wallet ----------
async function openWallet(d, wi) {
  const k = String(wi), addr = d.W[wi];
  const p = d.pos[k] || {};
  const w = d.wal[k] || {};
  const sigs = await loadSigs(d.mint);
  const evIdx = [];
  d.ev.forEach((e, i) => { if (e[1] === wi) evIdx.push(i); });
  const txs = d.tx.map((t, i) => [t, i]).filter(([t]) => t[1] === wi || t[2] === wi);
  const sup = d.snaps.length ? d.snaps[d.snaps.length - 1].sup : 1;
  const cl = d.clusterOf[k] ? d.cl[d.clusterOf[k] - 1] : null;
  const f = w.f != null && w.f >= 0 ? d.W[w.f] : null;
  let h = `<h2 style="margin:0 0 4px"><span class="mono" style="font-size:15px">${addr}</span>${tagsFor(d, wi, { inc: p.inc })}</h2>
    <div class="links" style="margin-bottom:12px"><a href="https://solscan.io/account/${addr}" target="_blank" rel="noopener">Solscan</a><a href="https://gmgn.ai/sol/address/${addr}" target="_blank" rel="noopener">GMGN</a><a href="https://app.bubblemaps.io/sol/token/${d.mint}" target="_blank" rel="noopener">Bubblemaps token</a></div>
    <div class="kpis">
      ${kpi("Buy", p.b ? `${p.b}× ${usd(p.bu)}` : "–", p.bt ? tok(p.bt) + " token" : "")}
      ${kpi("Sell", p.s ? `${p.s}× ${usd(p.su)}` : "–", p.st ? tok(p.st) + " token" : "")}
      ${kpi("Avg buy", p.avg ? priceFmt(p.avg) : "–", p.avg ? "MC setara " + usd(p.avg * sup) : "")}
      ${kpi("Realized", p.b || p.s ? usd(p.r, true) : "–", "", p.r)}
      ${kpi("Unrealized", p.u != null && p.avg ? usd(p.u, true) : "–", "", p.u)}
      ${kpi("Umur wallet", w.first ? age(Date.now() / 1000 - w.first) : w.ntx >= 100 ? "lama (≥100 tx)" : "–", f ? `dana awal dari ${short(f)}${w.funder_svc ? " (exchange)" : ""}` : "")}
    </div>
    ${cl ? `<p class="sub">Cluster #${d.clusterOf[k]}: ${cl.m.length} wallet (${esc(cl.why.join(", "))}).</p>` : ""}
    ${p.inc ? `<p class="sub">⚠ Saldo sekarang lebih besar dari token yang tercatat dibeli/diterima. Pembelian sebelum monitoring dimulai belum tercatat, jadi PnL hanya perkiraan.</p>` : ""}
    <section class="card"><h2>Saldo (% supply) dari waktu ke waktu</h2><div class="chart" style="height:220px"><canvas id="cWal"></canvas></div></section>
    <section class="card"><h2>Transaksi tercatat</h2><div class="scroll" style="max-height:360px;overflow-y:auto"><table><tr><th class="l">Waktu</th><th class="l">Jenis</th><th>Token</th><th>USD</th><th>Harga</th><th>MC setara</th><th>Saldo setelah</th><th class="l">Tx</th></tr>`;
  const rows = [];
  for (const i of evIdx) { const e = d.ev[i]; rows.push([e[0], `<td class="l ${e[2] === 1 ? "up" : "down"}">${e[2] === 1 ? "Beli" : "Jual"}${e[6] >= 0 ? ` <span class="muted">(dibayari ${short(d.W[e[6]])})</span>` : ""}</td><td>${tok(e[3])}</td><td>${usd(e[4])}${e[7] ? "*" : ""}</td><td>${priceFmt(e[4] / e[3])}</td><td>${usd(e[4] / e[3] * sup)}</td><td>${tok(e[5])}</td>`, sigs.ev[i]]); }
  for (const [t, i] of txs) rows.push([t[0], `<td class="l">${t[1] === wi ? "Kirim ke " + short(d.W[t[2]]) : "Terima dari " + short(d.W[t[1]])}</td><td>${tok(t[3])}</td><td>–</td><td>–</td><td>–</td><td>–</td>`, sigs.tx[i]]);
  rows.sort((a, b) => b[0] - a[0]);
  h += rows.map(r => `<tr><td class="l">${tfmt(r[0])}</td>${r[1]}<td class="l">${r[2] ? `<a href="https://solscan.io/tx/${r[2]}" target="_blank" rel="noopener">${r[2].slice(0, 8)}…</a>` : ""}</td></tr>`).join("") || `<tr><td colspan="8" class="l muted">Belum ada transaksi tercatat untuk wallet ini.</td></tr>`;
  h += `</table></div><p class="sub">* nilai USD dari harga pasar saat data diambil.</p></section>`;
  document.getElementById("modalBody").innerHTML = h;
  document.getElementById("modal").hidden = false;
  const data = d.snaps.map(s => ({ x: s.t * 1000, y: s.balMap[k] === undefined ? null : s.balMap[k] / (s.sup || sup) * 100 }));
  lineChart("cWal", [{ label: "% supply", data, borderColor: COLORS[0], spanGaps: true }], { yFmt: v => pct(v, 3) });
}

// ---------- kontrol ----------
function setupControls() {
  document.querySelectorAll("#presets button").forEach(b => b.onclick = () => {
    S.hours = +b.dataset.h; S.range = null;
    document.querySelectorAll("#presets button").forEach(x => x.classList.toggle("on", x === b));
    document.getElementById("customH").value = "";
    saveState(); render();
  });
  document.getElementById("applyRange").onclick = () => {
    const h = +document.getElementById("customH").value;
    const f = document.getElementById("from").value, t = document.getElementById("to").value;
    if (f) {
      const from = Date.parse(f) / 1000, to = t ? Date.parse(t) / 1000 : Date.now() / 1000;
      if (to > from) { S.range = { from, to }; }
    } else if (h > 0) { S.hours = h; S.range = null; }
    document.querySelectorAll("#presets button").forEach(x => x.classList.toggle("on", !S.range && +x.dataset.h === S.hours));
    saveState(); render();
  };
  document.getElementById("customH").addEventListener("keydown", e => { if (e.key === "Enter") document.getElementById("applyRange").click(); });
  document.getElementById("tabs").onclick = e => { const b = e.target.closest("button"); if (b) { S.tab = b.dataset.tab; saveState(); render(); } };
  document.getElementById("modalClose").onclick = () => document.getElementById("modal").hidden = true;
  document.getElementById("modal").onclick = e => { if (e.target.id === "modal") e.currentTarget.hidden = true; };
  document.addEventListener("keydown", e => { if (e.key === "Escape") document.getElementById("modal").hidden = true; });
  document.getElementById("view").addEventListener("click", e => {
    const el = e.target.closest("[data-w]");
    if (el) { const d = S.tokens[S.tab]; if (d) openWallet(d, +el.dataset.w); }
  });
}
function saveState() {
  const q = new URLSearchParams();
  q.set("tab", S.tab);
  if (S.range) { q.set("from", Math.round(S.range.from)); q.set("to", Math.round(S.range.to)); } else q.set("h", S.hours);
  try { history.replaceState(null, "", "#" + q.toString()); } catch (e) { /* abaikan */ }
}
function readState() {
  const q = new URLSearchParams(location.hash.slice(1));
  if (q.get("tab")) S.tab = q.get("tab");
  if (q.get("h")) S.hours = +q.get("h");
  if (q.get("from")) S.range = { from: +q.get("from"), to: +q.get("to") || Date.now() / 1000 };
  document.querySelectorAll("#presets button").forEach(x => x.classList.toggle("on", !S.range && +x.dataset.h === S.hours));
}

async function refresh() {
  try {
    const before = S.index && S.index.built;
    await loadIndex();
    if (before && before === S.index.built) return;
    S.tokens = {}; S.sigs = {};
    renderHeader();
    if (document.getElementById("modal").hidden) render();
  } catch (e) { console.warn(e); }
}

(async function main() {
  readState();
  setupControls();
  try {
    await loadIndex();
  } catch (e) {
    document.getElementById("view").innerHTML = `<div class="empty">Data belum tersedia. Tunggu GitHub Actions jalan pertama kali (lihat tab Actions di repo).</div>`;
    return;
  }
  if (S.tab !== "overview" && !S.index.tokens.some(t => t.mint === S.tab)) S.tab = "overview";
  renderHeader();
  render();
  setInterval(() => { if (document.getElementById("autoRefresh").checked) refresh(); }, 5 * 60 * 1000);
})();
