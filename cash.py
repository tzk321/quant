#!/usr/bin/env python3
"""BRIEF34 · 空仓资金按逆回购计息，看 CAGR 提升多少。"""
import json
from pathlib import Path

import pandas as pd

from qvcore.core import metrics
from qvcore.paths import ROOT, RUNS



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


def main(rf=0.02):
    d, s = latest("factor size+trend N=50")
    tr = pd.read_csv(d / "trades.csv")
    print("run", d.name, "cols", tr.columns.tolist())
    if "w" not in tr.columns:
        print("no w column"); return
    nav = pd.read_csv(d / "nav.csv", index_col=0).iloc[:, 0]
    nav.index = pd.to_datetime(nav.index)
    adj = []
    level = nav.iloc[0]
    tr["buy_date"] = pd.to_datetime(tr["buy_date"])
    tr["sell_date"] = pd.to_datetime(tr["sell_date"])
    for i in range(1, len(nav)):
        t = nav.index[i]
        # 找到包含 t 的期
        w = 1.0
        m = tr[(tr["buy_date"] <= t) & (tr["sell_date"] >= t)]
        if len(m):
            w = float(m.iloc[0]["w"])
        ratio = float(nav.iloc[i] / nav.iloc[i - 1])
        level *= ratio * (1 + (1 - w) * rf / 252)
        adj.append(level)
    a = pd.Series(adj, index=nav.index[1:])
    a = pd.concat([pd.Series([nav.iloc[0]], index=nav.index[:1]), a])
    m0 = metrics(nav)
    m1 = metrics(a)
    print(json.dumps({"base": m0, "cash": m1,
                      "delta_cagr_pp": round((m1["cagr"] - m0["cagr"]) * 100, 2),
                      "delta_sharpe": round(m1["sharpe"] - m0["sharpe"], 3)},
                     ensure_ascii=False, indent=1))
    a.to_frame("nav").to_csv(ROOT / "cash_nav.csv")


if __name__ == "__main__":
    main()
