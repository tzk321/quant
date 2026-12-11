#!/usr/bin/env python3
"""BRIEF27 · 日频短期反转（rev5，N=20，持有 5 日，5 组滚动）。"""
import json
import time

import numpy as np
import pandas as pd

from qvcore.core import metrics, save_run
from qvstrategies.factor import _panel, load_pool


def run(N=20, LB=5, HOLD=5, start="2020-12-01", end="2026-12-04",
        buy=0.00045, sell=0.00045, stamp=0.0005):
    t0 = time.time()
    pool = load_pool()
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    T = len(cal)

    r = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    elig = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)

    # 每日信号（t 日收盘算，t+1 开盘执行）
    sig = {}
    for t in range(LB, T):
        with np.errstate(invalid="ignore", divide="ignore"):
            rev = AC[t].astype(np.float64) / AC[t - LB].astype(np.float64) - 1.0
        ok = elig[t] & np.isfinite(rev) & np.isfinite(OP[t])
        idx = np.flatnonzero(ok)
        if idx.size < N:
            continue
        order = idx[np.argsort(rev[idx], kind="stable")][:N]
        sig[t] = order.tolist()

    br = np.full(T, np.nan)
    for t in range(1, T):
        m = elig[t] & np.isfinite(r[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(r[t][m]))
    bench = pd.Series(np.cumprod(1 + np.nan_to_num(br)), index=cal)

    nav = 1.0
    navs = {cal[0]: 1.0}
    groups = []          # {cols, start}
    wps = 1.0 / HOLD     # 每组权重（满仓时）
    rows = []
    for t in range(LB + 1, T):
        day_ret = []
        # 1) 到期组：t 开盘卖，最后一段收益 = OP[t]/AC[t-1]
        still = []
        for g in groups:
            if t - g["start"] >= HOLD:
                c = g["cols"]
                last = OP[t, c].astype(np.float64) / AC[t - 1, c].astype(np.float64) - 1.0
                okc = np.isfinite(last)
                if okc.sum():
                    day_ret.append(float(np.nanmean(last[okc])))
                    nav *= (1 - wps * (sell + stamp))
            else:
                still.append(g)
        groups = still
        # 2) 新组：t 开盘买（信号来自 t-1）
        cols = sig.get(t - 1)
        if cols:
            c = np.array(cols)
            px = OP[t, c].astype(np.float64)
            cur = AC[t, c].astype(np.float64)
            with np.errstate(invalid="ignore", divide="ignore"):
                first = cur / px - 1.0
            okc = np.isfinite(first) & (px > 0)
            if okc.sum() >= N // 2:
                groups.append({"cols": c[okc].tolist(), "start": t})
                day_ret.append(float(np.nanmean(first[okc])))
                nav *= (1 - wps * buy)
            else:
                groups.append({"cols": [], "start": t})
        # 3) 老组逐日收益
        for g in groups:
            if g["start"] == t or not g["cols"]:
                continue
            c = g["cols"]
            rr = r[t, c]
            okc = np.isfinite(rr)
            if okc.sum():
                day_ret.append(float(np.nanmean(rr[okc])))
        if day_ret:
            nav *= (1 + float(np.nanmean(day_ret)))
        navs[cal[t]] = nav
        rows.append({"date": str(cal[t].date()), "groups": sum(1 for g in groups if g["cols"]),
                     "nav": round(nav, 6)})

    s = pd.Series(navs)
    ms = metrics(s)
    bser = bench.reindex(s.index)
    bser = bser / bser.iloc[0]
    mb = metrics(bser)
    by = {}
    for y in sorted({d.year for d in s.index}):
        a, b = s[s.index.year == y], bser[bser.index.year == y]
        if len(a) > 1:
            by[y] = round(float((a.iloc[-1] / a.iloc[0]) - (b.iloc[-1] / b.iloc[0])) * 100, 2)
    pos_years = sum(1 for v in by.values() if v > 0)
    summary = {
        "strategy": f"rev5d N={N} HOLD={HOLD} LB={LB}",
        "params": {"N": N, "LB": LB, "HOLD": HOLD, "cost": "4.5+4.5+5bp 按换手"},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "by_year_excess_pp": by,
        "pos_years": f"{pos_years}/{len(by)}",
        "verdict": {
            "excess>=5pp": (ms["cagr"] - mb["cagr"]) >= 0.05,
            "sharpe>1.0": ms["sharpe"] > 1.0,
            "maxdd>-30%": ms["maxdd"] > -0.30,
            ">=4/6 years": pos_years >= 4,
        },
        "elapsed": round(time.time() - t0, 1),
    }
    d = save_run("rev5d", summary, trades=pd.DataFrame(rows[-200:]), nav=s)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("run:", d)
    return summary


if __name__ == "__main__":
    run()
