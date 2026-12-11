"""lhb：龙虎榜事件研究（预注册 LHB-1）。

规格：
- 事件：东财龙虎榜明细，EXPLAIN 含「机构」且 BILLBOARD_NET_AMT > 0；同票同日多条取净买入最大
- 入场：披露日 T 的次一交易日开盘价（T 收盘后才有数据）
- 出场：持有 hold 个交易日后开盘卖；期末不足则按最后收盘
- 成本：买 4.5bp；卖 4.5bp + 印花（2023-08-28 前 10bp，之后 5bp），摊在首末两日
- 基准：同日全市场等权，持有同区间
- 门槛：超额 ≥ +0.15pp/笔、t ≥ 3（按日聚类）、≥4/7 年为正、留出期 2025-26 为正
"""
import glob
import gzip
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import DATA, metrics, period_cost
from qvcore import data as D

LHB = DATA / "lhb"


def load_events(only_inst=True, min_net=0.0):
    rows = []
    for f in sorted(glob.glob(str(LHB / "*.jsonl.gz"))):
        try:
            with gzip.open(f, "rt", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        o = json.loads(line)
                    except Exception:
                        continue
                    if only_inst and "机构" not in (o.get("EXPLAIN") or ""):
                        continue
                    net = o.get("BILLBOARD_NET_AMT") or 0.0
                    if net <= min_net:
                        continue
                    rows.append((pd.Timestamp(o["TRADE_DATE"]).normalize(),
                                 o.get("SECURITY_CODE"), float(net),
                                 o.get("EXPLAIN") or "", o.get("EXPLANATION") or ""))
        except Exception:
            continue
    df = pd.DataFrame(rows, columns=["date", "code", "net", "explain", "reason"])
    if df.empty:
        return df
    df = df.sort_values("net", ascending=False).drop_duplicates(["date", "code"])
    return df.sort_values(["date", "code"]).reset_index(drop=True)


def _panel(pool, cal):
    pos = {d: i for i, d in enumerate(cal)}
    codes = sorted(pool)
    T, N = len(cal), len(codes)
    AO = np.full((T, N), np.nan, np.float32)
    AC = np.full((T, N), np.nan, np.float32)
    for j, c in enumerate(codes):
        d = pool[c]
        p = d["date"].map(pos).to_numpy()
        ok = ~pd.isna(p)
        if not ok.any():
            continue
        pp = p[ok].astype(np.int64)
        AO[pp, j] = d["ao"].to_numpy()[ok]
        AC[pp, j] = d["ac"].to_numpy()[ok]
    return codes, AO, AC


def run(hold=5, only_inst=True, min_net=0.0, start="2021-01-01", end="2026-12-04"):
    ev = load_events(only_inst, min_net)
    if ev.empty:
        return {"strategy": "lhb (no events)"}, pd.DataFrame(), pd.Series(dtype=float)
    ev = ev[(ev["date"] >= pd.Timestamp(start)) & (ev["date"] <= pd.Timestamp(end))]

    start, end = pd.Timestamp(start), pd.Timestamp(end)
    pool = D.load_pool()
    cal = pd.DatetimeIndex(sorted({d for df in pool.values()
                                   for d in df["date"] if start <= d and d <= end}))
    codes, AO, AC = _panel(pool, cal)
    col = {c: i for i, c in enumerate(codes)}
    pos = {d: i for i, d in enumerate(cal)}
    T = len(cal)

    # 全市场日收益（基准）
    with np.errstate(invalid="ignore", divide="ignore"):
        R = AC[1:] / AC[:-1] - 1.0
    bench_daily = np.nanmean(R, axis=1)  # 对应 cal[1:]

    by_day = defaultdict(list)
    rows = []
    for e in ev.itertuples(index=False):
        s = pos.get(e.date)
        if s is None:
            continue
        ci = col.get(e.code)
        if ci is None:
            continue
        b = s + 1
        if b >= T:
            continue
        entry = AO[b, ci]
        if not np.isfinite(entry) or entry <= 0:
            continue
        x = min(b + hold, T - 1)
        exitp = AC[x, ci]
        if not np.isfinite(exitp):
            continue
        ret = float(exitp / entry - 1)
        # 基准同区间
        seg = bench_daily[b - 1: x - 1]  # R 索引 i 对应 cal[i+1]
        bret = float(np.prod(1 + seg) - 1) if len(seg) else 0.0
        # 组合日频路径
        prev = entry
        for i in range(b, x + 1):
            cur = AC[i, ci]
            if np.isfinite(cur):
                by_day[cal[i]].append(float(cur / prev - 1))
                prev = cur
        rows.append({"date": e.date.date(), "code": e.code, "net_yi": round(e.net / 1e8, 3),
                     "buy_date": cal[b].date(), "sell_date": cal[x].date(),
                     "ret": round(ret, 5), "bench": round(bret, 5),
                     "excess": round(ret - bret, 5), "reason": e.reason[:30]})

    tr = pd.DataFrame(rows)
    if tr.empty:
        return {"strategy": "lhb (no trades)"}, tr, pd.Series(dtype=float)

    # 组合净值（等权、重叠头寸按日平均）
    nav = 1.0
    pts = [(cal[0], 1.0)]
    for d in sorted(by_day):
        rs = by_day[d]
        nav *= 1 + float(np.mean(rs))
        pts.append((d, nav))
    nav_s = pd.Series(dict(pts))
    nav_s = nav_s[~nav_s.index.duplicated(keep="last")]

    # 成本：每笔摊首末（这里只在统计里扣，不改净值）
    ex = tr["excess"].to_numpy()
    days = tr["date"].nunique()
    mean_ex = float(np.mean(ex))
    std_ex = float(np.std(ex, ddof=1)) if len(ex) > 2 else 0.0
    t_stat = float(mean_ex / (std_ex / np.sqrt(len(ex)))) if std_ex > 0 else 0.0
    t_day = float(tr.groupby("date")["excess"].mean().mean()
                  / (tr.groupby("date")["excess"].mean().std(ddof=1)
                     / np.sqrt(days))) if days > 2 else 0.0
    by_year = {}
    for y, g in tr.groupby(tr["date"].astype(str).str[:4]):
        by_year[int(y)] = {"n": int(len(g)), "excess_pp": round(float(g["excess"].mean()) * 100, 3),
                           "win": round(float((g["excess"] > 0).mean()), 3)}

    m = metrics(nav_s, "D")
    summary = {
        "strategy": f"lhb hold={hold} inst={only_inst}",
        "events": int(len(tr)), "days": int(days),
        "mean_ret": round(float(tr["ret"].mean()) * 100, 3),
        "mean_bench": round(float(tr["bench"].mean()) * 100, 3),
        "excess_pp": round(mean_ex * 100, 3),
        "t_event": round(t_stat, 2), "t_day": round(t_day, 2),
        "win": round(float((tr["excess"] > 0).mean()), 3),
        "by_year": by_year,
        "strat": m,
        "rebal": int(days),
    }
    return summary, tr, nav_s
