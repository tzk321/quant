#!/usr/bin/env python3
"""BRIEF40 辅助：只算最后一期的两腿名单 + 最小可执行本金（不做全回测）。"""
import json
import numpy as np
import pandas as pd

from qvstrategies.factor import _panel, load_pool
from divlowvol import load_div


def build(asof="2026-12-09"):
    pool = load_pool()
    start, end = pd.Timestamp("2020-12-01"), pd.Timestamp(asof)
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    T = len(cal)
    ret = np.full(AC.shape, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    vol60 = pd.DataFrame(ret).rolling(60, min_periods=40).std().to_numpy() * np.sqrt(252)
    elig0 = (ST == 0) & (TS == 1) & (RAW >= 1.0) & (AGE >= 250)

    me = [pd.Timestamp(x) for x in
          pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values]
    d = me[-1]
    S = int(cal.get_loc(d))
    b = min(S + 1, T - 1)

    # size 腿
    score = -MC[S].astype(np.float64)
    ok = elig0[S] & np.isfinite(RAW[S]) & np.isfinite(score) & np.isfinite(OP[b]) & (OP[b] > 0)
    idx = np.flatnonzero(ok)
    order = idx[np.argsort(-score[idx], kind="stable")][:50]
    size_codes = [codes[i] for i in order]

    # trend 判定（全市场等权 vs MA200）
    br = np.full(T, np.nan)
    for t in range(1, T):
        m = elig0[t] & np.isfinite(ret[t])
        if m.sum() >= 100:
            br[t] = float(np.nanmean(ret[t][m]))
    bench = pd.Series(np.cumprod(1 + np.nan_to_num(br)), index=cal)
    ma = bench.rolling(200, min_periods=200).mean()
    w = 0.0 if (np.isfinite(ma.iloc[S]) and bench.iloc[S] < ma.iloc[S]) else 1.0

    # 红利低波腿
    div = load_div()
    bycode = {}
    for c, g in div.groupby("code"):
        bycode[c] = (g["exdate"].values.astype("datetime64[D]"), g["dps"].values)

    def dps_ttm(code, asof_ts):
        v = bycode.get(code)
        if v is None:
            return 0.0
        exs, ds = v
        a = np.datetime64(pd.Timestamp(asof_ts).date(), "D")
        m = (exs <= a) & (exs > a - np.timedelta64(365, "D"))
        return float(ds[m].sum())

    okd = (np.isfinite(RAW[S]) & (ST[S] == 0) & (TS[S] == 1) & (RAW[S] >= 1.0)
           & (AGE[S] >= 250) & np.isfinite(vol60[S])
           & np.isfinite(OP[b]) & (OP[b] > 0))
    idx = np.flatnonzero(okd)
    px = AC[S].astype(np.float64)
    dy = np.array([(dps_ttm(codes[i], cal[S]) / px[i]) if px[i] > 0 else np.nan for i in idx])
    good = np.isfinite(dy)
    idx, dy = idx[good], dy[good]
    thr = np.quantile(dy, 0.70)
    sel = idx[dy >= thr]
    vv = vol60[S, sel]
    order = sel[np.argsort(vv, kind="stable")][:50]
    div_codes = [codes[i] for i in order]

    def price(c):
        df = pool.get(c)
        return float(df["close"].iloc[-1]) if df is not None else None

    def leg_min(cs, share):
        need = sum(price(c) * 100 for c in cs if price(c))
        return need / share if share > 0 else 0.0, need

    a_min, a_need = leg_min(size_codes, 0.5) if w > 0 else (0.0, 0.0)
    b_min, b_need = leg_min(div_codes, 0.5)
    return {
        "signal_date": str(cal[S].date()), "exec_date": str(cal[b].date()),
        "w_trend": w, "n_size": len(size_codes), "n_div": len(div_codes),
        "size_one_lot_yuan": round(a_need, 0), "div_one_lot_yuan": round(b_need, 0),
        "min_capital_total": round(max(a_min, b_min) + 1000, 0),
        "size_prices_median": round(float(np.median([price(c) for c in size_codes if price(c)])), 2),
        "div_prices_median": round(float(np.median([price(c) for c in div_codes if price(c)])), 2),
    }


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=1))
