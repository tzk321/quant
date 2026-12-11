"""每日运维：数据 QC + 5 分钟增量 + 纸上账本。

  qv.py daily --dry     只检查，不抓
  qv.py daily           抓当日 5 分钟增量并记录

不用代理（sblinux 上 7890 会掐 TLS）。
"""
import csv
import json
import time
from pathlib import Path

import pandas as pd

from qvcore.core import DATA
from qvcore import data as D

LEDGER = Path(__file__).resolve().parent / "ledger.csv"
MINUTE_DIR = DATA / "minute" / "adj"


def _log(msg):
    print(time.strftime("[%H:%M:%S]"), msg, flush=True)


def _last_date(code):
    d0 = MINUTE_DIR / code
    if not d0.is_dir():
        return None
    fs = sorted(d0.glob("*.csv.gz"))
    if not fs:
        return None
    try:
        d = pd.read_csv(fs[-1], usecols=["date"])
        return pd.Timestamp(d["date"].iloc[-1]) if len(d) else None
    except Exception:
        return None


def fetch_minute_today(codes=None, dry=False, budget=0):
    """BaoStock 5 分钟增量：从每只票最后日期+1 抓到今天（补跑不漏）。"""
    codes = codes or D.minute_codes()
    if budget:
        codes = codes[:budget]
    if dry:
        _log(f"dry：计划补 {len(codes)} 只的 5 分钟")
        return 0, 0
    import baostock as bs

    lg = bs.login()
    if lg.error_code != "0":
        _log(f"baostock 登录失败 {lg.error_msg}")
        return 0, len(codes)
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    ok = fail = 0
    for i, code in enumerate(codes, 1):
        last = _last_date(code)
        start = (last + pd.Timedelta(days=1)).strftime("%Y-%m-%d") if last else \
            (pd.Timestamp.now() - pd.Timedelta(days=14)).strftime("%Y-%m-%d")
        if start > today:
            ok += 1
            continue
        bs_code = ("sh." if code.startswith(("6", "5", "9")) else "sz.") + code
        rs = bs.query_history_k_data_plus(
            bs_code, "date,time,open,high,low,close,volume,amount",
            start_date=start, end_date=today, frequency="5", adjustflag="2")
        rows = []
        while rs.error_code == "0" and rs.next():
            rows.append(rs.get_row_data())
        if rows:
            f = MINUTE_DIR / code / f"{pd.Timestamp.now().year}.csv.gz"
            cols = ["date", "time", "open", "high", "low", "close", "volume", "amount"]
            new = pd.DataFrame(rows, columns=cols)
            for c in ("open", "high", "low", "close", "volume", "amount"):
                new[c] = pd.to_numeric(new[c], errors="coerce")
            if f.exists():
                old = pd.read_csv(f)
                old = old[old["date"] != today]
                allx = pd.concat([old[cols], new[cols]])
            else:
                allx = new[cols]
            allx = allx.drop_duplicates(["date", "time"]).sort_values(["date", "time"])
            allx.to_csv(f, index=False, compression="gzip")
            ok += 1
        else:
            fail += 1
        if i % 50 == 0:
            _log(f"{i}/{len(codes)} ok={ok} fail={fail}")
    bs.logout()
    return ok, fail


def run(dry=False, budget=0):
    _log("== 日线新鲜度 ==")
    fr = D.freshness()
    print(json.dumps(fr, ensure_ascii=False, indent=1))

    _log("== 5 分钟 ==")
    codes = D.minute_codes()
    last = []
    for c in codes[:200]:
        f = MINUTE_DIR / c / f"{pd.Timestamp.now().year}.csv.gz"
        try:
            d = pd.read_csv(f, usecols=["time"])
            if len(d):
                last.append(pd.to_datetime(d["time"].astype(str).str[:14], format="%Y%m%d%H%M%S").iloc[-1])
        except Exception:
            pass
    if last:
        s = pd.Series(last)
        print(json.dumps({"codes": len(codes), "sampled": len(last),
                          "median_last": str(s.median()), "max_last": str(s.max())},
                         ensure_ascii=False, indent=1))

    ok, fail = fetch_minute_today(codes, dry=dry, budget=budget)
    _log(f"5 分钟增量 ok={ok} fail={fail}")

    row = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "daily_latest": fr.get("latest"),
        "daily_stale": fr.get("stale_count"),
        "minute_codes": len(codes),
        "minute_ok": ok,
        "minute_fail": fail,
        "dry": bool(dry),
    }
    new = not LEDGER.exists()
    with LEDGER.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)
    _log(f"账本 → {LEDGER}")
    return 0
