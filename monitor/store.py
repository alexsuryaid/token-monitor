"""Penyimpanan data di repo: JSON/JSONL kecil yang ramah git."""
import json
import os
import time
from datetime import datetime, timezone

ROOT = os.environ.get("TM_DATA_DIR", "data")


def p(*parts):
    return os.path.join(ROOT, *parts)


def load_json(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, path)


def append_jsonl(path, rows):
    if not rows:
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        for r in rows:
            f.write(json.dumps(r, separators=(",", ":")) + "\n")


def read_jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def token_state_path(mint):
    return p("tokens", mint, "state.json")


def snapshots_path(mint, ts):
    return p("tokens", mint, "snapshots", day(ts)[:7] + ".jsonl")


def events_path(mint, ts):
    return p("tokens", mint, "events", day(ts) + ".jsonl")


def read_range(mint, kind, since_ts):
    """Baca semua baris snapshots/events sejak since_ts."""
    d = p("tokens", mint, kind)
    if not os.path.isdir(d):
        return []
    cutoff = day(since_ts)
    rows = []
    for name in sorted(os.listdir(d)):
        key = name.split(".")[0]
        if kind == "snapshots" and key < cutoff[:7]:
            continue
        if kind == "events" and key < cutoff:
            continue
        rows.extend(read_jsonl(os.path.join(d, name)))
    return [r for r in rows if (r.get("t") or 0) >= since_ts]


def prune(mint, keep_days):
    cutoff = day(time.time() - keep_days * 86400)
    for kind, n in (("events", 10), ("snapshots", 7)):
        d = p("tokens", mint, kind)
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            if name.split(".")[0] < cutoff[:n]:
                os.remove(os.path.join(d, name))
