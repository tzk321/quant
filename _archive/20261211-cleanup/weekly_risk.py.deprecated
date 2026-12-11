#!/usr/bin/env python3
"""BRIEF30 · size 选股（月频） + 周频趋势风控（每周最后交易日判定，下周生效）。"""
import json
import time

import numpy as np
import pandas as pd

from qvcore.core import metrics, period_cost, save_run
from qvstrategies.factor import _panel, load_pool


def run(holdings=50, ma_window=200, start="2020-12-01", end="2026-12-04", w_cost=0.00045):
    t0 = time.time()
    pool = load_pool()
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    T = len(cal)
    pos = {d: i for i, d in enumerate(cal)}

    r = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    elig = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)
    br = np.full(T, np.nan)
    for t in range(1, T):
        m = elig[t] & np.isfinite(r[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(r[t][m]))
    bench = pd.Series(np.cumprod(1 + np.nan_to_num(br)), index=cal)
    ma = bench.rolling(ma_window, min_periods=ma_window).mean()

    me = [pd.Timestamp(x) for x in
          pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values]

    # 周频风控：每周最后交易日收盘判定，从下一周第一个交易日生效
    wk = [d.isocalendar()[:2] for d in cal]
    wu = list(dict.fromkeys(wk))
    wid = {k: i for i, k in enumerate(wu)}
    w_of = np.array([wid[k] for k in wk])
    wlast = [0] * len(wu)
    for t in range(T):
        wlast[w_of[t]] = t
    wdec = np.ones(len(wu))
    for w in range(len(wu)):
        j = wlast[w]
        if np.isfinite(ma.iloc[j]) and bench.iloc[j] < ma.iloc[j]:
            wdec[w] = 0.0
    wt_series = np.array([wdec[w_of[t] - 1] if w_of[t] > 0 else 1.0 for t in range(T)])

    nav = 1.0
    w_prev = 0.0
    prev = []
    navs = {cal[0]: 1.0}
    rows = []
    for k, d in enumerate(me[:-1]):
        S = pos[d]
        b = S + 1
        if b >= T:
            break
        x = pos[me[k + 1]] + 1
        partial = x >= T
        if partial:
            x = T - 1
        score = -MC[S].astype(np.float64)
        ok = (np.isfinite(RAW[S]) & np.isfinite(score) & (ST[S] == 0) & (TS[S] == 1)
              & (RAW[S] >= 1.0) & (AGE[S] >= 250))
        idx = np.flatnonzero(ok)
        if idx.size < holdings:
            continue
        order = idx[np.argsort(-score[idx], kind="stable")][:holdings]
        ent_ok = np.isfinite(OP[b, order]) & (OP[b, order] > 0)
        cols = order[ent_ok].tolist()
        if not cols:
            continue
        if prev:
            rep = len(set(prev) - set(cols)) / len(prev)
            nav *= (1 - period_cost(rep, cal[b]))
        prev = cols

        for t in range(b, x + 1):
            wt = float(wt_series[t])
            if wt != w_prev:
                nav *= (1 - abs(wt - w_prev) * w_cost)
                w_prev = wt
            if t > b:
                pr = r[t, cols]
                good = np.isfinite(pr)
                if good.sum():
                    nav *= (1 + wt * float(np.nanmean(pr[good])))
            navs[cal[t]] = nav
        rows.append({"date": str(cal[x].date()), "n": len(cols),
                     "w_end": round(w_prev, 3), "nav": round(nav, 6)})

    s = pd.Series(navs)
    ms = metrics(s)
    bser = bench.reindex(s.index)
    bser = bser / bser.iloc[0]
    mb = metrics(bser)
    # 留出期
    hold = s[s.index >= "2025-01-01"]
    hb = bser[bser.index >= "2025-01-01"]
    mh = metrics(hold)
    mbh = metrics(hb)
    summary = {
        "strategy": f"size+trend_weekly N={holdings} MA={ma_window}",
        "params": {"holdings": holdings, "ma": ma_window, "risk": "trend_weekly",
                   "cost": "COST-POLICY v1 + w-switch 4.5bp"},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "holdout": {"strat": mh, "bench": mbh,
                    "excess": round(mh["cagr"] - mbh["cagr"], 4)},
        "elapsed": round(time.time() - t0, 1),
    }
    d = save_run("factor", summary, trades=pd.DataFrame(rows), nav=s)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("run:", d)
    return summary


if __name__ == "__main__":
    run()
