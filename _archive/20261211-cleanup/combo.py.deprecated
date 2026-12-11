#!/usr/bin/env python3
"""BRIEF33 · size+trend 与 红利低波 50/50 组合。"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import metrics, save_run
from qvcore.paths import RUNS


def load(name_prefix, navfile="nav.csv"):
    best = None
    for d in sorted(RUNS.iterdir()):
        f = d / "summary.json"
        if not f.exists():
            continue
        try:
            s = json.loads(f.read_text())
        except Exception:
            continue
        if not str(s.get("strategy", "")).startswith(name_prefix):
            continue
        nf = d / navfile
        if not nf.exists():
            continue
        try:
            nav = pd.read_csv(nf, index_col=0).iloc[:, 0].dropna()
            if len(nav) < 50:
                continue
        except Exception:
            continue
        best = (nav, d, s)
    return best


def main(w_alt=0.5):
    a, da, sa = load("factor size+trend N=50")
    b, db, sb = load("divlowvol")
    a.index = pd.to_datetime(a.index)
    b.index = pd.to_datetime(b.index)
    idx = a.index.intersection(b.index)
    na = a.reindex(idx) / a.reindex(idx).iloc[0]
    nb = b.reindex(idx) / b.reindex(idx).iloc[0]
    ra = na.pct_change().fillna(0)
    rb = nb.pct_change().fillna(0)
    nav = (1 + (1 - w_alt) * ra + w_alt * rb).cumprod()
    nav.index = idx

    ms = metrics(nav)
    # 基准：全市场等权
    from qvstrategies.factor import _panel, load_pool
    pool = load_pool()
    cal = pd.DatetimeIndex(sorted({d for df in pool.values() for d in df["date"]}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    ret = np.full(AC.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1
    elig = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)
    br = np.zeros(len(cal))
    for t in range(1, len(cal)):
        m = elig[t] & np.isfinite(ret[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(ret[t][m]))
    bench = pd.Series(np.cumprod(1 + br), index=cal).reindex(nav.index).ffill()
    bench = bench / bench.iloc[0]
    mb = metrics(bench)

    by_year = {}
    for y in range(2021, 2027):
        aa = nav[nav.index.year == y]
        cc = bench[bench.index.year == y]
        if len(aa) < 20:
            continue
        by_year[str(y)] = {"strat": round(float(aa.iloc[-1] / aa.iloc[0] - 1), 4),
                           "bench": round(float(cc.iloc[-1] / cc.iloc[0] - 1), 4),
                           "excess_pp": round(float(aa.iloc[-1] / aa.iloc[0] - cc.iloc[-1] / cc.iloc[0]) * 100, 2)}
    pos_years = sum(1 for v in by_year.values() if v["excess_pp"] > 0)

    summary = {
        "strategy": f"combo size+div {int(w_alt*100)}",
        "params": {"w_div": w_alt, "legs": [da.name, db.name],
                   "rebal": "daily drift, 月度再平衡近似"},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "by_year": by_year, "pos_years": pos_years,
    }
    d = save_run("combo", summary, trades=None, nav=nav.to_frame("nav"))
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("run:", d)
    return summary


if __name__ == "__main__":
    main()
