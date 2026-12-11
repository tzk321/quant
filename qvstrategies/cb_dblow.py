"""cb_dblow：可转债双低轮动（预注册 CB-1，BRIEF17）。

规则：
- 池：data/cb 下全部转债；当日有成交(volume>0)、上市>=20 个交易日、收盘<150
- 信号：每月最后一个交易日，双低 = 收盘价 + 转股溢价率(%)（集思录/东财口径），升序取 N 只
- 成交：次一交易日开盘买入；下个调仓日的次一交易日开盘卖出；期末按最后收盘 MTM
- 成本：买 4.5bp，卖 4.5bp（转债免印花），只对名册变动收；首期只收买侧
- 基准：同池等权（同一 elig），期内日频，零成本
"""
import glob
import json
import os

import numpy as np
import pandas as pd

from qvcore.core import DATA, metrics

CB = DATA / "cb"
FEE = 0.00045


def load_cb():
    """返回 {code: DataFrame(date, open, close, volume, premium)}"""
    out = {}
    for f in sorted(glob.glob(str(CB / "day" / "*.csv.gz"))):
        code = os.path.basename(f).split(".")[0]
        lf = CB / "ls" / f"{code}.csv.gz"
        if not lf.exists():
            continue
        try:
            d = pd.read_csv(f, parse_dates=["date"])
            l = pd.read_csv(lf, parse_dates=["date"])[["date", "premium"]]
        except Exception:
            continue
        if d.empty:
            continue
        d = d.merge(l, on="date", how="left").sort_values("date").reset_index(drop=True)
        d["age"] = np.arange(len(d))
        out[code] = d
    return out


def _panel(pool, cal):
    pos = {d: i for i, d in enumerate(cal)}
    codes = sorted(pool)
    T, N = len(cal), len(codes)
    OP = np.full((T, N), np.nan, np.float32)
    CL = np.full((T, N), np.nan, np.float32)
    PR = np.full((T, N), np.nan, np.float32)
    VOL = np.zeros((T, N), np.int8)
    AGE = np.zeros((T, N), np.int32)
    for j, c in enumerate(codes):
        d = pool[c]
        p = d["date"].map(pos).to_numpy()
        ok = ~pd.isna(p)
        if not ok.any():
            continue
        pp = p[ok].astype(np.int64)
        d = d.loc[ok]
        OP[pp, j] = pd.to_numeric(d["open"], errors="coerce").to_numpy()
        CL[pp, j] = pd.to_numeric(d["close"], errors="coerce").to_numpy()
        PR[pp, j] = pd.to_numeric(d["premium"], errors="coerce").to_numpy()
        VOL[pp, j] = (pd.to_numeric(d["volume"], errors="coerce").fillna(0).to_numpy() > 0).astype(np.int8)
        AGE[pp, j] = d["age"].to_numpy()
    return codes, OP, CL, PR, VOL, AGE


def _path(CL, lo, hi, cols, entry):
    seg = CL[lo:hi + 1][:, cols].astype(np.float64) / entry[None, :]
    v = np.nanmean(seg, axis=1)
    return np.where(np.isfinite(v), v, np.nan)


def run(holdings=20, max_price=150.0, start="2020-12-01", end="2026-12-04", cost=True):
    pool = load_cb()
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, CL, PR, VOL, AGE = _panel(pool, cal)
    T = len(cal)
    me = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values
    me = [pd.Timestamp(x) for x in me]
    pos = {d: i for i, d in enumerate(cal)}

    nav_level = bench_level = 1.0
    nav_pts = [(cal[0], 1.0)]
    bench_pts = [(cal[0], 1.0)]
    prev = []
    rows = []
    for k, d in enumerate(me[:-1]):
        s = pos[d]
        b = s + 1
        if b >= T:
            break
        x = pos[me[k + 1]] + 1
        partial = x >= T
        if partial:
            x = T - 1
        sell_day = cal[x]

        with np.errstate(invalid="ignore"):
            dblow = CL[s] + PR[s]
        elig = (np.isfinite(dblow) & (CL[s] < max_price) & (VOL[s] == 1)
                & (AGE[s] >= 20) & np.isfinite(OP[s]))
        idx = np.flatnonzero(elig)
        if idx.size < holdings:
            continue
        order = idx[np.argsort(dblow[idx], kind="stable")][:holdings]
        entry = OP[b, order].astype(np.float64)
        ok = np.isfinite(entry) & (entry > 0)
        cols = order[ok]
        ent = entry[ok]
        if not len(cols):
            continue
        exitp = (CL[x, cols] if partial else OP[x, cols]).astype(np.float64)
        bad = ~np.isfinite(exitp)
        if bad.any():
            exitp[bad] = CL[x, cols[bad]].astype(np.float64)
        bad = ~np.isfinite(exitp)
        if bad.any():
            exitp[bad] = ent[bad]

        vp = _path(CL, b, x, cols, ent)
        for i, t in enumerate(range(b, x + 1)):
            if np.isfinite(vp[i]):
                nav_pts.append((cal[t], nav_level * float(vp[i])))

        gross = float(np.mean(exitp / ent - 1))
        replaced = 1.0 if not prev else len(set(cols.tolist()) - set(prev)) / len(cols)
        c_ = FEE * replaced * (1 if k == 0 else 2) if cost else 0.0
        net = gross - c_
        nav_level *= 1 + net
        nav_pts[-1] = (sell_day, nav_level)

        eb = OP[b, idx].astype(np.float64)
        bok = np.isfinite(eb) & (eb > 0)
        idb, eb = idx[bok], eb[bok]
        if len(idb):
            vb = _path(CL, b, x, idb, eb)
            exb = (CL[x, idb] if partial else OP[x, idb]).astype(np.float64)
            badb = ~np.isfinite(exb)
            if badb.any():
                exb[badb] = CL[x, idb[badb]].astype(np.float64)
            badb = ~np.isfinite(exb)
            if badb.any():
                exb[badb] = eb[badb]
            bgross = float(np.mean(exb / eb - 1))
            for i, t in enumerate(range(b, x + 1)):
                if np.isfinite(vb[i]):
                    bench_pts.append((cal[t], bench_level * float(vb[i])))
            bench_level *= 1 + bgross
            bench_pts[-1] = (sell_day, bench_level)

        rows.append({"signal_date": d.date(), "buy_date": cal[b].date(), "sell_date": sell_day.date(),
                     "n_pool": int(idx.size), "picks": len(cols), "replaced": round(replaced, 3),
                     "gross": round(gross, 5), "cost": round(c_, 6), "net": round(net, 5),
                     "nav": round(nav_level, 5)})
        prev = cols.tolist()

    nav_s = pd.Series(dict(nav_pts))
    nav_s = nav_s[~nav_s.index.duplicated(keep="last")]
    bench_s = pd.Series(dict(bench_pts))
    bench_s = bench_s[~bench_s.index.duplicated(keep="last")]
    m = metrics(nav_s, "D")
    mb = metrics(bench_s, "D") if len(bench_s) > 2 else {}
    tr = pd.DataFrame(rows)
    summary = {"strategy": f"cb_dblow N={holdings}", "holdings": holdings,
               "strat": m, "bench": mb,
               "excess_cagr": round(m.get("cagr", 0) - mb.get("cagr", 0), 4),
               "rebal": len(tr),
               "avg_replaced": round(tr["replaced"].mean(), 3) if len(tr) else 0,
               "codes": len(pool), "by_year": _by_year(nav_s, bench_s)}
    return summary, tr, nav_s


def _by_year(nav, bench):
    out = {}
    for y, seg in nav.groupby(nav.index.year):
        bseg = bench[bench.index.year == y]
        if len(seg) < 2 or len(bseg) < 2:
            continue
        r = seg.iloc[-1] / seg.iloc[0] - 1
        rb = bseg.iloc[-1] / bseg.iloc[0] - 1
        out[str(y)] = {"strat": round(float(r), 4), "bench": round(float(rb), 4),
                       "excess_pp": round(float(r - rb) * 100, 2)}
    return out
