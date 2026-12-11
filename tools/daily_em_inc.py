#!/usr/bin/env python3
"""东财批量行情增量（替代 Baostock 逐只）。收盘后跑，一次 80 只。"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import gzip
import json
import sys
import time
import urllib.request
from pathlib import Path

from qvcore.paths import DATA
DAILY = DATA / "all_daily_bs"
TODAY = time.strftime("%Y-%m-%d")
FIELDS = "f2,f3,f5,f6,f8,f12,f15,f16,f17,f18"


def secid(c):
    return ("1." if c[0] in "69" else "0.") + c


def pref(c):
    return "sh" if c[0] in "69" else "sz"


def fetch(batch):
    ids = ",".join(secid(c) for c in batch)
    url = ("https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&secids=" + ids +
           "&fields=" + FIELDS)
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
    with urllib.request.urlopen(req, timeout=20) as r:
        j = json.loads(r.read())
    return (j.get("data") or {}).get("diff") or []


def append(code, row):
    f = DAILY / f"{code}.{pref(code)}.csv.gz"
    if not f.exists():
        return False
    line = ",".join(str(v) for v in row) + "\r\n"
    with gzip.open(f, "ab") as g:
        g.write(line.encode())
    return True


def main(dry=False, limit=0):
    idx = json.loads((DATA / "last_dates.json").read_text())
    todo = [c for c, d in idx.items() if d < TODAY]
    if limit:
        todo = todo[:limit]
    print(f"todo {len(todo)} today {TODAY}", flush=True)
    ok = fail = 0
    for i in range(0, len(todo), 80):
        batch = todo[i:i + 80]
        try:
            diff = fetch(batch)
        except Exception as e:
            print("batch err", i, e, flush=True)
            time.sleep(1.5)
            continue
        for d in diff:
            c = str(d.get("f12", "")).zfill(6)
            if c not in idx:
                continue
            try:
                close = float(d["f2"]); op = float(d["f17"]); hi = float(d["f15"])
                lo = float(d["f16"]); pre = float(d["f18"]); pct = float(d["f3"])
                vol = float(d["f5"]) * 100; amt = float(d["f6"]); turn = float(d["f8"])
            except Exception:
                fail += 1
                continue
            if not (close > 0 and op > 0):
                fail += 1
                continue
            row = [TODAY, f"{pref(c)}.{c}", f"{op:.4f}", f"{hi:.4f}", f"{lo:.4f}",
                   f"{close:.4f}", f"{pre:.4f}", int(vol), f"{amt:.4f}",
                   f"{turn:.6f}", 1, f"{pct:.6f}", 1 if "ST" in str(d.get("f14", "")) else 0]
            if not dry:
                append(c, row)
            idx[c] = TODAY
            ok += 1
        if i % 800 == 0:
            print(f"{i}/{len(todo)} ok={ok} fail={fail}", flush=True)
        time.sleep(0.15)
    if not dry:
        (DATA / "last_dates.json").write_text(json.dumps(idx, ensure_ascii=False))
    print(f"DONE ok={ok} fail={fail}", flush=True)


if __name__ == "__main__":
    dry = "--dry" in sys.argv
    lim = 0
    for a in sys.argv[1:]:
        if a.startswith("--limit="):
            lim = int(a.split("=")[1])
    main(dry=dry, limit=lim)
