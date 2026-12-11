#!/usr/bin/env python3
"""全市场日线增量（Baostock）：从每只票最后日期+1 补到今天，重写 csv.gz。

  python3 daily_bs_inc.py --dry
  python3 daily_bs_inc.py --budget 20
  python3 daily_bs_inc.py
"""

import sys as _sys
from pathlib import Path as _Path

# 脚本现在住在 tools/ 子目录，从任意 cwd 直接运行时也要能 import qvcore / qvstrategies
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))
import argparse
import datetime
import gzip
import json
import os
import time
from pathlib import Path
from qvcore.paths import DATA


DAILY = DATA / "all_daily_bs"
IDX = DATA / "last_dates.json"
FIELDS = "date,code,open,high,low,close,preclose,volume,amount,turn,tradestatus,pctChg,isST"
PREFIX = ("60", "00", "30", "68")


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def build_index(force=False):
    if IDX.exists() and not force:
        return json.loads(IDX.read_text())
    out = {}
    files = list(DAILY.glob("*.csv.gz"))
    for i, f in enumerate(files, 1):
        code = f.name.split(".")[0]
        if not code.startswith(PREFIX):
            continue
        try:
            with gzip.open(f, "rt") as fh:
                last = None
                for line in fh:
                    last = line
            if last:
                out[code] = last.split(",")[0]
        except Exception:
            pass
        if i % 2000 == 0:
            log("scan", i, "/", len(files))
    IDX.write_text(json.dumps(out))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--budget", type=int, default=0)
    ap.add_argument("--force-index", action="store_true")
    a = ap.parse_args()

    today = datetime.date.today().isoformat()
    idx = build_index(a.force_index)
    todo = sorted((c, d) for c, d in idx.items() if d < today)
    if a.budget:
        todo = todo[:a.budget]
    log("codes", len(idx), "todo", len(todo), "today", today)
    if a.dry or not todo:
        return

    import baostock as bs
    lg = bs.login()
    if lg.error_code != "0":
        raise SystemExit("login failed: " + lg.error_msg)
    ok = fail = 0
    for i, (code, last) in enumerate(todo, 1):
        start = (datetime.date.fromisoformat(last) + datetime.timedelta(days=1)).isoformat()
        ex = "sh" if code.startswith(("6", "9")) else "sz"
        rs = bs.query_history_k_data_plus(ex + "." + code, FIELDS, start_date=start,
                                          end_date=today, frequency="d", adjustflag="3")
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        if not rows:
            ok += 1
            continue
        f = DAILY / f"{code}.csv.gz"
        try:
            with gzip.open(f, "rt") as fh:
                old = fh.read()
            if not old.endswith("\n"):
                old += "\n"
            with gzip.open(f, "wt") as fh:
                fh.write(old + "".join(",".join(r) + "\n" for r in rows))
            idx[code] = rows[-1][0]
            ok += 1
        except Exception as e:
            fail += 1
            log("bad", code, repr(e)[:80])
        if i % 200 == 0:
            log(f"{i}/{len(todo)} ok={ok} fail={fail}")
            IDX.write_text(json.dumps(idx))
    bs.logout()
    IDX.write_text(json.dumps(idx))
    log("done ok=%d fail=%d" % (ok, fail))


if __name__ == "__main__":
    main()
