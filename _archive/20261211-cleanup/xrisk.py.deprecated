#!/usr/bin/env python3
"""BRIEF24 · 资产独立趋势 + 波动率倒数权重。MA200 上、w∝1/vol60，月度调仓 5bp。"""
import json
import time

import numpy as np
import pandas as pd

from qvcore.core import DATA, metrics, save_run

ETFDIR = DATA / "etf"
COST = 0.0005
MA = 200
VOLW = 60


def load_etfs():
    frames = {}
    for f in sorted(ETFDIR.glob("*.csv")):
        df = pd.read_csv(f, usecols=["date", "open", "close"])
        df["date"] = pd.to_datetime(df["date"])
        frames[f.stem] = df.set_index("date").sort_index()
    return frames


def run(ma=MA, volw=VOLW, cost=COST, start="2020-06-01", end=None):
    t0 = time.time()
    fr = load_etfs()
    codes = sorted(fr)
    N = len(codes)
    col = {c: i for i, c in enumerate(codes)}
    cal = pd.DatetimeIndex(sorted(set().union(*[set(f.index) for f in fr.values()])))
    T = len(cal)
    pos = {d: i for i, d in enumerate(cal)}
    CL = np.full((T, N), np.nan)
    for c in codes:
        CL[:, col[c]] = fr[c].reindex(cal)["close"].to_numpy()

    months = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last()

    def weights_at(i):
        ma_v = np.nanmean(CL[i - ma + 1:i + 1], axis=0)
        trend = np.isfinite(ma_v) & (CL[i] > ma_v)
        lr = np.diff(np.log(CL[i - volw:i + 1]), axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            vol = np.nanstd(lr, axis=0) * np.sqrt(252)
        ok = trend & np.isfinite(vol) & (vol > 1e-6)
        if ok.sum() == 0:
            return {}
        inv = 1.0 / vol[ok]
        idx = np.where(ok)[0]
        return {codes[int(j)]: float(inv[k] / inv.sum()) for k, j in enumerate(idx)}

    targets = {}
    for _, s in months.items():
        i = pos[pd.Timestamp(s)]
        if i < ma or i + 1 >= T:
            continue
        targets[i + 1] = weights_at(i)

    hold = np.zeros(N)
    nav = 1.0
    out = {}
    rows = []
    for i in range(T):
        d = cal[i]
        if i in targets:
            neww = np.zeros(N)
            for c, w in targets[i].items():
                neww[col[c]] = w
            diff = float(np.abs(neww - hold).sum())
            nav *= (1 - diff * cost)
            hold = neww
            rows.append({"date": str(d.date()),
                         "picks": ",".join(sorted(targets[i])),
                         "n_assets": len(targets[i]),
                         "turnover": round(diff / 2, 4), "nav": round(nav, 6)})
        if i > 0:
            with np.errstate(invalid="ignore", divide="ignore"):
                r = CL[i] / CL[i - 1] - 1
            ok = np.isfinite(r)
            nav *= (1 + float(np.sum(hold[ok] * r[ok])))
        out[d] = nav
    nav_s = pd.Series(out)
    if start:
        nav_s = nav_s[nav_s.index >= pd.Timestamp(start)]
    if end:
        nav_s = nav_s[nav_s.index <= pd.Timestamp(end)]
    nav_s = nav_s / nav_s.iloc[0]

    # 基准
    eq = np.zeros(N)
    nav_b = 1.0
    ob = {}
    for i in range(T):
        d = cal[i]
        if i in targets:
            neww = np.full(N, 1.0 / N)
            nav_b *= (1 - float(np.abs(neww - eq).sum()) * cost)
            eq = neww
        if i > 0:
            with np.errstate(invalid="ignore", divide="ignore"):
                r = CL[i] / CL[i - 1] - 1
            ok = np.isfinite(r)
            nav_b *= (1 + float(np.sum(eq[ok] * r[ok])))
        ob[d] = nav_b
    nav_b = pd.Series(ob)
    if start:
        nav_b = nav_b[nav_b.index >= pd.Timestamp(start)]
    nav_b = nav_b / nav_b.iloc[0]

    ms, mb = metrics(nav_s), metrics(nav_b)
    by = {int(y): round(float(g.iloc[-1] / g.iloc[0] - 1) * 100, 2)
          for y, g in nav_s.groupby(nav_s.index.year)}
    pos_years = sum(1 for v in by.values() if v > 0)
    summary = {
        "strategy": f"xrisk MA={ma} VOL={volw}",
        "params": {"ma": ma, "volw": volw, "cost_bp": cost * 1e4, "weight": "inv_vol"},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "by_year_pct": by,
        "pos_years": f"{pos_years}/{len(by)}",
        "verdict": {
            "cagr>=6%": ms["cagr"] >= 0.06,
            "sharpe>1.0": ms["sharpe"] > 1.0,
            "maxdd>-20%": ms["maxdd"] > -0.20,
            ">=5/7 years": pos_years >= 5,
        },
        "elapsed": round(time.time() - t0, 1),
    }
    d = save_run("xrisk", summary, trades=pd.DataFrame(rows), nav=nav_s)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("run:", d)
    return summary


if __name__ == "__main__":
    run()
