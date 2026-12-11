#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rev5d 实盘信号：全市场最近 LB=5 个交易日跌幅最惨的 N=20 只。

与回测 qvstrategies/rev5d.py 同一口径：
- 用后复权价 AC 算 5 日收益
- 剔除 ST(isST=1)、停牌(tradestatus!=1)、RAW<1.0、上市不足 250 日
- 取最跌的 20 只，次日开盘买，持有 5 个交易日

输出 $QV_ROOT/paper/rev5-picks.json：
  {asof, signal_date, trade_date, n, lb, hold, codes:[{code,name}], universe_size}
"""
import json
import os
import pickle
import sys
import time
from pathlib import Path
from qvcore.paths import ROOT, DATA as DATA_DIR, PAPER, CACHE as CACHE_DIR

import numpy as np

QV = str(ROOT)
DATA = DATA_DIR
CACHE = CACHE_DIR
import hashlib as _hl
PK = CACHE / f"daily_all_v3_{_hl.md5(str(DATA).encode()).hexdigest()[:8]}.pkl"
OUT = PAPER / "rev5-picks.json"

N = 10
LB = 5
HOLD = 5


def names():
    """从 fin 最新一期拿名字"""
    fin = sorted((DATA / "fin").glob("*.csv.gz"))
    if not fin:
        return {}
    import pandas as pd
    df = pd.read_csv(fin[-1], usecols=lambda c: c in ("SECURITY_CODE", "SECURITY_NAME_ABBR"))
    df = df.dropna(subset=["SECURITY_CODE"])
    df["code"] = df["SECURITY_CODE"].astype(str).str.zfill(6)
    return dict(zip(df["code"], df["SECURITY_NAME_ABBR"].astype(str)))


def main():
    t0 = time.time()
    if not PK.exists():
        sys.exit("没有 pool 缓存 %s，先跑 quant factor 生成" % PK)
    with open(PK, "rb") as f:
        pool = pickle.load(f)

    # 交易日历：所有票日期并集（最近 40 个足够算 5 日收益）
    alld = sorted({d for df in pool.values() for d in df["date"]})
    cal = alld[-40:]
    pos = {d: i for i, d in enumerate(cal)}
    T = len(cal)

    codes = sorted(pool)
    Nc = len(codes)
    AC = np.full((T, Nc), np.nan, np.float64)
    RAW = np.full((T, Nc), np.nan, np.float64)
    OP = np.full((T, Nc), np.nan, np.float64)
    ST = np.ones((T, Nc), np.int8)
    TS = np.zeros((T, Nc), np.int8)
    AGE = np.zeros((T, Nc), np.int32)

    for j, c in enumerate(codes):
        d = pool[c]
        p = d["date"].map(pos).to_numpy()
        ok = ~np.isnan(p)
        if not ok.any():
            continue
        pp = p[ok].astype(np.int64)
        d = d.loc[ok]
        AC[pp, j] = d["ac"].to_numpy()
        RAW[pp, j] = d["close"].to_numpy()
        OP[pp, j] = d["ao"].to_numpy()
        ST[pp, j] = d["isST"].fillna(1).to_numpy().astype(np.int8)
        TS[pp, j] = d["tradestatus"].fillna(0).to_numpy().astype(np.int8)
        AGE[pp, j] = d["age"].to_numpy()

    t = T - 1
    with np.errstate(invalid="ignore", divide="ignore"):
        rev = AC[t] / AC[t - LB] - 1.0
    elig = (ST[t] == 0) & (TS[t] == 1) & (RAW[t] >= 1.0) & (AGE[t] >= 250)
    ok = elig & np.isfinite(rev)
    idx = np.flatnonzero(ok)
    if idx.size < N:
        sys.exit("合格票不足：%d" % idx.size)
    order = idx[np.argsort(rev[idx], kind="stable")][:N]

    nm = names()
    picks = [{"code": codes[j], "name": nm.get(codes[j], ""), "rev5": round(float(rev[j]) * 100, 2)}
             for j in order]
    out = {
        "asof": str(cal[t]),
        "signal_date": str(cal[t]),
        "trade_date": None,          # 次日开盘执行，由 bot 填
        "n": N, "lb": LB, "hold": HOLD,
        "universe_size": int(idx.size),
        "codes": picks,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed": round(time.time() - t0, 1),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("信号日", out["asof"], "合格", idx.size, "只")
    for p in picks:
        print("  %s %-8s %+6.2f%%" % (p["code"], p["name"], p["rev5"]))
    print("->", OUT, out["elapsed"], "s")


if __name__ == "__main__":
    main()
