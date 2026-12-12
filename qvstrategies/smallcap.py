"""smallcap：微盘轮动（预注册规格，保留作对照）。

规则：
- 池：文件名 60/00 开头（含 .sz/.sh）；剔 ST、上市<60 交易日、当日停牌、不复权收盘<1、turn<=0
- 信号：每月最后一个交易日，按流通市值 close*volume/turn 升序取 N 只（volume 单位股，turn 为 %）
- 成交：次月首个交易日开盘买入，下个调仓日的次一交易日开盘卖出；期末按最后一天收盘 MTM
- 成本：COST-POLICY v1（留存不收费，只对名册变动收双边）
- 基准：同池等权（同过滤），期内日频再平衡，零成本
"""
import glob
import os

import numpy as np
import pandas as pd

from qvcore.core import DATA, period_cost, metrics
from qvcore.trading import MODES, band_pct, limit_flags_mode, path_with_sales, sell_plan

DAILY = DATA / "all_daily_bs"


def _load_code(path, code=None):
    d = pd.read_csv(path, parse_dates=["date"])
    if d.empty:
        return None
    d = d.sort_values("date").reset_index(drop=True)
    if code is None:
        code = os.path.basename(path).split(".")[0]
    pct = pd.to_numeric(d["pctChg"], errors="coerce")
    st = pd.to_numeric(d.get("isST"), errors="coerce").fillna(0).to_numpy()
    # 板幅存成列，判定口径（一字板 / 收盘涨跌幅）在 _panel 里选
    d["bnd"] = band_pct(code, d["date"].values.astype("datetime64[D]"), st)
    d["fac"] = (1 + pct.fillna(0) / 100).cumprod() / d["close"]
    d["ao"] = d["open"] * d["fac"]
    d["ac"] = d["close"] * d["fac"]
    d["age"] = np.arange(len(d))
    return d


def load_pool(limit=None):
    out = {}
    for f in sorted(glob.glob(str(DAILY / "*.csv.gz"))):
        base = os.path.basename(f).split(".")[0]
        if not (base.startswith("60") or base.startswith("00")):
            continue
        d = _load_code(f, base)
        if d is not None:
            out[base] = d
        if limit and len(out) >= limit:
            break
    return out


def _panel(pool, cal, limit_mode="open"):
    pos = {d: i for i, d in enumerate(cal)}
    codes = sorted(pool)
    T, N = len(cal), len(codes)
    OP = np.full((T, N), np.nan, np.float32)
    AC = np.full((T, N), np.nan, np.float32)
    MC = np.full((T, N), np.nan, np.float32)
    RAW = np.full((T, N), np.nan, np.float32)
    ST = np.zeros((T, N), np.int8)
    TS = np.zeros((T, N), np.int8)
    AGE = np.zeros((T, N), np.int32)
    LIMUP = np.zeros((T, N), np.int8)
    LIMDN = np.zeros((T, N), np.int8)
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
        with np.errstate(divide="ignore", invalid="ignore"):
            # volume 单位股、turn 为百分比 → close*volume/turn = 流通市值（元）
            MC[pp, j] = (d["close"].to_numpy() * d["volume"].to_numpy()
                         / pd.to_numeric(d["turn"], errors="coerce").to_numpy())
        ST[pp, j] = pd.to_numeric(d["isST"], errors="coerce").fillna(1).to_numpy().astype(np.int8)
        TS[pp, j] = pd.to_numeric(d["tradestatus"], errors="coerce").fillna(0).to_numpy().astype(np.int8)
        AGE[pp, j] = d["age"].to_numpy()
        up, dn = limit_flags_mode(limit_mode,
                                  pd.to_numeric(d["pctChg"], errors="coerce").to_numpy(dtype="float64"),
                                  d["bnd"].to_numpy(dtype="float64"),
                                  op=pd.to_numeric(d["open"], errors="coerce").to_numpy(dtype="float64"),
                                  pre=pd.to_numeric(d["preclose"], errors="coerce").to_numpy(dtype="float64"))
        LIMUP[pp, j] = up
        LIMDN[pp, j] = dn
    MC[~np.isfinite(MC)] = np.nan
    MC[MC <= 0] = np.nan
    return codes, OP, AC, MC, RAW, ST, TS, AGE, LIMUP, LIMDN


def _run_path(AC, lo, hi, cols, entry):
    seg = AC[lo:hi + 1][:, cols].astype(np.float64) / entry[None, :]
    v = np.nanmean(seg, axis=1)
    return np.where(np.isfinite(v), v, np.nan)


def run(holdings=20, start="2020-12-01", end=None, cost=True, limit=True, delist=True,
        limit_mode="open", capital=0.0):
    if limit_mode not in MODES:
        raise ValueError(f"limit_mode 只能是 {MODES}，收到 {limit_mode!r}")
    pool = load_pool()
    start = pd.Timestamp(start)
    end = pd.Timestamp(end) if end else max(df["date"].max() for df in pool.values())
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, MC, RAW, ST, TS, AGE, LIMUP, LIMDN = _panel(pool, cal, limit_mode)
    T = len(cal)
    me = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values
    me = [pd.Timestamp(x) for x in me]
    pos = {d: i for i, d in enumerate(cal)}

    nav_level = bench_level = 1.0
    nav_pts = [(cal[0], 1.0)]
    bench_pts = [(cal[0], 1.0)]
    prev = []
    rows = []
    excl = 0            # 因涨停买不到而被剔除的次数
    delayed = 0         # 因跌停顺延卖出的仓次数
    delisted = 0        # 持仓期内退市的仓次数
    for k, d in enumerate(me[:-1]):
        s = pos[d]
        nxt = pos[me[k + 1]]
        b = s + 1
        if b >= T:
            break
        x = nxt + 1
        partial = x >= T
        if partial:
            x = T - 1
        sell_day = cal[x]

        elig = (np.isfinite(MC[s]) & (ST[s] == 0) & (TS[s] == 1)
                & (RAW[s] >= 1.0) & (AGE[s] >= 60))
        idx = np.flatnonzero(elig)
        if idx.size < holdings:
            continue
        order = idx[np.argsort(MC[s, idx], kind="stable")][:holdings]
        entry = OP[b, order].astype(np.float64)
        ok = np.isfinite(entry) & (entry > 0)
        cols, ent = order[ok], entry[ok]
        n_excl = 0
        if limit and len(cols):
            keep = LIMUP[b, cols] != 1      # 买入日涨停 → 买不到，剔除且不补下一名
            n_excl = int((~keep).sum())
            cols, ent = cols[keep], ent[keep]
            excl += n_excl
        if not len(cols):
            continue
        px0 = (AC[x, cols] if partial else OP[x, cols]).astype(np.float64)
        bad = ~np.isfinite(px0)
        if bad.any():
            px0[bad] = AC[x, cols[bad]].astype(np.float64)
        bad = ~np.isfinite(px0)
        if bad.any():
            px0[bad] = ent[bad]

        # 卖出：跌停顺延（最多 5 个交易日）；持仓期内永久无行情视为退市，按最后一个有价日清仓
        sx, exitp, _late = sell_plan(AC, LIMDN, x, cols, px0, T - 1, limit=limit)
        notes = []
        gone = np.zeros(len(cols), dtype=bool)
        for i, c in enumerate(cols if delist else []):
            have = np.flatnonzero(np.isfinite(AC[b:, int(c)]))
            if not len(have):
                continue
            last = b + int(have[-1])
            if last < x:
                gone[i] = True
                sx[i] = last
                exitp[i] = float(AC[last, int(c)])
                notes.append(f"退市:{codes[int(c)]}@{cal[last].date()}")
        for i in np.flatnonzero(sx > x):
            notes.append(f"跌停顺延:{codes[int(cols[i])]}@{cal[sx[i]].date()}")
        delayed += int((sx > x).sum())
        delisted += int(gone.sum())
        t_sell = int(max(x, int(sx.max())))

        # 策略期内日频路径
        vp = path_with_sales(AC, b, t_sell, cols, ent, sx, exitp)
        for i, t in enumerate(range(b, t_sell + 1)):
            if np.isfinite(vp[i]):
                nav_pts.append((cal[t], nav_level * float(vp[i])))

        gross = float(np.mean(exitp / ent - 1))
        replaced = 1.0 if not prev else len(set(cols.tolist()) - set(prev)) / len(cols)
        c_ = period_cost(replaced, sell_day, first=(k == 0), capital=capital, n_pos=holdings) if cost else 0.0
        net = gross - c_
        nav_level *= 1 + net
        nav_pts[-1] = (cal[t_sell], nav_level)

        # 基准：同池等权，期内日频
        eb = OP[b, idx].astype(np.float64)
        bok = np.isfinite(eb) & (eb > 0)
        idb, eb = idx[bok], eb[bok]
        if len(idb):
            vb = _run_path(AC, b, x, idb, eb)
            exb = AC[x, idb].astype(np.float64) if partial else OP[x, idb].astype(np.float64)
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
                     "nav": round(nav_level, 5), "excl_limit": n_excl, "notes": ";".join(notes)})
        prev = cols.tolist()

    nav_s = pd.Series(dict(nav_pts))
    nav_s = nav_s[~nav_s.index.duplicated(keep="last")]
    bench_s = pd.Series(dict(bench_pts))
    bench_s = bench_s[~bench_s.index.duplicated(keep="last")]
    m = metrics(nav_s, "D")
    mb = metrics(bench_s, "D") if len(bench_s) > 2 else {}
    tr = pd.DataFrame(rows)
    summary = {"strategy": f"smallcap N={holdings}", "holdings": holdings,
               "limit": bool(limit), "delist": bool(delist), "limit_mode": limit_mode if limit else None,
               "limit_skips": excl, "sell_delayed": delayed, "delisted": delisted,
               "strat": m, "bench": mb,
               "excess_cagr": round(m.get("cagr", 0) - mb.get("cagr", 0), 4),
               "rebal": len(tr), "avg_replaced": round(tr["replaced"].mean(), 3) if len(tr) else 0}
    return summary, tr, nav_s
