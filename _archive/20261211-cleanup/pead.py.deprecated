#!/usr/bin/env python3
"""BRIEF22 · PEAD 事件研究。预注册口径，跑一次，不改参数。

  QV_DATA=./data python3 pead.py
"""
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from qvcore.core import DATA, metrics
from qvstrategies.factor import _panel, load_pool
from qvcore.paths import RUNS

FIN = DATA / "fin"



def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load_events():
    rows = []
    for f in sorted(FIN.glob("*.csv.gz")):
        try:
            df = pd.read_csv(f, usecols=lambda c: c in (
                "SECURITY_CODE", "REPORTDATE", "NOTICE_DATE", "SJLTZ",
                "YSTZ", "SECURITY_NAME_ABBR"))
        except Exception:
            continue
        rows.append(df)
    df = pd.concat(rows, ignore_index=True)
    df = df.dropna(subset=["NOTICE_DATE", "REPORTDATE"])
    df["code"] = df["SECURITY_CODE"].astype(str).str.zfill(6)
    df["notice"] = pd.to_datetime(df["NOTICE_DATE"]).dt.normalize()
    df["report"] = pd.to_datetime(df["REPORTDATE"]).dt.normalize()
    df["sjltz"] = pd.to_numeric(df["SJLTZ"], errors="coerce")
    df = df.dropna(subset=["sjltz"])
    # 同一 code+report 取最早披露 = 投资者第一次看到的
    df = df.sort_values("notice").drop_duplicates(["code", "report"], keep="first")
    name = df.get("SECURITY_NAME_ABBR", pd.Series([""] * len(df))).astype(str)
    return pd.DataFrame({"code": df["code"].to_numpy(), "name": name.to_numpy(),
                         "notice": df["notice"].to_numpy(), "sjltz": df["sjltz"].to_numpy()})


def run(hold=20, q=0.2, start="2021-01-01", end="2026-11-30"):
    t0 = time.time()
    ev = load_events()
    log("events", len(ev))
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    ev = ev[(ev.notice >= start) & (ev.notice <= end)]

    pool = load_pool()
    cal = pd.DatetimeIndex(sorted({d for df in pool.values() for d in df["date"]}))
    codes, OP, AC, RAW, MC, ST, TS, AGE = _panel(pool, cal)
    pos = {d: i for i, d in enumerate(cal)}
    col = {c: i for i, c in enumerate(codes)}
    T = len(cal)
    log("panel", len(codes), "x", T)

    rows = []
    for notice, g in ev.groupby("notice"):
        if len(g) < 20:
            continue
        thr = g["sjltz"].quantile([q, 1 - q]).to_numpy()
        top = g[g["sjltz"] >= thr[1]]
        bot = g[g["sjltz"] <= thr[0]]
        day = pd.Timestamp(notice)
        # T = 公告日之后第一个交易日（含周末顺延）
        i = int(np.searchsorted(cal.values, np.datetime64(day), side="right"))
        if i >= T:
            continue
        if i + hold >= T:
            continue
        # 基准：当日全市场可交易（用同一批有开盘价的）
        valid = np.isfinite(OP[i]) & (OP[i] > 0) & (ST[i] == 0) & (TS[i] == 1)
        bench = None
        if valid.sum() >= 100:
            ent_all = OP[i, valid].astype(float)
            ext_all = OP[i + hold, valid].astype(float)
            ok = np.isfinite(ext_all) & (ext_all > 0)
            if ok.sum() >= 100:
                bench = float(np.mean(ext_all[ok] / ent_all[ok] - 1))
        for tag, sub in (("top", top), ("bot", bot)):
            for _, e in sub.iterrows():
                j = col.get(e["code"])
                if j is None:
                    continue
                if not (np.isfinite(OP[i, j]) and OP[i, j] > 0):
                    continue
                if not (ST[i, j] == 0 and TS[i, j] == 1):
                    continue
                if not (np.isfinite(OP[i + hold, j]) and OP[i + hold, j] > 0):
                    continue
                r = float(OP[i + hold, j] / OP[i, j] - 1)
                rows.append({"notice": str(day.date()), "code": e["code"], "name": e["name"],
                             "tag": tag, "sjltz": float(e["sjltz"]), "ret": r,
                             "bench": bench, "excess": (r - bench) if bench is not None else np.nan})
    df = pd.DataFrame(rows)
    log("trades", len(df))

    COST = (0.00045 * 2 + 0.0005)  # 买4.5 + 卖4.5 + 印花5bp
    out = {"brief": "BRIEF22-pead", "hold": hold, "q": q}
    for tag in ("top", "bot"):
        d = df[df.tag == tag].copy()
        if d.empty:
            out[tag] = {"n": 0}
            continue
        d["net"] = d["ret"] - COST
        d["net_ex"] = d["excess"] - COST
        daily = d.groupby("notice")["net_ex"].mean()
        t_day = float(daily.mean() / daily.std() * np.sqrt(len(daily))) if len(daily) > 2 else 0.0
        d["year"] = pd.to_datetime(d["notice"]).dt.year
        by = d.groupby("year")["net_ex"].mean()
        out[tag] = {
            "n": int(len(d)), "days": int(len(daily)),
            "mean_ret": round(float(d["ret"].mean()), 5),
            "mean_bench": round(float(d["bench"].mean()), 5),
            "mean_excess": round(float(d["excess"].mean()), 5),
            "mean_net_excess": round(float(d["net_ex"].mean()), 5),
            "pp_per_trade": round(float(d["net_ex"].mean()) * 100, 3),
            "t_day": round(t_day, 2),
            "win": round(float((d["net_ex"] > 0).mean()), 4),
            "by_year": {int(k): round(float(v) * 100, 3) for k, v in by.items()},
            "pos_years": f"{int((by > 0).sum())}/{len(by)}",
        }
    top = out["top"]
    out["verdict"] = {
        "excess>=0.3pp": top.get("pp_per_trade", 0) >= 0.3,
        "t>=3": top.get("t_day", 0) >= 3,
        ">=4/6 years": int(top.get("pos_years", "0/0").split("/")[0]) >= 4,
        "2025-26 positive": all(v > 0 for k, v in top.get("by_year", {}).items() if k >= 2025),
    }
    out["cost_bp"] = round(COST * 10000, 1)
    out["elapsed"] = round(time.time() - t0, 1)
    OUT.mkdir(parents=True, exist_ok=True)
    fn = OUT / ("pead_" + time.strftime("%Y%m%d-%H%M") + ".json")
    fn.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    run()
