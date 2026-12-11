#!/usr/bin/env python3
"""生成全市场等权日频净值（基准线）。"""
import numpy as np
import pandas as pd

from qvstrategies.factor import _panel, load_pool


def main():
    pool = load_pool()
    cal = pd.DatetimeIndex(sorted({d for df in pool.values() for d in df["date"]}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    T = len(cal)
    r = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    elig = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)
    br = np.zeros(T)
    for t in range(1, T):
        m = elig[t] & np.isfinite(r[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(r[t][m]))
    nav = np.cumprod(1 + br)
    s = pd.Series(nav, index=cal, name="nav")
    from qvcore.paths import ROOT
    s.to_csv(ROOT / "bench.csv")
    print("wrote bench.csv", len(s), s.index[0].date(), s.index[-1].date(), float(s.iloc[-1]))


if __name__ == "__main__":
    main()
