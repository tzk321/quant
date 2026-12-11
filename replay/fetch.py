#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""拉上个月（默认 2026-11-01~2026-11-30）所有票的 5 分钟 K 线 + 日 K，落到 data/。

为什么是 5 分钟：东财 klt=5 支持 beg/end 历史区间（实测 11 月 21 天 × 48 根全齐），
klt=1 只能拿当天（东财 lmt 上限 240 根），baostock 的 1 分钟对本容器返回 10004012，
新浪 scale=1 只给 1023 根 ≈ 4 天。所以「秒级」历史免费拿不到，5 分钟是极限。

用法：
  python3 fetch.py                 # 用默认池（所有 profile universe 并集）
  python3 fetch.py --dates 20261101 20261130
"""
import argparse
import json
import os
import sys
import time
import urllib.request
from qvcore.paths import PAPER, SIM as SIM_DIR

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "data")
SIM = str(SIM_DIR)
UA = {"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"}

sys.path.insert(0, SIM)


def secid(code):
    return ("1." if str(code)[0] in "56" else "0.") + str(code)


def _get(url, tries=3):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            time.sleep(0.5 + i * 0.6)
    raise last


def em_kline(code, klt, beg, end):
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get"
           "?secid=%s&klt=%d&fqt=1&beg=%s&end=%s&lmt=0"
           "&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56" % (secid(code), klt, beg, end))
    j = json.loads(_get(url))
    d = j.get("data") or {}
    out = []
    for row in (d.get("klines") or []):
        p = row.split(",")
        try:
            out.append({"date": p[0], "open": float(p[1]), "close": float(p[2]),
                        "high": float(p[3]), "low": float(p[4]), "vol": float(p[5])})
        except Exception:
            continue
    return {"code": str(code), "name": d.get("name") or "", "klines": out}


def bs_daily(codes, start, end):
    """baostock 日 K（复权前），一次登录拉全池"""
    import baostock as bs
    bs.login()
    res = {}
    for c in codes:
        c = str(c)
        sym = ("sh." if c[0] in "56" else "sz.") + c
        rs = bs.query_history_k_data_plus(
            sym, "date,open,high,low,close,volume,amount",
            start_date=start, end_date=end, frequency="d", adjustflag="2")
        rows = []
        while rs.next():
            r = rs.get_row_data()
            try:
                rows.append({"date": r[0], "open": float(r[1]), "high": float(r[2]),
                             "low": float(r[3]), "close": float(r[4]),
                             "vol": float(r[5] or 0)})
            except Exception:
                continue
        res[c] = rows
        print("  daily", c, len(rows))
    bs.logout()
    return res


def pool():
    codes = set()
    prof_dir = os.path.join(SIM, "profiles")
    for f in os.listdir(prof_dir):
        if not f.endswith(".json") or ".bak" in f:
            continue
        try:
            d = json.load(open(os.path.join(prof_dir, f), encoding="utf-8"))
            codes |= set(map(str, d.get("universe") or []))
        except Exception:
            pass
    # 加权池：月度选股名单 + 组合计划里的票（size / combo 重放要用）
    for f in (str(PAPER / "picks-size.json"), str(PAPER / "combo-plan.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for x in (d.get("picks") or []):
            if x.get("code"):
                codes.add(str(x["code"]))
        for leg in (d.get("legs") or {}).values():
            for o in (leg.get("orders") or []):
                if o.get("code"):
                    codes.add(str(o["code"]))
    for f in ("bot-config.json", "aggr-config.json"):
        try:
            d = json.load(open(os.path.join(SIM, f), encoding="utf-8"))
            codes |= set(map(str, d.get("universe") or []))
        except Exception:
            pass
    return sorted(c for c in codes if c.isdigit() and len(c) == 6)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates", nargs=2, default=["20261101", "20261130"])
    ap.add_argument("--codes", nargs="*")
    a = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)
    codes = a.codes or pool()
    beg, end = a.dates
    print("pool", len(codes), "range", beg, end)

    five = {}
    for c in codes:
        try:
            r = em_kline(c, 5, beg, end)
            five[c] = r
            print("  5m", c, len(r["klines"]), r["name"])
        except Exception as e:
            print("  5m", c, "FAIL", e)
        time.sleep(0.15)
    json.dump(five, open(os.path.join(DATA, "k5.json"), "w"), ensure_ascii=False)

    start = "%s-%s-%s" % (beg[:4], beg[4:6], beg[6:])
    endd = "%s-%s-%s" % (end[:4], end[4:6], end[6:])
    # 日 K 多拉 450 天，给 ma60 / breadth 留历史
    from datetime import date, timedelta
    back = (date.fromisoformat(start) - timedelta(days=700)).isoformat()
    daily = bs_daily(codes, back, endd)
    json.dump(daily, open(os.path.join(DATA, "daily.json"), "w"), ensure_ascii=False)
    print("done ->", DATA)


if __name__ == "__main__":
    main()
