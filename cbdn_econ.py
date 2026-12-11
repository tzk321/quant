#!/usr/bin/env python3
"""BRIEF41 阶段2 · 可转债下修事件收益测算。

事件：data/cbdn/events.jsonl（董事会提议向下修正）
买入：T+1 开盘；卖出：持有 N 个交易日后收盘（N ∈ 1/3/5/10/20）
基准：同日全池在市转债等权同期收益
成本：双边 9bp
"""
import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from qvcore.paths import DATA, REPORTS

CB = DATA / "cb"
EV = DATA / "cbdn/events.jsonl"
OUT = REPORTS / "cbdn.json"
COST = 0.0009
NS = (1, 3, 5, 10, 20)


def load_bonds():
    out = {}
    for f in sorted(glob.glob(str(CB / "day" / "*.csv.gz"))):
        code = os.path.basename(f).split(".")[0]
        try:
            d = pd.read_csv(f, parse_dates=["date"])
        except Exception:
            continue
        if d.empty or "open" not in d:
            continue
        out[code] = d.sort_values("date").reset_index(drop=True)
    return out


def main():
    bonds = load_bonds()
    print("bonds", len(bonds))
    # 全池等权日收益（基准）
    px = {}
    for c, d in bonds.items():
        px[c] = d.set_index("date")["close"]
    P = pd.DataFrame(px).sort_index()
    bench_ret = P.pct_change()

    lst = {}
    for l in open(CB / "list.jsonl"):
        r = json.loads(l)
        lst.setdefault(r.get("CONVERT_STOCK_CODE"), []).append(r)

    evs = [json.loads(l) for l in open(EV)]
    evs.sort(key=lambda e: e["ts"] or 0)
    # 事件日期
    for e in evs:
        e["date"] = (pd.Timestamp(e["ts"], unit="ms")).normalize()

    # 映射到债代码
    for e in evs:
        cands = lst.get(e["sec_code"]) or []
        e["bond"] = None
        for c in cands:
            code = c["SECURITY_CODE"]
            for suffix in ("", ".sh", ".sz"):
                if (code + suffix) in bonds:
                    e["bond"] = code + suffix
                    break
            if e["bond"]:
                break

    usable = [e for e in evs if e["bond"]]
    print("events", len(evs), "mapped", len(usable))

    # 重叠剔除 ±20 交易日
    keep = []
    bybond = {}
    for e in usable:
        bybond.setdefault(e["bond"], []).append(e)
    for b, lst_e in bybond.items():
        d = bonds[b]
        idx = {dt: i for i, dt in enumerate(d["date"])}
        pos = []
        for e in sorted(lst_e, key=lambda x: x["date"]):
            i = idx.get(e["date"])
            pos.append((e, i))
        last = -999
        for e, i in pos:
            if i is None or i < 0:
                continue
            if i - last < 20:
                continue
            last = i
            e["i"] = i
            keep.append(e)
    print("after overlap filter", len(keep))

    rows = []
    for e in keep:
        b = e["bond"]
        d = bonds[b]
        idx = {dt: i for i, dt in enumerate(d["date"])}
        i = idx.get(e["date"])
        if i is None:
            continue
        bdates = list(d["date"])
        for n in NS:
            j = i + 1
            k = j + n
            if k >= len(d):
                continue
            buy = float(d["open"].iloc[j])
            sell = float(d["close"].iloc[k - 1])
            if not (np.isfinite(buy) and np.isfinite(sell)) or buy <= 0:
                continue
            r = sell / buy - 1 - COST
            # 基准：同区间全池等权
            t0, t1 = bdates[j], bdates[k - 1]
            try:
                bh = bench_ret.loc[(bench_ret.index > t0) & (bench_ret.index <= t1)]
                br = float((1 + bh.mean(axis=1)).prod() - 1)
            except Exception:
                br = np.nan
            rows.append({"bond": b, "date": str(e["date"].date()), "year": e["date"].year,
                         "n": n, "ret": r, "bench": br, "excess": r - br})
    df = pd.DataFrame(rows)
    print("obs", len(df))

    rep = {}
    for n in NS:
        g = df[df["n"] == n]
        if g.empty:
            continue
        x = g["excess"].dropna()
        if x.empty:
            continue
        t = float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 2 else np.nan
        by_year = g.groupby("year")["excess"].mean().round(4).to_dict()
        rep[str(n)] = {
            "n": int(len(x)),
            "mean_excess_pct": round(float(x.mean()) * 100, 3),
            "median_excess_pct": round(float(x.median()) * 100, 3),
            "win_rate": round(float((x > 0).mean()) * 100, 1),
            "t": round(t, 2),
            "worst_pct": round(float(x.min()) * 100, 2),
            "by_year_pct": {str(k): round(float(v) * 100, 2) for k, v in by_year.items()},
        }
    out = {"events": len(evs), "mapped": len(usable), "usable": len(keep),
           "obs": int(len(df)), "by_n": rep,
           "by_year_count": {str(k): int(v) for k, v in
                             pd.Series([e["date"].year for e in keep]).value_counts().sort_index().items()}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
