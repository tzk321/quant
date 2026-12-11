"""etf_rot：ETF 轮动（预注册规格）。

规则：
- 池：data/etf 下全部 ETF；现金腿 sh511010，基准 sh510300
- 信号：月末最后一个交易日，按 60 日动量降序取前 2；动量 >0 才持有，否则全仓国债 ETF
- 成交：信号日收盘调仓（与旧实现一致）
- 成本：单边 5bp × 双边换手（旧口径，未套 COST-POLICY v1）
"""
import numpy as np
import pandas as pd

from qvcore.core import metrics
from qvcore import data as D

CASH = "sh511010"
BENCH = "sh510300"
COST = 0.0005


def run(lookback=60, holdings=2, start=None, end=None, cost=True):
    px = D.load_etf()
    if start:
        px = px[px.index >= pd.Timestamp(start)]
    if end:
        px = px[px.index <= pd.Timestamp(end)]
    px = px.dropna(how="all")
    rets = px.pct_change()
    mom = px / px.shift(lookback) - 1
    dates = px.index
    sig_dates = set()
    for m in px.resample("ME").last().index:
        prior = dates[dates <= m]
        if len(prior):
            sig_dates.add(prior[-1])

    nav = 1.0
    cur = None
    navs = []
    hist = []
    trades = 0
    for i, d in enumerate(dates):
        if cur and i > 0:
            r = 0.0
            for c, w in cur.items():
                if c in rets.columns and not pd.isna(rets.loc[d, c]):
                    r += w * rets.loc[d, c]
            nav *= (1 + r)
        if d in sig_dates:
            m = mom.loc[d].dropna()
            picks = []
            if len(m) >= holdings:
                top = m.sort_values(ascending=False).head(holdings)
                picks = [c for c, v in top.items() if v > 0]
            target = picks if picks else [CASH]
            new = {c: 1.0 / len(target) for c in target}
            turnover = sum(abs(new.get(c, 0) - (cur or {}).get(c, 0))
                           for c in set(new) | set(cur or {}))
            if cost:
                nav *= (1 - COST * turnover)
            trades += 1
            hist.append({"date": d.date(), "picks": ";".join(target),
                         "turnover": round(turnover, 3), "nav": round(nav, 6)})
            cur = new
        navs.append((d, nav))

    s = pd.Series(dict(navs))
    bench = px[BENCH].dropna()
    bnav = bench / bench.iloc[0]
    m = metrics(s, "D")
    mb = metrics(bnav, "D")
    summary = {
        "strategy": f"etf_rot LB={lookback} N={holdings}",
        "strat": m, "bench": mb,
        "excess_cagr": round(m.get("cagr", 0) - mb.get("cagr", 0), 4),
        "rebalances": trades,
    }
    tr = pd.DataFrame(hist) if hist else pd.DataFrame()
    return summary, tr, s
