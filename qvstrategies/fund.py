"""fund：基本面 PIT 三臂（预注册 BRIEF18）。

- 数据：data/fin（东财季频业绩报表，含 NOTICE_DATE）+ all_daily_bs 日线
- PIT：调仓日 T 只用 NOTICE_DATE <= T 的最新报告
- 因子：PB = close/BPS；ROE_ann = WEIGHTAVG_ROE / 报告期占全年比例
- 三臂：value(PB 升)、quality(ROE 降)、combo(z(-PB)+z(ROE) 降)
- 成交/成本/基准同 smallcap
"""
import glob
import os
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import DATA, period_cost, metrics

DAILY = DATA / "all_daily_bs"
FIN = DATA / "fin"
CACHE = Path.home() / ".cache" / "qvcache"
PREFIX = ("60", "00", "30", "68")


def _load_one(path):
    try:
        d = pd.read_csv(path, parse_dates=["date"],
                        usecols=["date", "open", "close", "pctChg", "isST", "tradestatus"])
    except Exception:
        return None
    if d.empty:
        return None
    d = d.sort_values("date").reset_index(drop=True)
    d["fac"] = (1 + pd.to_numeric(d["pctChg"], errors="coerce").fillna(0) / 100).cumprod() / d["close"]
    d["ao"] = d["open"] * d["fac"]
    d["ac"] = d["close"] * d["fac"]
    d["age"] = np.arange(len(d))
    return d


def load_pool(force=False):
    """全 A（60/00/30/68）日线池，pickle 缓存。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    pk = CACHE / "daily_all.pkl"
    if pk.exists() and not force:
        with open(pk, "rb") as f:
            return pickle.load(f)
    from multiprocessing import Pool
    files = [f for f in sorted(glob.glob(str(DAILY / "*.csv.gz")))
             if os.path.basename(f)[:2] in PREFIX]
    out = {}
    with Pool(8) as p:
        for f, d in zip(files, p.imap(_load_one, files, chunksize=40)):
            if d is not None:
                out[os.path.basename(f).split(".")[0]] = d
    with open(pk, "wb") as f:
        pickle.dump(out, f, protocol=4)
    return out


def load_fin():
    rows = []
    for f in sorted(FIN.glob("*.csv.gz")):
        try:
            rows.append(pd.read_csv(f))
        except Exception:
            continue
    df = pd.concat(rows, ignore_index=True)
    df = df.dropna(subset=["NOTICE_DATE"])
    df["notice"] = pd.to_datetime(df["NOTICE_DATE"]).dt.normalize()
    df["report"] = pd.to_datetime(df["REPORTDATE"]).dt.normalize()
    q = df["QDATE"].astype(str).str.extract(r"(\d)$")[0].astype(float)
    frac = q.map({1: 4.0, 2: 2.0, 3: 4.0 / 3, 4: 1.0})
    df["roe_ann"] = pd.to_numeric(df["WEIGHTAVG_ROE"], errors="coerce") * frac
    df["bps"] = pd.to_numeric(df["BPS"], errors="coerce")
    df["code"] = df["SECURITY_CODE"].astype(str).str.zfill(6)
    df = df.sort_values("notice")
    df = df.drop_duplicates(["code", "report"], keep="last")
    df = df.sort_values(["code", "notice", "report"]).drop_duplicates(["code", "notice"], keep="last")
    out = {}
    for c, g in df.groupby("code"):
        out[c] = g.sort_values("notice")[["notice", "bps", "roe_ann"]].reset_index(drop=True)
    return out


def _panel(pool, cal):
    pos = {d: i for i, d in enumerate(cal)}
    codes = sorted(pool)
    T, N = len(cal), len(codes)
    OP = np.full((T, N), np.nan, np.float32)
    AC = np.full((T, N), np.nan, np.float32)
    RAW = np.full((T, N), np.nan, np.float32)
    ST = np.zeros((T, N), np.int8)
    TS = np.zeros((T, N), np.int8)
    AGE = np.zeros((T, N), np.int32)
    for j, c in enumerate(codes):
        d = pool[c]
        p = d["date"].map(pos).to_numpy()
        ok = ~pd.isna(p)
        if not ok.any():
            continue
        pp = p[ok].astype(np.int64)
        d = d.loc[ok]
        OP[pp, j] = d["ao"].to_numpy()
        AC[pp, j] = d["ac"].to_numpy()
        RAW[pp, j] = d["close"].to_numpy()
        ST[pp, j] = pd.to_numeric(d["isST"], errors="coerce").fillna(1).to_numpy().astype(np.int8)
        TS[pp, j] = pd.to_numeric(d["tradestatus"], errors="coerce").fillna(0).to_numpy().astype(np.int8)
        AGE[pp, j] = d["age"].to_numpy()
    return codes, OP, AC, RAW, ST, TS, AGE


def _pit(codes, fin, cal):
    """把最新公告值铺到交易日矩阵上。"""
    T, N = len(cal), len(codes)
    BPS = np.full((T, N), np.nan, np.float32)
    ROE = np.full((T, N), np.nan, np.float32)
    cv = cal.values.astype("datetime64[D]")
    for j, c in enumerate(codes):
        g = fin.get(c)
        if g is None or g.empty:
            continue
        nd = g["notice"].values.astype("datetime64[D]")
        idx = np.searchsorted(cv, nd, side="left")
        keep = (idx < T) & (idx >= 0)
        if not keep.any():
            continue
        idx = idx[keep]
        bps = g["bps"].to_numpy()[keep]
        roe = g["roe_ann"].to_numpy()[keep]
        order = np.argsort(idx, kind="stable")
        for k in order:
            BPS[idx[k]:, j] = bps[k]
            ROE[idx[k]:, j] = roe[k]
    return BPS, ROE


def _path(AC, lo, hi, cols, entry):
    seg = AC[lo:hi + 1][:, cols].astype(np.float64) / entry[None, :]
    v = np.nanmean(seg, axis=1)
    return np.where(np.isfinite(v), v, np.nan)


def _z(x):
    m = np.isfinite(x)
    if m.sum() < 10:
        return np.full_like(x, np.nan)
    mu, sd = np.nanmean(x[m]), np.nanstd(x[m])
    return (x - mu) / sd if sd > 0 else np.zeros_like(x)


def run(arm="value", holdings=50, start="2020-12-01", end="2026-12-04", cost=True, capital=0.0):
    pool = load_pool()
    fin = load_fin()
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, RAW, ST, TS, AGE = _panel(pool, cal)
    BPS, ROE = _pit(codes, fin, cal)
    T = len(cal)
    pos = {d: i for i, d in enumerate(cal)}
    me = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values
    me = [pd.Timestamp(x) for x in me]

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

        with np.errstate(invalid="ignore", divide="ignore"):
            pb = RAW[s].astype(np.float64) / BPS[s].astype(np.float64)
            roe = ROE[s].astype(np.float64)
        zval = _z(-pb)
        zq = _z(roe)
        combo = zval + zq
        base = (np.isfinite(RAW[s]) & (ST[s] == 0) & (TS[s] == 1)
                & (RAW[s] >= 1.0) & (AGE[s] >= 250) & (BPS[s] > 0))
        if arm == "value":
            ok = base & np.isfinite(pb) & (pb > 0)
            key = pb
        elif arm == "quality":
            ok = base & np.isfinite(roe)
            key = -roe
        else:
            ok = base & np.isfinite(combo)
            key = -combo
        idx = np.flatnonzero(ok)
        if idx.size < holdings:
            continue
        order = idx[np.argsort(key[idx], kind="stable")][:holdings]
        entry = OP[b, order].astype(np.float64)
        good = np.isfinite(entry) & (entry > 0)
        cols = order[good]
        ent = entry[good]
        if not len(cols):
            continue
        exitp = (AC[x, cols] if partial else OP[x, cols]).astype(np.float64)
        bad = ~np.isfinite(exitp)
        if bad.any():
            exitp[bad] = AC[x, cols[bad]].astype(np.float64)
        bad = ~np.isfinite(exitp)
        if bad.any():
            exitp[bad] = ent[bad]

        vp = _path(AC, b, x, cols, ent)
        for i, t in enumerate(range(b, x + 1)):
            if np.isfinite(vp[i]):
                nav_pts.append((cal[t], nav_level * float(vp[i])))

        gross = float(np.mean(exitp / ent - 1))
        replaced = 1.0 if not prev else len(set(cols.tolist()) - set(prev)) / len(cols)
        c_ = period_cost(replaced, sell_day, first=(k == 0), capital=capital, n_pos=holdings) if cost else 0.0
        net = gross - c_
        nav_level *= 1 + net
        nav_pts[-1] = (sell_day, nav_level)

        eb = OP[b, idx].astype(np.float64)
        bok = np.isfinite(eb) & (eb > 0)
        idb, eb = idx[bok], eb[bok]
        if len(idb):
            vb = _path(AC, b, x, idb, eb)
            exb = (AC[x, idb] if partial else OP[x, idb]).astype(np.float64)
            badb = ~np.isfinite(exb)
            if badb.any():
                exb[badb] = AC[x, idb[badb]].astype(np.float64)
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
    summary = {"strategy": f"fund {arm} N={holdings}", "arm": arm,
               "strat": m, "bench": mb,
               "excess_cagr": round(m.get("cagr", 0) - mb.get("cagr", 0), 4),
               "rebal": len(tr), "avg_replaced": round(tr["replaced"].mean(), 3) if len(tr) else 0,
               "by_year": _by_year(nav_s, bench_s)}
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
