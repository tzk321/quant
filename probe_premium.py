#!/usr/bin/env python3
"""探测 ETF 折溢价分布：收盘价 vs 单位净值。"""
import json
import re
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
from qvcore.paths import DATA, ROOT

ETF = DATA / "etf"
UA = {"User-Agent": "Mozilla/5.0"}


def get_nav(code):
    url = f"https://fund.eastmoney.com/pingzhongdata/{code}.js?v=20261209"
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            t = r.read().decode("utf-8", "ignore")
    except Exception as e:
        return None
    m = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", t, re.S)
    if not m:
        return None
    arr = json.loads(m.group(1))
    s = pd.Series({pd.Timestamp(x["x"], unit="ms").normalize(): float(x["y"]) for x in arr})
    return s[~s.index.duplicated(keep="last")].sort_index()


def main():
    rows = []
    for f in sorted(ETF.glob("*.csv")):
        code = re.sub(r"^(sh|sz)", "", f.stem)
        px = pd.read_csv(f, parse_dates=["date"]).set_index("date")["close"]
        nav = get_nav(code)
        if nav is None or nav.empty:
            print("no nav", code)
            continue
        idx = px.index.intersection(nav.index)
        if len(idx) < 100:
            print("short", code, len(idx))
            continue
        prem = (px.reindex(idx) / nav.reindex(idx) - 1.0).dropna()
        rows.append({
            "code": code, "n": len(prem),
            "mean": float(prem.mean()), "std": float(prem.std()),
            "p05": float(prem.quantile(0.05)), "p95": float(prem.quantile(0.95)),
            "abs_med": float(prem.abs().median()),
            "max_abs": float(prem.abs().max()),
            "last": float(prem.iloc[-1]),
        })
        print(code, len(prem), f"mean={prem.mean():.4%} abs_med={prem.abs().median():.4%} max_abs={prem.abs().max():.2%}")
    df = pd.DataFrame(rows)
    df.to_csv(ROOT / "etf_premium.csv", index=False)
    print("\n=== summary ===")
    print(df[["code", "abs_med", "max_abs"]].to_string(index=False))
    print("\nmedian abs_med:", f"{df['abs_med'].median():.4%}")
    print("median max_abs:", f"{df['max_abs'].median():.2%}")


if __name__ == "__main__":
    main()
