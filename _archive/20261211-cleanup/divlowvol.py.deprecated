#!/usr/bin/env python3
"""BRIEF32 · 红利低波：股息率前30% 内取 60 日波动最低 50 只。"""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import metrics, period_cost, save_run
from qvstrategies.factor import _panel, load_pool
from qvcore.paths import DATA

DIV = DATA / "div/div.jsonl"


def load_div():
    rows = []
    with open(DIV) as f:
        for line in f:
            r = json.loads(line)
            c = str(r.get("SECURITY_CODE") or "").zfill(6)
            d = r.get("EX_DIVIDEND_DATE")
            v = r.get("PRETAX_BONUS_RMB")
            if not c or not d or v is None:
                continue
            try:
                v = float(v)
            except Exception:
                continue
            if v <= 0:
                continue
            rows.append((c, pd.Timestamp(d[:10]), v / 10.0))
    df = pd.DataFrame(rows, columns=["code", "exdate", "dps"])
    df = df.drop_duplicates(["code", "exdate"], keep="last")
    return df.sort_values(["code", "exdate"])


def main(holdings=50, start="2020-12-01", end="2026-12-04", cost=True):
    t0 = time.time()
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

    # code -> [(exdate, dps)]
    bycode = {}
    for c, g in div.groupby("code"):
        bycode[c] = (g["exdate"].values.astype("datetime64[D]"), g["dps"].values)

    def dps_ttm(code, asof):
        v = bycode.get(code)
        if v is None:
            return 0.0
        exs, ds = v
        a = np.datetime64(asof.date(), "D")
        lo = a - np.timedelta64(365, "D")
        m = (exs <= a) & (exs > lo)
        return float(ds[m].sum())

    me = [pd.Timestamp(x) for x in
          pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values]

    nav = 1.0
    prev = []
    navs = {cal[0]: 1.0}
    rows = []
    for k, d in enumerate(me[:-1]):
        S = pos[d]
        b = S + 1
        if b >= T:
            break
        x = pos[me[k + 1]] + 1
        partial = x >= T
        if partial:
            x = T - 1

        ok = (np.isfinite(RAW[S]) & (ST[S] == 0) & (TS[S] == 1)
              & (RAW[S] >= 1.0) & (AGE[S] >= 250) & np.isfinite(vol60[S])
              & np.isfinite(OP[b]) & (OP[b] > 0))
        idx = np.flatnonzero(ok)
        if idx.size < holdings * 3:
            continue
        px = AC[S].astype(np.float64)
        dy = np.full(idx.size, np.nan)
        for j, ci in enumerate(idx):
            dps = dps_ttm(codes[ci], cal[S])
            if dps > 0 and px[ci] > 0:
                dy[j] = dps / px[ci]
        good = np.isfinite(dy)
        if good.sum() < holdings * 2:
            continue
        idx, dy = idx[good], dy[good]
        thr = np.quantile(dy, 0.70)
        sel = idx[dy >= thr]
        if sel.size < holdings:
            continue
        vv = vol60[S, sel]
        order = sel[np.argsort(vv, kind="stable")][:holdings]
        ent = OP[b, order].astype(np.float64)
        g2 = np.isfinite(ent) & (ent > 0)
        cols = order[g2].tolist()
        ent = ent[g2]
        if not cols:
            continue
        exitp = (AC[x, cols] if partial else OP[x, cols]).astype(np.float64)
        bad = ~np.isfinite(exitp)
        if bad.any():
            exitp[bad] = AC[x, np.array(cols)[bad]].astype(np.float64)

        if k == 0:
            nav *= (1 - period_cost(1.0, cal[b], first=True))
        else:
            rep = len(set(prev) - set(cols)) / len(cols)
            nav *= (1 - period_cost(rep, cal[b]))
        prev = cols

        for t in range(b, x + 1):
            if t > b:
                pr = ret[t, cols]
                gm = np.isfinite(pr)
                if gm.sum():
                    nav *= (1 + float(np.nanmean(pr[gm])))
            navs[cal[t]] = nav
        rows.append({"date": cal[x].date(), "n": len(cols), "nav": round(nav, 6)})

    s = pd.Series(navs)
    ms = metrics(s)

    # 基准：同池等权
    elig = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)
    br = np.zeros(T)
    for t in range(1, T):
        m = elig[t] & np.isfinite(ret[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(ret[t][m]))
    bs = pd.Series(np.cumprod(1 + br), index=cal).reindex(s.index)
    mb = metrics(bs)

    by_year = {}
    for y in range(2021, 2027):
        a = s[s.index.year == y]
        c = bs[bs.index.year == y]
        if len(a) < 20:
            continue
        by_year[str(y)] = {"strat": round(float(a.iloc[-1] / a.iloc[0] - 1), 4),
                           "bench": round(float(c.iloc[-1] / c.iloc[0] - 1), 4),
                           "excess_pp": round(float(a.iloc[-1] / a.iloc[0] - c.iloc[-1] / c.iloc[0]) * 100, 2)}
    pos_years = sum(1 for v in by_year.values() if v["excess_pp"] > 0)

    summary = {
        "strategy": f"divlowvol N={holdings}",
        "params": {"holdings": holdings, "div_thr": 0.70, "vol": 60,
                   "start": start.date().isoformat(), "end": end.date().isoformat(),
                   "cost": "COST-POLICY v1"},
        "strat": ms, "bench": mb,
        "excess_cagr": round(ms["cagr"] - mb["cagr"], 4),
        "by_year": by_year,
        "pos_years": pos_years,
        "rebal": len(rows),
        "elapsed": round(time.time() - t0, 1),
    }
    d = save_run("divlowvol", summary, trades=pd.DataFrame(rows), nav=s)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    print("run:", d)
    return summary


if __name__ == "__main__":
    main()
