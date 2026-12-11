"""统一数据层：日线面板、ETF、分钟、日历。

只读 DATA（默认 ~/shit-projects/quant-v2/data），不写、不改。
所有策略从这里拿数据，禁止各自 glob 一套。
"""
import glob
import os

import numpy as np
import pandas as pd

from qvcore.core import DATA

DAILY = DATA / "all_daily_bs"
ETF = DATA / "etf"
MINUTE = DATA / "minute" / "adj"


def daily_files(prefixes=("60", "00")):
    out = []
    for f in glob.glob(str(DAILY / "*.csv.gz")):
        base = os.path.basename(f).split(".")[0]
        if not prefixes or base.startswith(tuple(prefixes)):
            out.append((base, f))
    return out


def load_daily_code(path):
    d = pd.read_csv(path, parse_dates=["date"])
    if d.empty:
        return None
    d = d.sort_values("date").reset_index(drop=True)
    d["fac"] = (1 + d["pctChg"].fillna(0) / 100).cumprod() / d["close"]
    d["ao"] = d["open"] * d["fac"]
    d["ac"] = d["close"] * d["fac"]
    d["age"] = np.arange(len(d))
    return d


def load_pool(prefixes=("60", "00"), limit=None):
    out = {}
    for code, f in daily_files(prefixes):
        d = load_daily_code(f)
        if d is not None:
            out[code] = d
        if limit and len(out) >= limit:
            break
    return out


def panel(codes, field="ac"):
    """宽表：index=date, columns=code。field 默认后复权收盘。"""
    cols = {}
    for c in codes:
        f = DAILY / f"{c}.csv.gz"
        if not f.exists():
            continue
        d = load_daily_code(f)
        if d is not None and field in d:
            cols[c] = d.set_index("date")[field]
    return pd.DataFrame(cols).sort_index()


def trading_calendar(pool=None, start=None, end=None):
    if pool is None:
        pool = load_pool()
    cal = sorted({d for df in pool.values() for d in df["date"]})
    idx = pd.DatetimeIndex(cal)
    if start:
        idx = idx[idx >= pd.Timestamp(start)]
    if end:
        idx = idx[idx <= pd.Timestamp(end)]
    return idx


def load_etf():
    out = {}
    for f in glob.glob(str(ETF / "*.csv")):
        code = os.path.basename(f)[:-4]
        d = pd.read_csv(f, parse_dates=["date"]).set_index("date").sort_index()
        out[code] = d["close"]
    return pd.DataFrame(out).dropna(how="all")


def minute_codes():
    return sorted(p.name for p in MINUTE.iterdir() if p.is_dir())


def load_minute_raw(code):
    """原始列：date,time,open,high,low,close,volume,amount。"""
    d0 = MINUTE / code
    if not d0.is_dir():
        return None
    parts = [pd.read_csv(f) for f in sorted(d0.glob("*.csv.gz"))]
    return pd.concat(parts, ignore_index=True) if parts else None


def load_minute(code, start=None, end=None):
    """返回带 datetime 列的 5 分钟 DataFrame；按 start/end 过滤。"""
    d = load_minute_raw(code)
    if d is None:
        return None
    if "datetime" not in d.columns:
        if "time" in d.columns:
            d["datetime"] = pd.to_datetime(d["time"].astype(str).str[:14], format="%Y%m%d%H%M%S")
        else:
            d["datetime"] = pd.to_datetime(d["date"])
    else:
        d["datetime"] = pd.to_datetime(d["datetime"])
    if start:
        d = d[d["datetime"] >= pd.Timestamp(start)]
    if end:
        d = d[d["datetime"] <= pd.Timestamp(end)]
    return d.sort_values("datetime").reset_index(drop=True)


def freshness(pool=None, sample=80):
    """数据新鲜度：日线最新日期分布（抽样）。"""
    if pool is None:
        fs = daily_files()
        step = max(1, len(fs) // sample)
        pool = {}
        for code, f in fs[::step]:
            d = load_daily_code(f)
            if d is not None:
                pool[code] = d
    last = pd.Series({c: df["date"].iloc[-1] for c, df in pool.items()})
    return {
        "n": int(len(last)),
        "latest": str(last.max().date()) if len(last) else None,
        "oldest": str(last.min().date()) if len(last) else None,
        "stale_count": int((last < last.max()).sum()),
        "stale_codes": [str(c) for c in last[last < last.max()].index[:20]],
    }
