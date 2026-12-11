#!/usr/bin/env python3
"""BRIEF37/38/39 · size 月频选股 + 风控频率网格（freq=daily/weekly, mode=vol/trend/both）。"""
import json
import sys
import time

import numpy as np
import pandas as pd

from qvcore.core import metrics, period_cost, save_run
from qvstrategies.factor import _panel, load_pool


def run(mode="vol", freq="daily", holdings=50, target_vol=0.25, lookback=60, minobs=40,
        ma_window=200, start="2020-12-01", end="2026-12-04", w_cost=0.00045):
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

    periods = []
    prev = []
    for k, d in enumerate(me[:-1]):
        S = pos[d]
        b = S + 1
        if b >= T:
            break
        x = pos[me[k + 1]]
        if x >= T:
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
        periods.append({"b": b, "x": x, "cols": cols,
                        "rep": 1.0 if not prev else len(set(prev) - set(cols)) / len(prev)})
        prev = cols

    # 决策日
    if freq == "weekly":
        wk = [d.isocalendar()[:2] for d in cal]
        wu = list(dict.fromkeys(wk))
        wid = {k: i for i, k in enumerate(wu)}
        w_of = np.array([wid[k] for k in wk])
        wlast = [0] * len(wu)
        for t in range(T):
            wlast[w_of[t]] = t
        dec_day = {wlast[w] for w in range(len(wu) - 1)}
    else:
        dec_day = set(range(1, T))

    nav = 1.0
    navs = {cal[0]: 1.0}
    nav_hist = [1.0]
    w_prev = 1.0
    last_w = 1.0
    rows = []
    pi = 0
    cur = None
    for t in range(1, T):
        while pi < len(periods) and periods[pi]["x"] < t:
            pi += 1
            cur = None
        if pi < len(periods) and t == periods[pi]["b"]:
            cur = periods[pi]
            nav *= (1 - period_cost(cur["rep"], cal[t]))
        if last_w != w_prev:
            nav *= (1 - abs(last_w - w_prev) * w_cost)
            w_prev = last_w
        if cur is not None and cur["b"] <= t <= cur["x"]:
            pr = r[t, cur["cols"]]
            good = np.isfinite(pr)
            if good.sum():
                nav *= 1 + last_w * float(np.nanmean(pr[good]))
        navs[cal[t]] = nav
        nav_hist.append(nav)

        if cur is not None and t == cur["x"]:
            rows.append({"date": str(cal[t].date()), "w_end": round(last_w, 3),
                         "nav": round(nav, 6)})

        if t in dec_day:
            wv = 1.0
            if mode in ("vol", "both"):
                h = pd.Series(nav_hist[-(lookback + 1):])
                rr = h.pct_change().dropna()
                if len(rr) >= minobs:
                    v = float(rr.std() * np.sqrt(252))
                    wv = float(min(1.0, target_vol / v)) if v > 0 else 1.0
            wt = 1.0
            if mode in ("trend", "both"):
                if np.isfinite(ma.iloc[t]) and bench.iloc[t] < ma.iloc[t]:
                    wt = 0.0
            last_w = wv * wt if mode == "both" else (wv if mode == "vol" else wt)

    s = pd.Series(navs)
    ms = metrics(s)
    bser = bench.reindex(s.index)
    bser = bser / bser.iloc[0]
    mb = metrics(bser)
    hold = s[s.index >= "2025-01-01"]
    hb = bser[bser.index >= "2025-01-01"]
    mh = metrics(hold)
    mbh = metrics(hb)
    summary = {
        "strategy": f"size+{mode}_{freq} N={holdings}",
        "params": {"holdings": holdings, "target_vol": target_vol, "lookback": lookback,
                   "risk": f"{mode}_{freq}", "cost": "COST-POLICY v1 + w-switch 4.5bp"},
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
    mode = sys.argv[1] if len(sys.argv) > 1 else "vol"
    freq = sys.argv[2] if len(sys.argv) > 2 else "daily"
    run(mode=mode, freq=freq)
