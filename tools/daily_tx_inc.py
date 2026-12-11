#!/usr/bin/env python3
"""腾讯批量行情增量（东财限流时的替代）。收盘后跑。"""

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


def pref(c):
    return "sh" if c[0] in "69" else "sz"


def fetch(batch):
    q = ",".join(pref(c) + c for c in batch)
    url = "https://qt.gtimg.cn/q=" + q
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "Referer": "https://gu.qq.com/"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("gbk", "ignore")


def append(code, row):
    f = DAILY / f"{code}.{pref(code)}.csv.gz"
    if not f.exists():
        return False
    with gzip.open(f, "ab") as g:
        g.write((",".join(str(v) for v in row) + "\r\n").encode())
    return True


def parse(text):
    out = []
    for line in text.split(";"):
        line = line.strip()
        if not line.startswith("v_") or "=" not in line:
            continue
        body = line.split("=", 1)[1].strip().strip('"')
        p = body.split("~")
        if len(p) < 46:
            continue
        try:
            code = p[2].zfill(6)
            close = float(p[3]); pre = float(p[4]); op = float(p[5])
            ts = p[30]; pct = float(p[32]); hi = float(p[33]); lo = float(p[34])
            vol = float(p[6]) * 100; amt = float(p[37]) * 10000; turn = float(p[38])
        except Exception:
            continue
        if not (close > 0 and op > 0) or not ts.startswith(TODAY.replace("-", "")):
            continue
        out.append((code, [TODAY, f"{pref(code)}.{code}", f"{op:.4f}", f"{hi:.4f}",
                           f"{lo:.4f}", f"{close:.4f}", f"{pre:.4f}", int(vol),
                           f"{amt:.4f}", f"{turn:.6f}", 1, f"{pct:.6f}",
                           1 if "ST" in p[1] else 0]))
    return out


def main(dry=False, limit=0):
    idx = json.loads((DATA / "last_dates.json").read_text())
    todo = [c for c, d in idx.items() if d < TODAY]
    if limit:
        todo = todo[:limit]
    print(f"todo {len(todo)} today {TODAY}", flush=True)
    ok = fail = 0
    for i in range(0, len(todo), 60):
        batch = todo[i:i + 60]
        try:
            txt = fetch(batch)
        except Exception as e:
            print("batch err", i, type(e).__name__, e, flush=True)
            time.sleep(1)
            continue
        for code, row in parse(txt):
            if code not in idx:
                continue
            if not dry:
                append(code, row)
            idx[code] = TODAY
            ok += 1
        if i % 1200 == 0:
            print(f"{i}/{len(todo)} ok={ok}", flush=True)
        time.sleep(0.08)
    if not dry:
        (DATA / "last_dates.json").write_text(json.dumps(idx, ensure_ascii=False))
    print(f"DONE ok={ok} fail={fail}", flush=True)


if __name__ == "__main__":
    main(dry="--dry" in sys.argv,
         limit=next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--limit=")), 0))
