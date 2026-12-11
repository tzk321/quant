#!/usr/bin/env python3
"""BRIEF41 阶段2b · 数据质量过滤后的稳健性（停牌断层 / 强赎离场）。

过滤规则（事后追加，不作为判决依据，只用于确认结论不是数据造的）：
  1. 事件日 T 到 T+N 的自然日跨度 > N*2.2 天（有停牌断层）→ 剔除
  2. 单笔 |收益| > 30% → 单独列出（强赎/退市），不进均值
"""
import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from qvcore.paths import DATA, REPORTS, ROOT

CB = DATA / "cb"
EV = DATA / "cbdn/events.jsonl"
OUT = REPORTS / "cbdn_clean.json"
COST = 0.0009
NS = (1, 3, 5, 10, 20)


def main():
    bonds = {}
    for f in sorted(glob.glob(str(CB / "day" / "*.csv.gz"))):
        code = os.path.basename(f).split(".")[0]
        try:
            d = pd.read_csv(f, parse_dates=["date"])
        except Exception:
            continue
        if len(d):
            bonds[code] = d.sort_values("date").reset_index(drop=True)
    px = {c: d.set_index("date")["close"] for c, d in bonds.items()}
    P = pd.DataFrame(px).sort_index()
    bench_ret = P.pct_change()

    lst = {}
    for l in open(CB / "list.jsonl"):
        r = json.loads(l)
        lst.setdefault(r.get("CONVERT_STOCK_CODE"), []).append(r)

    evs = []
    for l in open(EV):
        e = json.loads(l)
        if not e.get("ts"):
            continue
        e["date"] = pd.Timestamp(e["ts"], unit="ms").normalize()
        for c in lst.get(e["sec_code"]) or []:
            if c["SECURITY_CODE"] in bonds:
                e["bond"] = c["SECURITY_CODE"]
                break
        if e.get("bond"):
            evs.append(e)

    # 重叠剔除
    keep = []
    bybond = {}
    for e in evs:
        bybond.setdefault(e["bond"], []).append(e)
    for b, group in bybond.items():
        idx = {dt: i for i, dt in enumerate(bonds[b]["date"])}
        last = -999
        for e in sorted(group, key=lambda x: x["date"]):
            i = idx.get(e["date"])
            if i is None or i - last < 20:
                continue
            last = i
            e["i"] = i
            keep.append(e)

    rows = []
    for e in keep:
        d = bonds[e["bond"]]
        i = e["i"]
        bdates = list(d["date"])
        for n in NS:
            j, k = i + 1, i + 1 + n
            if k >= len(d):
                continue
            buy, sell = float(d["open"].iloc[j]), float(d["close"].iloc[k - 1])
            if not (np.isfinite(buy) and np.isfinite(sell)) or buy <= 0:
                continue
            gap_days = (bdates[k - 1] - bdates[j]).days
            r = sell / buy - 1 - COST
            t0, t1 = bdates[j], bdates[k - 1]
            bh = bench_ret.loc[(bench_ret.index > t0) & (bench_ret.index <= t1)]
            br = float((1 + bh.mean(axis=1)).prod() - 1) if len(bh) else np.nan
            rows.append({"bond": e["bond"], "date": str(e["date"].date()),
                         "year": e["date"].year, "n": n, "ret": r, "bench": br,
                         "excess": r - br, "gap_days": gap_days})
    df = pd.DataFrame(rows)

    rep = {"raw_obs": int(len(df)), "by_n": {}}
    for n in NS:
        g = df[df["n"] == n].copy()
        raw_mean = float(g["excess"].mean()) * 100
        g2 = g[g["gap_days"] <= max(n * 2.2, 10)]
        g3 = g2[g2["ret"].abs() <= 0.30]
        x = g3["excess"].dropna()
        t = float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 2 else np.nan
        rep["by_n"][str(n)] = {
            "n_all": int(len(g)), "n_clean": int(len(x)),
            "mean_all_pct": round(raw_mean, 3),
            "mean_clean_pct": round(float(x.mean()) * 100, 3),
            "win_rate": round(float((x > 0).mean()) * 100, 1),
            "t": round(t, 2),
            "worst_pct": round(float(x.min()) * 100, 2),
            "by_year_pct": {str(k): round(float(v) * 100, 2)
                            for k, v in g3.groupby("year")["excess"].mean().items()},
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    print(json.dumps(rep, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
