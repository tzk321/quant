#!/usr/bin/env python3
"""BRIEF23 · 跨资产趋势轮动。预注册口径：K=3，LB=252，绝对动量过滤，5bp 单边。"""
import json
import time

import numpy as np
import pandas as pd

from qvcore.core import DATA, metrics, save_run

ETFDIR = DATA / "etf"
COST = 0.0005


def load_etfs():
    frames = {}
    for f in sorted(ETFDIR.glob("*.csv")):
        df = pd.read_csv(f, usecols=["date", "open", "close"])
        df["date"] = pd.to_datetime(df["date"])
        frames[f.stem] = df.set_index("date").sort_index()
    return frames


def run(K=3, lookback=252, absmom=True, cost=COST, start="2020-06-01", end=None):
    t0 = time.time()
    fr = load_etfs()
    codes = sorted(fr)
    N = len(codes)
    col = {c: i for i, c in enumerate(codes)}
    cal = pd.DatetimeIndex(sorted(set().union(*[set(f.index) for f in fr.values()])))
    T = len(cal)
    pos = {d: i for i, d in enumerate(cal)}
    OP = np.full((T, N), np.nan)
    CL = np.full((T, N), np.nan)
    for c in codes:
        df = fr[c].reindex(cal)
        OP[:, col[c]] = df["open"].to_numpy()
        CL[:, col[c]] = df["close"].to_numpy()

    months = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last()
    targets = {}
    for _, s in months.items():
        i = pos[pd.Timestamp(s)]
        if i < lookback or i + 1 >= T:
            continue
        px = CL[i] / CL[i - lookback] - 1
        ok = np.isfinite(px)
        if absmom:
            ok &= px > 0
        if ok.sum() == 0:
            picks = []
        else:
            order = np.argsort(np.where(ok, -px, np.inf))[:K]
            picks = [codes[j] for j in order if ok[j]]
        targets[i + 1] = picks

    def sim(targets, cost, start, end):
        hold = np.zeros(N)
        nav = 1.0
        out = {}
        rows = []
        for i in range(T):
            d = cal[i]
            if i in targets:
                picks = targets[i]
                neww = np.zeros(N)
                if picks:
                    for c in picks:
                        neww[col[c]] = 1.0 / len(picks)
                diff = float(np.abs(neww - hold).sum())
                fee = diff * cost
                nav *= (1 - fee)
                hold = neww
                rows.append({"date": str(d.date()), "picks": ",".join(picks),
                             "turnover": round(diff / 2, 4), "nav": round(nav, 6)})
            if i > 0:
                with np.errstate(invalid="ignore", divide="ignore"):
                    r = CL[i] / CL[i - 1] - 1
                ok = np.isfinite(r)
                rr = float(np.sum(hold[ok] * r[ok]))
                nav *= (1 + rr)
            out[d] = nav
        s = pd.Series(out)
        if start:
            s = s[s.index >= pd.Timestamp(start)]
        if end:
            s = s[s.index <= pd.Timestamp(end)]
        s = s / s.iloc[0]
        return s, pd.DataFrame(rows)

    nav_s, tr_s = sim(targets, cost, start, end)
    # 基准：等权持有全部 20 只，月度再平衡 5bp
    eq_targets = {}
    for _, s in months.items():
        i = pos[pd.Timestamp(s)]
        if i + 1 < T:
            eq_targets[i + 1] = list(codes)
    nav_b, _ = sim(eq_targets, cost, start, end)

    ms, mb = metrics(nav_s), metrics(nav_b)
    summary = {
        "strategy": f"xasset K={K} LB={lookback}",
        "params": {"K": K, "lookback": lookback, "absmom": absmom, "cost_bp": cost * 1e4},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "elapsed": round(time.time() - t0, 1),
    }
    # 分年超额
    by = {}
    for y in sorted({d.year for d in nav_s.index}):
        a = nav_s[nav_s.index.year == y]
        b = nav_b[nav_b.index.year == y]
        if len(a) > 1 and len(b) > 1:
            by[y] = round(float((a.iloc[-1] / a.iloc[0]) - (b.iloc[-1] / b.iloc[0])) * 100, 2)
    summary["by_year_excess_pp"] = by
    pos_years = sum(1 for v in by.values() if v > 0)
    summary["pos_years"] = f"{pos_years}/{len(by)}"
    summary["verdict"] = {
        "cagr>=8%": ms["cagr"] >= 0.08,
        "sharpe>0.8": ms["sharpe"] > 0.8,
        "maxdd>-25%": ms["maxdd"] > -0.25,
        ">=4/6 years": pos_years >= 4,
    }
    d = save_run("xasset", summary, trades=tr_s, nav=nav_s)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("run:", d)
    return summary


if __name__ == "__main__":
    run()
