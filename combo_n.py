#!/usr/bin/env python3
"""BRIEF42 · 组合 50/50 的 N 敏感性：两腿都用 N 只（默认 20/30）。

口径与 BRIEF33 一致，唯一变量是 N。用日漂移近似月度再平衡（与 combo.py 同法）。
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import metrics, save_run
from qvstrategies.factor import _panel, load_pool
from qvstrategies.factor import run as factor_run
from divlowvol import load_div
from qvcore.paths import DATA

DIV = DATA / "div/div.jsonl"


def div_nav(n, start="2020-12-01", end="2026-12-04"):
    """红利低波 N 只等权的净值（复刻 divlowvol.main，唯一变量 holdings=N）。"""
    pool = load_pool()
    div = load_div()
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    T = len(cal)
    pos = {d: i for i, d in enumerate(cal)}
    ret = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    vol60 = pd.DataFrame(ret).rolling(60, min_periods=40).std().to_numpy() * np.sqrt(252)
    bycode = {}
    for c, g in div.groupby("code"):
        bycode[c] = (g["exdate"].values.astype("datetime64[D]"), g["dps"].values)

    def dps_ttm(code, ts):
        v = bycode.get(code)
        if v is None:
            return 0.0
        exs, ds = v
        a = np.datetime64(pd.Timestamp(ts).date(), "D")
        m = (exs <= a) & (exs > a - np.timedelta64(365, "D"))
        return float(ds[m].sum())

    me = [pd.Timestamp(x) for x in
          pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values]
    nav = 1.0
    navs = {cal[0]: 1.0}
    for k, d in enumerate(me[:-1]):
        S = pos[d]
        b = S + 1
        if b >= T:
            break
        x = pos[me[k + 1]]
        if x >= T:
            x = T - 1
        ok = (np.isfinite(RAW[S]) & (ST[S] == 0) & (TS[S] == 1) & (RAW[S] >= 1.0)
              & (AGE[S] >= 250) & np.isfinite(vol60[S]) & np.isfinite(OP[b]) & (OP[b] > 0))
        idx = np.flatnonzero(ok)
        if idx.size < n * 2:
            continue
        px = AC[S].astype(np.float64)
        dy = np.array([(dps_ttm(codes[i], cal[S]) / px[i]) if px[i] > 0 else np.nan
                       for i in idx])
        good = np.isfinite(dy)
        idx, dy = idx[good], dy[good]
        thr = np.quantile(dy, 0.70)
        sel = idx[dy >= thr]
        if sel.size < n:
            continue
        vv = vol60[S, sel]
        order = sel[np.argsort(vv, kind="stable")][:n]
        cols = order[np.isfinite(OP[b, order]) & (OP[b, order] > 0)].tolist()
        if not cols:
            continue
        for t in range(b, x + 1):
            if t > b:
                pr = ret[t, cols]
                gm = np.isfinite(pr)
                if gm.sum():
                    nav *= 1 + float(np.nanmean(pr[gm]))
            navs[cal[t]] = nav
    return pd.Series(navs)


def main(n=20, w_alt=0.5):
    t0 = time.time()
    s, trades, a = factor_run(arm="size", risk="trend", holdings=n,
                              start="2020-12-01", end="2026-12-04", cost=True)
    b = div_nav(n)
    a.index = pd.to_datetime(a.index)
    b.index = pd.to_datetime(b.index)
    idx = a.index.intersection(b.index)
    na = a.reindex(idx) / a.reindex(idx).iloc[0]
    nb = b.reindex(idx) / b.reindex(idx).iloc[0]
    ra, rb = na.pct_change().fillna(0), nb.pct_change().fillna(0)
    nav = (1 + (1 - w_alt) * ra + w_alt * rb).cumprod()
    nav.index = idx
    ms = metrics(nav)

    # 基准
    pool = load_pool()
    cal = pd.DatetimeIndex(sorted({d for df in pool.values() for d in df["date"]}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    r = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        r[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    elig = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)
    br = np.zeros(len(cal))
    for t in range(1, len(cal)):
        m = elig[t] & np.isfinite(r[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(r[t][m]))
    bench = pd.Series(np.cumprod(1 + br), index=cal).reindex(nav.index).ffill()
    bench = bench / bench.iloc[0]
    mb = metrics(bench)

    by_year = {}
    for y in range(2021, 2027):
        aa = nav[nav.index.year == y]
        cc = bench[bench.index.year == y]
        if len(aa) < 20:
            continue
        by_year[str(y)] = {
            "strat": round(float(aa.iloc[-1] / aa.iloc[0] - 1), 4),
            "bench": round(float(cc.iloc[-1] / cc.iloc[0] - 1), 4),
            "excess_pp": round(float(aa.iloc[-1] / aa.iloc[0] - cc.iloc[-1] / cc.iloc[0]) * 100, 2)}
    pos_years = sum(1 for v in by_year.values() if v["excess_pp"] > 0)
    out = {
        "strategy": f"combo50 N={n}",
        "params": {"N": n, "w_div": w_alt, "rebal": "daily drift ~ 月度再平衡",
                   "start": "2020-12-01", "end": "2026-12-04"},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "by_year": by_year, "pos_years": pos_years,
        "elapsed": round(time.time() - t0, 1),
    }
    d = save_run("combo", out, trades=None, nav=nav.to_frame("nav"))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    print("run:", d)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    main(ap.parse_args().n)
