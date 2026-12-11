"""qv core：路径、成本口径、指标。所有策略共用，改这里等于改全局口径。"""
import json

import numpy as np
import pandas as pd

from qvcore.paths import DATA, REPORTS, ROOT, RUNS  # noqa: F401  （DATA/ROOT 供历史代码 from qvcore.core import DATA）

BUY = 0.00045   # 佣金 2.5bp + 滑点 2bp
SELL = 0.00045
STAMP_CUT = pd.Timestamp("2023-08-28")


def stamp_bp(d):
    return 10.0 if pd.Timestamp(d) < STAMP_CUT else 5.0


def period_cost(replaced, sell_date, first=False):
    """COST-POLICY v1：留存不收费，只对名册变动收双边。返回占组合比例的成本。"""
    if first:
        return BUY
    return replaced * (BUY + SELL + stamp_bp(sell_date) / 1e4)


def metrics(nav: pd.Series, freq="D"):
    nav = nav.dropna()
    if len(nav) < 3:
        return {}
    years = (nav.index[-1] - nav.index[0]).days / 365.25
    total = float(nav.iloc[-1] / nav.iloc[0] - 1)
    cagr = float((1 + total) ** (1 / years) - 1) if years > 0 else np.nan
    r = nav.pct_change().dropna()
    ann = 252 if freq == "D" else 12
    sharpe = float(r.mean() / r.std() * np.sqrt(ann)) if r.std() else 0.0
    dd = float((nav / nav.cummax() - 1).min())
    by_year = {}
    for y, g in nav.groupby(nav.index.year):
        by_year[int(y)] = round(float(g.iloc[-1] / g.iloc[0] - 1), 4)
    return {"total": round(total, 4), "cagr": round(cagr, 4), "sharpe": round(sharpe, 3),
            "maxdd": round(dd, 4), "by_year": by_year,
            "period": [str(nav.index[0].date()), str(nav.index[-1].date())]}


def save_run(name, summary, trades=None, nav=None):
    import time
    base = RUNS / f"{time.strftime('%Y%m%d-%H%M')}_{name}"
    d = base
    k = 2
    while d.exists() and (d / "summary.json").exists():
        d = base.with_name(f"{base.name}_{k}")
        k += 1
    d.mkdir(parents=True, exist_ok=True)
    (d / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    if trades is not None:
        trades.to_csv(d / "trades.csv", index=False)
    if nav is not None:
        nav.to_csv(d / "nav.csv", header=["nav"])
    return d
