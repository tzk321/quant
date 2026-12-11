#!/usr/bin/env python3
"""BRIEF35 · 空仓资金按真实 GC001 计息 vs 固定 2%。"""
import json
from pathlib import Path

import pandas as pd

from qvcore.core import metrics
from qvcore.paths import ROOT, DATA, RUNS

GC = DATA / "repo/gc001.csv"


def latest(prefix):
    best = None
    for d in sorted(RUNS.iterdir()):
        f = d / "summary.json"
        if not f.exists():
            continue
        try:
            s = json.loads(f.read_text())
        except Exception:
            continue
        if str(s.get("strategy", "")).startswith(prefix):
            tp = d / "trades.csv"
            if tp.exists() and tp.stat().st_size > 100:
                best = (d, s)
    return best


def build(nav, tr, rf_of):
    adj = []
    level = nav.iloc[0]
    for i in range(1, len(nav)):
        t = nav.index[i]
        w = 1.0
        m = tr[(tr["buy_date"] <= t) & (tr["sell_date"] >= t)]
        if len(m):
            w = float(m.iloc[0]["w"])
        ratio = float(nav.iloc[i] / nav.iloc[i - 1])
        level *= ratio * (1 + (1 - w) * rf_of(t) / 252)
        adj.append(level)
    a = pd.Series(adj, index=nav.index[1:])
    return pd.concat([pd.Series([nav.iloc[0]], index=nav.index[:1]), a])


def main():
    d, s = latest("factor size+trend N=50")
    tr = pd.read_csv(d / "trades.csv")
    tr["buy_date"] = pd.to_datetime(tr["buy_date"])
    tr["sell_date"] = pd.to_datetime(tr["sell_date"])
    nav = pd.read_csv(d / "nav.csv", index_col=0).iloc[:, 0]
    nav.index = pd.to_datetime(nav.index)

    gc = pd.read_csv(GC, parse_dates=["date"]).set_index("date")["rate"]
    gc = gc.reindex(pd.date_range(nav.index[0], nav.index[-1], freq="B")).ffill().bfill()

    def rf_fixed(t):
        return 0.02

    def rf_real(t):
        v = gc.get(t)
        return (float(v) / 100) if pd.notna(v) else 0.02

    a = build(nav, tr, rf_fixed)
    b = build(nav, tr, rf_real)
    m0, ma, mb = metrics(nav), metrics(a), metrics(b)

    # 空仓期实际加权年化
    cash_days = 0
    num = 0.0
    for i in range(1, len(nav)):
        t = nav.index[i]
        w = 1.0
        m = tr[(tr["buy_date"] <= t) & (tr["sell_date"] >= t)]
        if len(m):
            w = float(m.iloc[0]["w"])
        if w < 0.999:
            cash_days += 1
            num += (1 - w) * float(gc.get(t, 2.0))
    eff = num / max(cash_days, 1)

    out = {
        "run": d.name,
        "cash_days": cash_days,
        "weighted_cash_rate_%": round(eff, 3),
        "base_no_cash": m0,
        "A_fixed_2%": ma,
        "B_real_gc001": mb,
        "delta_B_vs_A_cagr_pp": round((mb["cagr"] - ma["cagr"]) * 100, 3),
        "delta_B_vs_A_sharpe": round(mb["sharpe"] - ma["sharpe"], 4),
        "gc_mean_%_period": round(float(gc.mean()), 3),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    b.to_frame("nav").to_csv(ROOT / "cash_real_nav.csv")


if __name__ == "__main__":
    main()
