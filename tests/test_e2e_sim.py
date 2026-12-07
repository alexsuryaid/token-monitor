import json
import os
import subprocess
import sys


def test_simulated_pipeline(tmp_path):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = tmp_path / "sim"
    r = subprocess.run([sys.executable, os.path.join(root, "scripts", "simulate.py"), "--hours", "10", "--out", str(out),
                        "--budget", "300"], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout + r.stderr
    idx = json.load(open(out / "site" / "data" / "index.json"))
    assert len(idx["tokens"]) == 3 and all(not t.get("pending") for t in idx["tokens"])
    credits = json.load(open(out / "data" / "credits.json"))
    assert all(run["used"] <= run["budget"] for run in credits["runs"])
    d = json.load(open(out / "site" / "data" / (idx["tokens"][0]["mint"] + ".json")))
    assert len(d["snaps"]) >= 9
    assert d["ev"], "harus ada swap"
    roles = {r for rs in d["roles"].values() for r in rs}
    assert {"dev", "sniper", "bundler"} <= roles
    assert d["cl"], "cluster funder sama harus terdeteksi"
    assert any(w.get("fresh") for w in d["wal"].values())
    # sampling aktif saat budget kecil
    assert any((s.get("cov") or {}).get("sampled") for s in d["snaps"])
