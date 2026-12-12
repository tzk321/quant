"""factor：BRIEF19 因子池封闭搜索（17 个候选，一次加载全部跑）。

因子方向统一为「分数越高越好」：
  pb->-pb, pe->-pe, ps->-ps, roe->+roe, gm->+gm, nm->+nm,
  yoy_rev->+YSTZ, yoy_np->+SJLTZ, vol60->-vol, mdd60->+mdd(负值越大越好),
  size->-MC, mom120->+mom
组合：单因子 top50；多因子 zscore 等权合成后 top50。
"""
import glob
import json
import os
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import DATA, period_cost, metrics
from qvcore.paths import CACHE as _CACHE
from qvcore.trading import MODES, band_pct, limit_flags_mode, path_with_sales, sell_plan

DAILY = DATA / "all_daily_bs"
FIN = DATA / "fin"
LISTING = DATA / "listing.json"
CACHE = _CACHE
PREFIX = ("60", "00", "30", "68")
AGE_MODES = ("day", "row")   # day=真实上市日；row=数据内行序号（旧）

SINGLE = ["pb", "pe", "ps", "roe", "gm", "nm", "yoy_rev", "yoy_np", "vol60", "mdd60", "size", "mom120"]
MULTI = {
    "val_qual": ["pb", "roe"],
    "val_lowvol": ["pb", "vol60"],
    "qual_lowvol": ["roe", "vol60"],
    "val_qual_lowvol": ["pb", "roe", "vol60"],
    "all12": SINGLE,
}
ARMS = SINGLE + list(MULTI)


def _load_one(path):
    try:
        d = pd.read_csv(path, parse_dates=["date"],
                        usecols=["date", "open", "high", "low", "preclose", "close", "pctChg",
                                 "isST", "tradestatus", "volume", "amount", "turn"])
    except Exception:
        return None
    if d.empty:
        return None
    d = d.sort_values("date").reset_index(drop=True)
    code = os.path.basename(path).split(".")[0]
    pct = pd.to_numeric(d["pctChg"], errors="coerce")
    # 板幅按板块/ST 区分（见 qvcore/trading.py）；存成列，判定口径在 _panel 里选
    st = pd.to_numeric(d["isST"], errors="coerce").fillna(0).to_numpy()
    d["bnd"] = band_pct(code, d["date"].values.astype("datetime64[D]"), st)
    d["fac"] = (1 + pct.fillna(0) / 100).cumprod() / d["close"]
    d["ao"] = d["open"] * d["fac"]
    d["ac"] = d["close"] * d["fac"]
    # v6：量价因子需要 high/low/amount。ah/al 同口径后复权（× fac），amt 是**原始成交额**（元，不复权）
    d["ah"] = pd.to_numeric(d["high"], errors="coerce") * d["fac"]
    d["al"] = pd.to_numeric(d["low"], errors="coerce") * d["fac"]
    d["amt"] = pd.to_numeric(d["amount"], errors="coerce")
    vol = pd.to_numeric(d["volume"], errors="coerce")
    turn = pd.to_numeric(d["turn"], errors="coerce")
    with np.errstate(divide="ignore", invalid="ignore"):
        # volume 单位是股（不是手），turn 是百分比：close*volume/turn 直接得流通市值（元）
        d["mc"] = d["close"] * vol / turn
    d["age"] = np.arange(len(d))
    return d


def load_listing():
    """读 data/listing.json → {code: (ipo, out)}，都是 datetime64[D]；out 为 None 表示未退市。

    文件不存在/读坏了返回 None，调用方回退到 AGE 行序号口径并打印警告。
    """
    if not LISTING.exists():
        return None
    try:
        raw = json.loads(LISTING.read_text(encoding="utf-8")).get("stocks", {})
    except (OSError, json.JSONDecodeError) as e:
        print(f"⚠ data/listing.json 读不了（{type(e).__name__}: {e}），退回 AGE 行序号口径")
        return None
    out = {}
    for c, v in raw.items():
        ipo = v.get("ipo") or ""
        if not ipo:
            continue
        o = v.get("out") or ""
        out[str(c)] = (np.datetime64(ipo, "D"),
                       np.datetime64(o, "D") if o else None)
    return out or None


def load_pool(force=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    import hashlib
    tag = hashlib.md5(str(DATA).encode()).hexdigest()[:8]   # 不同 QV_DATA 不共用缓存
    pk = CACHE / f"daily_all_v6_{tag}.pkl"      # v6：多读 high/low/amount（ah/al/amt 列）；v5 无这三列
    #                                            # v5：预计算 band 列（limup/limdn 改在 _panel 算）
    if pk.exists() and not force:
        try:
            with open(pk, "rb") as f:
                return pickle.load(f)
        except Exception as e:      # 缓存由旧版本 pandas 写成，直接重建
            print(f"缓存不可用（{type(e).__name__}: {e}），重建…")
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


def _num(s):
    return pd.to_numeric(s, errors="coerce")


def load_fin():
    """返回 code -> DataFrame(notice, report, bps, roe, gm, nm, yoy_rev, yoy_np, np, rev)"""
    rows = []
    for f in sorted(FIN.glob("*.csv.gz")):
        try:
            rows.append(pd.read_csv(f))
        except Exception:
            continue
    df = pd.concat(rows, ignore_index=True)
    df = df.dropna(subset=["NOTICE_DATE", "REPORTDATE"])
    df["notice"] = pd.to_datetime(df["NOTICE_DATE"]).dt.normalize()
    df["report"] = pd.to_datetime(df["REPORTDATE"]).dt.normalize()
    q = df["QDATE"].astype(str).str.extract(r"(\d)$")[0].astype(float)
    frac = q.map({1: 4.0, 2: 2.0, 3: 4.0 / 3, 4: 1.0}).fillna(1.0)
    df["roe"] = _num(df["WEIGHTAVG_ROE"]) * frac
    df["bps"] = _num(df["BPS"])
    df["gm"] = _num(df["XSMLL"])
    df["yoy_rev"] = _num(df["YSTZ"])
    df["yoy_np"] = _num(df["SJLTZ"])
    df["np"] = _num(df["PARENT_NETPROFIT"])
    df["rev"] = _num(df["TOTAL_OPERATE_INCOME"])
    df["code"] = df["SECURITY_CODE"].astype(str).str.zfill(6)

    # 数据质量：极端 ROE、非正 BPS 置空（BRIEF19 §0）
    df.loc[df["roe"].abs() > 100, "roe"] = np.nan
    df.loc[df["bps"] <= 0, "bps"] = np.nan

    df = df.sort_values("notice")
    df = df.drop_duplicates(["code", "report"], keep="last")
    df = df.sort_values(["code", "notice", "report"]).drop_duplicates(["code", "notice"], keep="last")

    # TTM：本期累计 + 上年年报 - 上年同期累计
    df["y"] = df["report"].dt.year
    df["md"] = df["report"].dt.strftime("%m-%d")
    key = df.set_index(["code", "y", "md"])[["np", "rev"]]
    prev = df[["code", "y", "md"]].copy()
    prev["y"] += 1
    prev = prev.join(key, on=["code", "y", "md"])
    df["np_prev"] = prev[["np", "rev"]].iloc[:, 0].to_numpy()
    df["rev_prev"] = prev[["np", "rev"]].iloc[:, 1].to_numpy()
    ann = df[df["md"] == "12-31"][["code", "y", "np", "rev"]].copy()
    ann["y"] += 1
    ann = ann.set_index(["code", "y"])
    idx = pd.MultiIndex.from_arrays([df["code"], df["y"]])
    df["np_ann"] = ann["np"].reindex(idx).to_numpy()
    df["rev_ann"] = ann["rev"].reindex(idx).to_numpy()

    qfrac = df["md"].map({"03-31": 4.0, "06-30": 2.0, "09-30": 4.0 / 3, "12-31": 1.0}).fillna(1.0)
    df["np_ttm"] = df["np"] + df["np_ann"] - df["np_prev"]
    df["rev_ttm"] = df["rev"] + df["rev_ann"] - df["rev_prev"]
    bad = df["np_ttm"].isna()
    df.loc[bad, "np_ttm"] = df.loc[bad, "np"] * qfrac[bad]
    bad = df["rev_ttm"].isna()
    df.loc[bad, "rev_ttm"] = df.loc[bad, "rev"] * qfrac[bad]
    df["nm"] = df["np_ttm"] / df["rev_ttm"].replace(0, np.nan) * 100.0

    out = {}
    for c, g in df.groupby("code"):
        out[c] = g.sort_values("notice")[
            ["notice", "bps", "roe", "gm", "nm", "yoy_rev", "yoy_np", "np_ttm", "rev_ttm"]
        ].reset_index(drop=True)
    return out


def _panel(pool, cal, limit_mode="open", listing=None, age_mode="day"):
    pos = {d: i for i, d in enumerate(cal)}
    codes = sorted(pool)
    T, N = len(cal), len(codes)
    cv = cal.values.astype("datetime64[D]")
    OP = np.full((T, N), np.nan, np.float32)
    AC = np.full((T, N), np.nan, np.float32)
    AH = np.full((T, N), np.nan, np.float32)
    AL = np.full((T, N), np.nan, np.float32)
    AMT = np.full((T, N), np.nan, np.float32)
    VOL = np.full((T, N), np.nan, np.float32)
    TURN = np.full((T, N), np.nan, np.float32)
    PRE = np.full((T, N), np.nan, np.float32)
    PCT = np.full((T, N), np.nan, np.float32)
    RAW = np.full((T, N), np.nan, np.float32)
    MC = np.full((T, N), np.nan, np.float32)
    ST = np.zeros((T, N), np.int8)
    TS = np.zeros((T, N), np.int8)
    AGE = np.zeros((T, N), np.int32)        # 数据内行序号（旧口径）
    AGED = np.full((T, N), -1, np.int32)    # 距 ipoDate 的自然日数（新口径）；-1=未知
    OUT = np.zeros((T, N), np.int8)         # 1 = 当日 >= outDate（已退市）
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
        AH[pp, j] = d["ah"].to_numpy()
        AL[pp, j] = d["al"].to_numpy()
        AMT[pp, j] = d["amt"].to_numpy()
        VOL[pp, j] = _num(d["volume"]).to_numpy()
        TURN[pp, j] = _num(d["turn"]).to_numpy()
        PRE[pp, j] = _num(d["preclose"]).to_numpy()
        PCT[pp, j] = _num(d["pctChg"]).to_numpy()
        RAW[pp, j] = d["close"].to_numpy()
        MC[pp, j] = d["mc"].to_numpy()
        ST[pp, j] = _num(d["isST"]).fillna(1).to_numpy().astype(np.int8)
        TS[pp, j] = _num(d["tradestatus"]).fillna(0).to_numpy().astype(np.int8)
        AGE[pp, j] = d["age"].to_numpy()
        if listing is not None:
            ipo, out = listing.get(c, (None, None))
            if ipo is not None:
                AGED[pp, j] = (cv[pp] - ipo).astype("timedelta64[D]").astype(np.int32)
            if out is not None:
                OUT[pp, j] = (cv[pp] >= out).astype(np.int8)
        up, dn = limit_flags_mode(limit_mode,
                                  _num(d["pctChg"]).to_numpy(dtype="float64"),
                                  d["bnd"].to_numpy(dtype="float64"),
                                  op=_num(d["open"]).to_numpy(dtype="float64"),
                                  pre=_num(d["preclose"]).to_numpy(dtype="float64"))
        LIMUP[pp, j] = up
        LIMDN[pp, j] = dn
    MC[~np.isfinite(MC)] = np.nan
    MC[MC <= 0] = np.nan
    return codes, OP, AC, AH, AL, AMT, VOL, TURN, PRE, PCT, RAW, MC, ST, TS, AGE, AGED, OUT, LIMUP, LIMDN


def _pit(codes, fin, cal, field):
    T, N = len(cal), len(codes)
    M = np.full((T, N), np.nan, np.float32)
    cv = cal.values.astype("datetime64[D]")
    for j, c in enumerate(codes):
        g = fin.get(c)
        if g is None or g.empty:
            continue
        v = g[field].to_numpy()
        ok = np.isfinite(v.astype(np.float64))
        if not ok.any():
            continue
        nd = g["notice"].values.astype("datetime64[D]")[ok]
        v = v[ok]
        idx = np.searchsorted(cv, nd, side="left")
        keep = idx < T
        if not keep.any():
            continue
        idx, v = idx[keep], v[keep]
        order = np.argsort(idx, kind="stable")
        for k in order:
            M[idx[k]:, j] = v[k]
    return M


def _winsor(x):
    m = np.isfinite(x)
    if m.sum() < 30:
        return x
    lo, hi = np.nanpercentile(x[m], [1, 99])
    return np.clip(x, lo, hi)


def _z(x):
    m = np.isfinite(x)
    if m.sum() < 10:
        return np.full_like(x, np.nan)
    mu, sd = np.nanmean(x[m]), np.nanstd(x[m])
    return (x - mu) / sd if sd > 0 else np.zeros_like(x)


def _path(AC, lo, hi, cols, entry):
    seg = AC[lo:hi + 1][:, cols].astype(np.float64) / entry[None, :]
    v = np.nanmean(seg, axis=1)
    return np.where(np.isfinite(v), v, np.nan)


def build_scores(arm, S, factors):
    """S=信号日索引；factors=dict name->整条矩阵。返回分数（越高越好）。"""
    if arm in MULTI:
        zs = []
        for f in MULTI[arm]:
            v = _winsor(factors[f][S].astype(np.float64))
            zs.append(_z(v))
        score = np.nansum(np.vstack(zs), axis=0) / len(zs)
        score[~np.isfinite(score)] = np.nan
        return score
    return _winsor(factors[arm][S].astype(np.float64))


def run(arm="pb", holdings=50, start="2020-12-01", end=None, cost=True,
        risk=None, target_vol=0.25, dd_trigger=0.15, ma_window=200, include_last=False,
        rebalance="monthly", limit=True, delist=True, limit_mode="open", age="day",
        age_min=365, capital=0.0):
    if limit_mode not in MODES:
        raise ValueError(f"limit_mode 只能是 {MODES}，收到 {limit_mode!r}")
    if age not in AGE_MODES:
        raise ValueError(f"age 只能是 {AGE_MODES}，收到 {age!r}")
    pool = load_pool()
    fin = load_fin()
    listing = load_listing() if age == "day" else None
    if age == "day" and listing is None:
        print("⚠ 没有可用的 data/listing.json：AGE 退回「数据内行序号」口径"
              "（跑 python tools/dl_listing.py 生成，见 BRIEF47）")
    eff_age = "day" if (age == "day" and listing is not None) else "row"
    amin_bars = int(round(int(age_min) * 250 / 365)) if eff_age == "row" else int(age_min)
    start = pd.Timestamp(start)
    end = pd.Timestamp(end) if end else max(df["date"].max() for df in pool.values())
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d <= end}))
    codes, OP, AC, AH, AL, AMT, VOL, TURN, PRE, PCT, RAW, MC, ST, TS, AGE, AGED, OUT, LIMUP, LIMDN = _panel(
        pool, cal, limit_mode, listing if eff_age == "day" else None, eff_age)
    T = len(cal)
    pos = {d: i for i, d in enumerate(cal)}

    F = {}
    F["bps"] = _pit(codes, fin, cal, "bps")
    F["roe"] = _pit(codes, fin, cal, "roe")
    F["gm"] = _pit(codes, fin, cal, "gm")
    F["nm"] = _pit(codes, fin, cal, "nm")
    F["yoy_rev"] = _pit(codes, fin, cal, "yoy_rev")
    F["yoy_np"] = _pit(codes, fin, cal, "yoy_np")
    F["np_ttm"] = _pit(codes, fin, cal, "np_ttm")
    F["rev_ttm"] = _pit(codes, fin, cal, "rev_ttm")

    ret = np.full_like(AC, np.nan, dtype=np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        ret[1:] = AC[1:].astype(np.float64) / AC[:-1].astype(np.float64) - 1.0
    dfret = pd.DataFrame(ret)

    factors = {}
    with np.errstate(invalid="ignore", divide="ignore"):
        factors["pb"] = -RAW.astype(np.float64) / F["bps"].astype(np.float64)
        factors["pe"] = -MC.astype(np.float64) / F["np_ttm"].astype(np.float64)
        factors["ps"] = -MC.astype(np.float64) / F["rev_ttm"].astype(np.float64)
    factors["roe"] = F["roe"].astype(np.float64)
    factors["gm"] = F["gm"].astype(np.float64)
    factors["nm"] = F["nm"].astype(np.float64)
    factors["yoy_rev"] = F["yoy_rev"].astype(np.float64)
    factors["yoy_np"] = F["yoy_np"].astype(np.float64)
    factors["vol60"] = -dfret.rolling(60, min_periods=40).std().to_numpy()
    rollmax = pd.DataFrame(AC).rolling(60, min_periods=40).max()
    with np.errstate(invalid="ignore", divide="ignore"):
        dd = AC / rollmax.to_numpy() - 1.0
    factors["mdd60"] = -pd.DataFrame(dd).rolling(60, min_periods=40).min().to_numpy()
    factors["size"] = -MC.astype(np.float64)
    with np.errstate(invalid="ignore", divide="ignore"):
        factors["mom120"] = AC.astype(np.float64) / np.roll(AC, 120, axis=0).astype(np.float64) - 1.0
    factors["mom120"][:120] = np.nan
    # 方向：-MC/净利润 越大越便宜。亏损（np_ttm ≤ 0）或无穷收（rev_ttm ≤ 0）时比率无经济含义，置 NaN。
    # 注意：不要写 pe<=0（盈利股的 -MC/np 本来就是负的，那样会把全部盈利股滤掉）。
    for k, base in (("pe", "np_ttm"), ("ps", "rev_ttm")):
        x = factors[k]
        x[~(np.isfinite(x) & (F[base] > 0))] = np.nan

    if rebalance == "weekly":
        iso = cal.isocalendar()
        key = iso["year"].to_numpy() * 100 + iso["week"].to_numpy()
        me = pd.Series(cal, index=key).groupby(level=0).last().values
    else:
        me = pd.Series(cal, index=cal).groupby([cal.year, cal.month]).last().values
    me = [pd.Timestamp(x) for x in me]

    nav_level = bench_level = 1.0
    nav_pts = [(cal[0], 1.0)]
    bench_pts = [(cal[0], 1.0)]
    prev = []
    ws = []
    w_prev = 0.0
    rows = []
    excl = 0            # 因涨停买不到而被剔除的次数
    delayed = 0         # 因跌停顺延卖出的仓次数
    delisted = 0        # 持仓期内退市的仓次数
    for k, d in enumerate(me if include_last else me[:-1]):
        S = pos[d]
        b = S + 1
        if b >= T:
            break
        x = pos[me[k + 1]] + 1
        partial = x >= T
        if partial:
            x = T - 1
        sell_day = cal[x]

        score = build_scores(arm, S, factors)
        base_elig = (np.isfinite(RAW[S]) & np.isfinite(score) & (ST[S] == 0) & (TS[S] == 1)
                     & (RAW[S] >= 1.0))
        if eff_age == "day":
            elig = base_elig & (AGED[S] >= int(age_min)) & (OUT[S] == 0)
        else:
            # row 口径的 AGE 是「数据里第几根 K 线」≈ 交易日数。把自然日门槛换算成 K 线数
            # （一年 365 自然日 ≈ 250 交易日），这样 age=row 与旧基线逐位可比。
            elig = base_elig & (AGE[S] >= amin_bars)
        idx = np.flatnonzero(elig)
        if idx.size < holdings:
            continue
        order = idx[np.argsort(-score[idx], kind="stable")][:holdings]
        entry = OP[b, order].astype(np.float64)
        good = np.isfinite(entry) & (entry > 0)
        cols, ent = order[good], entry[good]
        n_excl = 0
        if limit and len(cols):
            # 买入日涨停 → 买不到，剔除；不补下一名，等权分母同步缩小
            keep = LIMUP[b, cols] != 1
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
        # 退市：持仓期内永久失去行情 → 最后一个有价日按 AC 清仓（不按 0，也不静默留着）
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

        # 组合层风控：只用信号日 S 及之前的净值/基准历史
        w = 1.0
        if risk:
            nh = pd.Series(dict(nav_pts))
            nh = nh[~nh.index.duplicated(keep="last")].reindex(cal[:S + 1]).ffill()
            bh = pd.Series(dict(bench_pts))
            bh = bh[~bh.index.duplicated(keep="last")].reindex(cal[:S + 1]).ffill()
            if risk == "trend":
                ma = bh.rolling(ma_window, min_periods=ma_window).mean()
                if np.isfinite(ma.iloc[-1]) and bh.iloc[-1] < ma.iloc[-1]:
                    w = 0.0
            elif risk == "vol":
                rr = nh.pct_change().tail(60).dropna()
                if len(rr) >= 40:
                    v = float(rr.std() * np.sqrt(252))
                    if v > 0:
                        w = min(1.0, target_vol / v)
            elif risk == "both":
                ma = bh.rolling(ma_window, min_periods=ma_window).mean()
                wt = 0.0 if (np.isfinite(ma.iloc[-1]) and bh.iloc[-1] < ma.iloc[-1]) else 1.0
                rr = nh.pct_change().tail(60).dropna()
                wv = 1.0
                if len(rr) >= 40:
                    v = float(rr.std() * np.sqrt(252))
                    if v > 0:
                        wv = min(1.0, target_vol / v)
                w = wt * wv
            elif risk == "dd":
                peak = float(nh.cummax().iloc[-1])
                ddn = nh.iloc[-1] / peak - 1 if peak > 0 else 0.0
                w = 0.5 if ddn <= -dd_trigger else 1.0
        ws.append(w)

        vp = path_with_sales(AC, b, t_sell, cols, ent, sx, exitp)
        prev_v = 1.0
        for i, t in enumerate(range(b, t_sell + 1)):
            v = float(vp[i])
            if np.isfinite(v):
                if prev_v > 0 and v > 0 and w > 0:
                    nav_level *= 1 + w * (v / prev_v - 1.0)
                nav_pts.append((cal[t], nav_level))
                prev_v = v

        gross = float(np.mean(exitp / ent - 1))
        replaced = 1.0 if not prev else len(set(cols.tolist()) - set(prev)) / len(cols)
        # 成本按本期与上期仓位的较大者计（空仓卖出也要收费）
        cost_w = max(w, w_prev) if k > 0 else w
        c_ = period_cost(replaced, sell_day, first=(k == 0), capital=capital, n_pos=holdings) if cost else 0.0
        net = w * gross - cost_w * c_
        if cost_w > 0:
            nav_level *= 1 - cost_w * c_
        nav_pts[-1] = (cal[t_sell], nav_level)
        w_prev = w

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
                     "w": round(w, 3), "gross": round(gross, 5), "cost": round(c_, 6),
                     "net": round(net, 5), "nav": round(nav_level, 5), "excl_limit": n_excl,
                     "notes": ";".join(notes),
                     "codes": ",".join(str(codes[int(j)]) for j in cols)})
        prev = cols.tolist()

    nav_s = pd.Series(dict(nav_pts))
    nav_s = nav_s[~nav_s.index.duplicated(keep="last")]
    bench_s = pd.Series(dict(bench_pts))
    bench_s = bench_s[~bench_s.index.duplicated(keep="last")]
    m = metrics(nav_s, "D")
    mb = metrics(bench_s, "D") if len(bench_s) > 2 else {}
    tr = pd.DataFrame(rows)
    rtag = "W" if rebalance == "weekly" else ""
    summary = {"capital": capital, "strategy": f"factor {arm}{('+' + risk) if risk else ''}{rtag} N={holdings}", "arm": arm, "rebalance": rebalance,
               "risk": risk, "weight_avg": round(float(np.mean(ws)), 3) if ws else None,
               "limit": bool(limit), "delist": bool(delist), "limit_mode": limit_mode if limit else None,
               "age": eff_age, "age_min": int(age_min),
               "age_src": "listing.json" if eff_age == "day" else ("fallback:row" if age == "day" else "row"),
               "limit_skips": excl, "sell_delayed": delayed, "delisted": delisted,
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
